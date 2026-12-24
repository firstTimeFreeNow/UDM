package postgres

import (
	"context"
	"encoding/json"
	knowledge "github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain/talewiki"
	"os"
	"reflect"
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

// Uses existing full Japanese snapshot entities; never connects unless the
// disposable test DB was explicitly selected by the developer.
func TestPGCalculationEquipmentIntegration(t *testing.T) {
	url := os.Getenv("UDM_TALEWIKI_TEST_DATABASE_URL")
	if url == "" {
		t.Skip("UDM_TALEWIKI_TEST_DATABASE_URL not set")
	}
	ctx := context.Background()
	normal, err := NewPGStore(ctx, url)
	if err != nil {
		t.Fatal(err)
	}
	defer normal.Close()
	readonly, err := NewReadOnlyPGStore(ctx, url)
	if err != nil {
		t.Fatal(err)
	}
	defer readonly.Close()
	cases := []struct {
		question, slot string
		count          int
	}{
		{"アビスアーマーを＋12から＋13にする期待費用は？", "鎧", 1},
		{"†アビスソードを＋12から＋13にする期待費用は？", "武器", 1},
		{"アビスヘルムを＋12から＋13にする期待費用は？", "兜", 1},
		{"アクィルスアーマーを＋12から＋13にする期待費用は？", "鎧", 1},
		{"存在しない装備を＋12から＋13にする期待費用は？", "", 0},
		{"アビスアーマー改を＋12から＋13にする期待費用は？", "", 0},
		{"装備強化を＋12から＋13にする期待費用は？", "", 0},
		{"アビスソードとアビスアーマーを＋12から＋13にする期待費用は？", "", 2},
	}
	for _, c := range cases {
		t.Run(c.question, func(t *testing.T) {
			records, err := normal.CalculationEquipment(ctx, c.question)
			if err != nil || len(records) != c.count {
				t.Fatal(records, err)
			}
			other, err := readonly.CalculationEquipment(ctx, c.question)
			if err != nil || !reflect.DeepEqual(records, other) {
				t.Fatal("readonly mismatch", records, other, err)
			}
			if c.slot != "" {
				var attrs map[string]any
				if json.Unmarshal(records[0].Attributes, &attrs) != nil || attrs["slot"] != c.slot {
					t.Fatal(string(records[0].Attributes))
				}
			}
		})
	}
}

func TestPGCalculationEquipmentAliasAndVisibilityIntegration(t *testing.T) {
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
	tx, err := store.pool.Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	defer tx.Rollback(ctx)
	// A transaction-local fixture checks the alias branch without modifying the
	// imported snapshot after the test, even on failure.
	store.reads = tx
	_, err = tx.Exec(ctx, `INSERT INTO talewiki_active.entity_aliases(entity_id,alias,normalized_alias,alias_type)
 SELECT id,'評価用強化鎧','評価用強化鎧','abbreviation' FROM talewiki_active.entities WHERE name='†アビスアーマー'`)
	if err != nil {
		t.Fatal(err)
	}
	records, err := store.CalculationEquipment(ctx, "評価用強化鎧を＋12から＋13にする期待費用は？")
	if err != nil || len(records) != 1 || records[0].Entity.Title != "†アビスアーマー" {
		t.Fatal(records, err)
	}
	if _, err = tx.Exec(ctx, `UPDATE talewiki_active.entity_aliases SET alias_type='old_name' WHERE alias='評価用強化鎧'`); err != nil {
		t.Fatal(err)
	}
	records, err = store.CalculationEquipment(ctx, "評価用強化鎧を＋12から＋13にする期待費用は？")
	if err != nil || len(records) != 0 {
		t.Fatal("historical alias selected", records, err)
	}
	if _, err = tx.Exec(ctx, `UPDATE talewiki_active.entities SET visibility='archive' WHERE name='†アビスアーマー'`); err != nil {
		t.Fatal(err)
	}
	records, err = store.CalculationEquipment(ctx, "アビスアーマーを＋12から＋13にする期待費用は？")
	if err != nil || len(records) != 0 {
		t.Fatal("hidden equipment selected", records, err)
	}
}
