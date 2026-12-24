package talewiki

import (
	"context"
	knowledge "github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain/talewiki"
	"os/exec"
	"path/filepath"
	"testing"
)

type calculationReader struct {
	raw []byte
	err error
}

func (s calculationReader) CalculationDocument(context.Context) ([]byte, error) { return s.raw, s.err }
func TestCalculationUseCase(t *testing.T) {
	raw, err := exec.Command("python3", filepath.Join("..", "..", "..", "..", "..", "tests/talewiki/calculation_fixture.py")).CombinedOutput()
	if err != nil {
		t.Fatalf("fixture %v %s", err, raw)
	}
	ctx := context.Background()
	service := testService(&askStore{})
	result, err := service.Calculate(ctx, "calculator:eta", nil, nil)
	if err != nil || result.Status != "unavailable" {
		t.Fatalf("missing definitions: %+v %v", result, err)
	}
	service.WithCalculations(calculationReader{raw: raw})
	result, err = service.Calculate(ctx, "calculator:eta", map[string]any{"current_level": 1, "target_level": 2}, nil)
	if err != nil || result.Status != "ok" {
		t.Fatalf("calculate: %+v %v", result, err)
	}
	result, err = service.Calculate(ctx, "calculator:eta", map[string]any{}, nil)
	if err != nil || result.Status != "invalid_input" {
		t.Fatalf("normal input failure: %+v %v", result, err)
	}
	result, err = service.Calculate(ctx, "calculator:eta", nil, &knowledge.CalculationIdentity{Version: "other", SHA256: "other"})
	if err != nil || result.Status != "unavailable" {
		t.Fatalf("version: %+v %v", result, err)
	}
	service.WithCalculations(calculationReader{err: knowledge.Fail("UPSTREAM_UNAVAILABLE")})
	if _, err = service.Calculate(ctx, "calculator:eta", nil, nil); knowledge.CodeOf(err) != "UPSTREAM_UNAVAILABLE" {
		t.Fatal("reader error lost")
	}
	service.WithCalculations(calculationReader{raw: []byte(`{}`)})
	if _, err = service.Calculate(ctx, "calculator:eta", nil, nil); knowledge.CodeOf(err) != "UPSTREAM_UNAVAILABLE" {
		t.Fatal("corrupt catalog accepted")
	}
}

func TestInternalCalculationCannotBypassEquipmentEligibility(t *testing.T) {
	raw, err := exec.Command("python3", filepath.Join("..", "..", "..", "..", "..", "tests/talewiki/calculation_fixture.py")).CombinedOutput()
	if err != nil {
		t.Fatal(err)
	}
	service := testService(&askStore{}).WithCalculations(calculationReader{raw: raw})
	inputs := map[string]any{"current_stage": 12, "target_stage": 13}
	for _, target := range [][]knowledge.CalculationEquipment{nil, {{Slot: "兜", Level: 310}}, {{Slot: "鎧", Level: 300}}} {
		result, err := service.Calculate(context.Background(), "simulator:enhance", inputs, nil, target...)
		if err != nil || result.Status != "blocked" || len(result.Outputs) != 0 {
			t.Fatal(result, err)
		}
	}
}
