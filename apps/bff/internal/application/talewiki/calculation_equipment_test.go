package talewiki

import (
	"context"
	"encoding/json"
	"strings"
	"testing"

	knowledge "github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain/talewiki"
)

type equipmentCalculationReader struct {
	CalculationStore
	CalculationEquipmentStore
}

func equipmentRecord(name, attrs string) CalculationEquipmentRecord {
	return CalculationEquipmentRecord{Entity: knowledge.EntityRef{ID: "item:" + name, Type: "item", Slug: name, Title: "†" + name}, Attributes: json.RawMessage(attrs)}
}
func enhancementExtractor(extractor *extractionStub, target bool) {
	extractor.result = CalculationExtraction{RuleID: "simulator:enhance", Inputs: map[string]float64{"current_stage": 12}, Evidence: map[string]string{"current_stage": "＋12"}}
	// NFKC normalizes the evidence and the actual question in the verifier.
	if target {
		extractor.result.Inputs["target_stage"] = 13
		extractor.result.Evidence["target_stage"] = "＋13"
	}
}
func TestChatEnhancementEquipmentEligibility(t *testing.T) {
	cases := []struct {
		name, question, attrs, status, message string
		extra                                  bool
	}{
		{"weapon", "アビスソードを＋12から＋13にする期待費用は？", `{"slot":"武器","条件":"Lv310 Stab90 Hack88"}`, "ok", "期待SEED", false},
		{"armor", "アビスアーマーを＋12から＋13にする期待費用は？", `{"slot":"鎧","条件":"Lv310 Def78"}`, "ok", "期待SEED", false},
		{"helm", "アビスヘルムを＋12から＋13にする期待費用は？", `{"slot":"兜","条件":"Lv310"}`, "unavailable", "対象外", false},
		{"shield", "テスト盾を＋12から＋13にする期待費用は？", `{"slot":"盾","requiredLevel":310}`, "unavailable", "対象外", false},
		{"unsupported-level", "アクィルスアーマーを＋12から＋13にする期待費用は？", `{"slot":"鎧","条件":"Lv300 Def78"}`, "blocked", "対応した強化表がない", false},
		{"missing-slot", "テスト装備を＋12から＋13にする期待費用は？", `{"requiredLevel":310}`, "unavailable", "部位・装備レベル", false},
		{"missing-level", "テスト装備を＋12から＋13にする期待費用は？", `{"slot":"鎧"}`, "unavailable", "部位・装備レベル", false},
		{"conflicting-level", "テスト装備を＋12から＋13にする期待費用は？", `{"slot":"鎧","requiredLevel":310,"条件":"Lv300 Def78"}`, "unavailable", "部位・装備レベル", false},
		{"unknown-item", "存在しない装備を＋12から＋13にする期待費用は？", "", "unavailable", "一意に確認", false},
		{"unknown-name-suffix", "アビスアーマー改を＋12から＋13にする期待費用は？", "", "unavailable", "一意に確認", false},
		{"unspecified", "装備強化を＋12から＋13にする期待費用は？", "", "unavailable", "正式名称", false},
		{"multiple", "アビスソードとアビスアーマーを＋12から＋13にする期待費用は？", "", "unavailable", "一意に確認", true},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			s, store, _, extractor := chatFixture(t)
			enhancementExtractor(extractor, true)
			if c.attrs != "" {
				name := strings.Split(c.question, "を")[0]
				store.equipment = []CalculationEquipmentRecord{equipmentRecord(name, c.attrs)}
			}
			if c.extra {
				store.equipment = append(store.equipment, equipmentRecord("アビスソード", `{"slot":"武器","条件":"Lv310 Stab90 Hack88"}`))
			}
			done, answer := runChat(t, s, "u", AskRequest{Question: c.question})
			if done.Calculation == nil || done.Calculation.Status != c.status || !strings.Contains(answer, c.message) {
				t.Fatal(done, answer)
			}
			if c.status != "ok" && (len(done.Calculation.Outputs) != 0 || strings.Contains(answer, "93000000000")) {
				t.Fatal("ineligible item calculated", answer)
			}
		})
	}
}
func TestEnhancementContinuationRechecksEquipment(t *testing.T) {
	s, store, memory, extractor := chatFixture(t)
	enhancementExtractor(extractor, false)
	question := "アビスアーマーの現在値は＋12です。強化の期待費用を計算"
	first, _ := runChat(t, s, "u", AskRequest{Question: question})
	if first.ContinuationToken == "" || first.Calculation.Status != "invalid_input" {
		t.Fatal(first)
	}
	// Same item now has unsupported canonical attributes. The form cannot bypass
	// the target check, and the obsolete session must not remain usable.
	store.equipment[0].Attributes = json.RawMessage(`{"slot":"兜","条件":"Lv310"}`)
	done, answer := runChat(t, s, "u", AskRequest{Question: question, ContinuationToken: first.ContinuationToken, Inputs: map[string]any{"target_stage": float64(13)}})
	if done.Calculation.Status != "unavailable" || len(done.Calculation.Outputs) != 0 || len(memory.rows) != 0 || !strings.Contains(answer, "対象外") {
		t.Fatal(done, answer, memory.rows)
	}
}
func TestEnhancementLookupFailureAndMissingReader(t *testing.T) {
	s, store, _, extractor := chatFixture(t)
	enhancementExtractor(extractor, true)
	store.equipmentErr = knowledge.Fail("UPSTREAM_UNAVAILABLE")
	_, err := s.PrepareAsk(context.Background(), "u", AskRequest{Question: "アビスアーマーを＋12から＋13にする期待費用は？"})
	if knowledge.CodeOf(err) != "UPSTREAM_UNAVAILABLE" {
		t.Fatal(err)
	}
	store.equipmentErr = nil
	s.calculations = s.calculations.(equipmentCalculationReader).CalculationStore
	done, answer := runChat(t, s, "u", AskRequest{Question: "アビスアーマーを＋12から＋13にする期待費用は？"})
	if done.Calculation.Status != "unavailable" || len(done.Calculation.Outputs) != 0 || !strings.Contains(answer, "確認できない") {
		t.Fatal(done, answer)
	}
}

func TestIneligibleEquipmentIsRejectedBeforeModelExtraction(t *testing.T) {
	for _, item := range []CalculationEquipmentRecord{
		equipmentRecord("アビスヘルム", `{"slot":"兜","条件":"Lv310"}`),
		equipmentRecord("アクィルスアーマー", `{"slot":"鎧","条件":"Lv300 Def78"}`),
	} {
		t.Run(item.Entity.Title, func(t *testing.T) {
			s, store, _, extractor := chatFixture(t)
			store.equipment = []CalculationEquipmentRecord{item}
			extractor.result = CalculationExtraction{} // Model would return no rule.
			done, answer := runChat(t, s, "u", AskRequest{Question: item.Entity.Title + "を＋12から＋13にする期待費用は？"})
			if done.Calculation == nil || len(done.Calculation.Outputs) != 0 || extractor.calls != 0 || answer == "" {
				t.Fatal(done, answer, extractor.calls)
			}
		})
	}
}

func TestEnhancementFreeTextContinuationCannotReplaceTargetWithHelm(t *testing.T) {
	s, store, memory, extractor := chatFixture(t)
	enhancementExtractor(extractor, false)
	first, _ := runChat(t, s, "u", AskRequest{Question: "アビスアーマーの現在値は＋12です。強化の期待費用を計算"})
	if first.ContinuationToken == "" {
		t.Fatal(first)
	}
	store.equipment = append(store.equipment, equipmentRecord("アビスヘルム", `{"slot":"兜","条件":"Lv310"}`))
	extractor.result = CalculationExtraction{} // A failed extraction must not reuse the old item.
	calls := extractor.calls
	done, answer := runChat(t, s, "u", AskRequest{Question: "アビスヘルムを＋12から＋13にする期待費用は？", ContinuationToken: first.ContinuationToken})
	if done.Calculation.Status != "unavailable" || len(done.Calculation.Outputs) != 0 || len(memory.rows) != 0 || extractor.calls != calls || !strings.Contains(answer, "対象外") {
		t.Fatal(done, answer)
	}
}
func TestEnhancementBareStageContinuationPreservesTarget(t *testing.T) {
	s, _, _, extractor := chatFixture(t)
	enhancementExtractor(extractor, false)
	first, _ := runChat(t, s, "u", AskRequest{Question: "アビスアーマーの現在値は＋12です。強化の期待費用を計算"})
	if first.ContinuationToken == "" {
		t.Fatal(first)
	}
	extractor.result = CalculationExtraction{RuleID: "simulator:enhance", Inputs: map[string]float64{"target_stage": 13}, Evidence: map[string]string{"target_stage": "＋13"}}
	done, answer := runChat(t, s, "u", AskRequest{Question: "目標は＋13です", ContinuationToken: first.ContinuationToken})
	if done.Calculation.Status != "ok" || done.Calculation.Outputs["expected_seed_cost"] != "93000000000.00" {
		t.Fatal(done, answer)
	}
}

func TestEnhancementExplanationRemainsAKnowledgeQuestion(t *testing.T) {
	s, _, _, extractor := chatFixture(t)
	extractor.result = CalculationExtraction{}
	result, err := s.prepareCalculation(context.Background(), "u", AskRequest{Question: "装備強化に必要な石の入手方法を教えて"})
	if err != nil || result != nil {
		t.Fatal("knowledge question was forced into equipment input", result, err)
	}
}
