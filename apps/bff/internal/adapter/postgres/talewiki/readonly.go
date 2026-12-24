package postgres

import (
	"context"
	"time"

	knowledge "github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain/talewiki"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

// ReadOnlyPGStore exposes knowledge reads only. Every statement runs inside an
// explicit READ ONLY transaction, including on PgBouncer transaction-mode URLs.
// Application counters, sessions and feedback are deliberately not exposed.
type ReadOnlyPGStore struct{ store *PGStore }

func NewReadOnlyPGStore(ctx context.Context, url string) (*ReadOnlyPGStore, error) {
	s, err := NewPGStore(ctx, url)
	if err != nil {
		return nil, err
	}
	s.reads = readOnlyQueries{s.pool}
	return &ReadOnlyPGStore{s}, nil
}
func (r *ReadOnlyPGStore) Close() { r.store.Close() }
func (r *ReadOnlyPGStore) Search(ctx context.Context, q, kind string, limit int, old bool) (*knowledge.SearchData, error) {
	return r.store.Search(ctx, q, kind, limit, old)
}
func (r *ReadOnlyPGStore) View(ctx context.Context, kind, slug string) (*knowledge.ViewData, error) {
	return r.store.View(ctx, kind, slug)
}
func (r *ReadOnlyPGStore) Candidates(ctx context.Context, q string, vector []float32, model string, old bool, limit int) ([]knowledge.Candidate, string, error) {
	return r.store.Candidates(ctx, q, vector, model, old, limit)
}
func (r *ReadOnlyPGStore) CalculationDocument(ctx context.Context) ([]byte, error) {
	return r.store.CalculationDocument(ctx)
}

type readOnlyQueries struct{ pool *pgxpool.Pool }

func rollbackRead(tx pgx.Tx) {
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
	defer cancel()
	_ = tx.Rollback(ctx)
}
func (r readOnlyQueries) Query(ctx context.Context, sql string, args ...any) (pgx.Rows, error) {
	tx, err := r.pool.BeginTx(ctx, pgx.TxOptions{AccessMode: pgx.ReadOnly})
	if err != nil {
		return nil, err
	}
	rows, err := tx.Query(ctx, sql, args...)
	if err != nil {
		rollbackRead(tx)
		return nil, err
	}
	return &readOnlyRows{Rows: rows, tx: tx}, nil
}
func (r readOnlyQueries) QueryRow(ctx context.Context, sql string, args ...any) pgx.Row {
	tx, err := r.pool.BeginTx(ctx, pgx.TxOptions{AccessMode: pgx.ReadOnly})
	if err != nil {
		return readOnlyRow{err: err}
	}
	return readOnlyRow{row: tx.QueryRow(ctx, sql, args...), tx: tx}
}

type readOnlyRows struct {
	pgx.Rows
	tx pgx.Tx
}

func (r *readOnlyRows) Close() {
	r.Rows.Close()
	if r.tx != nil {
		rollbackRead(r.tx)
		r.tx = nil
	}
}

type readOnlyRow struct {
	row pgx.Row
	tx  pgx.Tx
	err error
}

func (r readOnlyRow) Scan(values ...any) error {
	if r.err != nil {
		return r.err
	}
	defer rollbackRead(r.tx)
	return r.row.Scan(values...)
}
