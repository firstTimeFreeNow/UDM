// talewiki-eval composes the real ask use case and adapters with isolated local
// counters/sessions. No HTTP server, authentication bypass route or DB writes.
package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"os"
	"strings"
	"sync"
	"time"

	gemini "github.com/firstTimeFreeNow/UDM/apps/bff/internal/adapter/gemini/talewiki"
	postgres "github.com/firstTimeFreeNow/UDM/apps/bff/internal/adapter/postgres/talewiki"
	app "github.com/firstTimeFreeNow/UDM/apps/bff/internal/application/talewiki"
	"github.com/firstTimeFreeNow/UDM/apps/bff/internal/config"
	knowledge "github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain/talewiki"
	"github.com/firstTimeFreeNow/UDM/apps/bff/internal/observability"
)

type question struct {
	ID              string   `json:"id"`
	Question        string   `json:"question"`
	Category        string   `json:"category"`
	ReferenceTitles []string `json:"reference_titles"`
	ReviewPoints    []string `json:"review_points"`
}
type plan struct {
	Questions []question `json:"questions"`
}
type retrieval struct {
	DatasetVersion string                `json:"dataset_version"`
	Candidates     []knowledge.Candidate `json:"candidates"`
}
type result struct {
	Question        question              `json:"question"`
	Answer          string                `json:"answer"`
	Events          []app.Event           `json:"events"`
	Retrievals      []retrieval           `json:"retrievals"`
	References      []*knowledge.ViewData `json:"reference_articles"`
	ReferenceErrors []string              `json:"reference_errors"`
	ElapsedSeconds  float64               `json:"elapsed_seconds"`
	AskCount        int                   `json:"local_ask_count"`
	Error           string                `json:"error,omitempty"`
	// Diagnostics holds allowlisted failure metadata for this question
	// (component, operation, code, SQLSTATE, context state, error
	// class, stage elapsed time, deadline remainder, attempt). It
	// never contains error messages, SQL, connection details or
	// credentials. Entries with code OK or DEGRADED are stage timings
	// and recovered failures, recorded so a shared budget's
	// consumption can be accounted stage by stage.
	Diagnostics []observability.Diagnostic `json:"diagnostics,omitempty"`
	// ReferenceDiagnostics is the same metadata for the reference
	// article fetch after generation. It is separate because that
	// fetch reuses the same operation names (ranked, View) as the
	// question path; merged, a reference failure would be
	// indistinguishable from the failure that failed the question.
	ReferenceDiagnostics []observability.Diagnostic `json:"reference_diagnostics,omitempty"`
}
type usage struct {
	QuestionID      string `json:"question_id"`
	Kind            string `json:"kind"`
	HTTPStatus      int    `json:"http_status"`
	PromptTokens    int    `json:"prompt_tokens"`
	CandidateTokens int    `json:"candidate_tokens"`
	ThoughtTokens   int    `json:"thought_tokens"`
	TotalTokens     int    `json:"total_tokens"`
	UsageReported   bool   `json:"usage_reported"`
}

type questionContextKey struct{}
type report struct {
	Scope            string                         `json:"scope"`
	Model            string                         `json:"model"`
	EmbeddingModel   string                         `json:"embedding_model"`
	Definition       *knowledge.CalculationIdentity `json:"definition,omitempty"`
	DefinitionStatus string                         `json:"definition_status"`
	// DefinitionDiagnostics is the same allowlisted metadata for the
	// calculation-definition read, which is not tied to one question.
	DefinitionDiagnostics []observability.Diagnostic `json:"definition_diagnostics,omitempty"`
	Results          []result                       `json:"results"`
	Requests         []usage                        `json:"requests"`
	LimitReached     bool                           `json:"request_limit_reached"`
	Limitations      []string                       `json:"limitations"`
}

// Bound actual network requests (including failures). There are no retries.
// Body observation reads only usage metadata; provider text is never logged.
type budgetTransport struct {
	base                    http.RoundTripper
	mu                      sync.Mutex
	Generations, Embeddings int
	Usage                   []usage
	LimitReached            bool
}

func (b *budgetTransport) RoundTrip(req *http.Request) (*http.Response, error) {
	questionID, _ := req.Context().Value(questionContextKey{}).(string)
	kind := "generation"
	if strings.HasSuffix(req.URL.Path, ":embedContent") {
		kind = "embedding"
	}
	b.mu.Lock()
	allowed := req.URL.Scheme == "https" && req.URL.Host == "generativelanguage.googleapis.com"
	if kind == "embedding" {
		allowed = allowed && b.Embeddings < 3
	} else {
		allowed = allowed && b.Generations < 6
	}
	if !allowed {
		b.LimitReached = true
		b.mu.Unlock()
		return nil, errors.New("evaluation request budget or destination rejected")
	}
	if kind == "embedding" {
		b.Embeddings++
	} else {
		b.Generations++
	}
	b.mu.Unlock()
	resp, err := b.base.RoundTrip(req)
	if err != nil {
		b.record(usage{Kind: kind, QuestionID: questionID})
		return nil, err
	}
	resp.Body = &observedBody{ReadCloser: resp.Body, finish: func(raw []byte) {
		u := usage{Kind: kind, QuestionID: questionID, HTTPStatus: resp.StatusCode}
		frames := append([][]byte{raw}, bytes.Split(raw, []byte("\n"))...)
		for _, line := range frames {
			line = bytes.TrimSpace(bytes.TrimPrefix(line, []byte("data:")))
			var frame struct {
				Usage *struct {
					Prompt     int `json:"promptTokenCount"`
					Candidates int `json:"candidatesTokenCount"`
					Thoughts   int `json:"thoughtsTokenCount"`
					Total      int `json:"totalTokenCount"`
				} `json:"usageMetadata"`
			}
			if json.Unmarshal(line, &frame) == nil && frame.Usage != nil {
				u.PromptTokens, u.CandidateTokens, u.ThoughtTokens, u.TotalTokens = frame.Usage.Prompt, frame.Usage.Candidates, frame.Usage.Thoughts, frame.Usage.Total
				u.UsageReported = true
			}
		}
		b.record(u)
	}}
	return resp, nil
}
func (b *budgetTransport) record(u usage) {
	b.mu.Lock()
	defer b.mu.Unlock()
	b.Usage = append(b.Usage, u)
}

type observedBody struct {
	io.ReadCloser
	raw    bytes.Buffer
	finish func([]byte)
	once   sync.Once
}

func (b *observedBody) Read(p []byte) (int, error) {
	n, err := b.ReadCloser.Read(p)
	if b.raw.Len()+n <= 4<<20 {
		b.raw.Write(p[:n])
	}
	return n, err
}
func (b *observedBody) Close() error {
	err := b.ReadCloser.Close()
	b.once.Do(func() { b.finish(b.raw.Bytes()) })
	return err
}

func evaluate(ctx context.Context, p plan, cfg config.TaleWiki, db *postgres.ReadOnlyPGStore, gen app.Generator, extractor app.CalculationExtractor) report {
	out := report{Scope: "current source ask use case (question/calculation enabled locally) + active Neon retrieval + real Gemini; local counters/sessions",
		Model: cfg.GeminiModel, EmbeddingModel: cfg.EmbeddingModel, DefinitionStatus: "unavailable",
		Limitations: []string{"Not a browser, Firebase authentication, Cloud Run deployment, production quota/session or load test.",
			"Human review pending. Keyword presence is not an automatic correctness judgment.",
			"Active Neon definitions are used as-is; no local definitions or missing data are injected."}}
	definitionCtx, definitionDiagnostics := observability.WithDiagnostics(ctx)
	if raw, err := db.CalculationDocument(definitionCtx); err != nil {
		out.DefinitionStatus = "read_failed"
	} else if len(raw) > 0 {
		if engine, err := knowledge.NewCalculationEngine(raw); err == nil {
			identity := engine.Identity()
			out.Definition = &identity
			out.DefinitionStatus = "verified"
		} else {
			out.DefinitionStatus = "invalid"
		}
	}
	out.DefinitionDiagnostics = definitionDiagnostics.Snapshot()
	for _, q := range p.Questions {
		ctx := context.WithValue(ctx, questionContextKey{}, q.ID)
		ctx = observability.WithRequestID(ctx, q.ID)
		ctx, diagnostics := observability.WithDiagnostics(ctx)
		start := time.Now()
		store := &evaluationStore{ReadOnlyPGStore: db, sessions: map[string]app.CalculationSessionRecord{}}
		options := cfg.Options()
		options.Enabled, options.QuestionEnabled, options.CalculationEnabled = true, true, true
		service := app.New(options, store, gen, nil).WithCalculations(db).WithCalculationChat(store, extractor)
		r := result{Question: q}
		session, err := service.PrepareAsk(ctx, "local-evaluation", app.AskRequest{Question: q.Question})
		if err != nil {
			r.Error = knowledge.CodeOf(err)
		} else {
			var answer strings.Builder
			session.Stream(ctx, func(event app.Event) error {
				if event.Type == "answer_delta" {
					answer.WriteString(event.Text)
				}
				// Browser-carried capabilities are not review artifacts.
				event.ContinuationToken = ""
				r.Events = append(r.Events, event)
				return nil
			})
			r.Answer = answer.String()
		}
		r.Retrievals = store.retrievals
		r.ElapsedSeconds = time.Since(start).Seconds()
		r.AskCount = store.asks
		// Snapshot before the reference fetch, under a fresh
		// collector, so question-path and reference-path entries
		// stay attributable (see ReferenceDiagnostics).
		r.Diagnostics = diagnostics.Snapshot()
		ctx, referenceDiagnostics := observability.WithDiagnostics(ctx)
		// Reference material is fetched AFTER generation and never added to the
		// prompt. Missing references remain visible; expected facts aren't truth.
		for _, title := range q.ReferenceTitles {
			search, err := db.Search(ctx, title, "", 8, false)
			found := false
			if err == nil {
				for _, entity := range search.Results {
					if entity.Title != title {
						continue
					}
					view, err := db.View(ctx, entity.Type, entity.Slug)
					if err == nil && view != nil {
						r.References = append(r.References, view)
						found = true
					}
					break
				}
			}
			if !found {
				r.ReferenceErrors = append(r.ReferenceErrors, title)
			}
		}
		r.ReferenceDiagnostics = referenceDiagnostics.Snapshot()
		out.Results = append(out.Results, r)
	}
	return out
}

func main() {
	// Adapter logs are already redacted, but keep evaluation stdout JSON-only.
	slog.SetDefault(slog.New(slog.NewTextHandler(io.Discard, nil)))
	path := flag.String("plan", "", "prepared three-question plan")
	flag.Parse()
	raw, err := os.ReadFile(*path)
	var p plan
	if err != nil || json.Unmarshal(raw, &p) != nil || len(p.Questions) != 3 {
		fmt.Fprintln(os.Stderr, "invalid evaluation plan")
		os.Exit(1)
	}
	seen := map[string]bool{}
	for _, q := range p.Questions {
		if q.ID == "" || q.Question == "" || seen[q.ID] {
			fmt.Fprintln(os.Stderr, "invalid evaluation questions")
			os.Exit(1)
		}
		seen[q.ID] = true
	}
	cfg, ok := config.LoadTaleWiki(os.Getenv)
	os.Unsetenv("UDM_TALEWIKI_GEMINI_API_KEY")
	os.Unsetenv("UDM_TALEWIKI_DATABASE_URL")
	if !ok || cfg.GeminiAPIKey == "" || cfg.DatabaseURL == "" {
		fmt.Fprintln(os.Stderr, "evaluation credentials or config unavailable")
		os.Exit(1)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 150*time.Second)
	defer cancel()
	db, err := postgres.NewReadOnlyPGStore(ctx, cfg.DatabaseURL)
	if err != nil {
		fmt.Fprintln(os.Stderr, "evaluation database unavailable")
		os.Exit(1)
	}
	defer db.Close()
	budget := &budgetTransport{base: http.DefaultTransport}
	client := &http.Client{Transport: budget, Timeout: 45 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	gen := gemini.NewGeminiClient(cfg.GeminiAPIKey, cfg.GeminiModel, cfg.EmbeddingModel, client)
	out := evaluate(ctx, p, cfg, db, gen, gen)
	out.Requests = budget.Usage
	out.LimitReached = budget.LimitReached
	encoded, err := json.Marshal(out)
	if err != nil || bytes.Contains(encoded, []byte(cfg.GeminiAPIKey)) || bytes.Contains(encoded, []byte(cfg.DatabaseURL)) {
		fmt.Fprintln(os.Stderr, "evaluation result rejected")
		os.Exit(1)
	}
	fmt.Println(string(encoded))
}
