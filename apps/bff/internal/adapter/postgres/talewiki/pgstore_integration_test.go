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
