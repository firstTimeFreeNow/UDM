package talewikihttp_test

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	httpadapter "github.com/firstTimeFreeNow/UDM/apps/bff/internal/adapter/http"
	talewikihttp "github.com/firstTimeFreeNow/UDM/apps/bff/internal/adapter/http/talewiki"
	usecase "github.com/firstTimeFreeNow/UDM/apps/bff/internal/application/talewiki"
	knowledge "github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain/talewiki"

	"github.com/firstTimeFreeNow/UDM/apps/bff/internal/config"
)

type fakeStore struct {
	searchErr   error
	viewErr     error
	searchData  *knowledge.SearchData
	viewData    *knowledge.ViewData
	candidates  []knowledge.Candidate
	reserveErr  error
	usage       *knowledge.Usage
	feedback    *knowledge.Feedback
	searchCalls int
	askCount    int
	dailyLimit  int
}

func (f *fakeStore) Search(context.Context, string, string, int, bool) (*knowledge.SearchData, error) {
	f.searchCalls++
	return f.searchData, f.searchErr
}
func (f *fakeStore) View(context.Context, string, string) (*knowledge.ViewData, error) {
	return f.viewData, f.viewErr
}
func (f *fakeStore) Candidates(context.Context, string, []float32, string, bool, int) ([]knowledge.Candidate, string, error) {
	return f.candidates, "2026-12-18.1", nil
}
func (f *fakeStore) ReserveAsk(_ context.Context, _ string, limits knowledge.Limits) (*knowledge.Usage, error) {
	if f.reserveErr != nil {
		return nil, f.reserveErr
	}
	f.askCount++
	limit := limits.UserDaily
	if f.dailyLimit > 0 {
		limit = f.dailyLimit
	}
	if f.askCount > limit {
		return nil, knowledge.Fail("DAILY_LIMIT_EXCEEDED")
	}
	return &knowledge.Usage{UsageData: knowledge.UsageData{Role: "user", UsageDate: "2026-12-18",
		AskCount: f.askCount, DailyLimit: limit, RemainingToday: limit - f.askCount}}, nil
}
func (f *fakeStore) Usage(context.Context, string, knowledge.Limits) (*knowledge.Usage, error) {
	if f.usage != nil {
		return f.usage, nil
	}
	return &knowledge.Usage{UsageData: knowledge.UsageData{Role: "user", UsageDate: "2026-12-18", DailyLimit: 100, RemainingToday: 100}}, nil
}
func (f *fakeStore) RecordTokens(context.Context, string, int, int) error { return nil }
func (f *fakeStore) SaveFeedback(_ context.Context, _ string, fb knowledge.Feedback) error {
	f.feedback = &fb
	return nil
}

type fakeGen struct {
	embedErr   error
	genErr     error
	deltas     []string
	embedCalls int
}

func (g *fakeGen) Embed(context.Context, string) ([]float32, error) {
	g.embedCalls++
	if g.embedErr != nil {
		return nil, g.embedErr
	}
	return make([]float32, 768), nil
}
func (g *fakeGen) Generate(_ context.Context, _ string, _ []knowledge.HistoryItem, _ string, onDelta func(string) error) (int, int, error) {
	if g.genErr != nil {
		return 0, 0, g.genErr
	}
	for _, d := range g.deltas {
		if err := onDelta(d); err != nil {
			return 0, 0, err
		}
	}
	return 100, 50, nil
}

func testConfig() config.TaleWiki {
	cfg, ok := config.LoadTaleWiki(func(name string) string {
		return map[string]string{
			"UDM_TALEWIKI_ENABLED":        "true",
			"UDM_TALEWIKI_DATABASE_URL":   "postgres://fixture.invalid/db",
			"UDM_TALEWIKI_GEMINI_API_KEY": "fixture",
		}[name]
	})
	if !ok {
		panic("fixture config invalid")
	}
	return cfg
}

func googleVerifier(_ context.Context, token string) (string, string, error) {
	switch token {
	case "google-token":
		return "uid-1", "google.com", nil
	case "password-token":
		return "uid-2", "password", nil
	default:
		return "", "", errors.New("bad token")
	}
}

func sampleCandidate() knowledge.Candidate {
	return knowledge.Candidate{EntityRef: knowledge.EntityRef{
		ID: "skill:chogo", Type: "skill", Slug: "chogo", Title: "調合スキル",
		Summary: "取得方法からMAXレベルまでの上げ方", Freshness: "current",
		Reach: "general", Categories: []string{"skill/license"},
	}, Score: 100, MatchedBy: []string{"exact_name"}}
}

func do(h http.Handler, method, path, token, body string) *httptest.ResponseRecorder {
	req := httptest.NewRequest(method, path, strings.NewReader(body))
	if token != "" {
		req.Header.Set("Authorization", "Bearer "+token)
	}
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, req)
	return rec
}

func TestDisabledModuleReturns503(t *testing.T) {
	cfg := testConfig()
	cfg.Enabled = false
	h := newTestHandler(cfg, nil, nil, googleVerifier)
	for _, tc := range [][2]string{
		{"GET", "/v1/talewiki/search?q=x"},
		{"GET", "/v1/talewiki/views/skill/chogo"},
		{"POST", "/v1/talewiki/ask"},
		{"GET", "/v1/talewiki/me/usage"},
	} {
		rec := do(h, tc[0], tc[1], "google-token", `{"question":"x"}`)
		if rec.Code != http.StatusServiceUnavailable || !strings.Contains(rec.Body.String(), "UPSTREAM_UNAVAILABLE") {
			t.Fatalf("%s %s: %d %s", tc[0], tc[1], rec.Code, rec.Body.String())
		}
	}
}

func TestSearchValidationAndETag(t *testing.T) {
	store := &fakeStore{searchData: &knowledge.SearchData{
		DatasetVersion: "2026-12-18.1", Query: "調合",
		Results:    []knowledge.SearchResult{{EntityRef: sampleCandidate().EntityRef, MatchedBy: []string{"exact_name"}}},
		Categories: []knowledge.CategoryCount{{Path: "skill/license", Count: 6}},
	}}
	h := newTestHandler(testConfig(), store, nil, googleVerifier)
	for _, path := range []string{
		"/v1/talewiki/search",
		"/v1/talewiki/search?q=" + strings.Repeat("あ", 201),
		"/v1/talewiki/search?q=x&type=bogus",
		"/v1/talewiki/search?q=x&limit=0",
		"/v1/talewiki/search?q=x&limit=abc",
	} {
		if rec := do(h, "GET", path, "", ""); rec.Code != http.StatusBadRequest {
			t.Fatalf("%s: %d %s", path, rec.Code, rec.Body.String())
		}
	}
	rec := do(h, "GET", "/v1/talewiki/search?q=調合&limit=999", "", "")
	if rec.Code != 200 {
		t.Fatalf("search: %d %s", rec.Code, rec.Body.String())
	}
	etag := rec.Header().Get("ETag")
	if etag == "" || !strings.Contains(rec.Header().Get("Cache-Control"), "max-age=60") {
		t.Fatalf("missing cache headers: %v", rec.Header())
	}
	req := httptest.NewRequest("GET", "/v1/talewiki/search?q=調合&limit=999", nil)
	req.Header.Set("If-None-Match", etag)
	rec2 := httptest.NewRecorder()
	h.ServeHTTP(rec2, req)
	if rec2.Code != http.StatusNotModified {
		t.Fatalf("etag revalidation: %d", rec2.Code)
	}
	if store.searchCalls != 1 {
		t.Fatalf("cached search hit store %d times", store.searchCalls)
	}
}

func TestSearchRateLimit(t *testing.T) {
	cfg := testConfig()
	cfg.SearchRatePerMinute = 2
	store := &fakeStore{searchData: &knowledge.SearchData{Results: []knowledge.SearchResult{}, Categories: []knowledge.CategoryCount{}}}
	h := newTestHandler(cfg, store, nil, googleVerifier)
	for i := 0; i < 2; i++ {
		if rec := do(h, "GET", fmt.Sprintf("/v1/talewiki/search?q=x%d", i), "", ""); rec.Code != 200 {
			t.Fatalf("request %d: %d", i, rec.Code)
		}
	}
	rec := do(h, "GET", "/v1/talewiki/search?q=x3", "", "")
	if rec.Code != http.StatusTooManyRequests || !strings.Contains(rec.Body.String(), "RATE_LIMITED") {
		t.Fatalf("rate limit: %d %s", rec.Code, rec.Body.String())
	}
}

func TestViewNotFound(t *testing.T) {
	h := newTestHandler(testConfig(), &fakeStore{}, nil, googleVerifier)
	rec := do(h, "GET", "/v1/talewiki/views/skill/missing", "", "")
	if rec.Code != http.StatusNotFound || !strings.Contains(rec.Body.String(), "NOT_FOUND") {
		t.Fatalf("view 404: %d %s", rec.Code, rec.Body.String())
	}
	if rec := do(h, "GET", "/v1/talewiki/views/bogus/x", "", ""); rec.Code != http.StatusBadRequest {
		t.Fatalf("view bad type: %d", rec.Code)
	}
}

func TestAskRequiresGoogleAuth(t *testing.T) {
	h := newTestHandler(testConfig(), &fakeStore{}, &fakeGen{}, googleVerifier)
	if rec := do(h, "POST", "/v1/talewiki/ask", "", `{"question":"調合は？"}`); rec.Code != 401 {
		t.Fatalf("no token: %d %s", rec.Code, rec.Body.String())
	}
	if rec := do(h, "POST", "/v1/talewiki/ask", "bad", `{"question":"調合は？"}`); rec.Code != 401 {
		t.Fatalf("bad token: %d", rec.Code)
	}
	rec := do(h, "POST", "/v1/talewiki/ask", "password-token", `{"question":"調合は？"}`)
	if rec.Code != http.StatusForbidden || !strings.Contains(rec.Body.String(), "FORBIDDEN") {
		t.Fatalf("non-google provider: %d %s", rec.Code, rec.Body.String())
	}
	if rec := do(h, "GET", "/v1/talewiki/me/usage", "", ""); rec.Code != 401 {
		t.Fatalf("usage no token: %d", rec.Code)
	}
}

func TestAskValidation(t *testing.T) {
	h := newTestHandler(testConfig(), &fakeStore{}, &fakeGen{}, googleVerifier)
	bodies := []string{
		`{"question":""}`,
		`{"question":"` + strings.Repeat("あ", 1001) + `"}`,
		`{"question":"x","history":[` + strings.Repeat(`{"role":"user","text":"a"},`, 6) + `{"role":"user","text":"a"}]}`,
		`{"question":"x","history":[{"role":"system","text":"a"}]}`,
		`{"question":"x","inputs":{"nested":{"a":1}}}`,
		`{"question":"x","model":"evil"}`,
		`not json`,
	}
	for _, body := range bodies {
		if rec := do(h, "POST", "/v1/talewiki/ask", "google-token", body); rec.Code != http.StatusBadRequest {
			t.Fatalf("body %.40s: %d %s", body, rec.Code, rec.Body.String())
		}
	}
}

func TestAskSSEWithMissingInputs(t *testing.T) {
	store := &fakeStore{candidates: []knowledge.Candidate{sampleCandidate()}}
	gen := &fakeGen{deltas: []string{
		"部分回答です。",
		"\n```missing_",
		"inputs\n[{\"id\":\"stab\",\"label\":\"STAB\",\"inputType\":\"number\",\"unit\":null,\"options\":[]}]\n```",
	}}
	h := newTestHandler(testConfig(), store, gen, googleVerifier)
	rec := do(h, "POST", "/v1/talewiki/ask", "google-token",
		`{"question":"討伐戦でどれくらい出ますか","inputs":{"character":"ルシアン"}}`)
	if rec.Code != 200 || !strings.HasPrefix(rec.Header().Get("Content-Type"), "text/event-stream") {
		t.Fatalf("ask: %d %v", rec.Code, rec.Header())
	}
	body := rec.Body.String()
	for _, want := range []string{
		"event: status", "event: sources", "skill:chogo",
		"event: answer_delta", "部分回答です。",
		"event: missing_inputs", `"id":"stab"`, `"inputType":"number"`,
		"event: done", `"datasetVersion":"2026-12-18.1"`, `"remainingToday":99`,
	} {
		if !strings.Contains(body, want) {
			t.Fatalf("SSE missing %q in:\n%s", want, body)
		}
	}
	if strings.Contains(body, "missing_inputs\n[") || strings.Contains(body, "```") {
		t.Fatalf("fence leaked into answer:\n%s", body)
	}
}

func TestAskDegradedWhenGeminiFails(t *testing.T) {
	store := &fakeStore{candidates: []knowledge.Candidate{sampleCandidate()}}
	gen := &fakeGen{embedErr: errors.New("embed down"), genErr: errors.New("gemini down")}
	h := newTestHandler(testConfig(), store, gen, googleVerifier)
	rec := do(h, "POST", "/v1/talewiki/ask", "google-token", `{"question":"調合スキル"}`)
	body := rec.Body.String()
	if rec.Code != 200 || !strings.Contains(body, "event: sources") ||
		!strings.Contains(body, "調合スキル（skill/chogo）") ||
		!strings.Contains(body, `"errorCode":"UPSTREAM_UNAVAILABLE"`) ||
		!strings.Contains(body, "event: done") {
		t.Fatalf("degraded ask: %d\n%s", rec.Code, body)
	}
	// Search is unaffected by Gemini failures.
	store.searchData = &knowledge.SearchData{Results: []knowledge.SearchResult{}, Categories: []knowledge.CategoryCount{}}
	if rec := do(h, "GET", "/v1/talewiki/search?q=調合", "", ""); rec.Code != 200 {
		t.Fatalf("search after gemini failure: %d", rec.Code)
	}
}

func TestAskLimits(t *testing.T) {
	// Daily limit from the store reservation.
	store := &fakeStore{candidates: []knowledge.Candidate{sampleCandidate()}, dailyLimit: 1}
	cfg := testConfig()
	cfg.AskRatePerMinute = 100
	h := newTestHandler(cfg, store, &fakeGen{deltas: []string{"ok"}}, googleVerifier)
	if rec := do(h, "POST", "/v1/talewiki/ask", "google-token", `{"question":"a"}`); rec.Code != 200 {
		t.Fatalf("first ask: %d %s", rec.Code, rec.Body.String())
	}
	rec := do(h, "POST", "/v1/talewiki/ask", "google-token", `{"question":"b"}`)
	if rec.Code != http.StatusTooManyRequests || !strings.Contains(rec.Body.String(), "DAILY_LIMIT_EXCEEDED") {
		t.Fatalf("daily limit: %d %s", rec.Code, rec.Body.String())
	}
	// Global limit and disabled user surface from reservation errors.
	for code, status := range map[string]int{
		"GLOBAL_LIMIT_EXCEEDED": http.StatusTooManyRequests,
		"QUESTION_DISABLED":     http.StatusForbidden,
	} {
		h := newTestHandler(cfg, &fakeStore{reserveErr: knowledge.Fail(code)}, &fakeGen{}, googleVerifier)
		rec := do(h, "POST", "/v1/talewiki/ask", "google-token", `{"question":"a"}`)
		if rec.Code != status || !strings.Contains(rec.Body.String(), code) {
			t.Fatalf("%s: %d %s", code, rec.Code, rec.Body.String())
		}
	}
	// Kill switch.
	cfg.QuestionEnabled = false
	h = newTestHandler(cfg, &fakeStore{}, &fakeGen{}, googleVerifier)
	rec = do(h, "POST", "/v1/talewiki/ask", "google-token", `{"question":"a"}`)
	if rec.Code != http.StatusForbidden || !strings.Contains(rec.Body.String(), "QUESTION_DISABLED") {
		t.Fatalf("kill switch: %d %s", rec.Code, rec.Body.String())
	}
	// Per-minute limit.
	cfg = testConfig()
	cfg.AskRatePerMinute = 1
	h = newTestHandler(cfg, &fakeStore{candidates: []knowledge.Candidate{sampleCandidate()}},
		&fakeGen{deltas: []string{"ok"}}, googleVerifier)
	_ = do(h, "POST", "/v1/talewiki/ask", "google-token", `{"question":"a"}`)
	rec = do(h, "POST", "/v1/talewiki/ask", "google-token", `{"question":"b"}`)
	if rec.Code != http.StatusTooManyRequests || !strings.Contains(rec.Body.String(), "RATE_LIMITED") {
		t.Fatalf("minute limit: %d %s", rec.Code, rec.Body.String())
	}
}

func TestUsageAndFeedback(t *testing.T) {
	store := &fakeStore{}
	h := newTestHandler(testConfig(), store, nil, googleVerifier)
	rec := do(h, "GET", "/v1/talewiki/me/usage", "google-token", "")
	if rec.Code != 200 || !strings.Contains(rec.Body.String(), `"dailyLimit":100`) {
		t.Fatalf("usage: %d %s", rec.Code, rec.Body.String())
	}
	rec = do(h, "POST", "/v1/talewiki/feedback", "google-token",
		`{"rating":"bad","category":"old","candidateEntityIds":["skill:chogo"],"datasetVersion":"2026-12-18.1"}`)
	if rec.Code != 200 || store.feedback == nil {
		t.Fatalf("feedback: %d %s", rec.Code, rec.Body.String())
	}
	if store.feedback.IncludedQuestion != nil || store.feedback.IncludedAnswer != nil {
		t.Fatal("question/answer stored without explicit inclusion")
	}
	if store.feedback.Model != "gemini-3.5-flash-lite" {
		t.Fatalf("feedback model = %q", store.feedback.Model)
	}
	for _, body := range []string{
		`{"rating":"meh"}`,
		`{"rating":"good","category":"bogus"}`,
		`{"rating":"good","comment":"` + strings.Repeat("あ", 2001) + `"}`,
	} {
		if rec := do(h, "POST", "/v1/talewiki/feedback", "google-token", body); rec.Code != http.StatusBadRequest {
			t.Fatalf("feedback validation %.30s: %d", body, rec.Code)
		}
	}
}

func newTestHandler(cfg config.TaleWiki, store usecase.Store, gen usecase.Generator, verify usecase.Verifier) http.Handler {
	return httpadapter.New(nil, nil, nil, talewikihttp.New(usecase.New(cfg.Options(), store, gen, verify)))
}

func TestGeneratedRoutesApplyCORSAndBindingErrors(t *testing.T) {
	cfg := testConfig()
	store := &fakeStore{searchData: &knowledge.SearchData{DatasetVersion: "fixture-1"}}
	module := talewikihttp.New(usecase.New(cfg.Options(), store, nil, googleVerifier))
	handler := httpadapter.New([]string{"https://allowed.example"}, nil, nil, module)
	for _, test := range []struct {
		path, origin string
		status       int
	}{
		{"/v1/talewiki/search?q=x", "https://allowed.example", http.StatusOK},
		{"/v1/talewiki/search?q=x", "https://denied.example", http.StatusForbidden},
		{"/v1/talewiki/search?q=x&limit=invalid", "https://allowed.example", http.StatusBadRequest},
		{"/v1/talewiki/search?q=x&limit=invalid", "https://denied.example", http.StatusForbidden},
		{"/v1/talewiki/unknown", "", http.StatusNotFound},
	} {
		request := httptest.NewRequest(http.MethodGet, test.path, nil)
		request.Header.Set("Origin", test.origin)
		response := httptest.NewRecorder()
		handler.ServeHTTP(response, request)
		if response.Code != test.status {
			t.Errorf("%s %s: %d %s", test.path, test.origin, response.Code, response.Body.String())
		}
		if test.origin == "https://allowed.example" && response.Header().Get("Access-Control-Allow-Origin") != test.origin {
			t.Errorf("CORS not preserved for %s", test.path)
		}
		if test.status == http.StatusOK && (!strings.Contains(response.Header().Get("Cache-Control"), "public") || response.Header().Get("ETag") == "") {
			t.Errorf("public caching lost: %v", response.Header())
		}
		var envelope map[string]any
		if err := json.Unmarshal(response.Body.Bytes(), &envelope); err != nil {
			t.Errorf("JSON boundary lost: %v", err)
		}
	}
}

// DB errors must never become a missing-page response, for search, view or ask.
func TestDatabaseErrorsRemain503(t *testing.T) {
	var logs bytes.Buffer
	previous := slog.Default()
	slog.SetDefault(slog.New(slog.NewJSONHandler(&logs, nil)))
	defer slog.SetDefault(previous)

	for _, tc := range []struct{ method, path, body string }{
		{"GET", "/v1/talewiki/search?q=fixture", ""},
		{"GET", "/v1/talewiki/views/skill/chogo", ""},
		{"POST", "/v1/talewiki/ask", `{"question":"fixture"}`},
	} {
		t.Run(tc.path, func(t *testing.T) {
			store := &fakeStore{searchErr: knowledge.Fail("DATABASE_ERROR"), viewErr: knowledge.Fail("DATABASE_ERROR"), reserveErr: knowledge.Fail("DATABASE_ERROR")}
			h := newTestHandler(testConfig(), store, nil, googleVerifier)
			req := httptest.NewRequest(tc.method, tc.path, strings.NewReader(tc.body))
			req.Header.Set("Authorization", "Bearer google-token")
			req.Header.Set("X-Request-Id", "database-request-123")
			rec := httptest.NewRecorder()
			h.ServeHTTP(rec, req)
			if rec.Code != 503 || !strings.Contains(rec.Body.String(), `"code":"DATABASE_ERROR"`) || !strings.Contains(rec.Body.String(), `"requestId":"database-request-123"`) {
				t.Fatalf("response: %d %s", rec.Code, rec.Body.String())
			}
		})
	}
	if !strings.Contains(logs.String(), `"requestId":"database-request-123"`) || !strings.Contains(logs.String(), `"component":"database"`) {
		t.Fatalf("missing correlation: %s", logs.String())
	}
	h := newTestHandler(testConfig(), &fakeStore{}, nil, googleVerifier)
	rec := do(h, "GET", "/v1/talewiki/views/skill/missing", "", "")
	if rec.Code != 404 || !strings.Contains(rec.Body.String(), `"code":"NOT_FOUND"`) {
		t.Fatalf("missing: %d %s", rec.Code, rec.Body.String())
	}
}
