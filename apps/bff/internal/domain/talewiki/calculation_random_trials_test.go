package talewiki

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"strconv"
	"strings"
	"testing"
)

func TestRandomTrialsSharedVectorsWithDistributedDefinitions(t *testing.T) {
	engine, err := NewCalculationEngine(calculationFixture(t))
	if err != nil {
		t.Fatal(err)
	}
	raw, err := os.ReadFile(filepath.Join("..", "..", "..", "..", "..", "tools/talewiki/data/calc/vectors/random-trials.json"))
	if err != nil {
		t.Fatal(err)
	}
	var fixture struct {
		Cases []struct {
			ID, Probability, Seed string
			Trials, Successes     int
			ExecutedTrials        int `json:"executed_trials"`
			Completed             bool
			Theoretical           map[string]any
		}
	}
	if err := json.Unmarshal(raw, &fixture); err != nil || len(fixture.Cases) == 0 {
		t.Fatalf("vectors: %v", err)
	}
	for _, example := range fixture.Cases {
		t.Run(example.ID, func(t *testing.T) {
			p, _ := strconv.ParseFloat(example.Probability, 64)
			ruleID := "term:cumulative-probability"
			inputs := map[string]any{"probability": p, "trial_count": float64(example.Trials)}
			switch {
			case strings.Contains(example.ID, "encrypt-eta"):
				ruleID = "simulator:encrypt"
				inputs = map[string]any{"mode": float64(1), "current_successes": float64(5), "trial_count": float64(example.Trials)}
			case strings.Contains(example.ID, "siena-option"):
				ruleID = "simulator:sienaaura"
				inputs = map[string]any{"target_option": "攻撃力増加", "existing_options": []any{}, "trial_count": float64(example.Trials)}
			case strings.HasPrefix(example.ID, "transition-siena-"):
				ruleID = "simulator:siena"
				inputs = map[string]any{"current_stage": float64(0), "target_stage": float64(3)}
			case strings.HasPrefix(example.ID, "transition-enhance-"):
				ruleID = "simulator:enhance"
				inputs = map[string]any{"current_stage": float64(12), "target_stage": float64(15)}
			case strings.HasPrefix(example.ID, "transition-core-"):
				ruleID = "simulator:core"
				inputs = map[string]any{"current_stage": float64(0), "target_stage": float64(5), "dungeon_category": float64(0), "core_class": float64(0)}
			}
			for _, surface := range []string{"chat", "simulator"} {
				result := engine.RunRandomTrials(ruleID, inputs, surface, example.Trials, example.Seed, CalculationEquipment{Slot: "武器", Level: 310})
				if result.Status != "ok" || result.Successes != example.Successes || result.Trials != example.ExecutedTrials || result.Completed != example.Completed {
					t.Fatalf("%s: %+v", surface, result)
				}
				encoded, err := json.Marshal(result.Theoretical)
				if err != nil {
					t.Fatal(err)
				}
				var actual map[string]any
				if err := json.Unmarshal(encoded, &actual); err != nil {
					t.Fatal(err)
				}
				if !reflect.DeepEqual(actual, example.Theoretical) {
					t.Fatalf("%s: theoretical %v != %v", surface, actual, example.Theoretical)
				}
			}
		})
	}
}

// Minimal ready definitions: cumulative probability, a negative-capable hit
// value, and a three-stage level transition. Expected trial summaries come
// from tools/talewiki/data/calc/vectors/random-trials.json, whose values are
// computed independently of both engines.
func randomTrialTestEngine(t *testing.T) *CalculationEngine {
	t.Helper()
	port := func(name, typ, unit string, min, max any) map[string]any {
		return map[string]any{"name": name, "type": typ, "unit": unit,
			"range":    map[string]any{"min": min, "max": max},
			"required": true, "default": nil, "repeated": false}
	}
	output := func(name, typ, unit string, digits int) map[string]any {
		return map[string]any{"name": name, "type": typ, "unit": unit,
			"rounding": map[string]any{"mode": "half_up", "digits": digits}}
	}
	payload, err := json.Marshal(map[string]any{
		"registry": []any{},
		"rules": []any{
			map[string]any{
				"id": "term:cumulative-probability", "status": "ready", "blocked_reasons": []any{},
				"assumption": false,
				"inputs": []any{port("probability", "decimal", "probability", 0, 1),
					port("trial_count", "integer", "trials", 0, nil)},
				"outputs": []any{output("cumulative_probability", "decimal", "probability", 6),
					output("expected_trials", "decimal_or_infinity", "trials", 2)},
				"prerequisites": []any{map[string]any{"status": "required",
					"condition": map[string]any{"type": "independent_constant_probability"}}},
				"methods": []any{
					map[string]any{"type": "cumulative_probability", "parameter_refs": []any{},
						"formula_refs": []any{}, "bindings": map[string]any{
							"probability": "input:probability", "trials": "input:trial_count",
							"output": "cumulative_probability"}},
					map[string]any{"type": "expectation", "parameter_refs": []any{},
						"formula_refs": []any{}, "bindings": map[string]any{
							"distribution": "geometric", "probability": "input:probability",
							"output": "expected_trials", "zero_probability": "infinity"}},
				},
			},
			map[string]any{
				"id": "calculator:hit", "status": "ready", "blocked_reasons": []any{},
				"assumption": false,
				"inputs": []any{port("final_dex", "integer", "DEX", nil, nil),
					port("hit_correction", "integer", "hit", nil, nil)},
				"outputs": []any{output("hit_value", "decimal", "hit", 0)},
				"prerequisites": []any{map[string]any{"status": "required",
					"condition": map[string]any{"type": "definition"}}},
				"methods": []any{map[string]any{"type": "linear_expression",
					"parameter_refs": []any{}, "formula_refs": []any{},
					"bindings": map[string]any{"output": "hit_value", "terms": []any{
						map[string]any{"input": "input:final_dex", "coefficient": 1},
						map[string]any{"input": "input:hit_correction", "coefficient": 1},
					}}}},
			},
			map[string]any{
				"id": "simulator:siena", "status": "ready", "blocked_reasons": []any{},
				"assumption": false,
				"inputs": []any{port("current_stage", "integer", "stage", 0, 10),
					port("target_stage", "integer", "stage", 0, 10)},
				"outputs": []any{output("expected_trials", "decimal", "trials", 2),
					output("expected_seed_cost", "decimal", "SEED", 2)},
				"prerequisites": []any{
					map[string]any{"status": "required", "condition": map[string]any{
						"type": "less_than_or_equal", "left": "input:current_stage",
						"right": "input:target_stage"}},
					map[string]any{"status": "required",
						"condition": map[string]any{"type": "independent_constant_probability"}},
				},
				"methods": []any{map[string]any{"type": "level_transition",
					"parameter_refs": []any{"jp:siena-amplification"}, "formula_refs": []any{},
					"bindings": map[string]any{
						"rows":             "jp:siena-amplification#/values/rows",
						"failure_behavior": "jp:siena-amplification#/values/failure_behavior",
						"from":             "input:current_stage", "to": "input:target_stage",
						"interval":           "from_inclusive_to_exclusive",
						"probability_field":  "probability",
						"cost_fields":        map[string]any{"expected_seed_cost": "seed_cost"},
						"attempts_output":    "expected_trials",
						"consume_on_failure": true, "discount": "none",
						"aggregate": "sum_geometric_expectations",
					}}},
			},
		},
		"parameter_sets": []any{map[string]any{
			"id": "jp:siena-amplification", "rule_id": "simulator:siena", "region": "jp",
			"status": "ready", "confidence": "observed", "field_confidence": map[string]any{},
			"values": map[string]any{"type": "siena_amplification", "failure_behavior": "retain_level",
				"rows": []any{
					map[string]any{"from": 0, "to": 1, "seed_cost": 100, "probability": "1"},
					map[string]any{"from": 1, "to": 2, "seed_cost": 110, "probability": "0.8"},
					map[string]any{"from": 2, "to": 3, "seed_cost": 121, "probability": "0.6"},
				}},
		}},
		"formulas": []any{},
	})
	if err != nil {
		t.Fatal(err)
	}
	sum := sha256.Sum256(payload)
	raw, err := json.Marshal(CalculationDocument{SchemaVersion: 1, Version: "test",
		SHA256: hex.EncodeToString(sum[:]), Payload: string(payload)})
	if err != nil {
		t.Fatal(err)
	}
	engine, err := NewCalculationEngine(raw)
	if err != nil {
		t.Fatal(err)
	}
	return engine
}

func TestRandomTrialsBernoulliSummary(t *testing.T) {
	engine := randomTrialTestEngine(t)
	if !engine.SupportsRandomTrials("term:cumulative-probability") ||
		engine.SupportsRandomTrials("calculator:hit") {
		t.Fatal("unexpected random-trial support")
	}
	summary := engine.RunRandomTrials("term:cumulative-probability",
		map[string]any{"probability": 0.5, "trial_count": 10}, "chat", 10000, "1")
	if summary.Status != "ok" || summary.Kind != "bernoulli" || summary.Region != "jp" ||
		summary.Successes != 5164 || summary.Trials != 10000 || !summary.Completed ||
		summary.Theoretical.Probability != "0.500000" ||
		summary.Theoretical.ExpectedSuccesses != "5000.000000" ||
		summary.Theoretical.ExpectedTrials != "2.00" {
		t.Fatalf("unexpected summary: %+v", summary)
	}
	// Same seed reproduces; over-cap and signed seeds are rejected.
	again := engine.RunRandomTrials("term:cumulative-probability",
		map[string]any{"probability": 0.5, "trial_count": 10}, "simulator", 10000, "1")
	if again.Successes != summary.Successes {
		t.Fatalf("seed did not reproduce: %+v", again)
	}
	for _, bad := range []struct {
		trials int
		seed   string
	}{{ChatRandomTrialLimit + 1, "1"}, {10, "+1"}, {10, ""}, {0, "1"}} {
		rejected := engine.RunRandomTrials("term:cumulative-probability",
			map[string]any{"probability": 0.5, "trial_count": 10}, "chat", bad.trials, bad.seed)
		if rejected.Status != "invalid_input" {
			t.Fatalf("trials=%d seed=%q: got %+v", bad.trials, bad.seed, rejected)
		}
	}
}

func TestRandomTrialsLevelTransitionAndUnsupported(t *testing.T) {
	engine := randomTrialTestEngine(t)
	summary := engine.RunRandomTrials("simulator:siena",
		map[string]any{"current_stage": 0, "target_stage": 3}, "simulator", 100, "1")
	if summary.Status != "ok" || summary.Kind != "level_transition" ||
		summary.Successes != 3 || summary.Trials != 4 || !summary.Completed ||
		summary.Theoretical.ExpectedTrials != "3.92" ||
		len(summary.Theoretical.StageProbabilities) != 3 {
		t.Fatalf("unexpected summary: %+v", summary)
	}
	unsupported := engine.RunRandomTrials("calculator:hit",
		map[string]any{"final_dex": 100, "hit_correction": -250}, "chat", 10, "1")
	if unsupported.Status != "blocked" ||
		len(unsupported.Reasons) != 1 || unsupported.Reasons[0] != "random_trials_not_supported" {
		t.Fatalf("unexpected unsupported result: %+v", unsupported)
	}
}

func TestNegativeHitValueFormatsLikeTypeScript(t *testing.T) {
	engine := randomTrialTestEngine(t)
	result := engine.Calculate("calculator:hit",
		map[string]any{"final_dex": 100, "hit_correction": -250})
	if result.Status != "ok" || result.Outputs["hit_value"] != "-150" {
		t.Fatalf("unexpected hit result: %+v", result)
	}
}
