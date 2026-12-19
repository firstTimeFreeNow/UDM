// Package talewiki implements the TaleWiki knowledge search, view, ask,
// usage and feedback endpoints of the BFF.
//
// Knowledge data lives in the talewiki_active PostgreSQL schema and
// per-user state in the app schema (see the redesign DB schema document).
// Question text, history and answers are never stored or logged; only
// usage counts and token estimates are persisted.
package talewiki

import (
	"context"
	"encoding/json"
	"errors"
	"strings"
	"unicode"

	"golang.org/x/text/unicode/norm"
)

// Error is a machine-readable failure carrying one of the contract error
// codes. It never contains user input or upstream payloads.
type Error struct{ Code string }

func (e *Error) Error() string { return e.Code }

func fail(code string) *Error { return &Error{Code: code} }

func codeOf(err error) string {
	var e *Error
	if errors.As(err, &e) {
		return e.Code
	}
	return "UPSTREAM_UNAVAILABLE"
}

var EntityTypes = map[string]bool{
	"item": true, "monster": true, "npc": true, "place": true,
	"content": true, "system": true, "skill": true, "quest": true,
	"recipe": true, "character": true,
}

type EntityRef struct {
	ID         string   `json:"id"`
	Type       string   `json:"type"`
	Slug       string   `json:"slug"`
	Title      string   `json:"title"`
	Summary    string   `json:"summary"`
	Freshness  string   `json:"freshness"`
	Reach      string   `json:"reach"`
	Categories []string `json:"categories"`
}

type SearchResult struct {
	EntityRef
	MatchedBy []string `json:"matchedBy"`
}

type CategoryCount struct {
	Path  string `json:"path"`
	Count int    `json:"count"`
}

type SearchData struct {
	DatasetVersion string          `json:"datasetVersion"`
	Query          string          `json:"query"`
	Results        []SearchResult  `json:"results"`
	Categories     []CategoryCount `json:"categories"`
}

type Source struct {
	ID         string  `json:"id"`
	SourceType string  `json:"sourceType"`
	Title      string  `json:"title"`
	URL        *string `json:"url,omitempty"`
}

type ViewData struct {
	DatasetVersion string          `json:"datasetVersion"`
	Entity         EntityRef       `json:"entity"`
	Document       json.RawMessage `json:"document"`
	Related        []EntityRef     `json:"related"`
	Sources        []Source        `json:"sources"`
}

type UsageData struct {
	Role           string `json:"role"`
	UsageDate      string `json:"usageDate"`
	AskCount       int    `json:"askCount"`
	DailyLimit     int    `json:"dailyLimit"`
	RemainingToday int    `json:"remainingToday"`
}

// Usage is the internal reservation result, including the global counters
// that are not exposed verbatim to clients.
type Usage struct {
	UsageData
	GlobalAskCount int
	GlobalLimit    int
}

type Chunk struct {
	SectionPath string
	Kind        string
	Title       string
	Body        string
	Freshness   string
	Reach       string
}

type Relation struct {
	Kind         string
	Direction    string // "out" from the candidate, "in" towards it
	OtherID      string
	OtherType    string
	OtherSlug    string
	OtherTitle   string
	QuantityText string
	Conditions   json.RawMessage
	Freshness    string
}

type Candidate struct {
	EntityRef
	NumericID int64
	Chunks    []Chunk
	Relations []Relation
	Sources   []Source
}

type Feedback struct {
	Rating             string
	Category           *string
	Comment            *string
	CandidateEntityIDs []string
	DatasetVersion     string
	Model              string
	IncludedQuestion   *string
	IncludedAnswer     *string
}

// Store abstracts the PostgreSQL access so handlers can be tested with a
// fake. Implementations must not log question or answer text.
type Store interface {
	Search(ctx context.Context, rawQuery, typeFilter string, limit int, includeOld bool) (*SearchData, error)
	View(ctx context.Context, entityType, slug string) (*ViewData, error)
	// Candidates returns ranked entities with chunks, relations and sources
	// for one question. embedding may be nil (keyword/relation only).
	Candidates(ctx context.Context, rawQuestion string, embedding []float32, embeddingModel string, includeOld bool, limit int) ([]Candidate, string, error)
	// ReserveAsk atomically ensures the user row exists and consumes one
	// ask from both the per-user and global daily counters, or fails with
	// DAILY_LIMIT_EXCEEDED / GLOBAL_LIMIT_EXCEEDED / QUESTION_DISABLED
	// (disabled user or app_config kill switch).
	ReserveAsk(ctx context.Context, uid string, limits Limits) (*Usage, error)
	Usage(ctx context.Context, uid string, limits Limits) (*Usage, error)
	RecordTokens(ctx context.Context, uid string, inputTokens, outputTokens int) error
	SaveFeedback(ctx context.Context, uid string, fb Feedback) error
}

type Limits struct {
	UserDaily    int
	TrustedDaily int
	AdminDaily   int // 0 = no per-user cap
	GlobalDaily  int
}

func (l Limits) forRole(role string, override *int) int {
	if override != nil {
		return *override
	}
	switch role {
	case "trusted":
		return l.TrustedDaily
	case "admin":
		return l.AdminDaily
	default:
		return l.UserDaily
	}
}

// Normalize folds a query exactly the way ingestion folds
// normalized_name / normalized_alias / search_text (see
// tools/talewiki/talewiki_snapshot.py): NFKC, lower case, keep only
// letters and digits.
func Normalize(s string) string {
	s = norm.NFKC.String(s)
	var b strings.Builder
	for _, r := range s {
		if unicode.IsLetter(r) || unicode.IsDigit(r) {
			b.WriteRune(unicode.ToLower(r))
		}
	}
	return b.String()
}

// WantsHistory reports whether the question explicitly asks about past
// specifications, in which case old/archive knowledge may be included as
// clearly-labelled past information.
func WantsHistory(text string) bool {
	for _, kw := range []string{
		"旧仕様", "旧名称", "昔", "以前", "過去", "変更経緯", "削除され",
		"かつて", "当時", "歴史", "旧名", "改名前",
	} {
		if strings.Contains(text, kw) {
			return true
		}
	}
	return false
}
