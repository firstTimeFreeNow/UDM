package main

import (
	"context"
	"time"

	postgres "github.com/firstTimeFreeNow/UDM/apps/bff/internal/adapter/postgres/talewiki"
	app "github.com/firstTimeFreeNow/UDM/apps/bff/internal/application/talewiki"
	knowledge "github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain/talewiki"
)

// Evaluation is serial and single-process. No user ID, counter, session or
// feedback write is delegated to PostgreSQL. This is not a production store.
type evaluationStore struct {
	*postgres.ReadOnlyPGStore
	asks       int
	sessions   map[string]app.CalculationSessionRecord
	retrievals []retrieval
}

func (s *evaluationStore) Candidates(ctx context.Context, q string, v []float32, model string, old bool, limit int) ([]knowledge.Candidate, string, error) {
	rows, version, err := s.ReadOnlyPGStore.Candidates(ctx, q, v, model, old, limit)
	s.retrievals = append(s.retrievals, retrieval{version, app.SelectCandidates(rows, 8)})
	return rows, version, err
}
func (s *evaluationStore) ReserveAsk(ctx context.Context, uid string, l knowledge.Limits) (*knowledge.Usage, error) {
	s.asks++
	return s.Usage(ctx, uid, l)
}
func (s *evaluationStore) Usage(context.Context, string, knowledge.Limits) (*knowledge.Usage, error) {
	return &knowledge.Usage{UsageData: knowledge.UsageData{AskCount: s.asks, RemainingToday: -1}}, nil
}
func (s *evaluationStore) RecordTokens(context.Context, string, int, int) error { return nil }
func (s *evaluationStore) SaveFeedback(context.Context, string, knowledge.Feedback) error {
	return knowledge.Fail("FORBIDDEN")
}
func (s *evaluationStore) CreateCalculationSession(_ context.Context, r app.CalculationSessionRecord) error {
	s.sessions[r.ID] = r
	return nil
}
func (s *evaluationStore) ClaimCalculationSession(_ context.Context, r app.CalculationSessionRecord, old string, max int) (string, error) {
	v, ok := s.sessions[r.ID]
	if !ok || v.UID != r.UID || v.RuleID != r.RuleID || v.Version != r.Version || v.DefinitionSHA256 != r.DefinitionSHA256 || v.TokenSHA256 != old {
		return "invalid", nil
	}
	if !time.Now().Before(v.ExpiresAt) || v.Continuations >= max {
		delete(s.sessions, r.ID)
		return "restart", nil
	}
	v.TokenSHA256 = r.TokenSHA256
	v.Continuations++
	s.sessions[r.ID] = v
	return "continued", nil
}
func (s *evaluationStore) ReplaceCalculationToken(_ context.Context, r app.CalculationSessionRecord, old string) error {
	v, ok := s.sessions[r.ID]
	if !ok || v.UID != r.UID || v.TokenSHA256 != old {
		return knowledge.Fail("INVALID_REQUEST")
	}
	v.TokenSHA256 = r.TokenSHA256
	s.sessions[r.ID] = v
	return nil
}
func (s *evaluationStore) DeleteCalculationSession(_ context.Context, uid, id string) error {
	if r, ok := s.sessions[id]; ok && r.UID == uid {
		delete(s.sessions, id)
	}
	return nil
}

var _ app.Store = (*evaluationStore)(nil)
var _ app.CalculationSessionStore = (*evaluationStore)(nil)
