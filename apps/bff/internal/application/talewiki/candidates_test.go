package talewiki

import (
	"testing"

	knowledge "github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain/talewiki"
)

func fixtureCandidate(title string, score float64, matchedBy ...string) knowledge.Candidate {
	return knowledge.Candidate{
		EntityRef: knowledge.EntityRef{Title: title},
		Score:     score,
		MatchedBy: matchedBy,
	}
}

func keptTitles(candidates []knowledge.Candidate) []string {
	titles := make([]string, 0, len(candidates))
	for _, c := range candidates {
		titles = append(titles, c.Title)
	}
	return titles
}

func containsTitle(candidates []knowledge.Candidate, title string) bool {
	for _, c := range candidates {
		if c.Title == title {
			return true
		}
	}
	return false
}

// Evaluation fixtures for candidate selection, using scores in the
// ranges the ranking query produces. These run without a database;
// whether the real dataset ranks the expected entities this way is
// covered by the opt-in integration evaluation in the postgres
// adapter tests.
func TestSelectCandidatesRepresentativeQuestions(t *testing.T) {
	t.Run("討伐戦って？", func(t *testing.T) {
		kept := SelectCandidates([]knowledge.Candidate{
			fixtureCandidate("エクリプスボス討伐戦", 74, "partial_name", "full_text"),
			fixtureCandidate("討伐戦の報酬", 68, "partial_name"),
			fixtureCandidate("別動隊討伐", 47, "similar_name"),
			fixtureCandidate("討伐戦の参加条件", 45, "full_text"),
			fixtureCandidate("無関係な場所A", 41, "embedding"),
			fixtureCandidate("関係先の場所B", 34, "relation"),
			fixtureCandidate("関係先の場所C", 33, "relation"),
			fixtureCandidate("関係先の場所D", 32, "relation"),
			fixtureCandidate("関係先の場所E", 31, "relation"),
		}, 8)
		if len(kept) == 0 || kept[0].Title != "エクリプスボス討伐戦" {
			t.Fatalf("central content must rank first: %v", keptTitles(kept))
		}
		for _, title := range []string{"関係先の場所B", "関係先の場所C", "関係先の場所D", "関係先の場所E"} {
			if containsTitle(kept, title) {
				t.Fatalf("relation-only neighbour %q kept: %v", title, keptTitles(kept))
			}
		}
		if len(kept) >= 8 {
			t.Fatalf("weak tail must be trimmed, kept %v", keptTitles(kept))
		}
	})

	t.Run("エートスについて教えて", func(t *testing.T) {
		// No such entity in the dataset: only similar names and
		// embedding neighbours rank. Keep a few so the answer can
		// report the miss, not eight look-alikes as sources.
		kept := SelectCandidates([]knowledge.Candidate{
			fixtureCandidate("字面の近い実体A", 48, "similar_name"),
			fixtureCandidate("字面の近い実体B", 46, "similar_name"),
			fixtureCandidate("意味の近い実体C", 44, "embedding"),
			fixtureCandidate("字面の近い実体D", 42, "similar_name"),
			fixtureCandidate("意味の近い実体E", 41, "embedding"),
			fixtureCandidate("字面の近い実体F", 40, "similar_name"),
		}, 8)
		if len(kept) != 3 {
			t.Fatalf("weak-only candidates must be capped at 3: %v", keptTitles(kept))
		}
	})

	t.Run("調合スキルの上げ方を教えて", func(t *testing.T) {
		kept := SelectCandidates([]knowledge.Candidate{
			fixtureCandidate("調合スキル", 108, "exact_name", "full_text"),
			fixtureCandidate("調合レシピ一覧", 52, "full_text"),
			fixtureCandidate("意味の近い実体", 44, "embedding"),
			fixtureCandidate("関係先の素材", 34, "relation"),
		}, 8)
		if len(kept) != 2 || kept[0].Title != "調合スキル" {
			t.Fatalf("exact match plus direct evidence only: %v", keptTitles(kept))
		}
	})

	t.Run("進化に必要な素材", func(t *testing.T) {
		kept := SelectCandidates([]knowledge.Candidate{
			fixtureCandidate("装備の進化", 70, "partial_name", "full_text"),
			fixtureCandidate("進化素材の入手方法", 58, "full_text"),
			fixtureCandidate("関係先の素材A", 40, "relation"),
			fixtureCandidate("関係先の素材B", 39, "relation"),
			fixtureCandidate("関係先の素材C", 38.5, "relation"),
			fixtureCandidate("関係先の素材D", 38.2, "relation"),
		}, 8)
		relationOnly := 0
		for _, c := range kept {
			if matchedOnly(c, "relation") {
				relationOnly++
			}
		}
		if relationOnly > 2 {
			t.Fatalf("relation-only cap exceeded: %v", keptTitles(kept))
		}
		if !containsTitle(kept, "装備の進化") || !containsTitle(kept, "進化素材の入手方法") {
			t.Fatalf("direct evidence dropped: %v", keptTitles(kept))
		}
	})

	t.Run("ボス防御力の計算式を教えて", func(t *testing.T) {
		kept := SelectCandidates([]knowledge.Candidate{
			fixtureCandidate("ダメージ計算式", 96, "exact_name", "full_text"),
			fixtureCandidate("ボス防御データ", 60, "full_text"),
			fixtureCandidate("キャラ依存ステータス", 50, "full_text"),
			fixtureCandidate("意味の近い実体", 43, "embedding"),
		}, 8)
		if len(kept) != 3 {
			t.Fatalf("embedding tail behind direct evidence: %v", keptTitles(kept))
		}
	})

	t.Run("only distant neighbours", func(t *testing.T) {
		kept := SelectCandidates([]knowledge.Candidate{
			fixtureCandidate("遠い実体", 30, "similar_name"),
			fixtureCandidate("もっと遠い実体", 28, "embedding"),
		}, 8)
		if kept != nil {
			t.Fatalf("expected no candidates, got %v", keptTitles(kept))
		}
	})
}
