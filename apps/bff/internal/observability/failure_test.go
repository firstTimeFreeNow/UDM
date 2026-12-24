package observability

import (
	"bytes"
	"context"
	"encoding/json"
	"log/slog"
	"strings"
	"testing"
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
