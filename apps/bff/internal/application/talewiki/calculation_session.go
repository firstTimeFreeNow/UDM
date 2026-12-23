package talewiki

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"time"

	knowledge "github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain/talewiki"
)

// Initial policy values, to be revised from actual usage measurements.
const DefaultCalculationMaxContinuations = 10
const DefaultCalculationTTLMinutes = 60
const DefaultCalculationMaxRandomTrials = 10000

// CalculationSessionRecord contains no question, answer or input values.
type CalculationSessionRecord struct {
	ID, UID, RuleID, Version, DefinitionSHA256, TokenSHA256 string
	Continuations                                           int
	CreatedAt, ExpiresAt                                    time.Time
}

// A claim must compare-and-swap the token digest in a DB transaction. Its
// outcome is continued, restart (verified expired/exhausted), or invalid.
// Account disabling and the existing ask kill switch apply to every claim.
type CalculationSessionStore interface {
	CreateCalculationSession(context.Context, CalculationSessionRecord) error
	ClaimCalculationSession(context.Context, CalculationSessionRecord, string, int) (string, error)
	DeleteCalculationSession(context.Context, string, string) error
	ReplaceCalculationToken(context.Context, CalculationSessionRecord, string) error
}

func (s *Service) WithCalculationChat(sessions CalculationSessionStore, extractor CalculationExtractor) *Service {
	s.calculationSessions, s.calculationExtractor = sessions, extractor
	return s
}

// Browser-carried state is authenticated by the exact token digest in Neon,
// never trusted merely because its JSON decodes. A fresh random nonce makes
// every successor distinct. Neither a signing key nor stored inputs are needed.
type calculationContinuation struct {
	ClaimedDigest string                        `json:"-"`
	ID            string                        `json:"id"`
	Nonce         string                        `json:"nonce"`
	RuleID        string                        `json:"rule_id"`
	Question      string                        `json:"question"`
	Identity      knowledge.CalculationIdentity `json:"identity"`
	Inputs        map[string]any                `json:"inputs"`
	CreatedAt     time.Time                     `json:"created_at"`
	ExpiresAt     time.Time                     `json:"expires_at"`
}

func randomCalculationID() (string, error) {
	var value [32]byte
	if _, err := rand.Read(value[:]); err != nil {
		return "", err
	}
	return base64.RawURLEncoding.EncodeToString(value[:]), nil
}
func tokenDigest(token string) string {
	sum := sha256.Sum256([]byte(token))
	return hex.EncodeToString(sum[:])
}
func encodeContinuation(state calculationContinuation) (string, error) {
	nonce, err := randomCalculationID()
	if err != nil {
		return "", err
	}
	state.Nonce = nonce
	raw, err := json.Marshal(state)
	if err != nil {
		return "", err
	}
	return base64.RawURLEncoding.EncodeToString(raw), nil
}
func decodeContinuation(token string) (calculationContinuation, error) {
	var state calculationContinuation
	raw, err := base64.RawURLEncoding.DecodeString(token)
	if err != nil || len(raw) > 12288 || json.Unmarshal(raw, &state) != nil || state.ID == "" || len(state.Inputs) > 20 || len(state.Question) > 4000 {
		return state, knowledge.Fail("INVALID_REQUEST")
	}
	return state, nil
}
func sessionRecord(uid, token string, state calculationContinuation) CalculationSessionRecord {
	return CalculationSessionRecord{ID: state.ID, UID: uid, RuleID: state.RuleID, Version: state.Identity.Version,
		DefinitionSHA256: state.Identity.SHA256, TokenSHA256: tokenDigest(token), CreatedAt: state.CreatedAt, ExpiresAt: state.ExpiresAt}
}
