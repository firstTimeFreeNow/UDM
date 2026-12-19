package postgres

import (
	"context"
	"os"
	"testing"
	"time"

	knowledge "github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain/talewiki"
)

// Opt-in integration test against a real PostgreSQL with the talewiki
// migrations and a snapshot loaded. Set UDM_TALEWIKI_TEST_DATABASE_URL to
// a disposable database; it writes one app.users/usage/feedback row.
func TestPGStoreIntegration(t *testing.T) {
	url := os.Getenv("UDM_TALEWIKI_TEST_DATABASE_URL")
	if url == "" {
		t.Skip("UDM_TALEWIKI_TEST_DATABASE_URL not set")
	}
	ctx := context.Background()
	store, err := NewPGStore(ctx, url)
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()

	search, err := store.Search(ctx, "調合スキル", "", 20, false)
	if err != nil {
		t.Fatal(err)
	}
	if len(search.Results) == 0 || search.Results[0].Title != "調合スキル" {
		t.Fatalf("search results: %+v", search.Results)
	}
	top := search.Results[0]
	view, err := store.View(ctx, top.Type, top.Slug)
	if err != nil || view == nil {
		t.Fatalf("view: %v %+v", err, view)
	}
	candidates, _, err := store.Candidates(ctx, "調合スキルの上げ方を教えて", nil, "", false, 8)
	if err != nil || len(candidates) == 0 {
		t.Fatalf("candidates: %v %d", err, len(candidates))
	}
	uid := "integration-" + time.Now().Format("20060102150405")
	limits := knowledge.Limits{UserDaily: 20, TrustedDaily: 100, GlobalDaily: 300}
	usage, err := store.ReserveAsk(ctx, uid, limits)
	if err != nil || usage.AskCount != 1 {
		t.Fatalf("reserve: %v %+v", err, usage)
	}
	if err := store.RecordTokens(ctx, uid, 10, 5); err != nil {
		t.Fatal(err)
	}
	if _, err := store.Usage(ctx, uid, limits); err != nil {
		t.Fatal(err)
	}
	if err := store.SaveFeedback(ctx, uid, knowledge.Feedback{
		Rating: "good", CandidateEntityIDs: []string{top.ID},
		DatasetVersion: search.DatasetVersion, Model: "test",
	}); err != nil {
		t.Fatal(err)
	}
}

// Exercise every SQL branch against PostgreSQL, including the extension-free
// fallback. Parsing and bind errors cannot be caught by Go-only unit tests.
func TestRankingSQLIntegration(t *testing.T) {
	url := os.Getenv("UDM_TALEWIKI_TEST_DATABASE_URL")
	if url == "" {
		t.Skip("UDM_TALEWIKI_TEST_DATABASE_URL not set")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	store, err := NewPGStore(ctx, url)
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	vector := make([]float32, 768)
	vector[0] = 1
	for _, tc := range []struct {
		name               string
		trigram, embedding bool
	}{
		{"keyword", false, false},
		{"trigram", true, false},
		{"embedding", false, true},
		{"trigram_and_embedding", true, true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			args := []any{[]string{"調合スキル"}, []string{"%調合スキル%"}, "", 20, false, "調合スキル"}
			if tc.embedding {
				args = append(args, vectorLiteral(vector), "fixture-model")
			}
			rows, err := store.pool.Query(ctx, rankingSQL(tc.trigram, tc.embedding), args...)
			if err != nil {
				t.Fatal(err)
			}
			results, version, _, err := scanRanked(rows)
			if err != nil {
				t.Fatal(err)
			}
			if version == "" || len(results) == 0 || results[0].result.Title != "調合スキル" {
				t.Fatalf("ranking: version=%q results=%+v", version, results)
			}
		})
	}
	t.Run("no_matches", func(t *testing.T) {
		result, err := store.Search(ctx, "missing%_\\fixture", "", 20, false)
		if err != nil {
			t.Fatal(err)
		}
		if len(result.Results) != 0 {
			t.Fatalf("unexpected matches: %+v", result.Results)
		}
	})
	t.Run("candidates_with_embedding", func(t *testing.T) {
		candidates, _, err := store.Candidates(ctx, "調合スキルの上げ方", vector, "fixture-model", false, 8)
		if err != nil || len(candidates) == 0 {
			t.Fatalf("candidates: %v count=%d", err, len(candidates))
		}
	})
}
