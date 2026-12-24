package talewiki

import (
	"context"
	knowledge "github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain/talewiki"
)

// CalculationStore reads the active dataset's verified document. A nil document
// means the deployed snapshot predates calculation definitions.
type CalculationStore interface {
	CalculationDocument(context.Context) ([]byte, error)
}

// WithCalculations composes the reader without expanding the existing Store
// contract or requiring existing search/ask fakes to implement another method.
func (s *Service) WithCalculations(store CalculationStore) *Service { s.calculations = store; return s }

// Calculate is an internal use case for the later chat integration. It neither
// reserves an ask nor exposes a new HTTP route/session or calls a model.
func (s *Service) Calculate(ctx context.Context, ruleID string, inputs map[string]any, expected *knowledge.CalculationIdentity, equipment ...knowledge.CalculationEquipment) (*knowledge.CalculationResult, error) {
	if !s.Active() || s.calculations == nil {
		return &knowledge.CalculationResult{Status: "unavailable", RuleID: ruleID, Outputs: map[string]any{}, Reasons: []string{"definitions_unavailable"}}, nil
	}
	raw, err := s.calculations.CalculationDocument(ctx)
	if err != nil {
		return nil, err
	}
	if len(raw) == 0 {
		return &knowledge.CalculationResult{Status: "unavailable", RuleID: ruleID, Outputs: map[string]any{}, Reasons: []string{"definitions_unavailable"}}, nil
	}
	engine, err := knowledge.NewCalculationEngine(raw)
	if err != nil {
		return nil, err
	}
	identity := engine.Identity()
	if expected != nil && *expected != identity {
		return &knowledge.CalculationResult{Status: "unavailable", RuleID: ruleID, Version: identity.Version, SHA256: identity.SHA256, Outputs: map[string]any{}, Reasons: []string{"definition_version_mismatch"}}, nil
	}
	result := engine.Calculate(ruleID, inputs, equipment...)
	return &result, nil
}
