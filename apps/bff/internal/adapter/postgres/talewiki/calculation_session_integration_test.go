package postgres

import (
	"context"
	"fmt"
	"os"
	"strings"
	"sync"
	"testing"
	"time"

	usecase "github.com/firstTimeFreeNow/UDM/apps/bff/internal/application/talewiki"
	knowledge "github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain/talewiki"
)

func TestPGCalculationSessionsIntegration(t *testing.T) {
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
	uid := fmt.Sprintf("calc-session-fixture-%d", time.Now().UnixNano())
	if _, err = store.pool.Exec(ctx, `INSERT INTO app.users(firebase_uid) VALUES($1)`, uid); err != nil {
		t.Fatal(err)
	}
	defer store.pool.Exec(ctx, `DELETE FROM app.users WHERE firebase_uid=$1`, uid)
	now := time.Now().UTC()
	record := usecase.CalculationSessionRecord{ID: uid, UID: uid, RuleID: "fixture", Version: "v", DefinitionSHA256: strings.Repeat("c", 64), TokenSHA256: strings.Repeat("a", 64), CreatedAt: now, ExpiresAt: now.Add(time.Hour)}
	if err = store.CreateCalculationSession(ctx, record); err != nil {
		t.Fatal(err)
	}
	next := record
	next.TokenSHA256 = strings.Repeat("b", 64)
	if outcome, err := store.ClaimCalculationSession(ctx, next, record.TokenSHA256, 2); err != nil || outcome != "continued" {
		t.Fatal(outcome, err)
	}
	rotated := next
	rotated.TokenSHA256 = strings.Repeat("d", 64)
	if err = store.ReplaceCalculationToken(ctx, rotated, next.TokenSHA256); err != nil {
		t.Fatal(err)
	}
	for _, other := range []usecase.CalculationSessionRecord{func() usecase.CalculationSessionRecord { r := next; r.UID = "other"; return r }(), func() usecase.CalculationSessionRecord { r := next; r.Version = "other"; return r }()} {
		if outcome, err := store.ClaimCalculationSession(ctx, other, rotated.TokenSHA256, 2); err != nil || outcome != "invalid" {
			t.Fatal(outcome, err)
		}
	}
	if outcome, err := store.ClaimCalculationSession(ctx, next, record.TokenSHA256, 2); err != nil || outcome != "invalid" {
		t.Fatal("replay", outcome, err)
	}
	results := make(chan string, 2)
	var wg sync.WaitGroup
	for _, digest := range []string{strings.Repeat("e", 64), strings.Repeat("f", 64)} {
		wg.Add(1)
		go func(digest string) {
			defer wg.Done()
			r := rotated
			r.TokenSHA256 = digest
			outcome, err := store.ClaimCalculationSession(ctx, r, rotated.TokenSHA256, 2)
			if err != nil {
				results <- "error"
			} else {
				results <- outcome
			}
		}(digest)
	}
	wg.Wait()
	close(results)
	counts := map[string]int{}
	for outcome := range results {
		counts[outcome]++
	}
	if counts["continued"] != 1 || counts["invalid"] != 1 {
		t.Fatal("non-atomic claim", counts)
	}
	var current string
	var count int
	if err = store.pool.QueryRow(ctx, `SELECT token_sha256,continuation_count FROM app.calculation_sessions WHERE session_id=$1`, record.ID).Scan(&current, &count); err != nil || count != 2 {
		t.Fatal(count, err)
	}
	if outcome, err := store.ClaimCalculationSession(ctx, next, current, 2); err != nil || outcome != "restart" {
		t.Fatal("count", outcome, err)
	}
	record.CreatedAt = now.Add(-time.Hour)
	record.ExpiresAt = now.Add(-time.Second)
	if err = store.CreateCalculationSession(ctx, record); err != nil {
		t.Fatal(err)
	}
	if outcome, err := store.ClaimCalculationSession(ctx, next, record.TokenSHA256, 10); err != nil || outcome != "restart" {
		t.Fatal("expiry", outcome, err)
	}
	record.CreatedAt = now
	record.ExpiresAt = now.Add(time.Hour)
	if err = store.CreateCalculationSession(ctx, record); err != nil {
		t.Fatal(err)
	}
	if _, err = store.pool.Exec(ctx, `UPDATE app.users SET status='disabled' WHERE firebase_uid=$1`, uid); err != nil {
		t.Fatal(err)
	}
	if _, err = store.ClaimCalculationSession(ctx, next, record.TokenSHA256, 10); knowledge.CodeOf(err) != "QUESTION_DISABLED" {
		t.Fatal("disabled user", err)
	}
	if _, err = store.pool.Exec(ctx, `UPDATE app.users SET status='active' WHERE firebase_uid=$1`, uid); err != nil {
		t.Fatal(err)
	}
	var previous []byte
	if err = store.pool.QueryRow(ctx, `SELECT value FROM app.app_config WHERE key='ask_enabled'`).Scan(&previous); err != nil {
		t.Fatal(err)
	}
	defer store.pool.Exec(ctx, `UPDATE app.app_config SET value=$1::jsonb WHERE key='ask_enabled'`, string(previous))
	if _, err = store.pool.Exec(ctx, `UPDATE app.app_config SET value='false'::jsonb WHERE key='ask_enabled'`); err != nil {
		t.Fatal(err)
	}
	if _, err = store.ClaimCalculationSession(ctx, next, record.TokenSHA256, 10); knowledge.CodeOf(err) != "QUESTION_DISABLED" {
		t.Fatal("kill switch", err)
	}
}
