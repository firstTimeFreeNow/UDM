package talewiki

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"math"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"testing"
)

func calculationFixture(t *testing.T) []byte {
	t.Helper()
	root := filepath.Join("..", "..", "..", "..", "..")
	out, err := exec.Command("python3", filepath.Join(root, "tests/talewiki/calculation_fixture.py")).CombinedOutput()
	if err != nil {
		t.Fatalf("fixture: %v %s", err, out)
	}
	return out
}
func TestCalculationSharedVectors(t *testing.T) {
	raw := calculationFixture(t)
	engine, err := NewCalculationEngine(raw)
	if err != nil {
		t.Fatal(err)
	}
	data, err := os.ReadFile(filepath.Join("..", "..", "..", "..", "..", "tools/talewiki/data/calc/vectors/engine.json"))
	if err != nil {
		t.Fatal(err)
	}
	var vectors struct {
		Cases []struct {
			ID      string         `json:"id"`
			RuleID  string         `json:"rule_id"`
			Inputs  map[string]any `json:"inputs"`
			Status  string         `json:"status"`
			Outputs map[string]any `json:"outputs"`
		} `json:"cases"`
	}
	if err := json.Unmarshal(data, &vectors); err != nil {
		t.Fatal(err)
	}
	if len(vectors.Cases) == 0 {
		t.Fatal("shared vectors must not be empty")
	}
	for _, c := range vectors.Cases {
		t.Run(c.ID, func(t *testing.T) {
			before, _ := json.Marshal(c.Inputs)
			r := engine.Calculate(c.RuleID, c.Inputs, CalculationEquipment{Slot: "武器", Level: 310})
			if r.Status != c.Status {
				t.Fatalf("status %s != %s (%v)", r.Status, c.Status, r.Reasons)
			}
			if r.Status != "ok" && len(r.Reasons) == 0 {
				t.Fatal("missing reason")
			}
			if r.Status == "blocked" {
				// A blocked rule reports its declared reasons. A ready rule
				// can still be blocked for one input combination outside
				// the verified coverage (enhancement crossing +11, inherit
				// above +11, a zero-percent relic difficulty, an unknown
				// recipe); that reports the generic unsupported reason,
				// not the rule's empty declared list.
				want := engine.rules[c.RuleID].BlockedReasons
				if engine.rules[c.RuleID].Status == "ready" {
					want = []string{"unsupported_or_unverified_definition"}
				}
				if !reflect.DeepEqual(r.Reasons, want) {
					t.Fatalf("blocked reasons %v != %v", r.Reasons, want)
				}
			}
			a, _ := json.Marshal(r.Outputs)
			b, _ := json.Marshal(c.Outputs)
			if string(a) != string(b) {
				t.Fatalf("outputs %s != %s", a, b)
			}
			if r.SHA256 != engine.Identity().SHA256 || r.Version != engine.Identity().Version {
				t.Fatal("missing identity")
			}
			after, _ := json.Marshal(c.Inputs)
			if string(before) != string(after) {
				t.Fatal("mutated inputs")
			}
			if !reflect.DeepEqual(r, engine.Calculate(c.RuleID, c.Inputs, CalculationEquipment{Slot: "武器", Level: 310})) {
				t.Fatal("not deterministic")
			}
		})
	}
}
func TestCalculationRejectsCorruptOrNonJPDocument(t *testing.T) {
	raw := calculationFixture(t)
	var doc CalculationDocument
	if json.Unmarshal(raw, &doc) != nil {
		t.Fatal("fixture")
	}
	doc.Payload += " "
	bad, _ := json.Marshal(doc)
	if _, err := NewCalculationEngine(bad); err == nil {
		t.Fatal("accepted hash mismatch")
	}
}

func TestCalculationUnverifiedMethodsAndNonfiniteInputs(t *testing.T) {
	raw := calculationFixture(t)
	engine, err := NewCalculationEngine(raw)
	if err != nil {
		t.Fatal(err)
	}
	for _, p := range []float64{math.NaN(), math.Inf(1), math.Inf(-1)} {
		if r := engine.Calculate("term:cumulative-probability", map[string]any{"probability": p, "trial_count": 1}); r.Status != "invalid_input" {
			t.Fatalf("nonfinite accepted %+v", r)
		}
	}
	var doc CalculationDocument
	_ = json.Unmarshal(raw, &doc)
	var payload map[string]any
	_ = json.Unmarshal([]byte(doc.Payload), &payload)
	parameters := payload["parameter_sets"].([]any)
	parameters[0].(map[string]any)["region"] = "kr_reference"
	modified, _ := json.Marshal(payload)
	doc.Payload = string(modified)
	sum := sha256.Sum256(modified)
	doc.SHA256 = hex.EncodeToString(sum[:])
	bad, _ := json.Marshal(doc)
	if _, err := NewCalculationEngine(bad); err == nil {
		t.Fatal("Korean defaults accepted")
	}
	for _, method := range []string{"eval", "unknown"} {
		_ = json.Unmarshal(raw, &doc)
		_ = json.Unmarshal([]byte(doc.Payload), &payload)
		for _, value := range payload["rules"].([]any) {
			rule := value.(map[string]any)
			if rule["id"] == "simulator:enhance" {
				rule["methods"].([]any)[0].(map[string]any)["type"] = method
			}
		}
		modified, _ = json.Marshal(payload)
		doc.Payload = string(modified)
		sum = sha256.Sum256(modified)
		doc.SHA256 = hex.EncodeToString(sum[:])
		bad, _ = json.Marshal(doc)
		e, err := NewCalculationEngine(bad)
		if err != nil {
			t.Fatal(err)
		}
		r := e.Calculate("simulator:enhance", map[string]any{"current_stage": 12, "target_stage": 13}, CalculationEquipment{Slot: "武器", Level: 310})
		if r.Status != "blocked" || len(r.Outputs) > 0 {
			t.Fatalf("unknown method calculated: %+v", r)
		}
	}
}

func TestEnhancementRequiresEligibleEquipment(t *testing.T) {
	engine, err := NewCalculationEngine(calculationFixture(t))
	if err != nil {
		t.Fatal(err)
	}
	inputs := map[string]any{"current_stage": 12, "target_stage": 13}
	cases := []struct {
		name   string
		target []CalculationEquipment
		reason string
	}{
		{"missing", nil, "equipment_required"},
		{"helm", []CalculationEquipment{{Slot: "兜", Level: 310}}, "equipment_not_supported"},
		{"shield", []CalculationEquipment{{Slot: "盾", Level: 310}}, "equipment_not_supported"},
		{"generic-defense", []CalculationEquipment{{Slot: "防具", Level: 310}}, "equipment_not_supported"},
		{"unknown-slot", []CalculationEquipment{{Level: 310}}, "equipment_required"},
		{"unknown-level", []CalculationEquipment{{Slot: "武器"}}, "equipment_required"},
		{"uncovered-level", []CalculationEquipment{{Slot: "鎧", Level: 300}}, "equipment_level_unavailable"},
		{"multiple", []CalculationEquipment{{Slot: "武器", Level: 310}, {Slot: "鎧", Level: 310}}, "equipment_required"},
		{"weapon", []CalculationEquipment{{Slot: "武器", Level: 310}}, ""},
		{"armor", []CalculationEquipment{{Slot: "鎧", Level: 310}}, ""},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			result := engine.Calculate("simulator:enhance", inputs, c.target...)
			if c.reason != "" {
				if result.Status != "blocked" || len(result.Outputs) != 0 || !reflect.DeepEqual(result.Reasons, []string{c.reason}) {
					t.Fatal(result)
				}
			} else if result.Status != "ok" || result.Outputs["expected_seed_cost"] != "93000000000.00" {
				t.Fatal(result)
			}
		})
	}
}
