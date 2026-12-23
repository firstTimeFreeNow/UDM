package talewiki

import (
	"context"
	"fmt"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	knowledge "github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain/talewiki"
)

type AskSession struct {
	calculationContext context.Context
	calculation        *chatCalculation
	service            *Service
	uid                string
	request            AskRequest
	candidates         []knowledge.Candidate
	datasetVersion     string
	usage              *knowledge.Usage
	includeOld         bool
	release            func()
	once               sync.Once
}

func (a *AskSession) Close() { a.once.Do(a.release) }
func (s *Service) PrepareAsk(ctx context.Context, uid string, req AskRequest) (*AskSession, error) {
	if !s.Active() {
		return nil, knowledge.Fail("UPSTREAM_UNAVAILABLE")
	}
	if !req.validate() {
		return nil, knowledge.Fail("INVALID_REQUEST")
	}
	if !s.cfg.QuestionEnabled {
		return nil, knowledge.Fail("QUESTION_DISABLED")
	}
	// One in-flight ask per user (single Cloud Run instance).
	s.mu.Lock()
	if s.inflight[uid] {
		s.mu.Unlock()
		return nil, knowledge.Fail("RATE_LIMITED")
	}
	s.inflight[uid] = true
	s.mu.Unlock()
	release := func() {
		s.mu.Lock()
		delete(s.inflight, uid)
		s.mu.Unlock()
	}
	prepared := false
	defer func() {
		if !prepared {
			release()
		}
	}()
	if !s.askLimiter.Allow(uid) {
		return nil, knowledge.Fail("RATE_LIMITED")
	}
	var usage *knowledge.Usage
	var err error
	if s.cfg.CalculationEnabled || req.ContinuationToken != "" {
		// Leave room for authentication and response delivery under the existing
		// server write timeout. The session owns cancellation through Close.
		var cancel context.CancelFunc
		ctx, cancel = context.WithTimeout(ctx, 40*time.Second)
		previousRelease := release
		release = func() { cancel(); previousRelease() }
	}
	if req.ContinuationToken != "" {
		var calculation *chatCalculation
		calculation, usage, err = s.continueCalculation(ctx, uid, req)
		if err != nil {
			return nil, err
		}
		if calculation != nil {
			prepared = true
			return &AskSession{service: s, uid: uid, request: req, usage: usage, calculation: calculation, calculationContext: ctx, release: release}, nil
		}
	}
	if usage == nil {
		usage, err = s.store.ReserveAsk(ctx, uid, s.cfg.Limits)
	}
	if err != nil {
		return nil, err
	}
	if s.cfg.CalculationEnabled && req.ContinuationToken == "" {
		calculation, err := s.prepareCalculation(ctx, uid, req)
		if err != nil {
			return nil, err
		}
		if calculation != nil {
			prepared = true
			return &AskSession{service: s, uid: uid, request: req, usage: usage, calculation: calculation, calculationContext: ctx, release: release}, nil
		}
	}
	includeOld := knowledge.WantsHistory(req.Question)
	for _, item := range req.History {
		if item.Role == "user" && knowledge.WantsHistory(item.Text) {
			includeOld = true
		}
	}
	var embedding []float32
	if s.gen != nil {
		// Embedding failure degrades to keyword/relation candidates.
		embedding, _ = s.gen.Embed(ctx, req.Question)
	}
	// Fetch more than the context budget so SelectCandidates can drop
	// weak and relation-only candidates instead of filling all eight
	// slots with whatever ranked eighth.
	ranked, datasetVersion, err := s.store.Candidates(
		ctx, req.Question, embedding, s.cfg.EmbeddingModel, includeOld, 12)
	if err != nil {
		return nil, err
	}
	candidates := SelectCandidates(ranked, 8)

	prepared = true
	return &AskSession{service: s, uid: uid, request: req, candidates: candidates, datasetVersion: datasetVersion, usage: usage, includeOld: includeOld, release: release}, nil
}
func (a *AskSession) Stream(ctx context.Context, send func(Event) error) {
	defer a.Close()
	if a.calculation != nil {
		a.streamCalculation(a.calculationContext, send)
		return
	}
	s := a.service
	req := a.request
	candidates := a.candidates
	datasetVersion := a.datasetVersion
	usage := a.usage
	includeOld := a.includeOld
	uid := a.uid
	remaining := usage.RemainingToday
	done := func() {
		_ = send(Event{Type: "done", DatasetVersion: datasetVersion,
			Model: s.cfg.GeminiModel, RemainingToday: &remaining})
	}
	_ = send(Event{Type: "status", Status: "generating"})
	sources := make([]knowledge.EntityRef, 0, len(candidates))
	for _, c := range candidates {
		sources = append(sources, c.EntityRef)
	}
	_ = send(Event{Type: "sources", Sources: sources})

	if len(candidates) == 0 {
		_ = send(Event{Type: "answer_delta",
			Text: "関連する知識が見つかりませんでした。実体名やキーワードを変えて検索してみてください。"})
		done()
		return
	}
	if s.gen == nil {
		s.degraded(send, candidates)
		done()
		return
	}
	prompt := BuildPrompt(req.Question, req.Inputs, candidates, includeOld)
	answerRunes := 0
	filter := &deltaFilter{emit: func(text string) error {
		answerRunes += utf8.RuneCountInString(text)
		return send(Event{Type: "answer_delta", Text: text})
	}}
	inputTokens, outputTokens, genErr := s.gen.Generate(
		ctx, systemPrompt, req.History, prompt, filter.Write)
	missing, finishErr := filter.Finish()
	if genErr != nil || finishErr != nil {
		if answerRunes == 0 {
			s.degraded(send, candidates)
		} else {
			_ = send(Event{Type: "error", ErrorCode: "UPSTREAM_UNAVAILABLE",
				Message: "回答の生成に失敗しました。出典の知識ビューを確認してください。"})
		}
	} else if len(missing) > 0 {
		_ = send(Event{Type: "missing_inputs", MissingInputs: missing})
	}
	if inputTokens == 0 {
		inputTokens = (utf8.RuneCountInString(systemPrompt) + utf8.RuneCountInString(prompt)) / 2
	}
	if outputTokens == 0 {
		outputTokens = answerRunes / 2
	}
	recordCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 5*time.Second)
	_ = s.store.RecordTokens(recordCtx, uid, inputTokens, outputTokens)
	cancel()
	done()
}

// degraded answers with candidate links when generation is unavailable;
// search and browsing keep working.

func (s *Service) degraded(send func(Event) error, candidates []knowledge.Candidate) {
	var b strings.Builder
	b.WriteString("回答の生成に失敗しました。関連する知識ビューを確認してください。\n")
	for _, c := range candidates {
		fmt.Fprintf(&b, "- %s（%s/%s）", c.Title, c.Type, c.Slug)
		if c.Summary != "" {
			fmt.Fprintf(&b, ": %s", truncateRunes(c.Summary, 120))
		}
		b.WriteString("\n")
	}
	_ = send(Event{Type: "answer_delta", Text: b.String()})
	_ = send(Event{Type: "error", ErrorCode: "UPSTREAM_UNAVAILABLE",
		Message: "回答の生成に失敗しました。出典の知識ビューを確認してください。"})
}
