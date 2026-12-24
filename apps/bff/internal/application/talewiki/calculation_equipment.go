package talewiki

import (
	"context"
	"encoding/json"
	"regexp"
	"strconv"
	"strings"

	knowledge "github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain/talewiki"
)

// CalculationEquipmentRecord reads existing canonical item attributes without
// extending the public view/ask contracts or persisting another copy of them.
type CalculationEquipmentRecord struct {
	Entity     knowledge.EntityRef
	Attributes json.RawMessage
}

type CalculationEquipmentStore interface {
	CalculationEquipment(context.Context, string) ([]CalculationEquipmentRecord, error)
}

var equipmentLevelCondition = regexp.MustCompile(`^Lv([0-9]+)(?:\s|$)`)

func equipmentContext(raw json.RawMessage) knowledge.CalculationEquipment {
	var attrs struct {
		Slot          string `json:"slot"`
		RequiredLevel *int   `json:"requiredLevel"`
		Condition     string `json:"条件"`
	}
	if json.Unmarshal(raw, &attrs) != nil {
		return knowledge.CalculationEquipment{}
	}
	target := knowledge.CalculationEquipment{Slot: attrs.Slot}
	if attrs.RequiredLevel != nil {
		target.Level = *attrs.RequiredLevel
	}
	if attrs.Condition != "" {
		match := equipmentLevelCondition.FindStringSubmatch(strings.TrimSpace(attrs.Condition))
		if len(match) != 2 {
			target.Level = 0
			return target
		}
		level, err := strconv.Atoi(match[1])
		if err != nil || attrs.RequiredLevel != nil && target.Level != level {
			target.Level = 0
			return target
		}
		target.Level = level
	}
	return target
}

// Resolve on every evaluation, including form continuations. Ranked search
// suggestions and LLM output are never proof that a named item is eligible.
func (s *Service) calculationEquipment(ctx context.Context, question string, engine *knowledge.CalculationEngine, rule CalculationCandidate) ([]knowledge.CalculationEquipment, *chatCalculation, error) {
	if !engine.RequiresEquipment(rule.ID) {
		return nil, nil, nil
	}
	reader, ok := s.calculations.(CalculationEquipmentStore)
	if !ok {
		return nil, unavailableCalculation("equipment_required", "対象装備を確認できないため計算できません。武器または鎧の正式名称を指定してください。"), nil
	}
	records, err := reader.CalculationEquipment(ctx, question)
	if err != nil {
		return nil, nil, err
	}
	if len(records) != 1 {
		return nil, unavailableCalculation("equipment_required", "対象装備を一意に確認できません。強化する武器または鎧を一つ、正式名称で指定してください。"), nil
	}
	record := records[0]
	if record.Entity.Type != "item" || record.Entity.ID == "" {
		return nil, unavailableCalculation("equipment_required", "対象装備の実体を確認できないため計算できません。"), nil
	}
	target := equipmentContext(record.Attributes)
	if target.Slot != "" && target.Slot != "武器" && target.Slot != "鎧" {
		return nil, unavailableCalculation("equipment_not_supported", record.Entity.Title+"は武器・鎧ではないため、装備強化の対象外です。強化費用は計算できません。"), nil
	}
	if target.Slot == "" || target.Level <= 0 {
		return nil, unavailableCalculation("equipment_required", record.Entity.Title+"の部位・装備レベルを確認できないため、強化費用は計算できません。"), nil
	}
	if reason := engine.EquipmentReason(rule.ID, target); reason != "" {
		result := unavailableCalculation(reason, "対象装備のレベルに対応した強化表がないため、強化費用は計算できません。別レベルの表は流用しません。")
		identity := engine.Identity()
		result.result.Status = "blocked"
		result.result.RuleID, result.result.Version, result.result.SHA256 = rule.ID, identity.Version, identity.SHA256
		return nil, result, nil
	}
	return []knowledge.CalculationEquipment{target}, nil, nil
}
