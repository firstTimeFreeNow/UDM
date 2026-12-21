package talewiki

import (
	knowledge "github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain/talewiki"
)

// Candidate selection thresholds. Ranking scores are defined by the
// store's ranking query: an exact entity mention scores around 100, a
// partial-name match in the 60s, chunk-text and embedding matches in
// the 30s-50s, and relation-only expansion at most the high 20s plus
// freshness/reach adjustments. The floor therefore keeps direct
// evidence while dropping candidates that are only neighbours of a
// strong match, and the relative gap drops the long tail behind a
// clear winner. These are heuristics tuned against the evaluation
// fixtures in candidates_test.go; they are not measured against the
// production dataset.
const (
	candidateScoreFloor   = 38.0
	candidateRelativeGap  = 45.0
	maxRelationOnly       = 2
	maxWeakOnly           = 3
	weakOnlyCandidateCap  = 3
)

func matchedOnly(c knowledge.Candidate, kinds ...string) bool {
	if len(c.MatchedBy) == 0 {
		return false
	}
	for _, matched := range c.MatchedBy {
		found := false
		for _, kind := range kinds {
			if matched == kind {
				found = true
				break
			}
		}
		if !found {
			return false
		}
	}
	return true
}

func hasDirectEvidence(c knowledge.Candidate) bool {
	for _, matched := range c.MatchedBy {
		switch matched {
		case "exact_name", "alias", "partial_name", "full_text":
			return true
		}
	}
	return false
}

// SelectCandidates trims ranked candidates (best first) to at most max
// entries worth putting in front of the model and the user as sources.
// Candidates below the score floor or far behind the top candidate are
// dropped, relation-only neighbours are capped so they cannot flood
// the context, and when nothing matches directly (for example the
// asked entity does not exist in the dataset and only similar names
// or embedding neighbours remain) at most a few weak candidates are
// kept so the answer can say the entity was not found instead of
// presenting look-alikes as the subject. The single best candidate is
// always kept when it clears a minimal bar, so a question with only
// weak evidence still gets an answer attempt.
func SelectCandidates(candidates []knowledge.Candidate, max int) []knowledge.Candidate {
	if max < 1 || len(candidates) == 0 {
		return nil
	}
	top := candidates[0].Score
	anyDirect := false
	for _, c := range candidates {
		if hasDirectEvidence(c) && c.Score >= candidateScoreFloor {
			anyDirect = true
			break
		}
	}
	limit := max
	if !anyDirect && limit > weakOnlyCandidateCap {
		limit = weakOnlyCandidateCap
	}
	out := make([]knowledge.Candidate, 0, limit)
	relationOnly, weakOnly := 0, 0
	for _, c := range candidates {
		if len(out) >= limit {
			break
		}
		if len(out) > 0 {
			if c.Score < candidateScoreFloor {
				continue
			}
			if c.Score < top-candidateRelativeGap && !hasDirectEvidence(c) {
				continue
			}
		} else if c.Score < candidateScoreFloor-6 {
			// Even the best candidate is only a distant neighbour;
			// reporting no related knowledge is more honest than
			// answering from it.
			return nil
		}
		if matchedOnly(c, "relation") {
			if relationOnly >= maxRelationOnly {
				continue
			}
			relationOnly++
		}
		if matchedOnly(c, "relation", "embedding", "similar_name") {
			if weakOnly >= maxWeakOnly {
				continue
			}
			weakOnly++
		}
		out = append(out, c)
	}
	return out
}
