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
			r := engine.Calculate(c.RuleID, c.Inputs)
			if r.Status != c.Status {
				t.Fatalf("status %s != %s (%v)", r.Status, c.Status, r.Reasons)
			}
			if r.Status != "ok" && len(r.Reasons) == 0 {
				t.Fatal("missing reason")
			}
			if r.Status == "blocked" && !reflect.DeepEqual(r.Reasons, engine.rules[c.RuleID].BlockedReasons) {
				t.Fatal("blocked reason changed")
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
			if !reflect.DeepEqual(r, engine.Calculate(c.RuleID, c.Inputs)) {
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
		r := e.Calculate("simulator:enhance", map[string]any{"current_stage": 12, "target_stage": 13})
		if r.Status != "blocked" || len(r.Outputs) > 0 {
			t.Fatalf("unknown method calculated: %+v", r)
		}
	}
}
