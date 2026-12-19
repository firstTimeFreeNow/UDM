package talewiki

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/firstTimeFreeNow/UDM/apps/bff/internal/config"
)

type fakeStore struct {
	searchData  *SearchData
	viewData    *ViewData
	candidates  []Candidate
	reserveErr  error
	usage       *Usage
	feedback    *Feedback
	searchCalls int
	askCount    int
	dailyLimit  int
}

func (f *fakeStore) Search(context.Context, string, string, int, bool) (*SearchData, error) {
	f.searchCalls++
	return f.searchData, nil
}
func (f *fakeStore) View(context.Context, string, string) (*ViewData, error) {
	return f.viewData, nil
}
func (f *fakeStore) Candidates(context.Context, string, []float32, string, bool, int) ([]Candidate, string, error) {
	return f.candidates, "2026-12-18.1", nil
}
func (f *fakeStore) ReserveAsk(_ context.Context, _ string, limits Limits) (*Usage, error) {
	if f.reserveErr != nil {
		return nil, f.reserveErr
	}
	f.askCount++
	limit := limits.UserDaily
	if f.dailyLimit > 0 {
		limit = f.dailyLimit
	}
	if f.askCount > limit {
		return nil, fail("DAILY_LIMIT_EXCEEDED")
	}
	return &Usage{UsageData: UsageData{Role: "user", UsageDate: "2026-12-18",
		AskCount: f.askCount, DailyLimit: limit, RemainingToday: limit - f.askCount}}, nil
}
func (f *fakeStore) Usage(context.Context, string, Limits) (*Usage, error) {
	if f.usage != nil {
		return f.usage, nil
	}
	return &Usage{UsageData: UsageData{Role: "user", UsageDate: "2026-12-18", DailyLimit: 20, RemainingToday: 20}}, nil
}
func (f *fakeStore) RecordTokens(context.Context, string, int, int) error { return nil }
func (f *fakeStore) SaveFeedback(_ context.Context, _ string, fb Feedback) error {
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
func (g *fakeGen) Generate(_ context.Context, _ string, _ []HistoryItem, _ string, onDelta func(string) error) (int, int, error) {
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

func sampleCandidate() Candidate {
	return Candidate{EntityRef: EntityRef{
		ID: "skill:chogo", Type: "skill", Slug: "chogo", Title: "調合スキル",
		Summary: "取得方法からMAXレベルまでの上げ方", Freshness: "current",
		Reach: "general", Categories: []string{"skill/license"},
	}}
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
	h := New(cfg, nil, nil, googleVerifier)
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
	store := &fakeStore{searchData: &SearchData{
		DatasetVersion: "2026-12-18.1", Query: "調合",
		Results:    []SearchResult{{EntityRef: sampleCandidate().EntityRef, MatchedBy: []string{"exact_name"}}},
		Categories: []CategoryCount{{Path: "skill/license", Count: 6}},
	}}
	h := New(testConfig(), store, nil, googleVerifier)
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
	store := &fakeStore{searchData: &SearchData{Results: []SearchResult{}, Categories: []CategoryCount{}}}
	h := New(cfg, store, nil, googleVerifier)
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
	h := New(testConfig(), &fakeStore{}, nil, googleVerifier)
	rec := do(h, "GET", "/v1/talewiki/views/skill/missing", "", "")
	if rec.Code != http.StatusNotFound || !strings.Contains(rec.Body.String(), "NOT_FOUND") {
		t.Fatalf("view 404: %d %s", rec.Code, rec.Body.String())
	}
	if rec := do(h, "GET", "/v1/talewiki/views/bogus/x", "", ""); rec.Code != http.StatusBadRequest {
		t.Fatalf("view bad type: %d", rec.Code)
	}
}

func TestAskRequiresGoogleAuth(t *testing.T) {
	h := New(testConfig(), &fakeStore{}, &fakeGen{}, googleVerifier)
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
	h := New(testConfig(), &fakeStore{}, &fakeGen{}, googleVerifier)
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
	store := &fakeStore{candidates: []Candidate{sampleCandidate()}}
	gen := &fakeGen{deltas: []string{
		"部分回答です。",
		"\n```missing_",
		"inputs\n[{\"id\":\"stab\",\"label\":\"STAB\",\"inputType\":\"number\",\"unit\":null,\"options\":[]}]\n```",
	}}
	h := New(testConfig(), store, gen, googleVerifier)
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
		"event: done", `"datasetVersion":"2026-12-18.1"`, `"remainingToday":19`,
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
	store := &fakeStore{candidates: []Candidate{sampleCandidate()}}
	gen := &fakeGen{embedErr: errors.New("embed down"), genErr: errors.New("gemini down")}
	h := New(testConfig(), store, gen, googleVerifier)
	rec := do(h, "POST", "/v1/talewiki/ask", "google-token", `{"question":"調合スキル"}`)
	body := rec.Body.String()
	if rec.Code != 200 || !strings.Contains(body, "event: sources") ||
		!strings.Contains(body, "調合スキル（skill/chogo）") ||
		!strings.Contains(body, `"errorCode":"UPSTREAM_UNAVAILABLE"`) ||
		!strings.Contains(body, "event: done") {
		t.Fatalf("degraded ask: %d\n%s", rec.Code, body)
	}
	// Search is unaffected by Gemini failures.
	store.searchData = &SearchData{Results: []SearchResult{}, Categories: []CategoryCount{}}
	if rec := do(h, "GET", "/v1/talewiki/search?q=調合", "", ""); rec.Code != 200 {
		t.Fatalf("search after gemini failure: %d", rec.Code)
	}
}

func TestAskLimits(t *testing.T) {
	// Daily limit from the store reservation.
	store := &fakeStore{candidates: []Candidate{sampleCandidate()}, dailyLimit: 1}
	cfg := testConfig()
	cfg.AskRatePerMinute = 100
	h := New(cfg, store, &fakeGen{deltas: []string{"ok"}}, googleVerifier)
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
		h := New(cfg, &fakeStore{reserveErr: fail(code)}, &fakeGen{}, googleVerifier)
		rec := do(h, "POST", "/v1/talewiki/ask", "google-token", `{"question":"a"}`)
		if rec.Code != status || !strings.Contains(rec.Body.String(), code) {
			t.Fatalf("%s: %d %s", code, rec.Code, rec.Body.String())
		}
	}
	// Kill switch.
	cfg.QuestionEnabled = false
	h = New(cfg, &fakeStore{}, &fakeGen{}, googleVerifier)
	rec = do(h, "POST", "/v1/talewiki/ask", "google-token", `{"question":"a"}`)
	if rec.Code != http.StatusForbidden || !strings.Contains(rec.Body.String(), "QUESTION_DISABLED") {
		t.Fatalf("kill switch: %d %s", rec.Code, rec.Body.String())
	}
	// Per-minute limit.
	cfg = testConfig()
	cfg.AskRatePerMinute = 1
	h = New(cfg, &fakeStore{candidates: []Candidate{sampleCandidate()}},
		&fakeGen{deltas: []string{"ok"}}, googleVerifier)
	_ = do(h, "POST", "/v1/talewiki/ask", "google-token", `{"question":"a"}`)
	rec = do(h, "POST", "/v1/talewiki/ask", "google-token", `{"question":"b"}`)
	if rec.Code != http.StatusTooManyRequests || !strings.Contains(rec.Body.String(), "RATE_LIMITED") {
		t.Fatalf("minute limit: %d %s", rec.Code, rec.Body.String())
	}
}

func TestUsageAndFeedback(t *testing.T) {
	store := &fakeStore{}
	h := New(testConfig(), store, nil, googleVerifier)
	rec := do(h, "GET", "/v1/talewiki/me/usage", "google-token", "")
	if rec.Code != 200 || !strings.Contains(rec.Body.String(), `"dailyLimit":20`) {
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

func TestParseMissingInputs(t *testing.T) {
	got := ParseMissingInputs("\n[{\"id\":\"mr\",\"label\":\"MR\",\"inputType\":\"number\"}," +
		"{\"id\":\"\",\"label\":\"x\",\"inputType\":\"number\"}," +
		"{\"id\":\"y\",\"label\":\"y\",\"inputType\":\"bogus\"}]\n```")
	if len(got) != 1 || got[0].ID != "mr" {
		t.Fatalf("parse: %+v", got)
	}
	if ParseMissingInputs("no json here") != nil {
		t.Fatal("expected nil for garbage")
	}
}

func TestNormalizeAndHistoryDetection(t *testing.T) {
	if got := Normalize(" 調合 スキル！ＡＢＣ "); got != "調合スキルabc" {
		t.Fatalf("normalize: %q", got)
	}
	if got := Normalize("ルーンの原石"); got != "ルーンの原石" {
		t.Fatalf("katakana preserved: %q", got)
	}
	if !WantsHistory("旧仕様ではどうでしたか") || WantsHistory("調合スキルの上げ方") {
		t.Fatal("history detection wrong")
	}
}

func TestGeminiClientAgainstFakeServer(t *testing.T) {
	var sawKey string
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		sawKey = r.Header.Get("x-goog-api-key")
		switch {
		case strings.HasSuffix(r.URL.Path, ":embedContent"):
			values := make([]float32, 768)
			values[0] = 1
			_ = json.NewEncoder(w).Encode(map[string]any{
				"embedding": map[string]any{"values": values}})
		case strings.HasSuffix(r.URL.Path, ":streamGenerateContent"):
			w.Header().Set("Content-Type", "text/event-stream")
			fmt.Fprint(w, "data: {\"candidates\":[{\"content\":{\"parts\":[{\"text\":\"こん\"}]}}]}\n\n")
			fmt.Fprint(w, "data: {\"candidates\":[{\"content\":{\"parts\":[{\"text\":\"にちは\"}]}}],\"usageMetadata\":{\"promptTokenCount\":10,\"candidatesTokenCount\":5}}\n\n")
		default:
			w.WriteHeader(http.StatusNotFound)
		}
	}))
	defer server.Close()
	client := NewGeminiClient("fixture-key", "gemini-3.5-flash-lite", "gemini-embedding-001", server.Client())
	client.baseURL = server.URL
	emb, err := client.Embed(context.Background(), "調合")
	if err != nil || len(emb) != 768 {
		t.Fatalf("embed: %v len=%d", err, len(emb))
	}
	var answer strings.Builder
	in, out, err := client.Generate(context.Background(), "sys", nil, "q",
		func(s string) error { answer.WriteString(s); return nil })
	if err != nil || answer.String() != "こんにちは" || in != 10 || out != 5 {
		t.Fatalf("generate: %v %q %d %d", err, answer.String(), in, out)
	}
	if sawKey != "fixture-key" {
		t.Fatal("api key header not sent")
	}
}

func TestGeminiEmbedErrorLogsRedactedDetail(t *testing.T) {
	var payload map[string]any
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		raw, _ := io.ReadAll(r.Body)
		_ = json.Unmarshal(raw, &payload)
		w.WriteHeader(http.StatusNotFound)
		fmt.Fprint(w, `{"error":{"code":404,"message":"model is not found for fixture-key","status":"NOT_FOUND"}}`)
	}))
	defer server.Close()
	var logs bytes.Buffer
	previous := log.Writer()
	log.SetOutput(&logs)
	defer log.SetOutput(previous)
	client := NewGeminiClient("fixture-key", "gemini-3.5-flash-lite", "gemini-embedding-001", server.Client())
	client.baseURL = server.URL
	if _, err := client.Embed(context.Background(), "調合"); err == nil ||
		err.Error() != "UPSTREAM_UNAVAILABLE" {
		t.Fatalf("embed error: %v", err)
	}
	if !strings.Contains(logs.String(), "HTTP 404") ||
		!strings.Contains(logs.String(), "NOT_FOUND") ||
		!strings.Contains(logs.String(), "model is not found") ||
		strings.Contains(logs.String(), "fixture-key") {
		t.Fatalf("log detail not redacted: %q", logs.String())
	}
	config, ok := payload["embedContentConfig"].(map[string]any)
	if !ok || config["taskType"] != "RETRIEVAL_QUERY" ||
		config["outputDimensionality"] != float64(768) {
		t.Fatalf("embed payload config: %#v", payload)
	}
}

func TestGeminiEmbedTruncatesOversizedVector(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		values := make([]float32, 3072)
		values[0], values[1] = 3, 4
		for i := 768; i < len(values); i++ {
			values[i] = 100
		}
		_ = json.NewEncoder(w).Encode(map[string]any{
			"embedding": map[string]any{"values": values}})
	}))
	defer server.Close()
	client := NewGeminiClient("fixture-key", "gemini-3.5-flash-lite", "gemini-embedding-001", server.Client())
	client.baseURL = server.URL
	emb, err := client.Embed(context.Background(), "調合")
	if err != nil || len(emb) != 768 {
		t.Fatalf("embed: %v len=%d", err, len(emb))
	}
	if emb[0] < 0.59 || emb[0] > 0.61 || emb[1] < 0.79 || emb[1] > 0.81 {
		t.Fatalf("truncated vector not renormalized: %v %v", emb[0], emb[1])
	}
}

func TestGeminiEmbedRejectsUndersizedVector(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_ = json.NewEncoder(w).Encode(map[string]any{
			"embedding": map[string]any{"values": make([]float32, 100)}})
	}))
	defer server.Close()
	client := NewGeminiClient("fixture-key", "gemini-3.5-flash-lite", "gemini-embedding-001", server.Client())
	client.baseURL = server.URL
	if _, err := client.Embed(context.Background(), "調合"); err == nil {
		t.Fatal("undersized embedding accepted")
	}
}
