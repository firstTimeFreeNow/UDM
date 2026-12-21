package talewiki

import (
	"sort"
	"strings"
	"unicode"
	"unicode/utf8"
)

// VocabularyEntry is one search-vocabulary term: a concept or
// abbreviation that does not belong to a single entity (N = normal
// difficulty, EX = EX mode, コアボ = コアボックス), unlike an alias
// which always points at one entity. Term may be raw or normalized;
// expansion is the phrase users would have typed in full.
type VocabularyEntry struct {
	Term      string
	Expansion string
}

type vocabularyMatch struct {
	entry          VocabularyEntry
	normalizedTerm string
	expansionTerms []string
	// kind is "exact", "suffix" (アフェH: vocabulary after the mention),
	// "prefix" (コアボ交換: vocabulary before the aspect) or "field"
	// (a standalone single-rune field such as the H in アフェ H).
	kind      string
	remainder string
}

// expansionPhrase drops parenthetical annotations from an expansion
// (コアの粉（テシスコア文脈） -> コアの粉): the annotation explains the
// sense for humans and would never match entity names or chunk text.
func expansionPhrase(expansion string) string {
	var b strings.Builder
	depth := 0
	for _, r := range expansion {
		switch r {
		case '（', '(':
			depth++
		case '）', ')':
			if depth > 0 {
				depth--
			}
		default:
			if depth == 0 {
				b.WriteRune(r)
			}
		}
	}
	return strings.TrimSpace(b.String())
}

// cleanRemainder strips particles clinging to a composite remainder
// (エルソの入手方法 leaves の入手方法, which is not a mention).
func cleanRemainder(s string) string {
	return strings.Trim(s, "のはがをにへともで")
}

func hasNonASCIILetter(s string) bool {
	for _, r := range s {
		if r > unicode.MaxASCII && unicode.IsLetter(r) {
			return true
		}
	}
	return false
}

func isASCIILetterOrDigit(s string) bool {
	for _, r := range s {
		if r > unicode.MaxASCII || !(unicode.IsLetter(r) || unicode.IsDigit(r)) {
			return false
		}
	}
	return s != ""
}

// matchVocabulary finds the best vocabulary match for one normalized
// term: exact beats composite, and among composites the longest
// vocabulary term wins so コラボAF is not also read as コラボ and
// 改共通 is not also read as 共通.
//
// Single-rune vocabulary (N, H, 粉) is deliberately conservative: it
// only matches a whole term/field, or an ASCII letter attached to a
// Japanese mention of at least two runes (アフェH, Nアフェ). That
// keeps the h in an English word and the 粉 in 花粉 from expanding.
func matchVocabulary(term string, entries []vocabularyMatch) *vocabularyMatch {
	var best *vocabularyMatch
	for i := range entries {
		entry := entries[i]
		nt := entry.normalizedTerm
		if nt == "" || len(entry.expansionTerms) == 0 {
			continue
		}
		// Already the expanded form (共通スキル, エルフィンタサーバー):
		// expanding again would only add a junk remainder term.
		if len(entry.expansionTerms) == 1 && entry.expansionTerms[0] == term {
			continue
		}
		var match *vocabularyMatch
		switch {
		case term == nt:
			match = &vocabularyMatch{kind: "exact"}
		case utf8.RuneCountInString(nt) == 1:
			if !isASCIILetterOrDigit(nt) {
				continue
			}
			if strings.HasSuffix(term, nt) {
				remainder := cleanRemainder(strings.TrimSuffix(term, nt))
				if utf8.RuneCountInString(remainder) >= 2 &&
					hasNonASCIILetter(remainder) {
					match = &vocabularyMatch{kind: "suffix", remainder: remainder}
				}
			} else if strings.HasPrefix(term, nt) {
				remainder := cleanRemainder(strings.TrimPrefix(term, nt))
				if utf8.RuneCountInString(remainder) >= 2 &&
					hasNonASCIILetter(remainder) {
					match = &vocabularyMatch{kind: "prefix", remainder: remainder}
				}
			}
		case strings.HasSuffix(term, nt):
			remainder := cleanRemainder(strings.TrimSuffix(term, nt))
			if remainder == "" || utf8.RuneCountInString(remainder) >= 2 {
				match = &vocabularyMatch{kind: "suffix", remainder: remainder}
			}
		case strings.HasPrefix(term, nt):
			remainder := cleanRemainder(strings.TrimPrefix(term, nt))
			if remainder == "" || utf8.RuneCountInString(remainder) >= 2 {
				match = &vocabularyMatch{kind: "prefix", remainder: remainder}
			}
		}
		if match == nil {
			continue
		}
		match.entry = entry.entry
		match.normalizedTerm = nt
		match.expansionTerms = entry.expansionTerms
		if best == nil ||
			(match.kind == "exact" && best.kind != "exact") ||
			(match.kind == best.kind &&
				utf8.RuneCountInString(nt) > utf8.RuneCountInString(best.normalizedTerm)) {
			best = match
		}
	}
	return best
}

// ExpandQueryTerms is QueryTerms plus search-vocabulary expansion. The
// term-order contract of QueryTerms is preserved (first term is the
// core mention, at most eight terms): an exact vocabulary core is
// replaced by its expansion (コアボ -> コアボックス first, コアボ
// supporting), a suffix composite keeps the mention first
// (アフェH -> アフェ, ハード難易度, アフェh), a prefix composite puts
// the expansion first (コアボ交換 -> コアボックス, 交換, ...), and
// matches in supporting terms or standalone single-rune fields
// (アフェ H) add their expansion as supporting terms. The full
// normalized text is left unchanged; ranking's contained-name signals
// keep working on what the user actually typed.
func ExpandQueryTerms(raw string, vocabulary []VocabularyEntry) (full string, terms []string) {
	full, terms = QueryTerms(raw)
	if len(vocabulary) == 0 || len(terms) == 0 {
		return full, terms
	}
	entries := make([]vocabularyMatch, 0, len(vocabulary))
	for _, entry := range vocabulary {
		phrase := expansionPhrase(entry.Expansion)
		// The normalized phrase itself first (改・共通スキル must stay
		// 改共通スキル, not lose 改 to field splitting), then its
		// particle segments as supporting terms (コアの粉 -> コア).
		_, segmentTerms := QueryTerms(phrase)
		expansionTerms := []string{}
		seenExpansion := map[string]bool{}
		for _, term := range append([]string{Normalize(phrase)}, segmentTerms...) {
			if term != "" && !seenExpansion[term] {
				seenExpansion[term] = true
				expansionTerms = append(expansionTerms, term)
			}
		}
		entries = append(entries, vocabularyMatch{
			entry:          entry,
			normalizedTerm: Normalize(entry.Term),
			expansionTerms: expansionTerms,
		})
	}
	sort.SliceStable(entries, func(i, j int) bool {
		return utf8.RuneCountInString(entries[i].normalizedTerm) >
			utf8.RuneCountInString(entries[j].normalizedTerm)
	})
	// A composite remainder may itself be vocabulary (コアボH leaves
	// コアボ); its expansion joins the supporting terms.
	remainderExpansion := func(remainder string) []string {
		for _, entry := range entries {
			if entry.normalizedTerm == remainder {
				return entry.expansionTerms
			}
		}
		return nil
	}

	var head, supporting []string
	primary := matchVocabulary(terms[0], entries)
	if primary == nil {
		head = []string{terms[0]}
	} else {
		switch primary.kind {
		case "exact":
			head = append(head, primary.expansionTerms...)
			head = append(head, terms[0])
		case "suffix":
			head = append(head, primary.remainder)
			head = append(head, primary.expansionTerms...)
			head = append(head, terms[0])
			supporting = append(supporting, remainderExpansion(primary.remainder)...)
		case "prefix":
			if utf8.RuneCountInString(primary.normalizedTerm) == 1 {
				// A difficulty letter before the mention (Nアフェ)
				// modifies it; the mention stays the core.
				head = append(head, primary.remainder)
				head = append(head, primary.expansionTerms...)
				head = append(head, terms[0])
			} else {
				head = append(head, primary.expansionTerms...)
				head = append(head, primary.remainder, terms[0])
			}
			supporting = append(supporting, remainderExpansion(primary.remainder)...)
		}
	}
	for _, term := range terms[1:] {
		if match := matchVocabulary(term, entries); match != nil {
			supporting = append(supporting, match.expansionTerms...)
			if match.remainder != "" {
				supporting = append(supporting, match.remainder)
				supporting = append(supporting, remainderExpansion(match.remainder)...)
			}
		}
	}
	// Standalone single-rune fields never survive QueryTerms (fields
	// under two runes are dropped), so アフェ H would lose the H.
	for _, field := range splitQueryFields(raw) {
		normalized := Normalize(field)
		if utf8.RuneCountInString(normalized) != 1 {
			continue
		}
		for _, entry := range entries {
			if entry.normalizedTerm == normalized &&
				!(len(terms) == 1 && terms[0] == normalized) {
				supporting = append(supporting, entry.expansionTerms...)
			}
		}
	}

	seen := map[string]bool{}
	out := make([]string, 0, 8)
	add := func(t string) {
		if t == "" || seen[t] || len(out) >= 8 {
			return
		}
		seen[t] = true
		out = append(out, t)
	}
	for _, t := range head {
		add(t)
	}
	for _, t := range supporting {
		add(t)
	}
	for _, t := range terms[1:] {
		add(t)
	}
	return full, out
}
