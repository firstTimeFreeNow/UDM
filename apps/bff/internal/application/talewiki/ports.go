package talewiki

import (
	"context"

	knowledge "github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain/talewiki"
)

// Store abstracts the PostgreSQL access so use cases can be tested without external
// services. Implementations must not log question or answer text.
type Store interface {
	Search(ctx context.Context, rawQuery, typeFilter string, limit int, includeOld bool) (*knowledge.SearchData, error)
	View(ctx context.Context, entityType, slug string) (*knowledge.ViewData, error)
	// Candidates returns ranked entities with chunks, relations and sources
	// for one question. embedding may be nil (keyword/relation only).
	Candidates(ctx context.Context, rawQuestion string, embedding []float32, embeddingModel string, includeOld bool, limit int) ([]knowledge.Candidate, string, error)
	// ReserveAsk atomically ensures the user row exists and consumes one
	// ask from both the per-user and global daily counters, or fails with
	// DAILY_LIMIT_EXCEEDED / GLOBAL_LIMIT_EXCEEDED / QUESTION_DISABLED
	// (disabled user or app_config kill switch).
	ReserveAsk(ctx context.Context, uid string, limits knowledge.Limits) (*knowledge.Usage, error)
	Usage(ctx context.Context, uid string, limits knowledge.Limits) (*knowledge.Usage, error)
	RecordTokens(ctx context.Context, uid string, inputTokens, outputTokens int) error
	SaveFeedback(ctx context.Context, uid string, fb knowledge.Feedback) error
}

// Generator abstracts Gemini so use cases can be tested with an in-memory fake. Implementations must never log the API key, question or
// answer text.
type Generator interface {
	Embed(ctx context.Context, text string) ([]float32, error)
	// Generate streams answer text through onDelta and returns token
	// estimates (0 when the API does not report usage).
	Generate(ctx context.Context, system string, history []knowledge.HistoryItem, prompt string, onDelta func(string) error) (inputTokens, outputTokens int, err error)
}

// Verifier returns the authenticated uid and sign-in provider.
type Verifier func(context.Context, string) (string, string, error)
