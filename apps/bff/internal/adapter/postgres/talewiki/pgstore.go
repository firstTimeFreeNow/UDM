package postgres

import (
	"context"
	"encoding/json"
	"errors"
	"github.com/firstTimeFreeNow/UDM/apps/bff/internal/observability"
	"github.com/jackc/pgx/v5/pgconn"
	"math"
	"net"
	"sort"
	"strconv"
	"strings"
	"time"

	usecase "github.com/firstTimeFreeNow/UDM/apps/bff/internal/application/talewiki"
	knowledge "github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain/talewiki"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

type queryReader interface {
	Query(context.Context, string, ...any) (pgx.Rows, error)
	QueryRow(context.Context, string, ...any) pgx.Row
}

// PGStore reads knowledge from talewiki_active and maintains per-user
// state in app. The connection is expected to be a pooled reader URL
// (e.g. Neon pooled endpoint) whose role can read talewiki_active and
// update app tables only.
type PGStore struct {
	pool  *pgxpool.Pool
	reads queryReader
}

func NewPGStore(ctx context.Context, databaseURL string) (*PGStore, error) {
	cfg, err := pgxpool.ParseConfig(databaseURL)
	if err != nil {
		return nil, databaseError(ctx, "NewPGStore", err)
	}
	cfg.MaxConns = 4
	cfg.MinConns = 0
	cfg.MaxConnLifetime = 30 * time.Minute
	cfg.MaxConnIdleTime = 5 * time.Minute
	// No startup RuntimeParams: the URL is expected to be a pooled
	// (PgBouncer transaction-mode) endpoint. Per-query context timeouts
	// bound every statement instead.
	pool, err := pgxpool.NewWithConfig(ctx, cfg)
	if err != nil {
		return nil, databaseError(ctx, "NewPGStore", err)
	}
	return &PGStore{pool: pool, reads: pool}, nil
}

func (s *PGStore) Close() { s.pool.Close() }

// loadVocabulary reads the whole search-vocabulary table (tens of
// rows) for query-term expansion. Any failure degrades to no
// expansion instead of failing the search: a dataset ingested before
// search_vocabulary existed has no such table, and the BFF may deploy
// before the next ingest. A real database failure still surfaces from
// the ranking query itself.
func (s *PGStore) loadVocabulary(ctx context.Context) []knowledge.VocabularyEntry {
	// This lookup shares the caller's budget (Candidates' 10s), so a
	// slow or hanging vocabulary query can consume it before ranked
	// starts. Record the stage into any diagnostics collector (never
	// the log: a missing table is an expected degradation) so that
	// time is attributable instead of surfacing as a ranked timeout.
	started := time.Now()
	rows, err := s.reads.Query(ctx,
		`SELECT normalized_term, expansion FROM talewiki_active.search_vocabulary`)
	if err != nil {
		recordDegraded(ctx, "loadVocabulary", err, started, 0, "")
		return nil
	}
	defer rows.Close()
	var out []knowledge.VocabularyEntry
	for rows.Next() {
		var entry knowledge.VocabularyEntry
		if err := rows.Scan(&entry.Term, &entry.Expansion); err != nil {
			recordDegraded(ctx, "loadVocabulary", err, started, 0, "")
			return nil
		}
		out = append(out, entry)
	}
	if err := rows.Err(); err != nil {
		recordDegraded(ctx, "loadVocabulary", err, started, 0, "")
		return nil
	}
	recordStageOK(ctx, "loadVocabulary", started, 0, "")
	return out
}

// queryTerms is the store-side entry to the domain term extraction
// with search-vocabulary expansion: the first term is the core
// mention, the rest are supporting terms.
func (s *PGStore) queryTerms(ctx context.Context, raw string) (full string, terms []string) {
	return knowledge.ExpandQueryTerms(raw, s.loadVocabulary(ctx))
}

func likePatterns(terms []string) []string {
	out := make([]string, len(terms))
	for i, t := range terms {
		r := strings.NewReplacer(`\`, `\\`, `%`, `\%`, `_`, `\_`)
		out[i] = "%" + r.Replace(t) + "%"
	}
	return out
}

const visibleEntity = `e.visibility IN ('public','search_only')
	AND ($5 OR (e.freshness NOT IN ('old','archive') AND e.reach <> 'archive'))`

// imagePathSQL reads attributes.image for the given entity alias.
// Generation may store either the distribution path itself or an
// object carrying it as "path" (the registry record); both resolve
// to the path string, anything else to ''. The value is still passed
// through knowledge.SanitizeImagePath before it reaches clients.
func imagePathSQL(alias string) string {
	return `CASE jsonb_typeof(` + alias + `.attributes->'image')
		WHEN 'string' THEN ` + alias + `.attributes->>'image'
		WHEN 'object' THEN coalesce(` + alias + `.attributes->'image'->>'path', '')
		ELSE '' END`
}

// rankingSQL is the single-CTE ranking query shared by search and ask
// candidate selection. $1 terms (first term is the core mention), $2
// LIKE patterns aligned with $1, $3 type filter (” = any), $4 limit,
// $5 includeOld, $6 full normalized text, $7 minimum score, $8
// embedding literal or NULL, $9 embedding model.
//
// Weights, highest first: exact name/alias mention, entity name
// mentioned inside a longer question (scaled by how much of the
// question the name covers), partial name/alias of the core term
// (scaled by coverage so shorter, more central names win), chunk-text
// matches (scaled by how many distinct terms the entity's text
// covers), name similarity, embedding similarity, and finally
// relation expansion from strong seeds only. Relation scores are
// capped well below direct evidence so neighbours of a match cannot
// outrank entities that match the question themselves. An entity
// matching several signal kinds accumulates a capped bonus over its
// best single signal instead of taking the maximum only.
func rankingSQL(trigram, embedding bool) string {
	branches := []string{
		`SELECT e.id, 100::float8, 'exact_name' FROM talewiki_active.entities e
		 WHERE ` + visibleEntity + ` AND e.normalized_name = ANY($1)`,
		`SELECT e.id, 64 + 32 * char_length(e.normalized_name)::float8
		   / greatest(char_length($6), char_length(e.normalized_name)), 'exact_name'
		 FROM talewiki_active.entities e
		 WHERE ` + visibleEntity + ` AND char_length(e.normalized_name) >= 3
		   AND $6 LIKE '%' || e.normalized_name || '%'`,
		`SELECT e.id, 95::float8, 'alias' FROM talewiki_active.entities e
		 JOIN talewiki_active.entity_aliases a ON a.entity_id = e.id
		 WHERE ` + visibleEntity + ` AND a.normalized_alias = ANY($1)
		   AND ($5 OR a.alias_type <> 'old_name')`,
		`SELECT e.id, 60 + 30 * char_length(a.normalized_alias)::float8
		   / greatest(char_length($6), char_length(a.normalized_alias)), 'alias'
		 FROM talewiki_active.entities e
		 JOIN talewiki_active.entity_aliases a ON a.entity_id = e.id
		 WHERE ` + visibleEntity + ` AND char_length(a.normalized_alias) >= 3
		   AND $6 LIKE '%' || a.normalized_alias || '%'
		   AND ($5 OR a.alias_type <> 'old_name')`,
		`SELECT e.id, 58 + 22 * char_length(($1::text[])[1])::float8
		   / greatest(char_length(e.normalized_name), 1), 'partial_name'
		 FROM talewiki_active.entities e
		 WHERE ` + visibleEntity + ` AND e.normalized_name LIKE ($2::text[])[1]`,
		`SELECT e.id, 54 + 20 * char_length(($1::text[])[1])::float8
		   / greatest(char_length(a.normalized_alias), 1), 'alias'
		 FROM talewiki_active.entities e
		 JOIN talewiki_active.entity_aliases a ON a.entity_id = e.id
		 WHERE ` + visibleEntity + ` AND a.normalized_alias LIKE ($2::text[])[1]
		   AND ($5 OR a.alias_type <> 'old_name')`,
		`SELECT e.id, (36 + least(18, 5 * (count(DISTINCT t) - 1))
		   + CASE WHEN bool_or(c.kind = 'summary') THEN 4 ELSE 0 END)::float8, 'full_text'
		 FROM talewiki_active.chunks c
		 JOIN talewiki_active.entities e ON e.id = c.entity_id, unnest($1) AS t
		 WHERE ` + visibleEntity + ` AND c.search_text LIKE '%' || t || '%'
		   AND ($5 OR (c.freshness NOT IN ('old','archive') AND c.kind <> 'history'))
		 GROUP BY e.id`,
	}
	if trigram {
		branches = append(branches,
			`SELECT e.id, 28 + 32 * similarity(e.normalized_name, ($1::text[])[1]), 'similar_name'
			 FROM talewiki_active.entities e
			 WHERE `+visibleEntity+` AND similarity(e.normalized_name, ($1::text[])[1]) > 0.4`,
			`SELECT e.id, 26 + 30 * similarity(a.normalized_alias, ($1::text[])[1]), 'similar_name'
			 FROM talewiki_active.entities e
			 JOIN talewiki_active.entity_aliases a ON a.entity_id = e.id
			 WHERE `+visibleEntity+` AND similarity(a.normalized_alias, ($1::text[])[1]) > 0.4
			   AND ($5 OR a.alias_type <> 'old_name')`,
		)
	}
	if embedding {
		branches = append(branches,
			`SELECT e.id, 62 * (1 - (emb.embedding <=> $8::public.vector)), 'embedding'
			 FROM talewiki_active.entity_embeddings emb
			 JOIN talewiki_active.entities e ON e.id = emb.entity_id
			 WHERE `+visibleEntity+` AND emb.model = $9 AND emb.dimensions = 768
			   AND (emb.embedding <=> $8::public.vector) < 0.55`,
		)
	}
	return `
WITH matched(id, score, matched_by) AS (
` + strings.Join(branches, "\nUNION ALL\n") + `
), seeds AS (
	SELECT id, max(score) AS score FROM matched GROUP BY id HAVING max(score) >= 70
), expanded AS (
	SELECT * FROM matched
	UNION ALL
	SELECT other.id, least(s.score * 0.32, 26), 'relation'
	FROM seeds s
	JOIN talewiki_active.relations r
	  ON r.from_entity_id = s.id OR r.to_entity_id = s.id
	JOIN talewiki_active.entities other
	  ON other.id = CASE WHEN r.from_entity_id = s.id THEN r.to_entity_id ELSE r.from_entity_id END
	WHERE other.visibility IN ('public','search_only')
	  AND ($5 OR (other.freshness NOT IN ('old','archive') AND other.reach <> 'archive'
	              AND r.freshness NOT IN ('old','archive')))
), kind_agg AS (
	SELECT id, matched_by, max(score) AS score
	FROM expanded GROUP BY id, matched_by
), agg AS (
	SELECT id,
	       max(score) + least(10, 0.2 * (sum(score) - max(score))) AS base,
	       array_agg(matched_by ORDER BY score DESC) AS matched_by
	FROM kind_agg GROUP BY id
), ranked AS (
	SELECT e.id, e.stable_key, e.type, e.slug, e.name, coalesce(e.summary,'') AS summary,
	       e.freshness, e.reach, a.matched_by,
	       a.base
	         + CASE e.freshness WHEN 'current' THEN 5 WHEN 'near_current' THEN 2 ELSE 0 END
	         + CASE e.reach WHEN 'mainstream' THEN 3 WHEN 'top' THEN 2 ELSE 0 END AS score,
	       coalesce((SELECT array_agg(category_path ORDER BY sort_order, category_path)
	                 FROM talewiki_active.entity_categories WHERE entity_id = e.id), '{}') AS categories,
	       coalesce(e.attributes->'simulator_guidance', '[]'::jsonb) AS simulator_guidance,
	       `+imagePathSQL("e")+` AS image
	FROM agg a JOIN talewiki_active.entities e ON e.id = a.id
	WHERE $3 = '' OR e.type = $3
), category_counts AS (
	SELECT coalesce(json_agg(json_build_object('path', path, 'count', n) ORDER BY n DESC, path), '[]'::json) AS doc
	FROM (
		SELECT ec.category_path AS path, count(DISTINCT ec.entity_id) AS n
		FROM ranked r
		JOIN talewiki_active.entity_categories ec ON ec.entity_id = r.id
		WHERE r.score >= $7
		GROUP BY ec.category_path ORDER BY n DESC, ec.category_path LIMIT 20
	) c
)
SELECT coalesce((SELECT version FROM talewiki_active.dataset_meta LIMIT 1), ''),
       (SELECT doc FROM category_counts),
       coalesce(r.id, 0), coalesce(r.stable_key,''), coalesce(r.type,''), coalesce(r.slug,''),
       coalesce(r.name,''), coalesce(r.summary,''), coalesce(r.freshness,''), coalesce(r.reach,''),
       coalesce(r.matched_by, '{}'), coalesce(r.categories, '{}'), coalesce(r.score, 0),
       coalesce(r.simulator_guidance, '[]'::jsonb), coalesce(r.image, '')
FROM (SELECT 1) AS one
LEFT JOIN (SELECT * FROM ranked WHERE score >= $7 ORDER BY score DESC, name LIMIT $4) r ON true
ORDER BY r.score DESC NULLS LAST, r.name`
}

type rankedRow struct {
	version    string
	categories []knowledge.CategoryCount
	result     knowledge.SearchResult
	numericID  int64
	score      float64
}

var matchedPriority = map[string]int{
	"exact_name": 0, "alias": 1, "partial_name": 2,
	"full_text": 3, "similar_name": 4, "embedding": 5, "relation": 6,
}

// ranked also returns the expanded terms so Candidates can reuse them
// for chunk matching instead of re-extracting unexpanded terms.
func (s *PGStore) ranked(ctx context.Context, raw, typeFilter string, limit int, includeOld bool, minScore float64, embedding []float32, embeddingModel string) ([]rankedRow, string, []knowledge.CategoryCount, []string, error) {
	full, terms := s.queryTerms(ctx, raw)
	var embArg any
	if len(embedding) == 768 {
		embArg = vectorLiteral(embedding)
	}
	args := []any{terms, likePatterns(terms), typeFilter, limit, includeOld, full, minScore, embArg, embeddingModel}
	// Full query first; if pg_trgm/pgvector are unavailable the retry
	// without those branches still serves keyword/relation results.
	attempts := [][2]bool{{true, embArg != nil}, {false, false}}
	var lastErr error
	var lastAttempt int
	var lastVariant string
	var lastStarted time.Time
	var acquireBefore *pgxpool.Stat
	if observability.HasDiagnostics(ctx) && s.pool != nil {
		acquireBefore = s.pool.Stat()
	}
	for i, a := range attempts {
		variant := observability.VariantFull
		if i > 0 {
			variant = observability.VariantKeywordFallback
		}
		queryArgs := args[:7]
		if a[1] {
			queryArgs = args
		}
		started := time.Now()
		rows, err := s.reads.Query(ctx, rankingSQL(a[0], a[1]), queryArgs...)
		if err == nil {
			out, version, cats, scanErr := scanRanked(rows)
			if scanErr == nil {
				recordStageOK(ctx, "ranked", started, i+1, variant)
				return out, version, cats, terms, nil
			}
			err = scanErr
		}
		lastErr, lastAttempt, lastVariant, lastStarted = err, i+1, variant, started
		if ctx.Err() != nil {
			break
		}
		if i+1 < len(attempts) {
			// The fallback may still succeed; keep the first
			// attempt's failure and elapsed time as a degraded
			// collector entry so a recovered (or budget-eating)
			// first attempt is not invisible. Not logged.
			recordDegraded(ctx, "ranked", err, started, i+1, variant)
		}
	}
	return nil, "", nil, terms, databaseErrorDetail(ctx, "ranked", lastErr, lastStarted, lastAttempt, lastVariant, s.poolAcquireDeltaMS(acquireBefore))
}

func scanRanked(rows pgx.Rows) ([]rankedRow, string, []knowledge.CategoryCount, error) {
	defer rows.Close()
	var out []rankedRow
	version := ""
	cats := []knowledge.CategoryCount{}
	for rows.Next() {
		var r rankedRow
		var catsJSON, guidanceJSON []byte
		if err := rows.Scan(&r.version, &catsJSON, &r.numericID, &r.result.ID, &r.result.Type,
			&r.result.Slug, &r.result.Title, &r.result.Summary, &r.result.Freshness,
			&r.result.Reach, &r.result.MatchedBy, &r.result.Categories, &r.score, &guidanceJSON,
			&r.result.Image); err != nil {
			return nil, "", nil, err
		}
		version = r.version
		if len(catsJSON) > 0 {
			_ = json.Unmarshal(catsJSON, &cats)
		}
		if r.result.ID == "" {
			continue
		}
		if len(guidanceJSON) > 0 {
			_ = json.Unmarshal(guidanceJSON, &r.result.SimulatorGuidance)
		}
		if r.result.Categories == nil {
			r.result.Categories = []string{}
		}
		r.result.Image = knowledge.SanitizeImagePath(r.result.Image)
		sort.SliceStable(r.result.MatchedBy, func(i, j int) bool {
			return matchedPriority[r.result.MatchedBy[i]] < matchedPriority[r.result.MatchedBy[j]]
		})
		out = append(out, r)
	}
	return out, version, cats, rows.Err()
}

func vectorLiteral(v []float32) string {
	var b strings.Builder
	b.WriteByte('[')
	for i, x := range v {
		if i > 0 {
			b.WriteByte(',')
		}
		if math.IsNaN(float64(x)) || math.IsInf(float64(x), 0) {
			x = 0
		}
		b.WriteString(strconv.FormatFloat(float64(x), 'g', -1, 32))
	}
	b.WriteByte(']')
	return b.String()
}

func (s *PGStore) Search(ctx context.Context, rawQuery, typeFilter string, limit int, includeOld bool) (*knowledge.SearchData, error) {
	ctx, cancel := context.WithTimeout(ctx, 8*time.Second)
	defer cancel()
	rows, version, cats, _, err := s.ranked(ctx, rawQuery, typeFilter, limit, includeOld, 36, nil, "")
	if err != nil {
		return nil, err
	}
	data := &knowledge.SearchData{DatasetVersion: version, Query: rawQuery, Results: []knowledge.SearchResult{}, Categories: cats}
	for _, r := range rows {
		data.Results = append(data.Results, r.result)
	}
	return data, nil
}

func (s *PGStore) View(ctx context.Context, entityType, slug string) (*knowledge.ViewData, error) {
	ctx, cancel := context.WithTimeout(ctx, 8*time.Second)
	defer cancel()
	started := time.Now()
	q := `
SELECT coalesce((SELECT version FROM talewiki_active.dataset_meta LIMIT 1), ''),
       e.stable_key, e.type, e.slug, e.name, coalesce(e.summary,''), e.freshness, e.reach,
       coalesce(e.description,''),
       coalesce((SELECT array_agg(category_path ORDER BY sort_order, category_path)
                 FROM talewiki_active.entity_categories WHERE entity_id = e.id), '{}'),
       vp.document,
       coalesce(e.attributes->'simulator_guidance', '[]'::jsonb),
       ` + imagePathSQL("e") + `,
       coalesce((SELECT json_agg(rel ORDER BY rel->>'title') FROM (
           SELECT jsonb_build_object(
               'id', other.stable_key, 'type', other.type, 'slug', other.slug,
               'title', other.name, 'summary', coalesce(other.summary,''),
               'freshness', other.freshness, 'reach', other.reach,
               'categories', coalesce((SELECT json_agg(category_path ORDER BY sort_order, category_path)
                   FROM talewiki_active.entity_categories WHERE entity_id = other.id), '[]'::json),
               'image', ` + imagePathSQL("other") + `
           ) AS rel
           FROM talewiki_active.relations r
           JOIN talewiki_active.entities other
             ON other.id = CASE WHEN r.from_entity_id = e.id THEN r.to_entity_id ELSE r.from_entity_id END
           WHERE (r.from_entity_id = e.id OR r.to_entity_id = e.id)
             AND r.freshness NOT IN ('old','archive')
             AND other.visibility IN ('public','search_only')
             AND other.freshness NOT IN ('old','archive')
           LIMIT 50
       ) rels), '[]'::json),
       coalesce((SELECT json_agg(src ORDER BY src->>'title') FROM (
           SELECT DISTINCT jsonb_build_object(
               'id', s.source_key, 'sourceType', s.source_type,
               'title', s.title, 'url', s.url) AS src
           FROM talewiki_active.sources s
           WHERE s.id = e.primary_source_id
              OR s.id IN (SELECT source_id FROM talewiki_active.chunks WHERE entity_id = e.id)
              OR s.id IN (SELECT source_id FROM talewiki_active.relations
                          WHERE from_entity_id = e.id OR to_entity_id = e.id)
           LIMIT 50
       ) srcs), '[]'::json)
FROM talewiki_active.entities e
LEFT JOIN talewiki_active.view_projections vp ON vp.entity_id = e.id
WHERE e.type = $1 AND e.slug = $2 AND e.visibility IN ('public','search_only')`
	var v knowledge.ViewData
	var description string
	var document []byte
	var relatedJSON, sourcesJSON, guidanceJSON []byte
	err := s.reads.QueryRow(ctx, q, entityType, slug).Scan(
		&v.DatasetVersion, &v.Entity.ID, &v.Entity.Type, &v.Entity.Slug, &v.Entity.Title,
		&v.Entity.Summary, &v.Entity.Freshness, &v.Entity.Reach, &description,
		&v.Entity.Categories, &document, &guidanceJSON, &v.Entity.Image, &relatedJSON, &sourcesJSON)
	if err == pgx.ErrNoRows {
		return nil, nil
	}
	if err != nil {
		return nil, databaseErrorDetail(ctx, "View", err, started, 0, "", nil)
	}
	if v.Entity.Categories == nil {
		v.Entity.Categories = []string{}
	}
	v.Related = []knowledge.EntityRef{}
	v.Sources = []knowledge.Source{}
	_ = json.Unmarshal(relatedJSON, &v.Related)
	_ = json.Unmarshal(sourcesJSON, &v.Sources)
	v.SimulatorGuidance = []knowledge.SimulatorGuidance{}
	_ = json.Unmarshal(guidanceJSON, &v.SimulatorGuidance)
	v.Entity.Image = knowledge.SanitizeImagePath(v.Entity.Image)
	for i := range v.Related {
		if v.Related[i].Categories == nil {
			v.Related[i].Categories = []string{}
		}
		v.Related[i].Image = knowledge.SanitizeImagePath(v.Related[i].Image)
	}
	if len(document) > 0 && string(document) != "null" {
		v.Document = document
		// Body entity_ref ids that neither the entity itself nor the
		// related list resolves still need a title and icon; fetch
		// just those. A failure here only loses icons, so degrade to
		// no references instead of failing the view.
		known := map[string]bool{v.Entity.ID: true}
		for _, rel := range v.Related {
			known[rel.ID] = true
		}
		var missing []string
		for _, id := range knowledge.DocumentEntityIDs(document) {
			if !known[id] {
				missing = append(missing, id)
			}
		}
		if len(missing) > 0 {
			if refs, err := s.entityRefsByKey(ctx, missing); err == nil {
				v.References = refs
			} else {
				recordDegraded(ctx, "ViewReferences", err, started, 0, "")
			}
		}
	} else {
		sections := []any{}
		if strings.TrimSpace(description) != "" {
			sections = append(sections, map[string]any{
				"heading": "概要",
				"blocks":  []any{map[string]any{"type": "paragraph", "text": description}},
			})
		}
		v.Document, _ = json.Marshal(map[string]any{"schemaVersion": 1, "sections": sections})
	}
	return &v, nil
}

// entityRefsByKey resolves document entity_ref stable keys to refs
// (title, icon) for the view's References. Visibility matches the
// related list; freshness does not filter, because the document
// itself already decided to reference the entity.
func (s *PGStore) entityRefsByKey(ctx context.Context, keys []string) ([]knowledge.EntityRef, error) {
	q := `
SELECT e.stable_key, e.type, e.slug, e.name, coalesce(e.summary,''),
       e.freshness, e.reach,
       coalesce((SELECT array_agg(category_path ORDER BY sort_order, category_path)
                 FROM talewiki_active.entity_categories WHERE entity_id = e.id), '{}'),
       ` + imagePathSQL("e") + `
FROM talewiki_active.entities e
WHERE e.stable_key = ANY($1) AND e.visibility IN ('public','search_only')`
	rows, err := s.reads.Query(ctx, q, keys)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var refs []knowledge.EntityRef
	for rows.Next() {
		var ref knowledge.EntityRef
		if err := rows.Scan(&ref.ID, &ref.Type, &ref.Slug, &ref.Title, &ref.Summary,
			&ref.Freshness, &ref.Reach, &ref.Categories, &ref.Image); err != nil {
			return nil, err
		}
		if ref.Categories == nil {
			ref.Categories = []string{}
		}
		ref.Image = knowledge.SanitizeImagePath(ref.Image)
		refs = append(refs, ref)
	}
	return refs, rows.Err()
}

func (s *PGStore) Candidates(ctx context.Context, rawQuestion string, embedding []float32, embeddingModel string, includeOld bool, limit int) ([]knowledge.Candidate, string, error) {
	ctx, cancel := context.WithTimeout(ctx, 10*time.Second)
	defer cancel()
	rows, version, _, terms, err := s.ranked(ctx, rawQuestion, "", limit, includeOld, 30, embedding, embeddingModel)
	if err != nil {
		return nil, "", err
	}
	candidates := make([]knowledge.Candidate, 0, len(rows))
	ids := make([]int64, 0, len(rows))
	byID := map[int64]*knowledge.Candidate{}
	for _, r := range rows {
		candidates = append(candidates, knowledge.Candidate{EntityRef: r.result.EntityRef, NumericID: r.numericID, Score: r.score, MatchedBy: r.result.MatchedBy})
		ids = append(ids, r.numericID)
	}
	for i := range candidates {
		byID[candidates[i].NumericID] = &candidates[i]
	}
	if len(ids) == 0 {
		return candidates, version, nil
	}
	if err := s.loadChunks(ctx, ids, includeOld, likePatterns(terms), byID); err != nil {
		return nil, "", err
	}
	if err := s.loadRelations(ctx, ids, includeOld, byID); err != nil {
		return nil, "", err
	}
	if err := s.loadSources(ctx, ids, byID); err != nil {
		return nil, "", err
	}
	return candidates, version, nil
}

func (s *PGStore) loadChunks(ctx context.Context, ids []int64, includeOld bool, patterns []string, byID map[int64]*knowledge.Candidate) error {
	started := time.Now()
	const q = `
SELECT entity_id, coalesce(section_path,''), kind, coalesce(title,''), body, freshness, reach
FROM (
	SELECT c.*, row_number() OVER (
		PARTITION BY c.entity_id
		ORDER BY (c.search_text LIKE ANY($3)) DESC,
		         CASE WHEN c.kind = 'summary' THEN 0 ELSE 1 END,
		         c.sort_order, c.id) AS rn
	FROM talewiki_active.chunks c
	WHERE c.entity_id = ANY($1)
	  AND ($2 OR (c.freshness NOT IN ('old','archive') AND c.kind <> 'history'))
) ranked WHERE rn <= 8 ORDER BY entity_id, rn`
	rows, err := s.reads.Query(ctx, q, ids, includeOld, patterns)
	if err != nil {
		return databaseErrorDetail(ctx, "loadChunks", err, started, 0, "", nil)
	}
	defer rows.Close()
	for rows.Next() {
		var id int64
		var c knowledge.Chunk
		if err := rows.Scan(&id, &c.SectionPath, &c.Kind, &c.Title, &c.Body, &c.Freshness, &c.Reach); err != nil {
			return databaseErrorDetail(ctx, "loadChunks", err, started, 0, "", nil)
		}
		if cand := byID[id]; cand != nil {
			cand.Chunks = append(cand.Chunks, c)
		}
	}
	if err := rows.Err(); err != nil {
		return databaseErrorDetail(ctx, "loadChunks", err, started, 0, "", nil)
	}
	recordStageOK(ctx, "loadChunks", started, 0, "")
	return nil
}

func (s *PGStore) loadRelations(ctx context.Context, ids []int64, includeOld bool, byID map[int64]*knowledge.Candidate) error {
	started := time.Now()
	const q = `
SELECT entity_id, kind, direction, other_key, other_type, other_slug, other_name,
       coalesce(quantity_text,''), conditions, freshness
FROM (
	SELECT base_id AS entity_id, kind, direction, other_key, other_type, other_slug,
	       other_name, quantity_text, conditions, freshness,
	       row_number() OVER (PARTITION BY base_id ORDER BY kind, other_name) AS rn
	FROM (
		SELECT r.from_entity_id AS base_id, r.kind, 'out' AS direction,
		       o.stable_key AS other_key, o.type AS other_type, o.slug AS other_slug,
		       o.name AS other_name, r.quantity_text, r.conditions, r.freshness
		FROM talewiki_active.relations r
		JOIN talewiki_active.entities o ON o.id = r.to_entity_id
		WHERE r.from_entity_id = ANY($1)
		  AND o.visibility IN ('public','search_only')
		  AND ($2 OR (r.freshness NOT IN ('old','archive') AND o.freshness NOT IN ('old','archive')))
		UNION ALL
		SELECT r.to_entity_id, r.kind, 'in',
		       o.stable_key, o.type, o.slug, o.name, r.quantity_text, r.conditions, r.freshness
		FROM talewiki_active.relations r
		JOIN talewiki_active.entities o ON o.id = r.from_entity_id
		WHERE r.to_entity_id = ANY($1)
		  AND o.visibility IN ('public','search_only')
		  AND ($2 OR (r.freshness NOT IN ('old','archive') AND o.freshness NOT IN ('old','archive')))
	) relation_rows
) ranked WHERE rn <= 20 ORDER BY entity_id, rn`
	rows, err := s.reads.Query(ctx, q, ids, includeOld)
	if err != nil {
		return databaseErrorDetail(ctx, "loadRelations", err, started, 0, "", nil)
	}
	defer rows.Close()
	for rows.Next() {
		var id int64
		var rel knowledge.Relation
		var conditions []byte
		if err := rows.Scan(&id, &rel.Kind, &rel.Direction, &rel.OtherID, &rel.OtherType,
			&rel.OtherSlug, &rel.OtherTitle, &rel.QuantityText, &conditions, &rel.Freshness); err != nil {
			return databaseErrorDetail(ctx, "loadRelations", err, started, 0, "", nil)
		}
		if len(conditions) > 0 && string(conditions) != "null" && string(conditions) != "{}" {
			rel.Conditions = conditions
		}
		if cand := byID[id]; cand != nil {
			cand.Relations = append(cand.Relations, rel)
		}
	}
	if err := rows.Err(); err != nil {
		return databaseErrorDetail(ctx, "loadRelations", err, started, 0, "", nil)
	}
	recordStageOK(ctx, "loadRelations", started, 0, "")
	return nil
}

func (s *PGStore) loadSources(ctx context.Context, ids []int64, byID map[int64]*knowledge.Candidate) error {
	started := time.Now()
	const q = `
SELECT entity_id, source_key, source_type, title, url FROM (
	SELECT e.id AS entity_id, s.source_key, s.source_type, s.title, s.url
	FROM talewiki_active.entities e
	JOIN talewiki_active.sources s ON s.id = e.primary_source_id
	WHERE e.id = ANY($1)
	UNION
	SELECT c.entity_id, s.source_key, s.source_type, s.title, s.url
	FROM talewiki_active.chunks c
	JOIN talewiki_active.sources s ON s.id = c.source_id
	WHERE c.entity_id = ANY($1)
	UNION
	SELECT r.from_entity_id, s.source_key, s.source_type, s.title, s.url
	FROM talewiki_active.relations r
	JOIN talewiki_active.sources s ON s.id = r.source_id
	WHERE r.from_entity_id = ANY($1)
	UNION
	SELECT r.to_entity_id, s.source_key, s.source_type, s.title, s.url
	FROM talewiki_active.relations r
	JOIN talewiki_active.sources s ON s.id = r.source_id
	WHERE r.to_entity_id = ANY($1)
) all_sources ORDER BY entity_id, title`
	rows, err := s.reads.Query(ctx, q, ids)
	if err != nil {
		return databaseErrorDetail(ctx, "loadSources", err, started, 0, "", nil)
	}
	defer rows.Close()
	for rows.Next() {
		var id int64
		var src knowledge.Source
		if err := rows.Scan(&id, &src.ID, &src.SourceType, &src.Title, &src.URL); err != nil {
			return databaseErrorDetail(ctx, "loadSources", err, started, 0, "", nil)
		}
		if cand := byID[id]; cand != nil && len(cand.Sources) < 10 {
			cand.Sources = append(cand.Sources, src)
		}
	}
	if err := rows.Err(); err != nil {
		return databaseErrorDetail(ctx, "loadSources", err, started, 0, "", nil)
	}
	recordStageOK(ctx, "loadSources", started, 0, "")
	return nil
}

const todayTokyo = `(now() AT TIME ZONE 'Asia/Tokyo')::date`

type querier interface {
	Query(ctx context.Context, sql string, args ...any) (pgx.Rows, error)
}

// loadAppConfig applies app.app_config runtime switches over the
// environment defaults. Unknown or malformed values are ignored so a bad
// config row cannot widen limits beyond validation bounds.
func loadAppConfig(ctx context.Context, q querier, limits knowledge.Limits) (knowledge.Limits, bool, error) {
	rows, err := q.Query(ctx, `SELECT key, value FROM app.app_config
		WHERE key IN ('ask_enabled', 'global_daily_limit', 'daily_limits')`)
	if err != nil {
		return limits, false, databaseError(ctx, "loadAppConfig", err)
	}
	defer rows.Close()
	askEnabled := true
	for rows.Next() {
		var key string
		var value []byte
		if err := rows.Scan(&key, &value); err != nil {
			return limits, false, databaseError(ctx, "loadAppConfig", err)
		}
		switch key {
		case "ask_enabled":
			var flag bool
			if json.Unmarshal(value, &flag) == nil {
				askEnabled = flag
			}
		case "global_daily_limit":
			var n int
			if json.Unmarshal(value, &n) == nil && n >= 1 && n <= 100000 {
				limits.GlobalDaily = n
			}
		case "daily_limits":
			var daily struct {
				User    *int `json:"user"`
				Trusted *int `json:"trusted"`
				Admin   *int `json:"admin"`
			}
			if json.Unmarshal(value, &daily) == nil {
				if daily.User != nil && *daily.User >= 1 && *daily.User <= 100000 {
					limits.UserDaily = *daily.User
				}
				if daily.Trusted != nil && *daily.Trusted >= 1 && *daily.Trusted <= 100000 {
					limits.TrustedDaily = *daily.Trusted
				}
				if daily.Admin != nil && *daily.Admin >= 0 && *daily.Admin <= 100000 {
					limits.AdminDaily = *daily.Admin
				}
			}
		}
	}
	if err := rows.Err(); err != nil {
		return limits, false, databaseError(ctx, "loadAppConfig", err)
	}
	return limits, askEnabled, nil
}

func usageFrom(role string, date time.Time, askCount, userLimit, globalCount, globalLimit int) *knowledge.Usage {
	// userLimit 0 means unlimited (the admin default): report limit 0 and
	// remaining -1 so clients can show "unlimited" instead of a count.
	remaining := -1
	if userLimit > 0 {
		remaining = globalLimit - globalCount
		if r := userLimit - askCount; r < remaining {
			remaining = r
		}
		if remaining < 0 {
			remaining = 0
		}
	}
	return &knowledge.Usage{
		UsageData: knowledge.UsageData{
			Role: role, UsageDate: date.Format("2006-01-02"), AskCount: askCount,
			DailyLimit: userLimit, RemainingToday: remaining,
		},
		GlobalAskCount: globalCount, GlobalLimit: globalLimit,
	}
}

func (s *PGStore) ReserveAsk(ctx context.Context, uid string, limits knowledge.Limits) (*knowledge.Usage, error) {
	ctx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, databaseError(ctx, "ReserveAsk", err)
	}
	defer tx.Rollback(ctx)

	// app_config runtime switches override the environment defaults:
	// ask_enabled (kill switch), global_daily_limit, daily_limits.
	var askEnabled bool
	limits, askEnabled, err = loadAppConfig(ctx, tx, limits)
	if err != nil {
		return nil, err
	}
	if !askEnabled {
		return nil, knowledge.Fail("QUESTION_DISABLED")
	}

	if _, err := tx.Exec(ctx, `INSERT INTO app.users (firebase_uid) VALUES ($1) ON CONFLICT (firebase_uid) DO NOTHING`, uid); err != nil {
		return nil, databaseError(ctx, "ReserveAsk", err)
	}
	var role, status string
	var override *int
	if err := tx.QueryRow(ctx, `SELECT role, status, daily_limit FROM app.users WHERE firebase_uid = $1 FOR UPDATE`, uid).
		Scan(&role, &status, &override); err != nil {
		return nil, databaseError(ctx, "ReserveAsk", err)
	}
	if status != "active" {
		return nil, knowledge.Fail("QUESTION_DISABLED")
	}
	userLimit := limits.ForRole(role, override)

	if _, err := tx.Exec(ctx, `UPDATE app.users SET last_seen_at = now() WHERE firebase_uid = $1`, uid); err != nil {
		return nil, databaseError(ctx, "ReserveAsk", err)
	}
	if _, err := tx.Exec(ctx, `INSERT INTO app.usage_daily (firebase_uid, usage_date) VALUES ($1, `+todayTokyo+`)
		ON CONFLICT (firebase_uid, usage_date) DO NOTHING`, uid); err != nil {
		return nil, databaseError(ctx, "ReserveAsk", err)
	}
	if _, err := tx.Exec(ctx, `INSERT INTO app.usage_global_daily (usage_date) VALUES (`+todayTokyo+`)
		ON CONFLICT (usage_date) DO NOTHING`); err != nil {
		return nil, databaseError(ctx, "ReserveAsk", err)
	}
	var globalCount int
	var date time.Time
	if userLimit == 0 {
		// Unlimited (the admin default): the global cap does not apply,
		// and the ask does not consume the global quota capped users
		// share. Read the counters for reporting only.
		err = tx.QueryRow(ctx, `SELECT `+todayTokyo+`,
			coalesce((SELECT ask_count FROM app.usage_global_daily
				WHERE usage_date = `+todayTokyo+`), 0)`).Scan(&date, &globalCount)
		if err != nil {
			return nil, databaseError(ctx, "ReserveAsk", err)
		}
	} else {
		err = tx.QueryRow(ctx, `UPDATE app.usage_global_daily SET ask_count = ask_count + 1
			WHERE usage_date = `+todayTokyo+` AND ask_count < $1
			RETURNING usage_date, ask_count`, limits.GlobalDaily).Scan(&date, &globalCount)
		if err == pgx.ErrNoRows {
			return nil, knowledge.Fail("GLOBAL_LIMIT_EXCEEDED")
		}
		if err != nil {
			return nil, databaseError(ctx, "ReserveAsk", err)
		}
	}
	var askCount int
	err = tx.QueryRow(ctx, `UPDATE app.usage_daily SET ask_count = ask_count + 1
		WHERE firebase_uid = $1 AND usage_date = `+todayTokyo+` AND ($2 = 0 OR ask_count < $2)
		RETURNING ask_count`, uid, userLimit).Scan(&askCount)
	if err == pgx.ErrNoRows {
		return nil, knowledge.Fail("DAILY_LIMIT_EXCEEDED")
	}
	if err != nil {
		return nil, databaseError(ctx, "ReserveAsk", err)
	}
	if err := tx.Commit(ctx); err != nil {
		return nil, databaseError(ctx, "ReserveAsk", err)
	}
	return usageFrom(role, date, askCount, userLimit, globalCount, limits.GlobalDaily), nil
}

func (s *PGStore) Usage(ctx context.Context, uid string, limits knowledge.Limits) (*knowledge.Usage, error) {
	ctx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	limits, _, err := loadAppConfig(ctx, s.pool, limits)
	if err != nil {
		return nil, err
	}
	var role string
	var override *int
	var date time.Time
	var askCount, globalCount int
	err = s.pool.QueryRow(ctx, `
SELECT coalesce(u.role, 'user'), u.daily_limit, `+todayTokyo+`,
       coalesce(d.ask_count, 0), coalesce(g.ask_count, 0)
FROM (SELECT 1) one
LEFT JOIN app.users u ON u.firebase_uid = $1
LEFT JOIN app.usage_daily d ON d.firebase_uid = $1 AND d.usage_date = `+todayTokyo+`
LEFT JOIN app.usage_global_daily g ON g.usage_date = `+todayTokyo, uid).
		Scan(&role, &override, &date, &askCount, &globalCount)
	if err != nil {
		return nil, databaseError(ctx, "Usage", err)
	}
	return usageFrom(role, date, askCount, limits.ForRole(role, override), globalCount, limits.GlobalDaily), nil
}

func (s *PGStore) RecordTokens(ctx context.Context, uid string, inputTokens, outputTokens int) error {
	ctx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	if _, err := s.pool.Exec(ctx, `INSERT INTO app.usage_daily (firebase_uid, usage_date, input_tokens, output_tokens)
		VALUES ($1, `+todayTokyo+`, $2, $3)
		ON CONFLICT (firebase_uid, usage_date) DO UPDATE
		SET input_tokens = app.usage_daily.input_tokens + EXCLUDED.input_tokens,
		    output_tokens = app.usage_daily.output_tokens + EXCLUDED.output_tokens`,
		uid, inputTokens, outputTokens); err != nil {
		return databaseError(ctx, "RecordTokens", err)
	}
	if _, err := s.pool.Exec(ctx, `INSERT INTO app.usage_global_daily (usage_date, input_tokens, output_tokens)
		VALUES (`+todayTokyo+`, $1, $2)
		ON CONFLICT (usage_date) DO UPDATE
		SET input_tokens = app.usage_global_daily.input_tokens + EXCLUDED.input_tokens,
		    output_tokens = app.usage_global_daily.output_tokens + EXCLUDED.output_tokens`,
		inputTokens, outputTokens); err != nil {
		return databaseError(ctx, "RecordTokens", err)
	}
	return nil
}

func (s *PGStore) SaveFeedback(ctx context.Context, uid string, fb knowledge.Feedback) error {
	ctx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	if _, err := s.pool.Exec(ctx, `INSERT INTO app.users (firebase_uid) VALUES ($1)
		ON CONFLICT (firebase_uid) DO NOTHING`, uid); err != nil {
		return databaseError(ctx, "SaveFeedback", err)
	}
	candidates := fb.CandidateEntityIDs
	if candidates == nil {
		candidates = []string{}
	}
	_, err := s.pool.Exec(ctx, `
INSERT INTO app.ask_feedback
	(firebase_uid, rating, category, comment, candidate_entity_ids, candidate_entity_keys,
	 dataset_version, model, included_question, included_answer)
VALUES ($1, $2, $3, $4,
	coalesce((SELECT array_agg(id) FROM talewiki_active.entities WHERE stable_key = ANY($5)), '{}'),
	$5, nullif($6, ''), nullif($7, ''), $8, $9)`,
		uid, fb.Rating, fb.Category, fb.Comment, candidates,
		fb.DatasetVersion, fb.Model, fb.IncludedQuestion, fb.IncludedAnswer)
	if err != nil {
		return databaseError(ctx, "SaveFeedback", err)
	}
	return nil
}

var _ usecase.Store = (*PGStore)(nil)

// databaseError deliberately discards driver messages: they may contain SQL,
// credentials or user input. SQLSTATE and the captured stack remain searchable.
func databaseError(ctx context.Context, operation string, err error) error {
	return databaseErrorDetail(ctx, operation, err, time.Time{}, 0, "", nil)
}

// databaseErrorDetail is databaseError with the stage measurements the
// Candidates path records: how long the attempt ran, which attempt and
// variant it was, and (collector only) the pool acquire-wait delta.
// A zero started means elapsed was not measured.
func databaseErrorDetail(ctx context.Context, operation string, err error, started time.Time, attempt int, variant string, poolAcquireMS *int64) error {
	entry := databaseDiagnostic(ctx, operation, "DATABASE_ERROR", err, started, attempt, variant)
	entry.PoolAcquireMS = poolAcquireMS
	observability.FailureDetailed(ctx, entry)
	return knowledge.Fail("DATABASE_ERROR")
}

// recordDegraded keeps a recovered failure (fallback attempt, skipped
// vocabulary lookup) in the diagnostics collector without logging it:
// in production these are expected degradations, in evaluation they
// are the evidence that separates a slow first stage from a slow
// ranking query.
func recordDegraded(ctx context.Context, operation string, err error, started time.Time, attempt int, variant string) {
	observability.RecordDiagnostic(ctx,
		databaseDiagnostic(ctx, operation, observability.CodeDegraded, err, started, attempt, variant))
}

// recordStageOK keeps a successful stage's elapsed time in the
// collector only, so the shared Candidates budget can be accounted
// stage by stage when a later stage hits the deadline.
func recordStageOK(ctx context.Context, operation string, started time.Time, attempt int, variant string) {
	observability.RecordDiagnostic(ctx, observability.Diagnostic{
		Component: "database",
		Operation: operation,
		Code:      observability.CodeOK,
		ElapsedMS: time.Since(started).Milliseconds(),
		Attempt:   attempt,
		Variant:   variant,
	})
}

func databaseDiagnostic(ctx context.Context, operation, code string, err error, started time.Time, attempt int, variant string) observability.Diagnostic {
	state := ""
	var pgErr *pgconn.PgError
	if errors.As(err, &pgErr) {
		state = pgErr.Code
	}
	// Classify from the error first: pgx may surface the deadline before
	// ctx.Err observes it. The error itself is never recorded.
	contextState := observability.ContextState(ctx)
	switch {
	case errors.Is(err, context.DeadlineExceeded):
		contextState = observability.ContextDeadlineExceeded
	case errors.Is(err, context.Canceled):
		contextState = observability.ContextCanceled
	}
	entry := observability.Diagnostic{
		Component:    "database",
		Operation:    operation,
		Code:         code,
		SQLState:     state,
		ContextState: contextState,
		ErrorClass:   classifyDatabaseError(err),
		Attempt:      attempt,
		Variant:      variant,
	}
	if !started.IsZero() {
		entry.ElapsedMS = time.Since(started).Milliseconds()
	}
	return entry
}

// classifyDatabaseError separates failures that carry no SQLSTATE by
// error type only. Order matters: a connection failure that also
// wrapped the context deadline stays a connect_error (with
// context_state=deadline_exceeded), because that is the actionable
// distinction; likewise DNS and network timeouts inside a connect
// attempt report as connect_error. The context checks must precede
// the net.Error check: context.DeadlineExceeded itself implements
// net.Error with Timeout() == true, so testing net.Error first would
// misreport every local deadline as a network timeout.
func classifyDatabaseError(err error) string {
	var pgErr *pgconn.PgError
	if errors.As(err, &pgErr) {
		return observability.ErrorClassSQLError
	}
	var connectErr *pgconn.ConnectError
	if errors.As(err, &connectErr) {
		return observability.ErrorClassConnectError
	}
	var dnsErr *net.DNSError
	if errors.As(err, &dnsErr) {
		return observability.ErrorClassDNSError
	}
	switch {
	case errors.Is(err, context.DeadlineExceeded):
		return observability.ErrorClassContextDeadline
	case errors.Is(err, context.Canceled):
		return observability.ErrorClassContextCanceled
	}
	var netErr net.Error
	if errors.As(err, &netErr) && netErr.Timeout() {
		return observability.ErrorClassNetworkTimeout
	}
	if errors.Is(err, pgx.ErrNoRows) {
		return observability.ErrorClassNoRows
	}
	return observability.ErrorClassOther
}

// poolAcquireDeltaMS returns the pool's acquire-wait growth since the
// snapshot, or nil when no snapshot was taken (no collector, or no
// pool). It separates connection acquisition/establishment time from
// query execution time inside one ranked attempt.
func (s *PGStore) poolAcquireDeltaMS(before *pgxpool.Stat) *int64 {
	if before == nil || s.pool == nil {
		return nil
	}
	delta := (s.pool.Stat().AcquireDuration() - before.AcquireDuration()).Milliseconds()
	if delta < 0 {
		delta = 0
	}
	return &delta
}
