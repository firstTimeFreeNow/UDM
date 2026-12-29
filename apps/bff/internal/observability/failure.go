// Package observability records allowlisted failure metadata, never error payloads.
package observability

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"runtime"
	"sync"
	"time"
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
	// ErrorClass is an allowlisted classification of the underlying
	// error's type (see the ErrorClass constants), never its message.
	// It separates failures that carry no SQLSTATE: a connection
	// failure, a network timeout and a scan/type error otherwise all
	// collapse into sql_state="" + context_state="active".
	ErrorClass string `json:"error_class,omitempty"`
	// ElapsedMS is how long the operation (or one attempt of it) ran
	// before this entry was recorded. Zero means not measured.
	ElapsedMS int64 `json:"elapsed_ms,omitempty"`
	// DeadlineRemainingMS is the time left on ctx's deadline when the
	// entry was recorded, clamped at zero. It distinguishes an error
	// that consumed the whole budget (remaining ~0 with
	// deadline_exceeded) from an immediate failure inside a budget
	// that still had room. Nil when ctx has no deadline; a pointer so
	// a genuine zero is not dropped by omitempty.
	DeadlineRemainingMS *int64 `json:"deadline_remaining_ms,omitempty"`
	// Attempt is the 1-based attempt number for operations that retry
	// with a reduced form (ranked full query, then keyword fallback).
	Attempt int `json:"attempt,omitempty"`
	// Variant names which form of the operation ran, from the
	// allowlist below.
	Variant string `json:"variant,omitempty"`
	// PoolAcquireMS, when set, is the pool's cumulative acquire-wait
	// delta over the operation, separating time spent acquiring or
	// establishing a connection from time spent executing. Callers
	// set it only when a collector is installed: under concurrent
	// production traffic the delta is not attributable to one request.
	PoolAcquireMS *int64 `json:"pool_acquire_ms,omitempty"`
}

// Error classes recorded in Diagnostic.ErrorClass. Callers classify by
// error type only; unknown values are dropped, never passed through.
const (
	ErrorClassSQLError        = "sql_error"
	ErrorClassConnectError    = "connect_error"
	ErrorClassNetworkTimeout  = "network_timeout"
	ErrorClassDNSError        = "dns_error"
	ErrorClassContextDeadline = "context_deadline"
	ErrorClassContextCanceled = "context_canceled"
	ErrorClassNoRows          = "no_rows"
	ErrorClassOther           = "other"
)

// Variants recorded in Diagnostic.Variant.
const (
	VariantFull            = "full"
	VariantKeywordFallback = "keyword_fallback"
)

// Codes recorded in Diagnostic.Code beyond the failure codes callers
// already pass. A degraded entry is a failure the caller recovered
// from (a fallback attempt, or an optional lookup skipped); an OK
// entry is a stage timing recorded only into a collector, so a later
// stage's deadline can be attributed to the stage that consumed the
// shared budget. Neither is logged.
const (
	CodeDegraded = "DEGRADED"
	CodeOK       = "OK"
)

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
	FailureDetailed(ctx, Diagnostic{
		Component:    component,
		Operation:    operation,
		Code:         code,
		SQLState:     sqlState,
		ContextState: contextState,
	})
}

// HasDiagnostics reports whether a collector is installed on ctx.
// Callers use it to skip measurements that are only meaningful (or
// only attributable) when diagnostics are being collected.
func HasDiagnostics(ctx context.Context) bool {
	d, ok := ctx.Value(diagnosticsKey{}).(*Diagnostics)
	return ok && d != nil
}

// RecordDiagnostic records a sanitized entry into the collector on ctx
// without logging. It is for degraded and OK stage entries, which are
// evaluation evidence, not production failures. Without a collector it
// is a no-op.
func RecordDiagnostic(ctx context.Context, entry Diagnostic) {
	if d, ok := ctx.Value(diagnosticsKey{}).(*Diagnostics); ok && d != nil {
		d.record(sanitizeDiagnostic(ctx, entry))
	}
}

// FailureDetailed is FailureClassified with the full allowlisted
// entry: it records into any collector on ctx and logs.
func FailureDetailed(ctx context.Context, entry Diagnostic) {
	entry = sanitizeDiagnostic(ctx, entry)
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
		"contextState", entry.ContextState, "errorClass", entry.ErrorClass,
		"elapsedMs", entry.ElapsedMS, "attempt", entry.Attempt, "variant", entry.Variant,
		"stack", stack)
}

// sanitizeDiagnostic enforces the allowlist on every field that could
// carry caller- or payload-derived text, and fills the deadline
// remainder from ctx when the caller did not set it.
func sanitizeDiagnostic(ctx context.Context, entry Diagnostic) Diagnostic {
	switch entry.ContextState {
	case ContextDeadlineExceeded, ContextCanceled, ContextActive:
	case "":
		entry.ContextState = ContextState(ctx)
	default:
		entry.ContextState = ContextActive
	}
	entry.SQLState = sanitizeSQLState(entry.SQLState)
	switch entry.ErrorClass {
	case ErrorClassSQLError, ErrorClassConnectError, ErrorClassNetworkTimeout,
		ErrorClassDNSError, ErrorClassContextDeadline, ErrorClassContextCanceled,
		ErrorClassNoRows, ErrorClassOther:
	default:
		entry.ErrorClass = ""
	}
	switch entry.Variant {
	case VariantFull, VariantKeywordFallback:
	default:
		entry.Variant = ""
	}
	if entry.ElapsedMS < 0 || entry.ElapsedMS > 600000 {
		entry.ElapsedMS = 0
	}
	if entry.Attempt < 1 || entry.Attempt > 9 {
		entry.Attempt = 0
	}
	if entry.PoolAcquireMS != nil && (*entry.PoolAcquireMS < 0 || *entry.PoolAcquireMS > 600000) {
		entry.PoolAcquireMS = nil
	}
	if entry.DeadlineRemainingMS == nil {
		if deadline, ok := ctx.Deadline(); ok {
			remaining := time.Until(deadline).Milliseconds()
			if remaining < 0 {
				remaining = 0
			}
			entry.DeadlineRemainingMS = &remaining
		}
	}
	return entry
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
