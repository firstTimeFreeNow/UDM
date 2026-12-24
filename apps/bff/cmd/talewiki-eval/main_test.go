package main

import (
	"context"
	"io"
	"net/http"
	"strings"
	"testing"
	"time"

	app "github.com/firstTimeFreeNow/UDM/apps/bff/internal/application/talewiki"
	knowledge "github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain/talewiki"
)

type roundTripFunc func(*http.Request) (*http.Response, error)

func (f roundTripFunc) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

func TestBudgetCountsFailuresAndRefusesFurtherPaidCalls(t *testing.T) {
	calls := 0
	b := &budgetTransport{base: roundTripFunc(func(r *http.Request) (*http.Response, error) {
		calls++
		return &http.Response{StatusCode: 429, Body: io.NopCloser(strings.NewReader(`data: {"usageMetadata":{"promptTokenCount":2,"candidatesTokenCount":3,"thoughtsTokenCount":5,"totalTokenCount":10}}`))}, nil
	})}
	for i := 0; i < 7; i++ {
		r, _ := http.NewRequest("POST", "https://generativelanguage.googleapis.com/v1beta/models/fixture:streamGenerateContent", nil)
		resp, err := b.RoundTrip(r)
		if i == 6 {
			if err == nil {
				t.Fatal("request budget exceeded")
			}
			continue
		}
		if err != nil {
			t.Fatal(err)
		}
		io.ReadAll(resp.Body)
		resp.Body.Close()
	}
	if calls != 6 || len(b.Usage) != 6 || b.Usage[0].ThoughtTokens != 5 || !b.LimitReached {
		t.Fatal("budget or thought-token accounting incorrect", calls, b.Usage)
	}
	r, _ := http.NewRequest("POST", "https://unrelated.example/v1/models/fixture:embedContent", nil)
	if _, err := b.RoundTrip(r); err == nil {
		t.Fatal("unexpected destination permitted")
	}
	for i := 0; i < 4; i++ {
		r, _ := http.NewRequest("POST", "https://generativelanguage.googleapis.com/v1beta/models/fixture:embedContent", nil)
		resp, err := b.RoundTrip(r)
		if i == 3 {
			if err == nil {
				t.Fatal("embedding budget exceeded")
			}
			continue
		}
		io.ReadAll(resp.Body)
		resp.Body.Close()
	}
	if calls != 9 {
		t.Fatal("unexpected network request count", calls)
	}
}

func TestLocalStateDoesNotNeedADatabaseForWrites(t *testing.T) {
	s := &evaluationStore{sessions: map[string]app.CalculationSessionRecord{}}
	ctx := context.Background()
	u, err := s.ReserveAsk(ctx, "fixture", knowledge.Limits{})
	if err != nil || u.AskCount != 1 {
		t.Fatal(u, err)
	}
	if err := s.RecordTokens(ctx, "fixture", 10, 20); err != nil {
		t.Fatal(err)
	}
	if err := s.SaveFeedback(ctx, "fixture", knowledge.Feedback{}); err == nil {
		t.Fatal("feedback must not be persisted")
	}
	r := app.CalculationSessionRecord{ID: "id", UID: "fixture", RuleID: "rule", Version: "v", DefinitionSHA256: "hash", TokenSHA256: "a", ExpiresAt: time.Now().Add(time.Minute)}
	s.CreateCalculationSession(ctx, r)
	r.TokenSHA256 = "b"
	if outcome, _ := s.ClaimCalculationSession(ctx, r, "a", 10); outcome != "continued" {
		t.Fatal(outcome)
	}
	if outcome, _ := s.ClaimCalculationSession(ctx, r, "a", 10); outcome != "invalid" {
		t.Fatal("replay accepted")
	}
	r.Version = "other"
	if outcome, _ := s.ClaimCalculationSession(ctx, r, "b", 10); outcome != "invalid" {
		t.Fatal("definition change accepted")
	}
}
