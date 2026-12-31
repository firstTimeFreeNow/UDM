package talewiki

import (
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

func Fail(code string) *Error { return &Error{Code: code} }

func CodeOf(err error) string {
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
	// Image is the self-hosted icon path relative to the talewiki-data
	// distribution root (e.g. "images/item/herb.png"), taken from
	// entities.attributes.image. Empty when the entity has no image;
	// clients render no icon then.
	Image string `json:"image,omitempty"`
}

// SanitizeImagePath keeps only a plain relative distribution path.
// Anything else (absolute URL, scheme, leading slash, parent
// traversal, whitespace or quotes) is dropped so a malformed
// attributes.image can never turn into an external or escaping src.
func SanitizeImagePath(s string) string {
	s = strings.TrimSpace(s)
	if s == "" || len(s) > 512 || strings.HasPrefix(s, "/") ||
		strings.Contains(s, "://") || strings.Contains(s, "\\") {
		return ""
	}
	for _, segment := range strings.Split(s, "/") {
		if segment == "" || segment == "." || segment == ".." {
			return ""
		}
	}
	for _, r := range s {
		if unicode.IsSpace(r) || unicode.IsControl(r) || r == '"' || r == '\'' || r == '<' || r == '>' {
			return ""
		}
	}
	return s
}

type SearchResult struct {
	EntityRef
	MatchedBy         []string            `json:"matchedBy"`
	SimulatorGuidance []SimulatorGuidance `json:"simulatorGuidance,omitempty"`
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

type SimulatorGuidance struct {
	RuleID           string         `json:"ruleId"`
	// RuleName is the confirmed Japanese display name, so several
	// guidances on one entity can be told apart in search and view.
	RuleName         string         `json:"ruleName,omitempty"`
	// Inputs carries handoff initial values for the simulator screen.
	Inputs           map[string]any `json:"inputs,omitempty"`
	SimulatorID      string `json:"simulatorId,omitempty"`
	FailureBehavior  string `json:"failureBehavior,omitempty"`
	// FailureBasis separates a user confirmation from a source-table
	// observation; the two must not be presented as the same evidence.
	FailureBasis     string `json:"failureBasis,omitempty"`
	FailureStatement string `json:"failureStatement,omitempty"`
}

type ViewData struct {
	DatasetVersion    string              `json:"datasetVersion"`
	Entity            EntityRef           `json:"entity"`
	Document          json.RawMessage     `json:"document"`
	Related           []EntityRef         `json:"related"`
	// References resolves entity_ref ids inside Document that are not
	// already the entity itself or in Related, so body references can
	// show the referenced title and icon. It is not a related list.
	References        []EntityRef         `json:"references,omitempty"`
	Sources           []Source            `json:"sources"`
	SimulatorGuidance []SimulatorGuidance `json:"simulatorGuidance"`
}

// DocumentEntityIDs collects the distinct entityId/entityIds values
// anywhere in a view document, capped so a malformed document cannot
// widen the reference lookup without bound.
func DocumentEntityIDs(document json.RawMessage) []string {
	const maxIDs = 200
	var root any
	if json.Unmarshal(document, &root) != nil {
		return nil
	}
	seen := map[string]bool{}
	var ids []string
	var walk func(value any)
	walk = func(value any) {
		if len(ids) >= maxIDs {
			return
		}
		switch v := value.(type) {
		case map[string]any:
			for key, item := range v {
				if key == "entityId" {
					if id, ok := item.(string); ok && id != "" && !seen[id] {
						seen[id] = true
						ids = append(ids, id)
					}
					continue
				}
				if key == "entityIds" {
					if list, ok := item.([]any); ok {
						for _, entry := range list {
							if id, ok := entry.(string); ok && id != "" && !seen[id] {
								seen[id] = true
								ids = append(ids, id)
							}
						}
					}
					continue
				}
				walk(item)
			}
		case []any:
			for _, item := range v {
				walk(item)
			}
		}
	}
	walk(root)
	return ids
}

type UsageData struct {
	Role           string `json:"role"`
	UsageDate      string `json:"usageDate"`
	AskCount       int    `json:"askCount"`
	// DailyLimit 0 with RemainingToday -1 means unlimited.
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
	// Score is the ranking score that ordered this candidate (higher is
	// more relevant) and MatchedBy names the signals that produced it:
	// exact_name, alias, partial_name, similar_name, full_text,
	// embedding or relation. Both are internal ranking metadata; they
	// are not part of the client contract.
	Score     float64
	MatchedBy []string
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

type Limits struct {
	UserDaily    int
	TrustedDaily int
	AdminDaily   int // 0 = unlimited (no per-user or global cap)
	GlobalDaily  int
}

func (l Limits) ForRole(role string, override *int) int {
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

// MissingInput is one field the client should ask the user for before the
// question can be answered completely.
type MissingInput struct {
	ID        string   `json:"id"`
	Label     string   `json:"label"`
	InputType string   `json:"inputType"`
	Unit      *string  `json:"unit,omitempty"`
	Options   []string `json:"options,omitempty"`
	Repeated  bool     `json:"repeated,omitempty"`
}

type HistoryItem struct {
	Role string `json:"role"`
	Text string `json:"text"`
}
