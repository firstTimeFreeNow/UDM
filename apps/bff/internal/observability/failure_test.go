package observability

import (
	"bytes"
	"context"
	"encoding/json"
	"log/slog"
	"strings"
	"testing"
	"time"
)

func discardLogs(t *testing.T) *bytes.Buffer {
	t.Helper()
	var logs bytes.Buffer
	previous := slog.Default()
	slog.SetDefault(slog.New(slog.NewJSONHandler(&logs, nil)))
	t.Cleanup(func() { slog.SetDefault(previous) })
	return &logs
}

func TestDiagnosticsCollectAllowlistedMetadataOnly(t *testing.T) {
	logs := discardLogs(t)
	ctx, diagnostics := WithDiagnostics(context.Background())
	Failure(ctx, "database", "ranked", "DATABASE_ERROR", "57014")
	// A malformed SQLSTATE is dropped, never passed through.
	Failure(ctx, "database", "loadChunks", "DATABASE_ERROR", "not-a-state; SELECT secret")
	got := diagnostics.Snapshot()
	want := []Diagnostic{
		{Component: "database", Operation: "ranked", Code: "DATABASE_ERROR", SQLState: "57014", ContextState: ContextActive},
		{Component: "database", Operation: "loadChunks", Code: "DATABASE_ERROR", ContextState: ContextActive},
	}
	if len(got) != len(want) {
		t.Fatalf("diagnostics = %+v", got)
	}
	for i := range want {
		if got[i] != want[i] {
			t.Fatalf("diagnostics[%d] = %+v, want %+v", i, got[i], want[i])
		}
	}
	if strings.Contains(logs.String(), "SELECT secret") {
		t.Fatalf("payload text in log: %s", logs.String())
	}
	encoded, err := json.Marshal(got)
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(encoded), `"sql_state":"57014"`) ||
		!strings.Contains(string(encoded), `"context_state":"active"`) {
		t.Fatalf("diagnostic JSON shape: %s", encoded)
	}
}

func TestDiagnosticsDistinguishDeadlineAndCancellation(t *testing.T) {
	discardLogs(t)
	deadlineCtx, cancelDeadline := context.WithCancelCause(context.Background())
	cancelDeadline(context.DeadlineExceeded)
	ctx, diagnostics := WithDiagnostics(deadlineCtx)
	Failure(ctx, "database", "ranked", "DATABASE_ERROR", "")
	canceledCtx, cancel := context.WithCancel(context.Background())
	cancel()
	ctx, canceledDiagnostics := WithDiagnostics(canceledCtx)
	Failure(ctx, "database", "ranked", "DATABASE_ERROR", "")
	if got := diagnostics.Snapshot(); len(got) != 1 || got[0].ContextState != ContextDeadlineExceeded {
		t.Fatalf("deadline diagnostics = %+v", got)
	}
	if got := canceledDiagnostics.Snapshot(); len(got) != 1 || got[0].ContextState != ContextCanceled {
		t.Fatalf("canceled diagnostics = %+v", got)
	}
}

func TestFailureWithoutCollectorStillLogs(t *testing.T) {
	logs := discardLogs(t)
	Failure(context.Background(), "bff", "gemini", "UPSTREAM_UNAVAILABLE", "")
	if !strings.Contains(logs.String(), `"contextState":"active"`) {
		t.Fatalf("log missing context state: %s", logs.String())
	}
}

func TestRecordDiagnosticSanitizesAndDoesNotLog(t *testing.T) {
	logs := discardLogs(t)
	ctx, diagnostics := WithDiagnostics(context.Background())
	RecordDiagnostic(ctx, Diagnostic{
		Component: "database", Operation: "ranked", Code: CodeDegraded,
		SQLState: "57014", ErrorClass: "connect_error; SELECT secret",
		Variant: "full; DROP", ElapsedMS: -5, Attempt: 99,
	})
	RecordDiagnostic(ctx, Diagnostic{
		Component: "database", Operation: "ranked", Code: CodeOK,
		ElapsedMS: 1234, Attempt: 1, Variant: VariantFull,
	})
	got := diagnostics.Snapshot()
	if len(got) != 2 {
		t.Fatalf("diagnostics = %+v", got)
	}
	// Unknown allowlist values are dropped, out-of-range numbers zeroed.
	if got[0].ErrorClass != "" || got[0].Variant != "" || got[0].ElapsedMS != 0 || got[0].Attempt != 0 {
		t.Fatalf("unsanitized entry: %+v", got[0])
	}
	if got[0].SQLState != "57014" || got[0].ContextState != ContextActive {
		t.Fatalf("kept fields lost: %+v", got[0])
	}
	if got[1].ElapsedMS != 1234 || got[1].Attempt != 1 || got[1].Variant != VariantFull {
		t.Fatalf("stage timing entry: %+v", got[1])
	}
	if logs.Len() != 0 {
		t.Fatalf("degraded/OK entries must not log: %s", logs.String())
	}
}

func TestDiagnosticDeadlineRemaining(t *testing.T) {
	discardLogs(t)
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	ctx, diagnostics := WithDiagnostics(ctx)
	Failure(ctx, "database", "ranked", "DATABASE_ERROR", "")
	got := diagnostics.Snapshot()
	if len(got) != 1 || got[0].DeadlineRemainingMS == nil {
		t.Fatalf("diagnostics = %+v", got)
	}
	if *got[0].DeadlineRemainingMS <= 9000 || *got[0].DeadlineRemainingMS > 10000 {
		t.Fatalf("deadline remaining = %d", *got[0].DeadlineRemainingMS)
	}
	// No deadline: the field stays absent rather than reporting zero.
	ctx, diagnostics = WithDiagnostics(context.Background())
	Failure(ctx, "database", "ranked", "DATABASE_ERROR", "")
	if got := diagnostics.Snapshot(); len(got) != 1 || got[0].DeadlineRemainingMS != nil {
		t.Fatalf("diagnostics without deadline = %+v", got)
	}
}
