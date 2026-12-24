package main

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"strings"
	"testing"

	gemini "github.com/firstTimeFreeNow/UDM/apps/bff/internal/adapter/gemini/talewiki"
	postgres "github.com/firstTimeFreeNow/UDM/apps/bff/internal/adapter/postgres/talewiki"
	"github.com/firstTimeFreeNow/UDM/apps/bff/internal/config"
	"github.com/jackc/pgx/v5/pgxpool"
)

// Run against the existing mini-snapshot in a disposable database. Gemini HTTP
// is in-process fake: this is an integration wiring check, not real LLM accuracy.
func TestEvaluationUsesAskAndReadOnlyRetrievalWithoutPersistingUsage(t *testing.T) {
	url := os.Getenv("UDM_TALEWIKI_TEST_DATABASE_URL")
	if url == "" {
		t.Skip("UDM_TALEWIKI_TEST_DATABASE_URL not set")
	}
	ctx := context.Background()
	pool, err := pgxpool.New(ctx, url)
	if err != nil {
		t.Fatal(err)
	}
	defer pool.Close()
	counts := func() string {
		var users, usage, sessions, feedback int
		for _, entry := range []struct {
			table string
			value *int
		}{
			{"app.users", &users}, {"app.usage_daily", &usage}, {"app.calculation_sessions", &sessions}, {"app.ask_feedback", &feedback},
		} {
			if err := pool.QueryRow(ctx, "SELECT count(*) FROM "+entry.table).Scan(entry.value); err != nil {
				t.Fatal(err)
			}
		}
		return fmt.Sprint(users, usage, sessions, feedback)
	}
	before := counts()
	db, err := postgres.NewReadOnlyPGStore(ctx, url)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	budget := &budgetTransport{base: roundTripFunc(func(r *http.Request) (*http.Response, error) {
		body, _ := io.ReadAll(r.Body)
		if strings.Contains(string(body), "DO_NOT_INJECT_REVIEW_POINTS") {
			t.Error("review hints leaked into model input")
		}
		if strings.HasSuffix(r.URL.Path, ":embedContent") {
			values := make([]float32, 768)
			values[0] = 1
			raw, _ := json.Marshal(map[string]any{"embedding": map[string]any{"values": values}})
			return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(string(raw)))}, nil
		}
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader("data: {\"candidates\":[{\"content\":{\"parts\":[{\"text\":\"fixture answer, unchanged\"}]}}],\"usageMetadata\":{\"promptTokenCount\":10,\"candidatesTokenCount\":4}}\n"))}, nil
	})}
	cfg, _ := config.LoadTaleWiki(func(string) string { return "" })
	gen := gemini.NewGeminiClient("fixture-key", cfg.GeminiModel, cfg.EmbeddingModel, &http.Client{Transport: budget})
	p := plan{Questions: []question{
		{ID: "skill", Question: "調合スキルの上げ方を教えて", ReferenceTitles: []string{"調合スキル"}, ReviewPoints: []string{"DO_NOT_INJECT_REVIEW_POINTS"}},
		{ID: "item", Question: "ルーンの原石は何に使うの？", ReferenceTitles: []string{"ルーンの原石"}},
		{ID: "content", Question: "アビスはどんなコンテンツ？", ReferenceTitles: []string{"アビス"}},
	}}
	out := evaluate(ctx, p, cfg, db, gen, gen)
	if len(out.Results) != 3 || budget.Generations != 3 || budget.Embeddings != 3 {
		t.Fatal("wrong run shape", len(out.Results), budget.Generations, budget.Embeddings)
	}
	for _, r := range out.Results {
		if r.Error != "" || r.Answer != "fixture answer, unchanged" || r.AskCount != 1 || len(r.Retrievals) == 0 {
			t.Fatal("ask pipeline was not exercised", r)
		}
		for _, e := range r.Events {
			if e.ContinuationToken != "" {
				t.Fatal("capability persisted")
			}
		}
	}
	if counts() != before {
		t.Fatal("evaluation wrote application state")
	}
	if len(out.Results[0].References) == 0 || len(out.Results[0].Retrievals[0].Candidates) == 0 {
		t.Fatal("review evidence missing")
	}
	for _, u := range budget.Usage {
		if u.QuestionID == "" {
			t.Fatal("request cannot be associated with a question")
		}
	}
}

func TestEvaluationEnhancementEquipmentIntegration(t *testing.T) {
	url := os.Getenv("UDM_TALEWIKI_TEST_DATABASE_URL")
	if url == "" {
		t.Skip("UDM_TALEWIKI_TEST_DATABASE_URL not set")
	}
	ctx := context.Background()
	db, err := postgres.NewReadOnlyPGStore(ctx, url)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	budget := &budgetTransport{base: roundTripFunc(func(r *http.Request) (*http.Response, error) {
		body, _ := io.ReadAll(r.Body)
		if strings.HasSuffix(r.URL.Path, ":embedContent") {
			t.Fatal("equipment evaluation fell through to RAG")
		}
		text := "確認済みの強化表に基づく期待値です。"
		if strings.Contains(string(body), "計算意図の抽出") {
			text = `{"rule_id":"simulator:enhance","inputs":{"current_stage":12,"target_stage":13},"evidence":{"current_stage":"＋12","target_stage":"＋13"}}`
		}
		frame, _ := json.Marshal(map[string]any{"candidates": []any{map[string]any{"content": map[string]any{"parts": []any{map[string]any{"text": text}}}}}})
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader("data: " + string(frame) + "\n"))}, nil
	})}
	cfg, _ := config.LoadTaleWiki(func(string) string { return "" })
	gen := gemini.NewGeminiClient("fixture-key", cfg.GeminiModel, cfg.EmbeddingModel, &http.Client{Transport: budget})
	p := plan{Questions: []question{
		{ID: "armor", Question: "アビスアーマーを＋12から＋13にする期待費用は？"},
		{ID: "helm", Question: "アビスヘルムを＋12から＋13にする期待費用は？"},
		{ID: "level", Question: "アクィルスアーマーを＋12から＋13にする期待費用は？"},
	}}
	out := evaluate(ctx, p, cfg, db, gen, gen)
	for i, r := range out.Results {
		if r.Error != "" || r.AskCount != 1 {
			t.Fatal(r)
		}
		found := false
		for _, event := range r.Events {
			if event.Type == "done" {
				found = true
				if event.Calculation == nil {
					t.Fatal("missing calculation", r)
				}
				if i == 0 {
					if event.Calculation.Status != "ok" || event.Calculation.Outputs["expected_seed_cost"] != "93000000000.00" {
						t.Fatal(r)
					}
				} else if len(event.Calculation.Outputs) != 0 || event.Calculation.Status == "ok" {
					t.Fatal("ineligible item calculated", r)
				}
			}
		}
		if !found {
			t.Fatal("missing done", r)
		}
	}
	if !strings.Contains(out.Results[1].Answer, "対象外") || !strings.Contains(out.Results[2].Answer, "対応した強化表がない") {
		t.Fatal(out.Results)
	}
	// Only the eligible case needs model extraction and a final explanation.
	if budget.Generations != 2 || budget.Embeddings != 0 {
		t.Fatal(budget.Generations, budget.Embeddings)
	}
}
