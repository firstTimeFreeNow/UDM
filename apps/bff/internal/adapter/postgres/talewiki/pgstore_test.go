package postgres

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	knowledge "github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain/talewiki"
	"github.com/firstTimeFreeNow/UDM/apps/bff/internal/observability"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"log/slog"
	"net"
	"strings"
	"testing"
	"time"
)

// The ranking weights are the fix for unrelated candidates outranking
// the entity a question is about, so pin the load-bearing ones here.
// Whether they produce the right order on the real dataset needs a
// database; see the opt-in evaluation in pgstore_integration_test.go.
func TestRankingSQLWeights(t *testing.T) {
	sql := rankingSQL(true, true)
	for _, want := range []string{
		// Partial-name matching uses the core term only and scales
		// with coverage.
		"e.normalized_name LIKE ($2::text[])[1]",
		"58 + 22 * char_length(($1::text[])[1])",
		// Chunk text scales with distinct matched terms.
		"count(DISTINCT t)",
		// Similarity and embedding are supporting signals, capped
		// below direct evidence, with noise thresholds.
		"'similar_name'",
		"similarity(e.normalized_name, ($1::text[])[1]) > 0.4",
		"(emb.embedding <=> $8::public.vector) < 0.55",
		// Relation expansion only from strong seeds and capped far
		// below direct matches.
		"HAVING max(score) >= 70",
		"least(s.score * 0.32, 26)",
		// Multiple signal kinds accumulate a capped bonus.
		"least(10, 0.2 * (sum(score) - max(score)))",
		// Score floor and score returned to the caller.
		"WHERE score >= $7",
		"coalesce(r.score, 0)",
	} {
		if !strings.Contains(sql, want) {
			t.Errorf("rankingSQL missing %q", want)
		}
	}
	if strings.Contains(sql, "least(s.score * 0.55, 45)") {
		t.Error("old relation weight still present")
	}
}

func TestRankingSQLCarriesImagePath(t *testing.T) {
	// Search and ask candidates share this query, so the icon path
	// from attributes.image (string or {path} object) rides along.
	for _, sql := range []string{rankingSQL(true, true), rankingSQL(false, false)} {
		for _, want := range []string{
			"jsonb_typeof(e.attributes->'image')",
			"e.attributes->'image'->>'path'",
			"coalesce(r.image, '')",
		} {
			if !strings.Contains(sql, want) {
				t.Errorf("rankingSQL missing %q", want)
			}
		}
	}
	if got := imagePathSQL("other"); !strings.Contains(got, "other.attributes->>'image'") {
		t.Errorf("imagePathSQL alias: %s", got)
	}
}

func TestRankingSQLWithoutExtensions(t *testing.T) {
	sql := rankingSQL(false, false)
	if strings.Contains(sql, "similarity(") || strings.Contains(sql, "entity_embeddings") {
		t.Fatal("extension branches must be omitted in the fallback query")
	}
}

func TestDatabaseErrorLogsSafeOriginAndStack(t *testing.T) {
	var logs bytes.Buffer
	previous := slog.Default()
	slog.SetDefault(slog.New(slog.NewJSONHandler(&logs, nil)))
	defer slog.SetDefault(previous)
	ctx := observability.WithRequestID(context.Background(), "db-trace-123")
	original := fmt.Errorf("postgres://user:password@secret-host/db: %w", &pgconn.PgError{
		Code: "42804", Message: "sensitive SQL and question text", Detail: "api-key-secret",
	})
	err := databaseError(ctx, "ranked", original)
	if knowledge.CodeOf(err) != "DATABASE_ERROR" {
		t.Fatal(err)
	}
	var record map[string]any
	if err := json.Unmarshal(logs.Bytes(), &record); err != nil {
		t.Fatal(err)
	}
	if record["requestId"] != "db-trace-123" || record["sqlState"] != "42804" || record["component"] != "database" || record["operation"] != "ranked" {
		t.Fatalf("diagnostics: %v", record)
	}
	stack, ok := record["stack"].([]any)
	if !ok || len(stack) == 0 || !strings.Contains(fmt.Sprint(stack), "TestDatabaseErrorLogsSafeOriginAndStack") {
		t.Fatalf("stack: %v", record["stack"])
	}
	for _, secret := range []string{"password", "secret-host", "sensitive SQL", "api-key-secret"} {
		if strings.Contains(logs.String(), secret) {
			t.Fatalf("sensitive detail in log: %s", secret)
		}
	}
}

func TestUsageFrom(t *testing.T) {
	date := time.Date(2026, 12, 22, 0, 0, 0, 0, time.UTC)
	for _, tc := range []struct {
		name                               string
		role                               string
		askCount, userLimit                int
		globalCount, globalLimit           int
		wantDailyLimit, wantRemainingToday int
	}{
		{"general user under both caps", "user", 3, 100, 10, 300, 100, 97},
		{"global cap is the tighter bound", "user", 3, 100, 250, 300, 100, 50},
		{"at the per-user cap", "user", 100, 100, 150, 300, 100, 0},
		{"admin unlimited ignores both caps", "admin", 500, 0, 300, 300, 0, -1},
	} {
		t.Run(tc.name, func(t *testing.T) {
			got := usageFrom(tc.role, date, tc.askCount, tc.userLimit, tc.globalCount, tc.globalLimit)
			if got.DailyLimit != tc.wantDailyLimit || got.RemainingToday != tc.wantRemainingToday {
				t.Fatalf("usageFrom = limit %d remaining %d, want %d / %d",
					got.DailyLimit, got.RemainingToday, tc.wantDailyLimit, tc.wantRemainingToday)
			}
			if got.Role != tc.role || got.AskCount != tc.askCount || got.UsageDate != "2026-12-22" {
				t.Fatalf("unexpected usage: %+v", got.UsageData)
			}
		})
	}
}

func TestDatabaseErrorDiagnosticsDistinguishTimeoutAndCancellation(t *testing.T) {
	previous := slog.Default()
	slog.SetDefault(slog.New(slog.NewJSONHandler(&bytes.Buffer{}, nil)))
	defer slog.SetDefault(previous)
	for _, tc := range []struct {
		name string
		err  error
		want string
	}{
		{"local deadline", fmt.Errorf("query: %w", context.DeadlineExceeded), observability.ContextDeadlineExceeded},
		{"cancellation", fmt.Errorf("query: %w", context.Canceled), observability.ContextCanceled},
		// SQLSTATE 57014 with a still-active context is a database-side
		// cancellation, not proof that the local deadline fired.
		{"database cancellation", &pgconn.PgError{Code: "57014", Message: "canceling statement"}, observability.ContextActive},
	} {
		t.Run(tc.name, func(t *testing.T) {
			ctx, diagnostics := observability.WithDiagnostics(context.Background())
			err := databaseError(ctx, "ranked", tc.err)
			if knowledge.CodeOf(err) != "DATABASE_ERROR" {
				t.Fatal(err)
			}
			got := diagnostics.Snapshot()
			if len(got) != 1 || got[0].Operation != "ranked" || got[0].ContextState != tc.want {
				t.Fatalf("diagnostics = %+v, want context state %q", got, tc.want)
			}
		})
	}
}

// Failures without a SQLSTATE used to collapse into one bucket
// (sql_state="" + context_state="active"). The error class separates
// connection, DNS and network-timeout failures from other errors by
// type only; messages are never recorded.
func TestClassifyDatabaseError(t *testing.T) {
	for _, tc := range []struct {
		name string
		err  error
		want string
	}{
		{"sql error", &pgconn.PgError{Code: "57014"}, observability.ErrorClassSQLError},
		{"connect error", fmt.Errorf("dial: %w", &pgconn.ConnectError{}), observability.ErrorClassConnectError},
		{"dns error", &net.DNSError{IsTimeout: true}, observability.ErrorClassDNSError},
		{"network timeout", timeoutError{}, observability.ErrorClassNetworkTimeout},
		{"deadline", fmt.Errorf("query: %w", context.DeadlineExceeded), observability.ErrorClassContextDeadline},
		// context.DeadlineExceeded implements net.Error with
		// Timeout() == true; a chain carrying it is a local deadline,
		// not a network timeout, even beside a timeout error. A
		// connect failure carrying it stays a connect_error.
		{"deadline with network timeout", fmt.Errorf("query: %w: %w", timeoutError{}, context.DeadlineExceeded), observability.ErrorClassContextDeadline},
		{"connect deadline", fmt.Errorf("dial: %w: %w", &pgconn.ConnectError{}, context.DeadlineExceeded), observability.ErrorClassConnectError},
		{"canceled", fmt.Errorf("query: %w", context.Canceled), observability.ErrorClassContextCanceled},
		{"no rows", pgx.ErrNoRows, observability.ErrorClassNoRows},
		{"other", fmt.Errorf("scan: unsupported type"), observability.ErrorClassOther},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if got := classifyDatabaseError(tc.err); got != tc.want {
				t.Fatalf("classifyDatabaseError = %q, want %q", got, tc.want)
			}
		})
	}
}

type timeoutError struct{}

func (timeoutError) Error() string   { return "i/o timeout" }
func (timeoutError) Timeout() bool   { return true }
func (timeoutError) Temporary() bool { return true }

// A degraded entry (recovered first attempt, skipped vocabulary) is
// collector-only evidence: present in diagnostics with its stage
// elapsed time, absent from the log.
func TestRecordDegradedIsCollectorOnly(t *testing.T) {
	var logs bytes.Buffer
	previous := slog.Default()
	slog.SetDefault(slog.New(slog.NewJSONHandler(&logs, nil)))
	defer slog.SetDefault(previous)
	ctx, diagnostics := observability.WithDiagnostics(context.Background())
	recordDegraded(ctx, "loadVocabulary", &pgconn.PgError{Code: "42P01"},
		time.Now().Add(-250*time.Millisecond), 0, "")
	got := diagnostics.Snapshot()
	if len(got) != 1 || got[0].Code != observability.CodeDegraded ||
		got[0].Operation != "loadVocabulary" || got[0].SQLState != "42P01" ||
		got[0].ErrorClass != observability.ErrorClassSQLError || got[0].ElapsedMS < 250 {
		t.Fatalf("diagnostics = %+v", got)
	}
	if logs.Len() != 0 {
		t.Fatalf("degraded entry logged: %s", logs.String())
	}
}
