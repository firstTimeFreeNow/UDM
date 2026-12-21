package talewiki

import (
	"sort"
	"strings"
	"unicode/utf8"
)

// questionSuffixes are trailing question phrases that carry no entity
// meaning. They are stripped from normalized query terms so that, for
// example, 「討伐戦って？」 searches for 討伐戦 instead of the whole
// 討伐戦って (which matches neither partial names nor chunk text).
// Longest first; stripping repeats so 「〜について教えてください」
// reduces in steps. Single-rune suffixes only strip when at least three
// runes remain, so short entity names ending in a particle survive.
var questionSuffixes = []string{
	"について教えてください", "について教えて", "について知りたい",
	"とはなんですか", "ってなんですか", "とは何ですか", "って何ですか",
	"について", "とはなに", "ってなに", "とは何", "って何",
	"教えてください", "知りたいです", "教えて", "知りたい",
	"ください", "ですか", "ますか", "でしょうか", "だろうか",
	"なのか", "とは", "って", "かな",
	"を", "は", "が", "に", "へ", "も", "と", "の", "で", "か",
}

func stripQuestionSuffix(term string) string {
	for {
		stripped := false
		for _, suffix := range questionSuffixes {
			if !strings.HasSuffix(term, suffix) {
				continue
			}
			rest := strings.TrimSuffix(term, suffix)
			minRest := 2
			if utf8.RuneCountInString(suffix) == 1 {
				minRest = 3
			}
			if utf8.RuneCountInString(rest) >= minRest {
				term = rest
				stripped = true
				break
			}
		}
		if !stripped {
			return term
		}
	}
}

// particleSegments splits a normalized term on Japanese particles so a
// phrase such as 調合スキルの上げ方 also yields the entity mention
// 調合スキル and the aspect 上げ方 as separate search terms. Segments
// shorter than two runes are dropped.
func particleSegments(term string) []string {
	parts := strings.FieldsFunc(term, func(r rune) bool {
		switch r {
		case 'の', 'は', 'が', 'を', 'に', 'へ', 'と', 'も', 'で':
			return true
		}
		return false
	})
	out := make([]string, 0, len(parts))
	for _, part := range parts {
		if utf8.RuneCountInString(part) >= 2 && part != term {
			out = append(out, part)
		}
	}
	return out
}

// QueryTerms derives the full normalized text plus up to eight normalized
// search terms for one question or search query. The first term is the
// core phrase with question suffixes stripped; following terms are
// particle segments (longest first) and any additional whitespace- or
// punctuation-separated fields. Ranking treats the first term as the
// primary mention (partial-name and similarity matching) and the rest
// as supporting terms (exact mention and chunk-text coverage), so term
// order is part of the contract.
// splitQueryFields splits a raw query on whitespace and punctuation.
func splitQueryFields(raw string) []string {
	return strings.FieldsFunc(raw, func(r rune) bool {
		return r == ' ' || r == '　' || r == '、' || r == '。' || r == '?' || r == '？' ||
			r == '!' || r == '！' || r == '/' || r == '・' || r == ',' || r == '，'
	})
}

func QueryTerms(raw string) (full string, terms []string) {
	full = Normalize(raw)
	seen := map[string]bool{}
	add := func(t string) {
		if t == "" || seen[t] || len(terms) >= 8 {
			return
		}
		seen[t] = true
		terms = append(terms, t)
	}
	fields := splitQueryFields(raw)
	var segments []string
	for _, field := range fields {
		term := stripQuestionSuffix(Normalize(field))
		if utf8.RuneCountInString(term) < 2 {
			continue
		}
		add(term)
		segments = append(segments, particleSegments(term)...)
	}
	// Longest segments first: they are the most specific mentions and
	// should survive the eight-term cap ahead of generic short words.
	sort.SliceStable(segments, func(i, j int) bool {
		return utf8.RuneCountInString(segments[i]) > utf8.RuneCountInString(segments[j])
	})
	for _, segment := range segments {
		add(segment)
	}
	if len(terms) == 0 && full != "" {
		add(full)
	}
	return full, terms
}
