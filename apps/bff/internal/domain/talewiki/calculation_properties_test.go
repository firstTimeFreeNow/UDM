package talewiki

import (
	"math"
	"math/big"
	"strconv"
	"testing"
)

func TestCumulativeMonotonicity(t *testing.T) {
	engine, err := NewCalculationEngine(calculationFixture(t))
	if err != nil {
		t.Fatal(err)
	}
	counts := []int64{0, 1, 2, 7, 100, 10000, 1000000000, 9007199254740991}
	previousByCount := make([]float64, len(counts))
	for _, p := range []float64{0, math.SmallestNonzeroFloat64, 1e-20, 1e-12, 1e-8, .01, .25, .5, .99, 1} {
		previous := 0.0
		for index, n := range counts {
			result := engine.Calculate("term:cumulative-probability", map[string]any{"probability": p, "trial_count": n})
			if result.Status != "ok" {
				t.Fatalf("p=%g n=%d: %+v", p, n, result)
			}
			value, err := strconv.ParseFloat(result.Outputs["cumulative_probability"].(string), 64)
			if err != nil || value < previous || value < previousByCount[index] || value > 1 {
				t.Fatalf("nonmonotone p=%g n=%d: %v", p, n, result)
			}
			previous, previousByCount[index] = value, value
		}
	}
}

func TestCumulativeEveryPrecisionAndExactMidpoints(t *testing.T) {
	for digits := 0; digits <= 12; digits++ {
		for n := uint64(1); n <= 20; n++ {
			// Exact powers of two supply an independent rational oracle. The
			// cases straddle both the small exact and enclosing interval paths.
			denominator := new(big.Int).Lsh(big.NewInt(1), uint(n))
			exact := new(big.Rat).SetFrac(new(big.Int).Sub(denominator, big.NewInt(1)), denominator)
			got := formatCumulative(big.NewRat(1, 2), n, digits)
			if got != exact.FloatString(digits) {
				t.Fatalf("n=%d digits=%d: %s", n, digits, got)
			}
		}
	}
}

func TestEtaAdditivityAcrossMaterialBoundaries(t *testing.T) {
	engine, err := NewCalculationEngine(calculationFixture(t))
	if err != nil {
		t.Fatal(err)
	}
	cuts := []int{1, 20, 21, 40, 41, 60, 61, 80, 81, 90, 91, 100}
	totals := map[string]*big.Int{"experience": new(big.Int), "seed_cost": new(big.Int)}
	materials := map[string]*big.Int{}
	for i := 1; i < len(cuts); i++ {
		r := engine.Calculate("calculator:eta", map[string]any{"current_level": cuts[i-1], "target_level": cuts[i]})
		if r.Status != "ok" {
			t.Fatal(r)
		}
		for key, total := range totals {
			value, ok := new(big.Int).SetString(r.Outputs[key].(string), 10)
			if !ok {
				t.Fatal(r)
			}
			total.Add(total, value)
		}
		for key, text := range r.Outputs["materials"].(map[string]string) {
			value, ok := new(big.Int).SetString(text, 10)
			if !ok {
				t.Fatal(r)
			}
			if materials[key] == nil {
				materials[key] = new(big.Int)
			}
			materials[key].Add(materials[key], value)
		}
	}
	entire := engine.Calculate("calculator:eta", map[string]any{"current_level": 1, "target_level": 100})
	if entire.Status != "ok" {
		t.Fatal(entire)
	}
	for key, total := range totals {
		if entire.Outputs[key] != total.String() {
			t.Fatal(key, entire)
		}
	}
	actual := entire.Outputs["materials"].(map[string]string)
	if len(actual) != len(materials) {
		t.Fatal("material keys differ")
	}
	for key, total := range materials {
		if actual[key] != total.String() {
			t.Fatal(key, entire)
		}
	}
}

func BenchmarkCumulativeProbability(b *testing.B) {
	for name, input := range map[string]struct {
		p string
		n uint64
	}{
		"rounding-boundary":    {"0.06376098137281204", 2},
		"large-trials":         {"0.00000000000000000001", 9007199254740991},
		"smallest-probability": {"5e-324", 9007199254740991},
	} {
		b.Run(name, func(b *testing.B) {
			p, err := rational(input.p)
			if err != nil {
				b.Fatal(err)
			}
			b.ReportAllocs()
			for b.Loop() {
				_ = formatCumulative(p, input.n, 6)
			}
		})
	}
}
