// Package observability records allowlisted failure metadata, never error payloads.
package observability

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"runtime"
	"sync"
)

type requestIDKey struct{}
type diagnosticsKey struct{}

func WithRequestID(ctx context.Context, id string) context.Context {
	return context.WithValue(ctx, requestIDKey{}, id)
}

// Diagnostic is the complete allowlist of failure metadata that may leave
// the process in logs or evaluation results. It deliberately has no field
// for an error message, SQL text, a URL or any other payload: operation
// labels are application constants, SQLSTATE is a five-character code, and
// ContextState only distinguishes how the context ended.
type Diagnostic struct {
	Component    string `json:"component"`
	Operation    string `json:"operation"`
	Code         string `json:"code"`
	SQLState     string `json:"sql_state,omitempty"`
	ContextState string `json:"context_state"`
}

// Context states recorded in Diagnostic.ContextState.
const (
	ContextActive           = "active"
	ContextDeadlineExceeded = "deadline_exceeded"
	ContextCanceled         = "canceled"
)

// Diagnostics collects Diagnostic values recorded through Failure on one
// context tree. Evaluation uses it to keep per-question diagnostics that
// would otherwise only reach the (discarded) log. It is safe for
// concurrent use; production request paths do not install one and pay
// only a context lookup.
type Diagnostics struct {
	mu      sync.Mutex
	entries []Diagnostic
}

// WithDiagnostics returns a context whose Failure calls are also recorded
// into the returned collector, in call order.
func WithDiagnostics(ctx context.Context) (context.Context, *Diagnostics) {
	d := &Diagnostics{}
	return context.WithValue(ctx, diagnosticsKey{}, d), d
}

// Snapshot returns a copy of the diagnostics recorded so far.
func (d *Diagnostics) Snapshot() []Diagnostic {
	d.mu.Lock()
	defer d.mu.Unlock()
	return append([]Diagnostic(nil), d.entries...)
}

func (d *Diagnostics) record(entry Diagnostic) {
	d.mu.Lock()
	defer d.mu.Unlock()
	d.entries = append(d.entries, entry)
}

// ContextState classifies how ctx ended, without exposing why. An active
// context means the failure was recorded before any local deadline or
// cancellation, so a database-side cancellation (SQLSTATE 57014) stays
// distinguishable from a local deadline.
func ContextState(ctx context.Context) string {
	switch {
	case errors.Is(ctx.Err(), context.DeadlineExceeded) ||
		errors.Is(context.Cause(ctx), context.DeadlineExceeded):
		return ContextDeadlineExceeded
	case errors.Is(ctx.Err(), context.Canceled):
		return ContextCanceled
	default:
		return ContextActive
	}
}

// Failure captures call sites without arguments, SQL, URLs or upstream messages.
// All labels must be constants controlled by the application.
func Failure(ctx context.Context, component, operation, code, sqlState string) {
	FailureClassified(ctx, component, operation, code, sqlState, ContextState(ctx))
}

// FailureClassified is Failure with an explicit context classification,
// for callers whose error already proves how the operation ended even if
// ctx has not observed it yet. Unknown classifications are recorded as
// active rather than passed through.
func FailureClassified(ctx context.Context, component, operation, code, sqlState, contextState string) {
	switch contextState {
	case ContextDeadlineExceeded, ContextCanceled:
	default:
		contextState = ContextActive
	}
	entry := Diagnostic{
		Component:    component,
		Operation:    operation,
		Code:         code,
		SQLState:     sanitizeSQLState(sqlState),
		ContextState: contextState,
	}
	if d, ok := ctx.Value(diagnosticsKey{}).(*Diagnostics); ok && d != nil {
		d.record(entry)
	}
	id := RequestID(ctx)
	pcs := make([]uintptr, 24)
	n := runtime.Callers(2, pcs)
	frames := runtime.CallersFrames(pcs[:n])
	stack := []string{}
	for {
		frame, more := frames.Next()
		stack = append(stack, fmt.Sprintf("%s (%s:%d)", frame.Function, frame.File, frame.Line))
		if !more {
			break
		}
	}
	slog.ErrorContext(ctx, "TaleWiki operation failed", "component", entry.Component, "operation", entry.Operation,
		"code", entry.Code, "requestId", id, "sqlState", entry.SQLState,
		"contextState", entry.ContextState, "stack", stack)
}

// sanitizeSQLState keeps only the five-character alphanumeric form. Any
// other value is dropped rather than risk carrying payload text into a
// log or an evaluation result.
func sanitizeSQLState(state string) string {
	if len(state) != 5 {
		return ""
	}
	for _, r := range state {
		if (r < '0' || r > '9') && (r < 'A' || r > 'Z') {
			return ""
		}
	}
	return state
}

func RequestID(ctx context.Context) string {
	id, _ := ctx.Value(requestIDKey{}).(string)
	return id
}
