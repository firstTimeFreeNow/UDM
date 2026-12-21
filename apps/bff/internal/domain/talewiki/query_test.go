package talewiki

import (
	"reflect"
	"testing"
)

// Representative questions for candidate selection. The first term must
// be the core mention with question phrasing removed; supporting terms
// carry the entity mention and the aspect being asked about.
func TestQueryTermsRepresentativeQuestions(t *testing.T) {
	for _, tc := range []struct {
		question string
		terms    []string
	}{
		{"討伐戦って？", []string{"討伐戦"}},
		{"エートスについて教えて", []string{"エートス"}},
		{"調合スキルの上げ方を教えて", []string{"調合スキルの上げ方", "調合スキル", "上げ方"}},
		{"素材の入手方法は？", []string{"素材の入手方法", "入手方法", "素材"}},
		{"エクリプスボス討伐戦の参加条件は？",
			[]string{"エクリプスボス討伐戦の参加条件", "エクリプスボス討伐戦", "参加条件"}},
		{"ボス防御力の計算式を教えて", []string{"ボス防御力の計算式", "ボス防御力", "計算式"}},
		{"キャラの依存ステータスとは", []string{"キャラの依存ステータス", "依存ステータス", "キャラ"}},
		{"進化に必要な素材", []string{"進化に必要な素材", "必要な素材", "進化"}},
		{"クエスト報酬について", []string{"クエスト報酬"}},
		{"調合スキル", []string{"調合スキル"}},
	} {
		_, terms := QueryTerms(tc.question)
		if !reflect.DeepEqual(terms, tc.terms) {
			t.Errorf("QueryTerms(%q) = %q, want %q", tc.question, terms, tc.terms)
		}
	}
}
