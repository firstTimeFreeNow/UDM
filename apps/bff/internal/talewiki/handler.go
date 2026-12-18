package talewiki

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	"github.com/firstTimeFreeNow/UDM/apps/bff/internal/config"
	"github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain"
)

// Verifier validates a Firebase ID token and returns the uid and the
// sign-in provider claim ("" when unavailable).
type Verifier func(ctx context.Context, token string) (uid, provider string, err error)

type Handler struct {
	cfg    config.TaleWiki
	store  Store
	gen    Generator
	verify Verifier
	now    func() time.Time

	ipLimiter  *windowLimiter
	askLimiter *windowLimiter

	mu       sync.Mutex
	inflight map[string]bool
	cache    map[string]cacheEntry
}

type cacheEntry struct {
	data    json.RawMessage
	etag    string
	expires time.Time
}

func New(cfg config.TaleWiki, store Store, gen Generator, verify Verifier) *Handler {
	h := &Handler{
		cfg: cfg, store: store, gen: gen, verify: verify, now: time.Now,
		inflight: map[string]bool{}, cache: map[string]cacheEntry{},
	}
	h.ipLimiter = newWindowLimiter(cfg.SearchRatePerMinute, time.Minute, h.now)
	h.askLimiter = newWindowLimiter(cfg.AskRatePerMinute, time.Minute, h.now)
	return h
}

func (h *Handler) limits() Limits {
	return Limits{
		UserDaily: h.cfg.UserDailyLimit, TrustedDaily: h.cfg.TrustedDailyLimit,
		AdminDaily: h.cfg.AdminDailyLimit, GlobalDaily: h.cfg.GlobalDailyLimit,
	}
}

var requestIDPattern = regexp.MustCompile(`^[A-Za-z0-9_-]{8,80}$`)

func requestID(r *http.Request) string {
	if id := r.Header.Get("X-Request-Id"); requestIDPattern.MatchString(id) {
		return id
	}
	return domain.NewID()
}

func (h *Handler) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Vary", "Origin")
	w.Header().Set("X-Content-Type-Options", "nosniff")
	path := strings.TrimSuffix(r.URL.Path, "/")
	switch {
	case r.Method == http.MethodGet && path == "/v1/talewiki/search":
		h.search(w, r)
	case r.Method == http.MethodGet && strings.HasPrefix(path, "/v1/talewiki/views/"):
		rest := strings.TrimPrefix(path, "/v1/talewiki/views/")
		parts := strings.Split(rest, "/")
		if len(parts) != 2 {
			h.fail(w, r, "NOT_FOUND")
			return
		}
		h.view(w, r, parts[0], parts[1])
	case r.Method == http.MethodPost && path == "/v1/talewiki/ask":
		h.ask(w, r)
	case r.Method == http.MethodGet && path == "/v1/talewiki/me/usage":
		h.usage(w, r)
	case r.Method == http.MethodPost && path == "/v1/talewiki/feedback":
		h.feedback(w, r)
	default:
		h.fail(w, r, "NOT_FOUND")
	}
}

func (h *Handler) active() bool { return h.cfg.Active() && h.store != nil }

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
}

func (h *Handler) fail(w http.ResponseWriter, r *http.Request, code string) {
	status, ok := errorStatus[code]
	if !ok {
		status = http.StatusServiceUnavailable
		code = "UPSTREAM_UNAVAILABLE"
	}
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Cache-Control", "private, no-store")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(map[string]any{
		"version": 1, "requestId": requestID(r), "ok": false,
		"error": map[string]any{"code": code, "outcomeUnknown": false},
	})
}

func (h *Handler) failErr(w http.ResponseWriter, r *http.Request, err error) {
	h.fail(w, r, codeOf(err))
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

func (h *Handler) search(w http.ResponseWriter, r *http.Request) {
	if !h.active() {
		h.fail(w, r, "UPSTREAM_UNAVAILABLE")
		return
	}
	if !h.ipLimiter.Allow(clientIP(r)) {
		h.fail(w, r, "RATE_LIMITED")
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
	if q == "" || utf8.RuneCountInString(q) > 200 || (typeFilter != "" && !EntityTypes[typeFilter]) {
		h.fail(w, r, "INVALID_REQUEST")
		return
	}
	cacheKey := "search\x00" + q + "\x00" + typeFilter + "\x00" + strconv.Itoa(limit)
	if entry, ok := h.cached(cacheKey); ok {
		h.writeRawData(w, r, entry.data, "", "public, max-age=60, stale-while-revalidate=300", 0)
		return
	}
	data, err := h.store.Search(r.Context(), q, typeFilter, limit, WantsHistory(q))
	if err != nil {
		h.failErr(w, r, err)
		return
	}
	if data.Results == nil {
		data.Results = []SearchResult{}
	}
	if data.Categories == nil {
		data.Categories = []CategoryCount{}
	}
	h.writeData(w, r, data, cacheKey, "public, max-age=60, stale-while-revalidate=300", time.Minute)
}

func (h *Handler) view(w http.ResponseWriter, r *http.Request, entityType, slug string) {
	if !h.active() {
		h.fail(w, r, "UPSTREAM_UNAVAILABLE")
		return
	}
	if !h.ipLimiter.Allow(clientIP(r)) {
		h.fail(w, r, "RATE_LIMITED")
		return
	}
	if !EntityTypes[entityType] || slug == "" || utf8.RuneCountInString(slug) > 200 {
		h.fail(w, r, "INVALID_REQUEST")
		return
	}
	cacheKey := "view\x00" + entityType + "\x00" + slug
	if entry, ok := h.cached(cacheKey); ok {
		h.writeRawData(w, r, entry.data, "", "public, max-age=300, stale-while-revalidate=600", 0)
		return
	}
	data, err := h.store.View(r.Context(), entityType, slug)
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
	if h.verify == nil || !strings.HasPrefix(header, "Bearer ") {
		h.fail(w, r, "AUTH_REQUIRED")
		return "", false
	}
	uid, provider, err := h.verify(r.Context(), strings.TrimPrefix(header, "Bearer "))
	if err != nil || uid == "" {
		h.fail(w, r, "AUTH_REQUIRED")
		return "", false
	}
	if provider != "" && provider != "google.com" {
		h.fail(w, r, "FORBIDDEN")
		return "", false
	}
	return uid, true
}

func (h *Handler) usage(w http.ResponseWriter, r *http.Request) {
	if !h.active() {
		h.fail(w, r, "UPSTREAM_UNAVAILABLE")
		return
	}
	uid, ok := h.authenticate(w, r)
	if !ok {
		return
	}
	usage, err := h.store.Usage(r.Context(), uid, h.limits())
	if err != nil {
		h.failErr(w, r, err)
		return
	}
	h.writeData(w, r, usage.UsageData, "", "", 0)
}

type feedbackRequest struct {
	Rating             string   `json:"rating"`
	Category           *string  `json:"category"`
	Comment            *string  `json:"comment"`
	CandidateEntityIDs []string `json:"candidateEntityIds"`
	DatasetVersion     string   `json:"datasetVersion"`
	Model              string   `json:"model"`
	IncludedQuestion   *string  `json:"includedQuestion"`
	IncludedAnswer     *string  `json:"includedAnswer"`
}

func (h *Handler) feedback(w http.ResponseWriter, r *http.Request) {
	if !h.active() {
		h.fail(w, r, "UPSTREAM_UNAVAILABLE")
		return
	}
	uid, ok := h.authenticate(w, r)
	if !ok {
		return
	}
	var req feedbackRequest
	if !decodeBody(w, r, &req) {
		h.fail(w, r, "INVALID_REQUEST")
		return
	}
	valid := (req.Rating == "good" || req.Rating == "bad") &&
		len(req.CandidateEntityIDs) <= 32 &&
		utf8.RuneCountInString(req.DatasetVersion) <= 128
	if req.Category != nil {
		switch *req.Category {
		case "missing", "wrong", "old", "citation", "other":
		default:
			valid = false
		}
	}
	if req.Comment != nil && utf8.RuneCountInString(*req.Comment) > 2000 {
		valid = false
	}
	if req.IncludedQuestion != nil && utf8.RuneCountInString(*req.IncludedQuestion) > 1000 {
		valid = false
	}
	if req.IncludedAnswer != nil && utf8.RuneCountInString(*req.IncludedAnswer) > 20000 {
		valid = false
	}
	for _, id := range req.CandidateEntityIDs {
		if id == "" || len(id) > 256 {
			valid = false
		}
	}
	if !valid {
		h.fail(w, r, "INVALID_REQUEST")
		return
	}
	// The model is recorded from server configuration, never trusted from
	// the client. Question/answer text is stored only when the client
	// explicitly included it.
	err := h.store.SaveFeedback(r.Context(), uid, Feedback{
		Rating: req.Rating, Category: req.Category, Comment: req.Comment,
		CandidateEntityIDs: req.CandidateEntityIDs, DatasetVersion: req.DatasetVersion,
		Model: h.cfg.GeminiModel, IncludedQuestion: req.IncludedQuestion,
		IncludedAnswer: req.IncludedAnswer,
	})
	if err != nil {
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

type askRequest struct {
	Question string         `json:"question"`
	History  []HistoryItem  `json:"history"`
	Inputs   map[string]any `json:"inputs"`
}

func (req *askRequest) validate() bool {
	req.Question = strings.TrimSpace(req.Question)
	if req.Question == "" || utf8.RuneCountInString(req.Question) > 1000 {
		return false
	}
	if len(req.History) > 6 {
		return false
	}
	total := 0
	for _, item := range req.History {
		if item.Role != "user" && item.Role != "assistant" {
			return false
		}
		if utf8.RuneCountInString(item.Text) > 4000 {
			return false
		}
		total += utf8.RuneCountInString(item.Text)
	}
	if total > 12000 || len(req.Inputs) > 20 {
		return false
	}
	for key, value := range req.Inputs {
		if key == "" || len(key) > 64 {
			return false
		}
		switch v := value.(type) {
		case string:
			if utf8.RuneCountInString(v) > 200 {
				return false
			}
		case float64, bool:
		default:
			return false
		}
	}
	return true
}

type askEvent struct {
	Type           string         `json:"type"`
	Status         string         `json:"status,omitempty"`
	Sources        []EntityRef    `json:"sources,omitempty"`
	Text           string         `json:"text,omitempty"`
	MissingInputs  []MissingInput `json:"missingInputs,omitempty"`
	DatasetVersion string         `json:"datasetVersion,omitempty"`
	Model          string         `json:"model,omitempty"`
	RemainingToday *int           `json:"remainingToday,omitempty"`
	ErrorCode      string         `json:"errorCode,omitempty"`
	Message        string         `json:"message,omitempty"`
}

func (h *Handler) ask(w http.ResponseWriter, r *http.Request) {
	if !h.active() {
		h.fail(w, r, "UPSTREAM_UNAVAILABLE")
		return
	}
	uid, ok := h.authenticate(w, r)
	if !ok {
		return
	}
	var req askRequest
	if !decodeBody(w, r, &req) || !req.validate() {
		h.fail(w, r, "INVALID_REQUEST")
		return
	}
	if !h.cfg.QuestionEnabled {
		h.fail(w, r, "QUESTION_DISABLED")
		return
	}
	// One in-flight ask per user (single Cloud Run instance).
	h.mu.Lock()
	if h.inflight[uid] {
		h.mu.Unlock()
		h.fail(w, r, "RATE_LIMITED")
		return
	}
	h.inflight[uid] = true
	h.mu.Unlock()
	defer func() {
		h.mu.Lock()
		delete(h.inflight, uid)
		h.mu.Unlock()
	}()
	if !h.askLimiter.Allow(uid) {
		h.fail(w, r, "RATE_LIMITED")
		return
	}
	usage, err := h.store.ReserveAsk(r.Context(), uid, h.limits())
	if err != nil {
		h.failErr(w, r, err)
		return
	}
	includeOld := WantsHistory(req.Question)
	for _, item := range req.History {
		if item.Role == "user" && WantsHistory(item.Text) {
			includeOld = true
		}
	}
	var embedding []float32
	if h.gen != nil {
		// Embedding failure degrades to keyword/relation candidates.
		embedding, _ = h.gen.Embed(r.Context(), req.Question)
	}
	candidates, datasetVersion, err := h.store.Candidates(
		r.Context(), req.Question, embedding, h.cfg.EmbeddingModel, includeOld, 8)
	if err != nil {
		h.failErr(w, r, err)
		return
	}

	flusher, canFlush := w.(http.Flusher)
	w.Header().Set("Content-Type", "text/event-stream")
	w.Header().Set("Cache-Control", "private, no-store")
	w.Header().Set("X-Accel-Buffering", "no")
	w.WriteHeader(http.StatusOK)
	send := func(ev askEvent) error {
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
	remaining := usage.RemainingToday
	done := func() {
		_ = send(askEvent{Type: "done", DatasetVersion: datasetVersion,
			Model: h.cfg.GeminiModel, RemainingToday: &remaining})
	}
	_ = send(askEvent{Type: "status", Status: "generating"})
	sources := make([]EntityRef, 0, len(candidates))
	for _, c := range candidates {
		sources = append(sources, c.EntityRef)
	}
	_ = send(askEvent{Type: "sources", Sources: sources})

	if len(candidates) == 0 {
		_ = send(askEvent{Type: "answer_delta",
			Text: "関連する知識が見つかりませんでした。実体名やキーワードを変えて検索してみてください。"})
		done()
		return
	}
	if h.gen == nil {
		h.degraded(send, candidates)
		done()
		return
	}
	prompt := BuildPrompt(req.Question, req.Inputs, candidates, includeOld)
	answerRunes := 0
	filter := &deltaFilter{emit: func(text string) error {
		answerRunes += utf8.RuneCountInString(text)
		return send(askEvent{Type: "answer_delta", Text: text})
	}}
	inputTokens, outputTokens, genErr := h.gen.Generate(
		r.Context(), systemPrompt, req.History, prompt, filter.Write)
	missing, finishErr := filter.Finish()
	if genErr != nil || finishErr != nil {
		if answerRunes == 0 {
			h.degraded(send, candidates)
		} else {
			_ = send(askEvent{Type: "error", ErrorCode: "UPSTREAM_UNAVAILABLE",
				Message: "回答の生成に失敗しました。出典の知識ビューを確認してください。"})
		}
	} else if len(missing) > 0 {
		_ = send(askEvent{Type: "missing_inputs", MissingInputs: missing})
	}
	if inputTokens == 0 {
		inputTokens = (utf8.RuneCountInString(systemPrompt) + utf8.RuneCountInString(prompt)) / 2
	}
	if outputTokens == 0 {
		outputTokens = answerRunes / 2
	}
	recordCtx, cancel := context.WithTimeout(context.WithoutCancel(r.Context()), 5*time.Second)
	_ = h.store.RecordTokens(recordCtx, uid, inputTokens, outputTokens)
	cancel()
	done()
}

// degraded answers with candidate links when generation is unavailable;
// search and browsing keep working.
func (h *Handler) degraded(send func(askEvent) error, candidates []Candidate) {
	var b strings.Builder
	b.WriteString("回答の生成に失敗しました。関連する知識ビューを確認してください。\n")
	for _, c := range candidates {
		fmt.Fprintf(&b, "- %s（%s/%s）", c.Title, c.Type, c.Slug)
		if c.Summary != "" {
			fmt.Fprintf(&b, ": %s", truncateRunes(c.Summary, 120))
		}
		b.WriteString("\n")
	}
	_ = send(askEvent{Type: "answer_delta", Text: b.String()})
	_ = send(askEvent{Type: "error", ErrorCode: "UPSTREAM_UNAVAILABLE",
		Message: "回答の生成に失敗しました。出典の知識ビューを確認してください。"})
}

// windowLimiter is a small in-memory sliding-window limiter. The BFF runs
// as a single Cloud Run instance, so per-instance state is sufficient.
type windowLimiter struct {
	mu     sync.Mutex
	limit  int
	window time.Duration
	now    func() time.Time
	hits   map[string][]time.Time
}

func newWindowLimiter(limit int, window time.Duration, now func() time.Time) *windowLimiter {
	if limit < 1 {
		limit = 1
	}
	return &windowLimiter{limit: limit, window: window, now: now, hits: map[string][]time.Time{}}
}

func (l *windowLimiter) Allow(key string) bool {
	l.mu.Lock()
	defer l.mu.Unlock()
	now := l.now()
	cutoff := now.Add(-l.window)
	if len(l.hits) > 10000 {
		l.hits = map[string][]time.Time{}
	}
	kept := l.hits[key][:0]
	for _, t := range l.hits[key] {
		if t.After(cutoff) {
			kept = append(kept, t)
		}
	}
	if len(kept) >= l.limit {
		l.hits[key] = kept
		return false
	}
	l.hits[key] = append(kept, now)
	return true
}
