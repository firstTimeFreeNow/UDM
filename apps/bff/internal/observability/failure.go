// Package observability records allowlisted failure metadata, never error payloads.
package observability

import (
	"context"
	"fmt"
	"log/slog"
	"runtime"
)

type requestIDKey struct{}

func WithRequestID(ctx context.Context, id string) context.Context {
	return context.WithValue(ctx, requestIDKey{}, id)
}

// Failure captures call sites without arguments, SQL, URLs or upstream messages.
// All labels must be constants controlled by the application.
func Failure(ctx context.Context, component, operation, code, sqlState string) {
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
	slog.ErrorContext(ctx, "TaleWiki operation failed", "component", component, "operation", operation,
		"code", code, "requestId", id, "sqlState", sqlState, "stack", stack)
}

func RequestID(ctx context.Context) string {
	id, _ := ctx.Value(requestIDKey{}).(string)
	return id
}
