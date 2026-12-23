package postgres

import (
	"context"
	"errors"
	"time"

	usecase "github.com/firstTimeFreeNow/UDM/apps/bff/internal/application/talewiki"
	knowledge "github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain/talewiki"
	"github.com/jackc/pgx/v5"
)

var _ usecase.CalculationSessionStore = (*PGStore)(nil)

func (s *PGStore) CreateCalculationSession(ctx context.Context, r usecase.CalculationSessionRecord) error {
	ctx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return databaseError(ctx, "CreateCalculationSession", err)
	}
	defer tx.Rollback(ctx)
	// Opportunistic cleanup uses the existing request path, with no new job.
	if _, err = tx.Exec(ctx, `DELETE FROM app.calculation_sessions WHERE expires_at <= now()`); err != nil {
		return databaseError(ctx, "CreateCalculationSession", err)
	}
	_, err = tx.Exec(ctx, `INSERT INTO app.calculation_sessions
	(session_id,firebase_uid,rule_id,definition_version,definition_sha256,token_sha256,created_at,expires_at)
	VALUES ($1,$2,$3,$4,$5,$6,$7,$8)`, r.ID, r.UID, r.RuleID, r.Version, r.DefinitionSHA256, r.TokenSHA256, r.CreatedAt, r.ExpiresAt)
	if err != nil {
		return databaseError(ctx, "CreateCalculationSession", err)
	}
	if err = tx.Commit(ctx); err != nil {
		return databaseError(ctx, "CreateCalculationSession", err)
	}
	return nil
}

func (s *PGStore) ClaimCalculationSession(ctx context.Context, next usecase.CalculationSessionRecord, previous string, max int) (string, error) {
	ctx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return "", databaseError(ctx, "ClaimCalculationSession", err)
	}
	defer tx.Rollback(ctx)
	_, enabled, err := loadAppConfig(ctx, tx, knowledge.Limits{})
	if err != nil {
		return "", err
	}
	if !enabled {
		return "", knowledge.Fail("QUESTION_DISABLED")
	}
	var count int
	var expired bool
	var status string
	err = tx.QueryRow(ctx, `SELECT c.continuation_count,c.expires_at <= now(),u.status
	FROM app.calculation_sessions c JOIN app.users u ON u.firebase_uid=c.firebase_uid
	WHERE c.session_id=$1 AND c.firebase_uid=$2 AND c.token_sha256=$3
	AND c.rule_id=$4 AND c.definition_version=$5 AND c.definition_sha256=$6
	FOR UPDATE OF c,u`, next.ID, next.UID, previous, next.RuleID, next.Version, next.DefinitionSHA256).Scan(&count, &expired, &status)
	if errors.Is(err, pgx.ErrNoRows) {
		return "invalid", nil
	}
	if err != nil {
		return "", databaseError(ctx, "ClaimCalculationSession", err)
	}
	if status != "active" {
		return "", knowledge.Fail("QUESTION_DISABLED")
	}
	outcome := "continued"
	if expired || count >= max {
		outcome = "restart"
		_, err = tx.Exec(ctx, `DELETE FROM app.calculation_sessions WHERE session_id=$1`, next.ID)
	} else {
		_, err = tx.Exec(ctx, `UPDATE app.calculation_sessions SET token_sha256=$2,continuation_count=continuation_count+1 WHERE session_id=$1`, next.ID, next.TokenSHA256)
	}
	if err != nil {
		return "", databaseError(ctx, "ClaimCalculationSession", err)
	}
	if err = tx.Commit(ctx); err != nil {
		return "", databaseError(ctx, "ClaimCalculationSession", err)
	}
	return outcome, nil
}

func (s *PGStore) ReplaceCalculationToken(ctx context.Context, next usecase.CalculationSessionRecord, previous string) error {
	ctx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	tag, err := s.pool.Exec(ctx, `UPDATE app.calculation_sessions SET token_sha256=$3
	WHERE session_id=$1 AND firebase_uid=$2 AND token_sha256=$4`, next.ID, next.UID, next.TokenSHA256, previous)
	if err != nil {
		return databaseError(ctx, "ReplaceCalculationToken", err)
	}
	if tag.RowsAffected() != 1 {
		return knowledge.Fail("INVALID_REQUEST")
	}
	return nil
}
func (s *PGStore) DeleteCalculationSession(ctx context.Context, uid, id string) error {
	ctx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	_, err := s.pool.Exec(ctx, `DELETE FROM app.calculation_sessions WHERE session_id=$1 AND firebase_uid=$2`, id, uid)
	if err != nil {
		return databaseError(ctx, "DeleteCalculationSession", err)
	}
	return nil
}
