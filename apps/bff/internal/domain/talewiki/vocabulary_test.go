package talewiki

import (
	"reflect"
	"testing"
)

// Representative search vocabulary, mirroring the ingested dataset:
// concept/abbreviation terms that belong to no single entity.
var testVocabulary = []VocabularyEntry{
	{Term: "N", Expansion: "ノーマル難易度"},
	{Term: "H", Expansion: "ハード難易度"},
	{Term: "EX", Expansion: "EXモード"},
	{Term: "コアボ", Expansion: "コアボックス"},
	{Term: "粉", Expansion: "コアの粉（テシスコア文脈）"},
	{Term: "エルソ", Expansion: "ELSO"},
	{Term: "OM", Expansion: "オープンマーケット"},
	{Term: "コラボ", Expansion: "コラボレーション装備"},
	{Term: "コラボAF", Expansion: "コラボレーションアーティファクト"},
	{Term: "共通", Expansion: "共通スキル"},
	{Term: "改共通", Expansion: "改・共通スキル"},
	{Term: "エル", Expansion: "エルフィンタサーバー"},
}

func TestExpandQueryTerms(t *testing.T) {
	for _, tc := range []struct {
		question string
		terms    []string
	}{
		// Exact vocabulary becomes the core term.
		{"コアボ", []string{"コアボックス", "コアボ"}},
		{"OM", []string{"オープンマーケット", "om"}},
		{"エルソ", []string{"elso", "エルソ"}},
		{"N", []string{"ノーマル難易度", "n"}},
		// Parenthetical annotation is dropped from the expansion.
		{"粉", []string{"コアの粉", "コア", "粉"}},
		// Longest vocabulary wins: コラボAF is not read as コラボ,
		// 改共通 is not read as 共通, and 改 survives expansion.
		{"コラボAF", []string{"コラボレーションアーティファクト", "コラボaf"}},
		{"改共通", []string{"改共通スキル", "共通スキル", "改共通"}},
		// Alias + difficulty composites keep the mention as core.
		{"アフェH", []string{"アフェ", "ハード難易度", "アフェh"}},
		{"アフェEX", []string{"アフェ", "exモード", "アフェex"}},
		{"Nアフェ", []string{"アフェ", "ノーマル難易度", "nアフェ"}},
		// Vocabulary before an aspect: expansion is the core.
		{"コアボ交換", []string{"コアボックス", "交換", "コアボ交換"}},
		// Keep the original vocabulary segment as a supporting search term.
		{"エルソの入手方法", []string{"elso", "入手方法", "エルソの入手方法", "エルソ"}},
		// A standalone single-rune field survives as expansion.
		{"アフェ H 入場条件", []string{"アフェ", "ハード難易度", "入場条件"}},
		// Composite inside a longer question expands as supporting.
		{"アフェHの入場条件を教えて",
			[]string{"アフェhの入場条件", "ハード難易度", "アフェ", "アフェh", "入場条件"}},
		// Already-expanded forms and unrelated words do not expand:
		// single-rune vocabulary must not fire inside 花粉 or wish.
		{"共通スキル", []string{"共通スキル"}},
		{"エルフィンタサーバー", []string{"エルフィンタサーバー"}},
		{"花粉", []string{"花粉"}},
		{"wish", []string{"wish"}},
		{"調合スキル", []string{"調合スキル"}},
	} {
		_, terms := ExpandQueryTerms(tc.question, testVocabulary)
		if !reflect.DeepEqual(terms, tc.terms) {
			t.Errorf("ExpandQueryTerms(%q) = %q, want %q",
				tc.question, terms, tc.terms)
		}
	}
}

func TestExpandQueryTermsWithoutVocabulary(t *testing.T) {
	_, terms := ExpandQueryTerms("アフェH", nil)
	if !reflect.DeepEqual(terms, []string{"アフェh"}) {
		t.Errorf("ExpandQueryTerms without vocabulary = %q", terms)
	}
}
