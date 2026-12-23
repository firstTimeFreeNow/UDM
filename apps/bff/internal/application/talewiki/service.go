package talewiki

import (
	"context"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	knowledge "github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain/talewiki"
)

// Options contains policy only; credentials remain in the composition root.
type Options struct {
	CalculationEnabled                    bool
	CalculationMaxContinuations           int
	CalculationTTL                        time.Duration
	CalculationMaxRandomTrials            int
	Enabled, QuestionEnabled              bool
	GeminiModel, EmbeddingModel           string
	Limits                                knowledge.Limits
	SearchRatePerMinute, AskRatePerMinute int
}
type Service struct {
	cfg                   Options
	store                 Store
	calculations          CalculationStore
	calculationSessions   CalculationSessionStore
	calculationExtractor  CalculationExtractor
	now                   func() time.Time
	gen                   Generator
	verify                Verifier
	mu                    sync.Mutex
	inflight              map[string]bool
	ipLimiter, askLimiter *windowLimiter
}

func New(cfg Options, store Store, gen Generator, verify Verifier) *Service {
	if cfg.CalculationMaxContinuations == 0 {
		cfg.CalculationMaxContinuations = DefaultCalculationMaxContinuations
	}
	if cfg.CalculationTTL == 0 {
		cfg.CalculationTTL = DefaultCalculationTTLMinutes * time.Minute
	}
	if cfg.CalculationMaxRandomTrials == 0 {
		cfg.CalculationMaxRandomTrials = DefaultCalculationMaxRandomTrials
	}
	return &Service{cfg: cfg, store: store, gen: gen, verify: verify, inflight: map[string]bool{},
		now:        time.Now,
		ipLimiter:  newWindowLimiter(cfg.SearchRatePerMinute, time.Minute, time.Now),
		askLimiter: newWindowLimiter(cfg.AskRatePerMinute, time.Minute, time.Now)}
}
func (s *Service) Active() bool { return s.cfg.Enabled && s.store != nil }
func (s *Service) CheckPublic(ip string) error {
	if !s.Active() {
		return knowledge.Fail("UPSTREAM_UNAVAILABLE")
	}
	if !s.ipLimiter.Allow(ip) {
		return knowledge.Fail("RATE_LIMITED")
	}
	return nil
}
func (s *Service) Authenticate(ctx context.Context, token string) (string, error) {
	if s.verify == nil || token == "" {
		return "", knowledge.Fail("AUTH_REQUIRED")
	}
	uid, provider, err := s.verify(ctx, token)
	if err != nil || uid == "" {
		return "", knowledge.Fail("AUTH_REQUIRED")
	}
	if provider != "" && provider != "google.com" {
		return "", knowledge.Fail("FORBIDDEN")
	}
	return uid, nil
}
func (s *Service) Search(ctx context.Context, q, kind string, limit int) (*knowledge.SearchData, error) {
	if !s.Active() {
		return nil, knowledge.Fail("UPSTREAM_UNAVAILABLE")
	}
	q = strings.TrimSpace(q)
	if q == "" || utf8.RuneCountInString(q) > 200 || (kind != "" && !knowledge.EntityTypes[kind]) || limit < 1 {
		return nil, knowledge.Fail("INVALID_REQUEST")
	}
	data, err := s.store.Search(ctx, q, kind, min(limit, 50), knowledge.WantsHistory(q))
	if err != nil {
		return nil, err
	}
	if data.Results == nil {
		data.Results = []knowledge.SearchResult{}
	}
	if data.Categories == nil {
		data.Categories = []knowledge.CategoryCount{}
	}
	return data, nil
}
func (s *Service) View(ctx context.Context, kind, slug string) (*knowledge.ViewData, error) {
	if !s.Active() {
		return nil, knowledge.Fail("UPSTREAM_UNAVAILABLE")
	}
	if !knowledge.EntityTypes[kind] || slug == "" || utf8.RuneCountInString(slug) > 200 {
		return nil, knowledge.Fail("INVALID_REQUEST")
	}
	data, err := s.store.View(ctx, kind, slug)
	if err != nil {
		return nil, err
	}
	if data == nil {
		return nil, knowledge.Fail("NOT_FOUND")
	}
	return data, nil
}
func (s *Service) Usage(ctx context.Context, uid string) (knowledge.UsageData, error) {
	if !s.Active() {
		return knowledge.UsageData{}, knowledge.Fail("UPSTREAM_UNAVAILABLE")
	}
	usage, err := s.store.Usage(ctx, uid, s.cfg.Limits)
	if err != nil {
		return knowledge.UsageData{}, err
	}
	return usage.UsageData, nil
}

func (s *Service) Feedback(ctx context.Context, uid string, req FeedbackRequest) error {
	if !s.Active() {
		return knowledge.Fail("UPSTREAM_UNAVAILABLE")
	}
	valid := (req.Rating == "good" || req.Rating == "bad") &&
		len(req.CandidateEntityIDs) <= 32 &&
		utf8.RuneCountInString(req.DatasetVersion) <= 128
	if req.Category != nil {
		switch *req.Category {
		case "missing", "wrong", "old", "citation", "other":
		default:
			valid = false
		}
	}
	if req.Comment != nil && utf8.RuneCountInString(*req.Comment) > 2000 {
		valid = false
	}
	if req.IncludedQuestion != nil && utf8.RuneCountInString(*req.IncludedQuestion) > 1000 {
		valid = false
	}
	if req.IncludedAnswer != nil && utf8.RuneCountInString(*req.IncludedAnswer) > 20000 {
		valid = false
	}
	for _, id := range req.CandidateEntityIDs {
		if id == "" || len(id) > 256 {
			valid = false
		}
	}
	if !valid {
		return knowledge.Fail("INVALID_REQUEST")
	}
	return s.store.SaveFeedback(ctx, uid, knowledge.Feedback{
		Rating: req.Rating, Category: req.Category, Comment: req.Comment,
		CandidateEntityIDs: req.CandidateEntityIDs, DatasetVersion: req.DatasetVersion,
		Model: s.cfg.GeminiModel, IncludedQuestion: req.IncludedQuestion,
		IncludedAnswer: req.IncludedAnswer,
	})
}
