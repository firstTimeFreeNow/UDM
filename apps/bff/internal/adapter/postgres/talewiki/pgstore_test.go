package postgres

import (
	"strings"
	"testing"
)

// The ranking weights are the fix for unrelated candidates outranking
// the entity a question is about, so pin the load-bearing ones here.
// Whether they produce the right order on the real dataset needs a
// database; see the opt-in evaluation in pgstore_integration_test.go.
func TestRankingSQLWeights(t *testing.T) {
	sql := rankingSQL(true, true)
	for _, want := range []string{
		// Partial-name matching uses the core term only and scales
		// with coverage.
		"e.normalized_name LIKE $2[1]",
		"58 + 22 * char_length($1[1])",
		// Chunk text scales with distinct matched terms.
		"count(DISTINCT t)",
		// Similarity and embedding are supporting signals, capped
		// below direct evidence, with noise thresholds.
		"'similar_name'",
		"similarity(e.normalized_name, $1[1]) > 0.4",
		"(emb.embedding <=> $8::public.vector) < 0.55",
		// Relation expansion only from strong seeds and capped far
		// below direct matches.
		"HAVING max(score) >= 70",
		"least(s.score * 0.32, 26)",
		// Multiple signal kinds accumulate a capped bonus.
		"least(10, 0.2 * (sum(score) - max(score)))",
		// Score floor and score returned to the caller.
		"WHERE score >= $7",
		"coalesce(r.score, 0)",
	} {
		if !strings.Contains(sql, want) {
			t.Errorf("rankingSQL missing %q", want)
		}
	}
	if strings.Contains(sql, "least(s.score * 0.55, 45)") {
		t.Error("old relation weight still present")
	}
}

func TestRankingSQLWithoutExtensions(t *testing.T) {
	sql := rankingSQL(false, false)
	if strings.Contains(sql, "similarity(") || strings.Contains(sql, "entity_embeddings") {
		t.Fatal("extension branches must be omitted in the fallback query")
	}
}
