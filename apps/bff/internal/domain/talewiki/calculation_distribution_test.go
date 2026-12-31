package talewiki

import (
	"math"
	"strconv"
	"testing"
)

// Distribution outputs are filled only for declared output names: the
// minimal test definitions declare none, so their results keep the
// existing shape.
func TestDistributionOutputsOnlyWhenDeclared(t *testing.T) {
	engine := randomTrialTestEngine(t)
	result := engine.Calculate("term:cumulative-probability",
		map[string]any{"probability": 0.5, "trial_count": 10})
	if result.Status != "ok" {
		t.Fatal(result)
	}
	if _, ok := result.Outputs["trials_variance"]; ok {
		t.Fatalf("undeclared distribution output filled: %v", result.Outputs)
	}
}

func TestDistributionOutputsBernoulli(t *testing.T) {
	engine, err := NewCalculationEngine(calculationFixture(t))
	if err != nil {
		t.Fatal(err)
	}
	result := engine.Calculate("term:cumulative-probability", map[string]any{
		"probability": 0.5, "trial_count": 10, "cost_per_trial": 100, "budget": 1000,
	})
	if result.Status != "ok" {
		t.Fatal(result)
	}
	// Geometric p=0.5: variance (1-p)/p^2 = 2, quantiles 1/4/7, cost is
	// 100 per trial, successes over 10 trials variance 10*.5*.5 = 2.5.
	want := map[string]string{
		"trials_variance": "2.00", "trials_stddev": "1.41",
		"cost_variance": "20000.00", "cost_stddev": "141.42",
		"cost_for_50": "100", "cost_for_90": "400", "cost_for_99": "700",
		"successes_variance": "2.50", "successes_stddev": "1.58",
	}
	for name, value := range want {
		if result.Outputs[name] != value {
			t.Fatalf("%s = %v, want %s (all: %v)", name, result.Outputs[name], value, result.Outputs)
		}
	}
	// p=0: distribution values are infinity objects, successes variance 0.
	zero := engine.Calculate("term:cumulative-probability", map[string]any{
		"probability": 0.0, "trial_count": 10, "cost_per_trial": 100, "budget": 1000,
	})
	if zero.Status != "ok" {
		t.Fatal(zero)
	}
	for _, name := range []string{"trials_variance", "trials_stddev", "cost_variance", "cost_for_99"} {
		value, ok := zero.Outputs[name].(map[string]string)
		if !ok || value["kind"] != "infinity" {
			t.Fatalf("%s = %v, want infinity", name, zero.Outputs[name])
		}
	}
	if zero.Outputs["successes_variance"] != "0.00" {
		t.Fatalf("successes_variance = %v", zero.Outputs["successes_variance"])
	}
}

func TestDistributionOutputsLevelTransitionAndMarkov(t *testing.T) {
	engine, err := NewCalculationEngine(calculationFixture(t))
	if err != nil {
		t.Fatal(err)
	}
	equipment := CalculationEquipment{Slot: "武器", Level: 310}
	// Siena 0->3 stages p=1, 0.8, 0.6: variance 0 + .2/.64 + .4/.36.
	siena := engine.Calculate("simulator:siena",
		map[string]any{"current_stage": 0, "target_stage": 3})
	if siena.Status != "ok" || siena.Outputs["trials_variance"] != "1.42" {
		t.Fatalf("siena: %v", siena.Outputs)
	}
	// Enhancement +0..+11 is markov with zero seed cost.
	enhance := engine.Calculate("simulator:enhance",
		map[string]any{"current_stage": 0, "target_stage": 11}, equipment)
	if enhance.Status != "ok" {
		t.Fatal(enhance)
	}
	if enhance.Outputs["cost_for_50"] != "0" || enhance.Outputs["cost_variance"] != "0.00" {
		t.Fatalf("markov cost: %v", enhance.Outputs)
	}
	q50, _ := strconv.Atoi(enhance.Outputs["trials_for_50"].(string))
	q90, _ := strconv.Atoi(enhance.Outputs["trials_for_90"].(string))
	q99, _ := strconv.Atoi(enhance.Outputs["trials_for_99"].(string))
	if !(0 < q50 && q50 <= q90 && q90 <= q99) {
		t.Fatalf("markov quantiles %d %d %d", q50, q90, q99)
	}
	// Already at target: zero variance and quantiles.
	done := engine.Calculate("simulator:enhance",
		map[string]any{"current_stage": 11, "target_stage": 11}, equipment)
	if done.Outputs["trials_variance"] != "0.00" || done.Outputs["trials_for_99"] != "0" {
		t.Fatalf("done: %v", done.Outputs)
	}
	// Full ranges complete with sane ordering (binned cost DP path).
	for name, inputs := range map[string]map[string]any{
		"simulator:enhance": {"current_stage": 12, "target_stage": 15},
		"simulator:siena":   {"current_stage": 0, "target_stage": 10},
		"simulator:core": {"current_stage": 0, "target_stage": 24,
			"dungeon_category": 1, "core_class": 0, "slot_count": 6},
	} {
		result := engine.Calculate(name, inputs, equipment)
		if result.Status != "ok" {
			t.Fatalf("%s: %+v", name, result)
		}
		c50, _ := strconv.ParseFloat(result.Outputs["cost_for_50"].(string), 64)
		c90, _ := strconv.ParseFloat(result.Outputs["cost_for_90"].(string), 64)
		c99, _ := strconv.ParseFloat(result.Outputs["cost_for_99"].(string), 64)
		if !(0 < c50 && c50 <= c90 && c90 <= c99) {
			t.Fatalf("%s cost quantiles %v %v %v", name, c50, c90, c99)
		}
	}
}

func TestDistributionOutputsDeclaredRules(t *testing.T) {
	engine, err := NewCalculationEngine(calculationFixture(t))
	if err != nil {
		t.Fatal(err)
	}
	for _, ruleID := range []string{"calculator:encrypt", "calculator:weapon", "simulator:relic", "simulator:hammer"} {
		if !engine.SupportsRandomTrials(ruleID) {
			t.Fatalf("%s should support random trials", ruleID)
		}
	}
	weapon := engine.Calculate("calculator:weapon", map[string]any{
		"stage": 12, "series": 0, "main_stat": 100, "sub_stat": 50,
	})
	if weapon.Status != "ok" {
		t.Fatal(weapon)
	}
	d50, _ := strconv.ParseFloat(weapon.Outputs["damage_for_50"].(string), 64)
	d99, _ := strconv.ParseFloat(weapon.Outputs["damage_for_99"].(string), 64)
	minDamage, _ := strconv.ParseFloat(weapon.Outputs["min_damage"].(string), 64)
	maxDamage, _ := strconv.ParseFloat(weapon.Outputs["max_damage"].(string), 64)
	if d50 < minDamage || d99 > maxDamage || d50 > d99 {
		t.Fatalf("weapon quantiles %v %v range %v..%v", d50, d99, minDamage, maxDamage)
	}
	fixed := engine.Calculate("calculator:weapon", map[string]any{
		"stage": 11, "series": 2, "main_stat": 100, "sub_stat": 50,
	})
	if fixed.Outputs["damage_variance"] != "0.00" ||
		fixed.Outputs["damage_for_50"] != fixed.Outputs["min_damage"] {
		t.Fatalf("fixed weapon: %v", fixed.Outputs)
	}
	hammer := engine.Calculate("simulator:hammer", map[string]any{
		"target_kind": 0, "target_value": 6, "slot_count": 1, "lock_count": 0,
	})
	if hammer.Status != "ok" || hammer.Outputs["trials_for_50"] == nil {
		t.Fatalf("hammer: %v", hammer.Outputs)
	}
	relic := engine.Calculate("simulator:relic", map[string]any{
		"series": 0, "stage": 5, "difficulty": 10, "remaining_kinds": 3,
		"remaining_total": 12, "cost_per_trial": 5000000,
	})
	if relic.Status != "ok" || relic.Outputs["specific_trials_variance"] == nil ||
		relic.Outputs["trials_for_99_specific"] == nil {
		t.Fatalf("relic: %v", relic.Outputs)
	}
	encrypt := engine.Calculate("calculator:encrypt", map[string]any{
		"current_value": 0, "target_value": 140, "cap_value": 200, "mix_count": 4,
		"current_successes": 5, "eta_eligible": 1, "bianu_fee": 10000000,
		"discount": 0, "scroll_kind": 0, "scroll_price": 5000000, "eta_fee": 10000000,
		"current_scroll_kind": 5, "scroll_stat": 4, "current_scroll_stat": 5,
		"second_enabled": 0,
	})
	if encrypt.Status != "ok" || encrypt.Outputs["scroll_trials_variance"] == nil ||
		encrypt.Outputs["bianu_trials_variance"] == nil ||
		encrypt.Outputs["eta_trials_variance"] == nil ||
		encrypt.Outputs["cost_for_99"] == nil {
		t.Fatalf("encrypt: %v", encrypt.Outputs)
	}
}

func TestRandomTrialsRepeatedSamples(t *testing.T) {
	engine := randomTrialTestEngine(t)
	summary := engine.RunRandomTrialsRepeated("term:cumulative-probability",
		map[string]any{"probability": 0.5, "trial_count": 10}, "simulator", 10000, "1")
	if summary.Status != "ok" || summary.SampleCount == nil {
		t.Fatalf("repeated: %+v", summary)
	}
	count := *summary.SampleCount
	if count < 4000 || count > 6000 || *summary.CompletedSamples != count || *summary.LowSample {
		t.Fatalf("sample count %d", count)
	}
	if summary.Successes != 1 || summary.Trials < 1 || !summary.Completed {
		t.Fatalf("first sample fields: %+v", summary)
	}
	mean, _ := strconv.ParseFloat(*summary.SampleMean, 64)
	if math.Abs(mean-2) > 0.2 {
		t.Fatalf("sample mean %v", mean)
	}
	histogramTotal := 0
	for _, bin := range *summary.Histogram {
		histogramTotal += bin.Count
	}
	if histogramTotal != count || len(*summary.Histogram) != 20 {
		t.Fatalf("histogram %d bins total %d count %d", len(*summary.Histogram), histogramTotal, count)
	}
	if summary.Theoretical.TrialsVariance != "2.00" || summary.Theoretical.TrialsFor99 != "7" {
		t.Fatalf("theoretical distribution: %+v", summary.Theoretical)
	}
	// Same seed reproduces exactly.
	again := engine.RunRandomTrialsRepeated("term:cumulative-probability",
		map[string]any{"probability": 0.5, "trial_count": 10}, "simulator", 10000, "1")
	if *again.SampleCount != count || *again.SampleMean != *summary.SampleMean {
		t.Fatalf("seed did not reproduce: %+v vs %+v", again, summary)
	}
	// Single-run mode carries no sample fields and keeps its summary.
	single := engine.RunRandomTrials("term:cumulative-probability",
		map[string]any{"probability": 0.5, "trial_count": 10}, "chat", 10000, "1")
	if single.SampleCount != nil || single.Successes != 5164 {
		t.Fatalf("single-run changed: %+v", single)
	}
	// Caps: chat 10000, simulator 1000000.
	if SimulatorRandomTrialLimit != 1000000 || ChatRandomTrialLimit != 10000 {
		t.Fatal("random trial limits changed")
	}
	over := engine.RunRandomTrialsRepeated("term:cumulative-probability",
		map[string]any{"probability": 0.5, "trial_count": 10}, "chat", 10001, "1")
	if over.Status != "invalid_input" {
		t.Fatalf("chat over cap: %+v", over)
	}
	// Low sample flag and zero completed samples.
	rare := engine.RunRandomTrialsRepeated("term:cumulative-probability",
		map[string]any{"probability": 0.0001, "trial_count": 10}, "simulator", 100, "1")
	if rare.Status != "ok" || !*rare.LowSample {
		t.Fatalf("rare: %+v", rare)
	}
}

func TestRandomTrialsRepeatedWeaponAndMarkov(t *testing.T) {
	engine, err := NewCalculationEngine(calculationFixture(t))
	if err != nil {
		t.Fatal(err)
	}
	weapon := engine.RunRandomTrialsRepeated("calculator:weapon", map[string]any{
		"stage": 12, "series": 0, "main_stat": 100, "sub_stat": 50,
	}, "simulator", 1000, "7")
	if weapon.Status != "ok" || weapon.Kind != "weapon" ||
		*weapon.SampleCount != 1000 || weapon.Theoretical.DamageVariance == "" {
		t.Fatalf("weapon repeated: %+v", weapon)
	}
	// +10 -> +11 drops to +0 on failure, so use luck/protection and a
	// short range for a completable sample.
	markov := engine.RunRandomTrialsRepeated("simulator:enhance",
		map[string]any{"current_stage": 9, "target_stage": 10, "luck_stones": 5, "protection_tags": 5},
		"simulator", 100000, "7", CalculationEquipment{Slot: "武器", Level: 310})
	if markov.Status != "ok" || markov.Kind != "markov" || *markov.SampleCount == 0 ||
		markov.Successes != 1 {
		t.Fatalf("markov repeated: %+v", markov)
	}
	hammer := engine.RunRandomTrialsRepeated("simulator:hammer", map[string]any{
		"target_kind": 0, "target_value": 6, "slot_count": 1, "lock_count": 0,
	}, "simulator", 10000, "7")
	if hammer.Status != "ok" || hammer.Kind != "bernoulli" || *hammer.SampleCount == 0 {
		t.Fatalf("hammer repeated: %+v", hammer)
	}
}

