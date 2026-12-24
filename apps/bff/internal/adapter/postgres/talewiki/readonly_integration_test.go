package postgres

import (
	"context"
	"errors"
	"fmt"
	"os"
	"reflect"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgconn"
)

func TestReadOnlyEvaluationQueriesIntegration(t *testing.T) {
	url := os.Getenv("UDM_TALEWIKI_TEST_DATABASE_URL")
	if url == "" {
		t.Skip("UDM_TALEWIKI_TEST_DATABASE_URL not set; disposable database only")
	}
	ctx := context.Background()
	s, err := NewPGStore(ctx, url)
	if err != nil {
		t.Fatal(err)
	}
	defer s.Close()
	name := fmt.Sprintf("evaluation_readonly_%d", time.Now().UnixNano())
	if _, err = s.pool.Exec(ctx, "CREATE TABLE "+name+" (id integer)"); err != nil {
		t.Fatal(err)
	}
	defer s.pool.Exec(ctx, "DROP TABLE "+name)
	r := readOnlyQueries{s.pool}
	var mode string
	if err = r.QueryRow(ctx, "SHOW transaction_read_only").Scan(&mode); err != nil || mode != "on" {
		t.Fatal(mode, err)
	}
	var id int
	err = r.QueryRow(ctx, "INSERT INTO "+name+" VALUES (1) RETURNING id").Scan(&id)
	var pgerr *pgconn.PgError
	if !errors.As(err, &pgerr) || pgerr.Code != "25006" {
		t.Fatal("write was not rejected by PostgreSQL", err)
	}
	rows, err := r.Query(ctx, "SELECT 1")
	if err != nil {
		t.Fatal(err)
	}
	for rows.Next() {
		if err := rows.Scan(&id); err != nil {
			t.Fatal(err)
		}
	}
	rows.Close()
	if s.pool.Stat().AcquiredConns() != 0 {
		t.Fatal("read transaction leaked a connection")
	}
	if _, err := r.Query(ctx, "SELECT nonexistent_evaluation_column"); err == nil {
		t.Fatal("expected SQL error")
	}
	if err := r.QueryRow(ctx, "SELECT 2").Scan(&id); err != nil || id != 2 {
		t.Fatal("rollback did not recover from an error", err)
	}
	if err := s.pool.QueryRow(ctx, "SELECT count(*) FROM "+name).Scan(&id); err != nil || id != 0 {
		t.Fatal("unexpected write", id, err)
	}
}

func TestReadOnlyEvaluationMatchesRegularRetrievalIntegration(t *testing.T) {
	url := os.Getenv("UDM_TALEWIKI_TEST_DATABASE_URL")
	if url == "" {
		t.Skip("UDM_TALEWIKI_TEST_DATABASE_URL not set")
	}
	ctx := context.Background()
	normal, err := NewPGStore(ctx, url)
	if err != nil {
		t.Fatal(err)
	}
	defer normal.Close()
	reader, err := NewReadOnlyPGStore(ctx, url)
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()
	for _, q := range []string{"調合スキル", "素材の入手方法は？", "ダメージ計算式について", "missing_evaluation_object"} {
		t.Run(q, func(t *testing.T) {
			want, err := normal.Search(ctx, q, "", 8, false)
			if err != nil {
				t.Fatal(err)
			}
			got, err := reader.Search(ctx, q, "", 8, false)
			if err != nil || !reflect.DeepEqual(want, got) {
				t.Fatal("search result changed", err)
			}
			wantCandidates, wantVersion, err := normal.Candidates(ctx, q, nil, "", false, 12)
			if err != nil {
				t.Fatal(err)
			}
			gotCandidates, gotVersion, err := reader.Candidates(ctx, q, nil, "", false, 12)
			if err != nil || wantVersion != gotVersion || !reflect.DeepEqual(wantCandidates, gotCandidates) {
				t.Fatal("candidate result changed", err)
			}
			if len(got.Results) > 0 {
				e := got.Results[0]
				wantView, err := normal.View(ctx, e.Type, e.Slug)
				if err != nil {
					t.Fatal(err)
				}
				gotView, err := reader.View(ctx, e.Type, e.Slug)
				if err != nil || !reflect.DeepEqual(wantView, gotView) {
					t.Fatal("view result changed", err)
				}
			}
		})
	}
}
