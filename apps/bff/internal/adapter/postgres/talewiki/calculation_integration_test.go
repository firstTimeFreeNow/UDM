package postgres

import (
	"context"
	knowledge "github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain/talewiki"
	"os"
	"testing"
)

// Uses the existing opt-in disposable DB. Run before and after ingest to cover
// old-schema fallback and the actual JSONB payload/reader round trip.
func TestPGCalculationDocumentIntegration(t *testing.T) {
	url := os.Getenv("UDM_TALEWIKI_TEST_DATABASE_URL")
	if url == "" {
		t.Skip("UDM_TALEWIKI_TEST_DATABASE_URL not set")
	}
	store, err := NewPGStore(context.Background(), url)
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	raw, err := store.CalculationDocument(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if len(raw) == 0 {
		t.Log("legacy dataset: calculations unavailable")
		return
	}
	engine, err := knowledge.NewCalculationEngine(raw)
	if err != nil {
		t.Fatal(err)
	}
	result := engine.Calculate("calculator:eta", map[string]any{"current_level": 1, "target_level": 2})
	if result.Status != "ok" || result.Outputs["seed_cost"] != "300000000" {
		t.Fatalf("JSONB calculation: %+v", result)
	}
	t.Log("JSONB document verified:", engine.Identity())
}
