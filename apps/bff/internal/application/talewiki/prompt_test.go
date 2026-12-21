package talewiki

import (
	"strings"
	"testing"
	"unicode/utf8"

	knowledge "github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain/talewiki"
)

func TestParseMissingInputs(t *testing.T) {
	got := ParseMissingInputs("\n[{\"id\":\"mr\",\"label\":\"MR\",\"inputType\":\"number\"}," +
		"{\"id\":\"\",\"label\":\"x\",\"inputType\":\"number\"}," +
		"{\"id\":\"y\",\"label\":\"y\",\"inputType\":\"bogus\"}]\n```")
	if len(got) != 1 || got[0].ID != "mr" {
		t.Fatalf("parse: %+v", got)
	}
	if ParseMissingInputs("no json here") != nil {
		t.Fatal("expected nil for garbage")
	}
}

func TestBuildPromptAllocatesBodyByRank(t *testing.T) {
	long := strings.Repeat("本文", 4000)
	candidate := func(title string, score float64) knowledge.Candidate {
		return knowledge.Candidate{
			EntityRef: knowledge.EntityRef{
				Title: title, Type: "content", Freshness: "current", Reach: "mainstream",
				Summary: "概要",
			},
			Score:     score,
			MatchedBy: []string{"partial_name", "full_text"},
			Chunks: []knowledge.Chunk{
				{SectionPath: "詳細", Body: long, Freshness: "current", Reach: "mainstream"},
				{SectionPath: "補足", Body: long, Freshness: "current", Reach: "mainstream"},
			},
		}
	}
	candidates := []knowledge.Candidate{
		candidate("上位候補", 74), candidate("次点候補", 68),
		candidate("中位候補", 55), candidate("下位候補", 45),
		candidate("末尾候補A", 44), candidate("末尾候補B", 43),
		candidate("末尾候補C", 42), candidate("末尾候補D", 41),
	}
	prompt := BuildPrompt("討伐戦って？", nil, candidates, false)
	if !strings.Contains(prompt, "関連度: 74") || !strings.Contains(prompt, "一致: 実体名部分一致・本文一致") {
		t.Fatalf("relevance metadata missing:\n%.400s", prompt)
	}
	// The top candidate must carry substantially more body than the
	// old uniform 1200-rune-per-chunk excerpt allowed, while the
	// whole prompt stays within the context budget plus headings,
	// summaries and the question.
	if got := utf8.RuneCountInString(prompt); got > maxContextBodyRunes+4000 {
		t.Fatalf("prompt too large: %d runes", got)
	}
	top := prompt[strings.Index(prompt, "[S1]"):strings.Index(prompt, "[S2]")]
	if got := utf8.RuneCountInString(top); got < 4000 {
		t.Fatalf("top candidate body too thin: %d runes", got)
	}
	tail := prompt[strings.Index(prompt, "[S8]"):]
	if got := utf8.RuneCountInString(tail); got > 2600 {
		t.Fatalf("tail candidate body too large: %d runes", got)
	}
}

func TestBuildPromptExcerptsAroundMatchedTerm(t *testing.T) {
	body := strings.Repeat("前置き", 1500) + "討伐戦の参加条件はレベル310以上" + strings.Repeat("後書き", 1500)
	prompt := BuildPrompt("討伐戦の参加条件は？", nil, []knowledge.Candidate{{
		EntityRef: knowledge.EntityRef{Title: "討伐戦", Type: "content", Freshness: "current", Reach: "mainstream"},
		Score:     80,
		MatchedBy: []string{"exact_name"},
		Chunks:    []knowledge.Chunk{{SectionPath: "参加条件", Body: body, Freshness: "current", Reach: "mainstream"}},
	}}, false)
	if !strings.Contains(prompt, "参加条件はレベル310以上") {
		t.Fatalf("matched passage missing from excerpt:\n%.600s", prompt)
	}
}

func TestBuildPromptCapsRelationsAndSources(t *testing.T) {
	c := knowledge.Candidate{
		EntityRef: knowledge.EntityRef{Title: "素材", Type: "item", Freshness: "current", Reach: "mainstream"},
		Score:     70,
		MatchedBy: []string{"partial_name"},
	}
	for i := 0; i < 20; i++ {
		c.Relations = append(c.Relations, knowledge.Relation{
			Kind: "drops", Direction: "in", OtherTitle: "関係先", Freshness: "current",
		})
		c.Sources = append(c.Sources, knowledge.Source{Title: "出典", SourceType: "wiki"})
	}
	prompt := BuildPrompt("素材の入手方法は？", nil, []knowledge.Candidate{c}, false)
	if got := strings.Count(prompt, "関係: "); got != 12 {
		t.Fatalf("relations not capped: %d", got)
	}
	if got := strings.Count(prompt, "出典: "); got != 3 {
		t.Fatalf("sources not capped: %d", got)
	}
}

func TestSystemPromptAsksForNaturalAnswer(t *testing.T) {
	for _, want := range []string{
		"定型の前置きで始めない", "出典一覧", "ロードマップ", "略語", "自然に聞き返す",
		"代用せず", "無いと明言", "missing_inputs",
		"出典番号", "現場の声", "定型句として繰り返さず", "本家韓国では",
		"断定の強さ", "1NP＝1円", "10,000NP＝500億SEED", "週間SEED上限",
		"外部取引価格は物差しに使わない",
	} {
		if !strings.Contains(systemPrompt, want) {
			t.Fatalf("system prompt missing %q", want)
		}
	}
}
