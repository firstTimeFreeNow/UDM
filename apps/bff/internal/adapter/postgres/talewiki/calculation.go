package postgres

import (
	"context"
	"errors"
	usecase "github.com/firstTimeFreeNow/UDM/apps/bff/internal/application/talewiki"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"time"
)

var _ usecase.CalculationStore = (*PGStore)(nil)

func (s *PGStore) CalculationDocument(ctx context.Context) ([]byte, error) {
	ctx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	var raw []byte
	err := s.reads.QueryRow(ctx, `SELECT document FROM talewiki_active.calc_definitions WHERE definition_key = 'default'`).Scan(&raw)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, nil
	}
	var pgerr *pgconn.PgError
	if errors.As(err, &pgerr) && pgerr.Code == "42P01" {
		return nil, nil
	} // Legacy active snapshot.
	if err != nil {
		return nil, databaseError(ctx, "CalculationDocument", err)
	}
	return raw, nil
}
