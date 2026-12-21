package talewikihttp

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"github.com/firstTimeFreeNow/UDM/apps/bff/internal/observability"
	"io"
	"log/slog"
	"net"
	"net/http"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	usecase "github.com/firstTimeFreeNow/UDM/apps/bff/internal/application/talewiki"
	"github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain"
	knowledge "github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain/talewiki"
)

type Handler struct {
	service *usecase.Service
	now     func() time.Time
	mu      sync.Mutex
	cache   map[string]cacheEntry
}
type cacheEntry struct {
	data    json.RawMessage
	etag    string
	expires time.Time
}

func New(service *usecase.Service) *Handler {
	return &Handler{service: service, now: time.Now, cache: map[string]cacheEntry{}}
}
func (h *Handler) active() bool { return h.service.Active() }

var requestIDPattern = regexp.MustCompile(`^[A-Za-z0-9_-]{8,80}$`)

func requestID(r *http.Request) string {
	if id := r.Header.Get("X-Request-Id"); requestIDPattern.MatchString(id) {
		return id
	}
	return domain.NewID()
}

var errorStatus = map[string]int{
	"AUTH_REQUIRED":         http.StatusUnauthorized,
	"FORBIDDEN":             http.StatusForbidden,
	"QUESTION_DISABLED":     http.StatusForbidden,
	"RATE_LIMITED":          http.StatusTooManyRequests,
	"DAILY_LIMIT_EXCEEDED":  http.StatusTooManyRequests,
	"GLOBAL_LIMIT_EXCEEDED": http.StatusTooManyRequests,
	"NOT_FOUND":             http.StatusNotFound,
	"INVALID_REQUEST":       http.StatusBadRequest,
	"UPSTREAM_UNAVAILABLE":  http.StatusServiceUnavailable,
	"DATABASE_ERROR":        http.StatusServiceUnavailable,
}

func (h *Handler) fail(w http.ResponseWriter, r *http.Request, code string) {
	status, ok := errorStatus[code]
	if !ok {
		status = http.StatusServiceUnavailable
		code = "UPSTREAM_UNAVAILABLE"
	}

	id := requestID(r)
	component := "bff"
	if code == "DATABASE_ERROR" {
		component = "database"
	}
	level := slog.LevelWarn
	if status >= 500 {
		level = slog.LevelError
	}
	slog.Log(r.Context(), level, "TaleWiki request failed", "component", component,
		"code", code, "requestId", id, "httpStatus", status, "method", r.Method, "route", r.Pattern)
	if status >= 500 && code != "DATABASE_ERROR" {
		observability.Failure(r.Context(), "bff", "http.response", code, "")
	}
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Cache-Control", "private, no-store")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(map[string]any{
		"version": 1, "requestId": id, "ok": false,
		"error": map[string]any{"code": code, "outcomeUnknown": false},
	})
}

func (h *Handler) failErr(w http.ResponseWriter, r *http.Request, err error) {
	h.fail(w, r, knowledge.CodeOf(err))
}

// writeData emits the shared envelope. When cacheControl is non-empty the
// payload is ETag-cached (in memory and via HTTP validators).
func (h *Handler) writeData(w http.ResponseWriter, r *http.Request, data any, cacheKey, cacheControl string, ttl time.Duration) {
	raw, err := json.Marshal(data)
	if err != nil {
		h.fail(w, r, "UPSTREAM_UNAVAILABLE")
		return
	}
	h.writeRawData(w, r, raw, cacheKey, cacheControl, ttl)
}

func (h *Handler) writeRawData(w http.ResponseWriter, r *http.Request, raw json.RawMessage, cacheKey, cacheControl string, ttl time.Duration) {
	etag := ""
	if cacheControl != "" {
		sum := sha256.Sum256(raw)
		etag = `"` + hex.EncodeToString(sum[:16]) + `"`
		if cacheKey != "" {
			h.mu.Lock()
			if len(h.cache) > 512 {
				h.cache = map[string]cacheEntry{}
			}
			h.cache[cacheKey] = cacheEntry{data: raw, etag: etag, expires: h.now().Add(ttl)}
			h.mu.Unlock()
		}
		w.Header().Set("ETag", etag)
		w.Header().Set("Cache-Control", cacheControl)
		if match := r.Header.Get("If-None-Match"); match == etag || match == "*" {
			w.WriteHeader(http.StatusNotModified)
			return
		}
	} else {
		w.Header().Set("Cache-Control", "private, no-store")
	}
	w.Header().Set("Content-Type", "application/json")
	_ = json.NewEncoder(w).Encode(map[string]any{
		"version": 1, "requestId": requestID(r), "ok": true, "data": raw,
	})
}

func (h *Handler) cached(key string) (cacheEntry, bool) {
	h.mu.Lock()
	defer h.mu.Unlock()
	entry, ok := h.cache[key]
	if !ok || h.now().After(entry.expires) {
		return cacheEntry{}, false
	}
	return entry, true
}

func clientIP(r *http.Request) string {
	if xff := r.Header.Get("X-Forwarded-For"); xff != "" {
		first := strings.TrimSpace(strings.Split(xff, ",")[0])
		if net.ParseIP(first) != nil {
			return first
		}
	}
	host, _, err := net.SplitHostPort(r.RemoteAddr)
	if err != nil {
		return r.RemoteAddr
	}
	return host
}

func (h *Handler) Search(w http.ResponseWriter, r *http.Request) {
	if !h.active() {
		h.fail(w, r, "UPSTREAM_UNAVAILABLE")
		return
	}
	if err := h.service.CheckPublic(clientIP(r)); err != nil {
		h.failErr(w, r, err)
		return
	}

	q := strings.TrimSpace(r.URL.Query().Get("q"))
	typeFilter := r.URL.Query().Get("type")
	limit := 20
	if v := r.URL.Query().Get("limit"); v != "" {
		n, err := strconv.Atoi(v)
		if err != nil || n < 1 {
			h.fail(w, r, "INVALID_REQUEST")
			return
		}
		limit = min(n, 50)
	}
	if q == "" || utf8.RuneCountInString(q) > 200 || (typeFilter != "" && !knowledge.EntityTypes[typeFilter]) {
		h.fail(w, r, "INVALID_REQUEST")
		return
	}
	cacheKey := "search\x00" + q + "\x00" + typeFilter + "\x00" + strconv.Itoa(limit)
	if entry, ok := h.cached(cacheKey); ok {
		h.writeRawData(w, r, entry.data, "", "public, max-age=60, stale-while-revalidate=300", 0)
		return
	}
	data, err := h.service.Search(r.Context(), q, typeFilter, limit)
	if err != nil {
		h.failErr(w, r, err)
		return
	}
	if data.Results == nil {
		data.Results = []knowledge.SearchResult{}
	}
	if data.Categories == nil {
		data.Categories = []knowledge.CategoryCount{}
	}
	h.writeData(w, r, data, cacheKey, "public, max-age=60, stale-while-revalidate=300", time.Minute)
}

func (h *Handler) View(w http.ResponseWriter, r *http.Request, entityType, slug string) {
	if !h.active() {
		h.fail(w, r, "UPSTREAM_UNAVAILABLE")
		return
	}
	if err := h.service.CheckPublic(clientIP(r)); err != nil {
		h.failErr(w, r, err)
		return
	}

	if !knowledge.EntityTypes[entityType] || slug == "" || utf8.RuneCountInString(slug) > 200 {
		h.fail(w, r, "INVALID_REQUEST")
		return
	}
	cacheKey := "view\x00" + entityType + "\x00" + slug
	if entry, ok := h.cached(cacheKey); ok {
		h.writeRawData(w, r, entry.data, "", "public, max-age=300, stale-while-revalidate=600", 0)
		return
	}
	data, err := h.service.View(r.Context(), entityType, slug)
	if err != nil {
		h.failErr(w, r, err)
		return
	}
	if data == nil {
		h.fail(w, r, "NOT_FOUND")
		return
	}
	h.writeData(w, r, data, cacheKey, "public, max-age=300, stale-while-revalidate=600", 5*time.Minute)
}

// authenticate requires a Firebase ID token from the Google provider when
// the provider claim is available.

func (h *Handler) authenticate(w http.ResponseWriter, r *http.Request) (string, bool) {
	header := r.Header.Get("Authorization")
	if !strings.HasPrefix(header, "Bearer ") {
		h.fail(w, r, "AUTH_REQUIRED")
		return "", false
	}
	uid, err := h.service.Authenticate(r.Context(), strings.TrimPrefix(header, "Bearer "))
	if err != nil {
		h.failErr(w, r, err)
		return "", false
	}
	return uid, true
}
func (h *Handler) Usage(w http.ResponseWriter, r *http.Request) {
	if !h.active() {
		h.fail(w, r, "UPSTREAM_UNAVAILABLE")
		return
	}
	uid, ok := h.authenticate(w, r)
	if !ok {
		return
	}
	usage, err := h.service.Usage(r.Context(), uid)
	if err != nil {
		h.failErr(w, r, err)
		return
	}
	h.writeData(w, r, usage, "", "", 0)
}

func (h *Handler) Feedback(w http.ResponseWriter, r *http.Request) {
	if !h.active() {
		h.fail(w, r, "UPSTREAM_UNAVAILABLE")
		return
	}
	uid, ok := h.authenticate(w, r)
	if !ok {
		return
	}
	var req usecase.FeedbackRequest
	if !decodeBody(w, r, &req) {
		h.fail(w, r, "INVALID_REQUEST")
		return
	}
	if err := h.service.Feedback(r.Context(), uid, req); err != nil {
		h.failErr(w, r, err)
		return
	}
	h.writeData(w, r, map[string]bool{"accepted": true}, "", "", 0)
}
func decodeBody(w http.ResponseWriter, r *http.Request, dst any) bool {
	r.Body = http.MaxBytesReader(w, r.Body, 64*1024)
	dec := json.NewDecoder(r.Body)
	dec.DisallowUnknownFields()
	if dec.Decode(dst) != nil {
		return false
	}
	// Reject trailing data.
	if err := dec.Decode(&struct{}{}); err != io.EOF {
		return false
	}
	return true
}

func (h *Handler) Ask(w http.ResponseWriter, r *http.Request) {
	if !h.active() {
		h.fail(w, r, "UPSTREAM_UNAVAILABLE")
		return
	}
	uid, ok := h.authenticate(w, r)
	if !ok {
		return
	}
	var req usecase.AskRequest
	if !decodeBody(w, r, &req) {
		h.fail(w, r, "INVALID_REQUEST")
		return
	}
	session, err := h.service.PrepareAsk(r.Context(), uid, req)
	if err != nil {
		h.failErr(w, r, err)
		return
	}
	defer session.Close()
	flusher, canFlush := w.(http.Flusher)
	w.Header().Set("Content-Type", "text/event-stream")
	w.Header().Set("Cache-Control", "private, no-store")
	w.Header().Set("X-Accel-Buffering", "no")
	w.WriteHeader(http.StatusOK)
	send := func(ev usecase.Event) error {
		if ev.Type == "error" {
			observability.Failure(r.Context(), "bff", "ask.stream", ev.ErrorCode, "")
		}

		raw, err := json.Marshal(ev)
		if err != nil {
			return err
		}
		if _, err := fmt.Fprintf(w, "event: %s\ndata: %s\n\n", ev.Type, raw); err != nil {
			return err
		}
		if canFlush {
			flusher.Flush()
		}
		return nil
	}
	session.Stream(r.Context(), send)
}

func (h *Handler) InvalidRequest(w http.ResponseWriter, r *http.Request) {
	h.fail(w, r, "INVALID_REQUEST")
}
