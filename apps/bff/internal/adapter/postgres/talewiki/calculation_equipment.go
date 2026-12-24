package postgres

import (
	"context"
	"time"

	usecase "github.com/firstTimeFreeNow/UDM/apps/bff/internal/application/talewiki"
	knowledge "github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain/talewiki"
)

var _ usecase.CalculationEquipmentStore = (*PGStore)(nil)
var _ usecase.CalculationEquipmentStore = (*ReadOnlyPGStore)(nil)

// Match complete query terms against canonical names or registered aliases. Do
// not resolve an item by ranking, series name, level, or a fuzzy match. Return
// multiple matches intact so the application can refuse ambiguous targets.
func (s *PGStore) CalculationEquipment(ctx context.Context, question string) ([]usecase.CalculationEquipmentRecord, error) {
	ctx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	_, terms := knowledge.QueryTerms(question)
	rows, err := s.reads.Query(ctx, `SELECT e.stable_key, e.type, e.slug, e.name, e.attributes
 FROM talewiki_active.entities e
 WHERE e.type = 'item' AND e.visibility IN ('public','search_only')
 AND e.freshness NOT IN ('old','archive')
 AND ((char_length(e.normalized_name) >= 3 AND e.normalized_name = ANY($1))
 OR EXISTS (SELECT 1 FROM talewiki_active.entity_aliases a WHERE a.entity_id = e.id
 AND a.alias_type <> 'old_name' AND char_length(a.normalized_alias) >= 3
 AND a.normalized_alias = ANY($1)))
 ORDER BY e.stable_key LIMIT 2`, terms)
	if err != nil {
		return nil, databaseError(ctx, "CalculationEquipment", err)
	}
	defer rows.Close()
	var records []usecase.CalculationEquipmentRecord
	for rows.Next() {
		var record usecase.CalculationEquipmentRecord
		if err := rows.Scan(&record.Entity.ID, &record.Entity.Type, &record.Entity.Slug, &record.Entity.Title, &record.Attributes); err != nil {
			return nil, databaseError(ctx, "CalculationEquipment", err)
		}
		records = append(records, record)
	}
	if err := rows.Err(); err != nil {
		return nil, databaseError(ctx, "CalculationEquipment", err)
	}
	return records, nil
}

func (r *ReadOnlyPGStore) CalculationEquipment(ctx context.Context, question string) ([]usecase.CalculationEquipmentRecord, error) {
	return r.store.CalculationEquipment(ctx, question)
}
