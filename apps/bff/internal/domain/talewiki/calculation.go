package talewiki

// Pure calculation declarations and interpreter. No network, database, clock
// or numeric game constants are used by this file. Random trials use only a
// caller-supplied seed and the deterministic PRNG below, so the same
// definition, inputs and seed reproduce the summary.
import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"math"
	"math/big"
	"regexp"
	"strconv"
	"strings"
)

// CalculationEquipment is supplied by a caller after resolving one canonical
// item. It is execution context, never an LLM-extracted numeric input.
type CalculationEquipment struct {
	Slot  string
	Level int
}

type CalculationIdentity struct {
	Version string `json:"version"`
	SHA256  string `json:"sha256"`
}
type CalculationDocument struct {
	SchemaVersion int    `json:"schema_version"`
	Version       string `json:"version"`
	SHA256        string `json:"sha256"`
	Payload       string `json:"payload"`
}
type CalculationResult struct {
	Status  string         `json:"status"`
	RuleID  string         `json:"rule_id"`
	Version string         `json:"version"`
	SHA256  string         `json:"sha256"`
	Outputs map[string]any `json:"outputs"`
	Reasons []string       `json:"reasons"`
}

// Initial, adjustable random-trial caps. They are separate constants so the
// chat and simulator surfaces can be tuned independently after measurement;
// neither value is a measured optimum. Keep in sync with engine.ts.
const (
	ChatRandomTrialLimit      = 10000
	SimulatorRandomTrialLimit = 10000
)

// RandomTrialTheoretical carries the theoretical values a trial summary must
// always be shown next to. Probabilities are half_up to 6 digits, expected
// trial counts to 2 digits; ExpectedTrials is a string or {"kind":"infinity"}
// when a bernoulli probability is 0.
type RandomTrialTheoretical struct {
	Probability           string   `json:"probability,omitempty"`
	ExpectedSuccesses     string   `json:"expected_successes,omitempty"`
	CumulativeProbability string   `json:"cumulative_probability,omitempty"`
	ExpectedTrials        any      `json:"expected_trials,omitempty"`
	StageProbabilities    []string `json:"stage_probabilities,omitempty"`
}

// RandomTrialResult is a summary only; individual draws are never returned.
type RandomTrialResult struct {
	Status string `json:"status"`
	RuleID string `json:"rule_id"`
	// Only Japanese parameters are ever loaded; there is no Korean-reference mode.
	Region          string                 `json:"region"`
	Version         string                 `json:"version"`
	SHA256          string                 `json:"sha256"`
	Kind            string                 `json:"kind,omitempty"` // bernoulli | level_transition
	Seed            string                 `json:"seed"`           // normalized unsigned 64-bit decimal
	RequestedTrials int                    `json:"requested_trials"`
	Trials          int                    `json:"trials"` // draws executed; level transitions stop at the target
	Successes       int                    `json:"successes"`
	Completed       bool                   `json:"completed"`
	Theoretical     RandomTrialTheoretical `json:"theoretical"`
	Reasons         []string               `json:"reasons"`
}
type calculationPort struct {
	Name  string `json:"name"`
	Type  string `json:"type"`
	Unit  string `json:"unit"`
	Range *struct {
		Min *float64 `json:"min"`
		Max *float64 `json:"max"`
	} `json:"range"`
	Required bool            `json:"required"`
	// RequiredWhen makes an input applicable only when the selector input
	// equals the declared value; unrelated inputs may be absent and a
	// supplied unrelated value is ignored.
	RequiredWhen *struct {
		Input  string  `json:"input"`
		Equals float64 `json:"equals"`
	} `json:"required_when"`
	Default  json.RawMessage `json:"default"`
	Repeated bool            `json:"repeated"`
	Rounding *struct {
		Mode   string `json:"mode"`
		Digits *int   `json:"digits"`
	} `json:"rounding"`
}
type calculationCondition struct {
	Type   string   `json:"type"`
	Left   string   `json:"left"`
	Right  string   `json:"right"`
	Input  string   `json:"input"`
	Absent *float64 `json:"absent"`
}
type calculationBindings struct {
	Rows             string            `json:"rows"`
	From             string            `json:"from"`
	To               string            `json:"to"`
	Interval         string            `json:"interval"`
	Probability      string            `json:"probability"`
	Trials           string            `json:"trials"`
	Output           string            `json:"output"`
	Distribution     string            `json:"distribution"`
	ZeroProbability  string            `json:"zero_probability"`
	Aggregate        json.RawMessage   `json:"aggregate"`
	Outputs          []string          `json:"outputs"`
	ExtraOutputs     []string          `json:"extra_outputs"`
	CostPerTrial     string            `json:"cost_per_trial"`
	Budget           string            `json:"budget"`
	TargetBand       string            `json:"target_band"`
	OwnedSeed        string            `json:"owned_seed"`
	OwnedMaterials   string            `json:"owned_materials"`
	OtherCategory    string            `json:"other_category_multiplier_percent"`
	BaseAmount       string            `json:"base_amount"`
	DiscountPercent  string            `json:"discount_percent"`
	SlotCount        string            `json:"slot_count"`
	CurrentEnchant   string            `json:"current_enchant_value"`
	IsEffect         string            `json:"is_effect"`
	FailureBehavior  string            `json:"failure_behavior"`
	ProbabilityField string            `json:"probability_field"`
	CostFields       map[string]string `json:"cost_fields"`
	AttemptsOutput   string            `json:"attempts_output"`
	ConsumeOnFailure bool              `json:"consume_on_failure"`
	Discount         string            `json:"discount"`
	Modes            string            `json:"modes"`
	Mode             string            `json:"mode"`
	CurrentSuccesses string            `json:"current_successes"`
	Kind             string            `json:"kind"`
	EnchantTotal     string            `json:"enchant_total"`
	TargetLevel      string            `json:"target_level"`
	EnhancementStage string            `json:"enhancement_stage"`
	Target           string            `json:"target"`
	Existing         string            `json:"existing"`
	Blocks           string            `json:"blocks"`
	Buffs            string            `json:"buffs"`
	Formula          string            `json:"formula"`
	Inputs           map[string]string `json:"inputs"`
	Table            map[string]any    `json:"table"`
	Terms            []struct {
		Input       string `json:"input"`
		Coefficient int64  `json:"coefficient"`
	} `json:"terms"`
	ProbabilityFieldByInput *struct {
		Input  string   `json:"input"`
		Fields []string `json:"fields"`
	} `json:"probability_field_by_input"`
	CostTransformByInput *struct {
		Input      string   `json:"input"`
		Transforms []string `json:"transforms"`
	} `json:"cost_transform_by_input"`
}
type calculationMethod struct {
	Type          string              `json:"type"`
	ParameterRefs []string            `json:"parameter_refs"`
	FormulaRefs   []string            `json:"formula_refs"`
	Bindings      calculationBindings `json:"bindings"`
}
type calculationRule struct {
	ID             string              `json:"id"`
	Status         string              `json:"status"`
	BlockedReasons []string            `json:"blocked_reasons"`
	Assumption     bool                `json:"assumption"`
	Inputs         []calculationPort   `json:"inputs"`
	Outputs        []calculationPort   `json:"outputs"`
	Methods        []calculationMethod `json:"methods"`
	Prerequisites  []struct {
		Status    string               `json:"status"`
		Condition calculationCondition `json:"condition"`
	} `json:"prerequisites"`
}
type calculationParameter struct {
	ID              string             `json:"id"`
	RuleID          string             `json:"rule_id"`
	Region          string             `json:"region"`
	Status          string             `json:"status"`
	Confidence      string             `json:"confidence"`
	FieldConfidence map[string]*string `json:"field_confidence"`
	Values          map[string]any     `json:"values"`
}
type CalculationEngine struct {
	document   CalculationDocument
	rules      map[string]calculationRule
	parameters map[string]calculationParameter
}

func NewCalculationEngine(raw []byte) (*CalculationEngine, error) {
	var doc CalculationDocument
	if json.Unmarshal(raw, &doc) != nil || doc.SchemaVersion != 1 || doc.Version == "" {
		return nil, Fail("UPSTREAM_UNAVAILABLE")
	}
	sum := sha256.Sum256([]byte(doc.Payload))
	if hex.EncodeToString(sum[:]) != doc.SHA256 {
		return nil, Fail("UPSTREAM_UNAVAILABLE")
	}
	var payload struct {
		Rules      []calculationRule      `json:"rules"`
		Parameters []calculationParameter `json:"parameter_sets"`
	}
	dec := json.NewDecoder(strings.NewReader(doc.Payload))
	dec.UseNumber()
	if dec.Decode(&payload) != nil || len(payload.Rules) == 0 || len(payload.Parameters) == 0 {
		return nil, Fail("UPSTREAM_UNAVAILABLE")
	}
	engine := &CalculationEngine{doc, map[string]calculationRule{}, map[string]calculationParameter{}}
	for _, p := range payload.Parameters {
		if p.Region != "jp" || !strings.HasPrefix(p.ID, "jp:") {
			return nil, Fail("UPSTREAM_UNAVAILABLE")
		}
		if _, ok := engine.parameters[p.ID]; ok {
			return nil, Fail("UPSTREAM_UNAVAILABLE")
		}
		engine.parameters[p.ID] = p
	}
	for _, r := range payload.Rules {
		if _, ok := engine.rules[r.ID]; ok || r.ID == "" || (r.Status != "ready" && r.Status != "blocked") || (len(r.BlockedReasons) > 0) != (r.Status == "blocked") {
			return nil, Fail("UPSTREAM_UNAVAILABLE")
		}
		engine.rules[r.ID] = r
	}
	return engine, nil
}
func (e *CalculationEngine) Identity() CalculationIdentity {
	return CalculationIdentity{e.document.Version, e.document.SHA256}
}
func number(v any) (float64, error) {
	var f float64
	var err error
	switch v := v.(type) {
	case float64:
		f = v
	case int:
		f = float64(v)
	case int64:
		f = float64(v)
	case json.Number:
		f, err = v.Float64()
	default:
		return 0, errors.New("invalid number")
	}
	if err != nil || math.IsNaN(f) || math.IsInf(f, 0) || math.Abs(f) > 9007199254740991 {
		return 0, errors.New("invalid number")
	}
	return f, nil
}
func operand(ref string, inputs map[string]any) (float64, error) {
	if !strings.HasPrefix(ref, "input:") {
		return 0, errors.New("invalid operand")
	}
	return number(inputs[strings.TrimPrefix(ref, "input:")])
}

var calculationDecimal = regexp.MustCompile(`^[+-]?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]{1,3})?$`)

func rational(v any) (*big.Rat, error) {
	var text string
	switch v := v.(type) {
	case string:
		text = v
	case json.Number:
		if _, err := number(v); err != nil {
			return nil, err
		}
		text = string(v)
	case float64:
		text = strconv.FormatFloat(v, 'g', -1, 64)
	default:
		return nil, errors.New("invalid numeric literal")
	}
	if len(text) > 400 || !calculationDecimal.MatchString(text) {
		return nil, errors.New("invalid numeric literal")
	}
	mantissa, exponent := strings.ToLower(text), 0
	if parts := strings.SplitN(mantissa, "e", 2); len(parts) == 2 {
		mantissa = parts[0]
		exponent, _ = strconv.Atoi(parts[1])
	}
	if dot := strings.IndexByte(mantissa, '.'); dot >= 0 {
		exponent -= len(mantissa) - dot - 1
	}
	if exponent < -400 || exponent > 400 {
		return nil, errors.New("invalid exponent")
	}
	q, ok := new(big.Rat).SetString(text)
	if !ok || q.Sign() < 0 {
		return nil, errors.New("invalid numeric literal")
	}
	return q, nil
}
func validConfidence(v string) bool { return v == "confirmed" || v == "observed" }
func validateCalculationInputs(rule calculationRule, inputs map[string]any) error {
	if inputs == nil {
		return errors.New("missing/unknown input")
	}
	declared := map[string]bool{}
	for _, p := range rule.Inputs {
		declared[p.Name] = true
	}
	for name := range inputs {
		if !declared[name] {
			return errors.New("missing/unknown input")
		}
	}
	for _, p := range rule.Inputs {
		applicable := p.Required
		if p.RequiredWhen != nil {
			selector, err := number(inputs[p.RequiredWhen.Input])
			applicable = err == nil && selector == p.RequiredWhen.Equals
		}
		if !applicable {
			continue
		}
		if _, ok := inputs[p.Name]; !ok || string(p.Default) != "null" {
			return errors.New("invalid input")
		}
		if p.Type == "string" {
			var values []string
			if p.Repeated {
				raw, ok := inputs[p.Name].([]any)
				if !ok {
					return errors.New("invalid input")
				}
				for _, item := range raw {
					text, ok := item.(string)
					if !ok || strings.TrimSpace(text) == "" {
						return errors.New("invalid input")
					}
					values = append(values, text)
				}
			} else {
				text, ok := inputs[p.Name].(string)
				if !ok || strings.TrimSpace(text) == "" {
					return errors.New("invalid input")
				}
				values = []string{text}
			}
			seen := map[string]bool{}
			for _, value := range values {
				if seen[value] {
					return errors.New("invalid input")
				}
				seen[value] = true
			}
			continue
		}
		value, err := number(inputs[p.Name])
		if err != nil || p.Repeated || p.Range == nil || (p.Type != "integer" && p.Type != "decimal") || p.Type == "integer" && value != math.Trunc(value) {
			return errors.New("invalid input")
		}
		if p.Range.Min != nil && value < *p.Range.Min || p.Range.Max != nil && value > *p.Range.Max {
			return errors.New("input outside range")
		}
	}
	for _, p := range rule.Prerequisites {
		if p.Status != "required" {
			return errors.New("unknown premise")
		}
		switch p.Condition.Type {
		case "independent_constant_probability", "mode_applicability", "same_block_exclusive", "definition", "empty_repeated":
		case "less_than_or_equal":
			a, err := operand(p.Condition.Left, inputs)
			b, err2 := operand(p.Condition.Right, inputs)
			if err != nil || err2 != nil || a > b {
				return errors.New("reversed range")
			}
		case "equal_or_absent", "absent_together":
			a, err := operand(p.Condition.Left, inputs)
			b, err2 := operand(p.Condition.Right, inputs)
			if err != nil || err2 != nil || p.Condition.Absent == nil || *p.Condition.Absent != math.Trunc(*p.Condition.Absent) {
				return errors.New("unknown premise")
			}
			absent := *p.Condition.Absent
			holds := a == absent || a == b
			if p.Condition.Type == "absent_together" {
				holds = (a == absent) == (b == absent)
			}
			if !holds {
				return errors.New("premise not met")
			}
		default:
			return errors.New("unknown premise")
		}
	}
	return nil
}

// RequiresEquipment identifies methods whose table applies to equipment, rather
// than depending on a feature ID or an unchecked scope label.
func (e *CalculationEngine) RequiresEquipment(ruleID string) bool {
	for _, method := range e.rules[ruleID].Methods {
		for _, ref := range method.ParameterRefs {
			if e.parameters[ref].Values["type"] == "equipment_enhancement" {
				return true
			}
		}
	}
	return false
}

// EquipmentReason checks resolved item context independently of numeric inputs.
// Callers can reject an unsupported target before asking a model for numbers.
func (e *CalculationEngine) EquipmentReason(ruleID string, equipment ...CalculationEquipment) string {
	rule := e.rules[ruleID]
	if !e.RequiresEquipment(ruleID) {
		return ""
	}
	if len(equipment) != 1 || equipment[0].Slot == "" {
		return "equipment_required"
	}
	target := equipment[0]
	if target.Slot != "武器" && target.Slot != "鎧" {
		return "equipment_not_supported"
	}
	if target.Level <= 0 {
		return "equipment_required"
	}
	for _, method := range rule.Methods {
		for _, ref := range method.ParameterRefs {
			parameter := e.parameters[ref]
			if parameter.Values["type"] != "equipment_enhancement" {
				continue
			}
			level, err := number(parameter.Values["equipment_level"])
			if err != nil || level <= 0 || math.Trunc(level) != level || level != float64(target.Level) {
				return "equipment_level_unavailable"
			}
		}
	}
	return ""
}

func (e *CalculationEngine) Calculate(ruleID string, inputs map[string]any, equipment ...CalculationEquipment) CalculationResult {
	result, _ := e.calculateInternal(ruleID, inputs, equipment...)
	return result
}

func (e *CalculationEngine) calculateInternal(ruleID string, inputs map[string]any, equipment ...CalculationEquipment) (CalculationResult, *trialSpec) {
	result := CalculationResult{Status: "unavailable", RuleID: ruleID, Version: e.document.Version, SHA256: e.document.SHA256, Outputs: map[string]any{}, Reasons: []string{}}
	rule, ok := e.rules[ruleID]
	if !ok {
		result.Reasons = []string{"unknown_rule"}
		return result, nil
	}
	if rule.Status != "ready" {
		result.Status = "blocked"
		result.Reasons = append(result.Reasons, rule.BlockedReasons...)
		return result, nil
	}
	if validateCalculationInputs(rule, inputs) != nil {
		result.Status = "invalid_input"
		result.Reasons = []string{"invalid_input"}
		return result, nil
	}
	if reason := e.EquipmentReason(rule.ID, equipment...); reason != "" {
		result.Status = "blocked"
		result.Reasons = []string{reason}
		return result, nil
	}
	outputs, spec, err := e.calculateRule(rule, inputs)
	if err != nil {
		// A conflicting or unknown buff name is the caller's input
		// error, not an unsupported definition.
		if err.Error() == "buff_conflict_or_unknown" || err.Error() == "invalid_hammer_input" {
			result.Status = "invalid_input"
			result.Reasons = []string{"invalid_input"}
		} else {
			result.Status = "blocked"
			result.Reasons = []string{"unsupported_or_unverified_definition"}
		}
		return result, nil
	}
	result.Status = "ok"
	result.Outputs = outputs
	return result, spec
}

// trialSpec is the probability derived while computing the theoretical
// outputs, reused by RunRandomTrials so trials never re-derive it by a
// second path.
type trialSpec struct {
	kind           string // bernoulli | level_transition
	probability    *big.Rat
	probabilities  []*big.Rat
	expectedTrials *big.Rat
}

// splitmix64. Identical arithmetic in engine.ts (explicit BigInt masking
// there, uint64 overflow here); seed 0 yields 0xe220a8397b1dcdaf first.
type splitmix64 struct{ state uint64 }

func (r *splitmix64) next() uint64 {
	r.state += 0x9e3779b97f4a7c15
	z := r.state
	z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9
	z = (z ^ (z >> 27)) * 0x94d049bb133111eb
	return z ^ (z >> 31)
}

// drawSucceeds is the exact success test without floating point:
// draw/2^64 < p, compared as draw*denominator < numerator*2^64.
func drawSucceeds(draw uint64, p *big.Rat) bool {
	left := new(big.Int).Mul(new(big.Int).SetUint64(draw), p.Denom())
	right := new(big.Int).Lsh(p.Num(), 64)
	return left.Cmp(right) < 0
}

var randomTrialMethods = map[string]bool{
	"cumulative_probability": true, "expectation": true,
	"encrypt_probability": true, "exclusive_draw": true, "level_transition": true,
}

// SupportsRandomTrials reports ready rules whose probability this engine can
// derive. Inputs and equipment context are still validated by
// RunRandomTrials itself.
func (e *CalculationEngine) SupportsRandomTrials(ruleID string) bool {
	rule, ok := e.rules[ruleID]
	if !ok || rule.Status != "ready" || len(rule.Methods) == 0 {
		return false
	}
	for _, method := range rule.Methods {
		if !randomTrialMethods[method.Type] {
			return false
		}
	}
	return true
}

// RunRandomTrials executes at most the surface cap of seeded draws and
// returns only the summary plus theoretical values. surface is "chat" or
// "simulator"; seed is an unsigned 64-bit decimal string, matching engine.ts.
func (e *CalculationEngine) RunRandomTrials(ruleID string, inputs map[string]any, surface string, trials int, seed string, equipment ...CalculationEquipment) RandomTrialResult {
	return e.RunRandomTrialsWithLimit(ruleID, inputs, surface, trials, seed, 0, equipment...)
}

// RunRandomTrialsWithLimit is RunRandomTrials with a caller-configured cap.
// A positive limit replaces the surface default, so the configured chat cap
// is the effective cap instead of a second, ignored setting.
func (e *CalculationEngine) RunRandomTrialsWithLimit(ruleID string, inputs map[string]any, surface string, trials int, seed string, limitOverride int, equipment ...CalculationEquipment) RandomTrialResult {
	summary := RandomTrialResult{
		Status: "unavailable", RuleID: ruleID, Region: "jp",
		Version: e.document.Version, SHA256: e.document.SHA256,
		Seed: seed, RequestedTrials: trials, Reasons: []string{},
	}
	rule, ok := e.rules[ruleID]
	if !ok {
		summary.Reasons = []string{"unknown_rule"}
		return summary
	}
	if rule.Status != "ready" {
		summary.Status = "blocked"
		summary.Reasons = append(summary.Reasons, rule.BlockedReasons...)
		return summary
	}
	limit := 0
	switch surface {
	case "chat":
		limit = ChatRandomTrialLimit
	case "simulator":
		limit = SimulatorRandomTrialLimit
	}
	if limitOverride > 0 && limit != 0 {
		limit = limitOverride
	}
	// Digits only, matching engine.ts: ParseUint alone would accept a sign.
	seedDigits := seed != ""
	for _, c := range seed {
		if c < '0' || c > '9' {
			seedDigits = false
		}
	}
	seedValue, seedErr := strconv.ParseUint(seed, 10, 64)
	if limit == 0 || !seedDigits || seedErr != nil || trials < 1 || trials > limit {
		summary.Status = "invalid_input"
		summary.Reasons = []string{"invalid_input"}
		return summary
	}
	summary.Seed = strconv.FormatUint(seedValue, 10)
	result, spec := e.calculateInternal(ruleID, inputs, equipment...)
	if result.Status != "ok" {
		summary.Status = result.Status
		summary.Reasons = append(summary.Reasons, result.Reasons...)
		return summary
	}
	if spec == nil {
		summary.Status = "blocked"
		summary.Reasons = []string{"random_trials_not_supported"}
		return summary
	}
	rng := &splitmix64{state: seedValue}
	summary.Kind = spec.kind
	if spec.kind == "bernoulli" {
		for i := 0; i < trials; i++ {
			if drawSucceeds(rng.next(), spec.probability) {
				summary.Successes++
			}
		}
		summary.Trials = trials
		summary.Completed = true
		expected := new(big.Rat).Mul(spec.probability, new(big.Rat).SetInt64(int64(trials)))
		summary.Theoretical.Probability = spec.probability.FloatString(6)
		summary.Theoretical.ExpectedSuccesses = expected.FloatString(6)
		summary.Theoretical.CumulativeProbability = formatCumulative(spec.probability, uint64(trials), 6)
		if spec.probability.Sign() == 0 {
			summary.Theoretical.ExpectedTrials = map[string]string{"kind": "infinity"}
		} else {
			summary.Theoretical.ExpectedTrials = new(big.Rat).Inv(spec.probability).FloatString(2)
		}
	} else {
		// Failure retains the stage (already enforced for the theoretical
		// result); a success advances one stage. Stop as soon as the target
		// stage is reached, so Trials can be below the requested budget.
		for summary.Trials < trials && summary.Successes < len(spec.probabilities) {
			summary.Trials++
			if drawSucceeds(rng.next(), spec.probabilities[summary.Successes]) {
				summary.Successes++
			}
		}
		summary.Completed = summary.Successes == len(spec.probabilities)
		summary.Theoretical.ExpectedTrials = spec.expectedTrials.FloatString(2)
		for _, probability := range spec.probabilities {
			summary.Theoretical.StageProbabilities = append(summary.Theoretical.StageProbabilities, probability.FloatString(6))
		}
	}
	summary.Status = "ok"
	return summary
}

type calculationValue struct {
	scalar      *big.Rat
	record      map[string]*big.Rat
	infinity    bool
	probability *big.Rat
	trials      uint64
}

// formatCumulative certifies the final rounding with outward integer bounds.
// There is no floating-point approximation or intermediate rounded result.
func formatCumulative(p *big.Rat, trials uint64, digits int) string {
	one := big.NewInt(1)
	if trials == 0 || p.Sign() == 0 {
		return new(big.Rat).FloatString(digits)
	}
	if p.Cmp(big.NewRat(1, 1)) == 0 {
		return big.NewRat(1, 1).FloatString(digits)
	}
	q := new(big.Int).Sub(p.Denom(), p.Num())
	if trials <= uint64(digits+1) {
		// For decimal p, a midpoint's reduced denominator divides 2*10^digits.
		// Thus an exact midpoint requires n <= digits+1. Handle every tie exactly.
		n := new(big.Int).SetUint64(trials)
		d := new(big.Int).Exp(p.Denom(), n, nil)
		numerator := new(big.Int).Sub(d, new(big.Int).Exp(q, n, nil))
		return new(big.Rat).SetFrac(numerator, d).FloatString(digits)
	}
	for precision := int64(32); ; precision *= 2 {
		scale := new(big.Int).Exp(big.NewInt(10), big.NewInt(precision), nil)
		ceil := func(a, divisor *big.Int) *big.Int {
			return new(big.Int).Quo(new(big.Int).Add(a, new(big.Int).Sub(divisor, one)), divisor)
		}
		base := new(big.Int).Mul(q, scale)
		lower, upper := new(big.Int).Quo(base, p.Denom()), ceil(base, p.Denom())
		low, high := new(big.Int).Set(scale), new(big.Int).Set(scale)
		for exponent := trials; exponent > 0; exponent /= 2 {
			if exponent%2 != 0 {
				low = new(big.Int).Quo(new(big.Int).Mul(low, lower), scale)
				high = ceil(new(big.Int).Mul(high, upper), scale)
			}
			lower = new(big.Int).Quo(new(big.Int).Mul(lower, lower), scale)
			upper = ceil(new(big.Int).Mul(upper, upper), scale)
		}
		a := new(big.Rat).SetFrac(new(big.Int).Sub(scale, high), scale).FloatString(digits)
		b := new(big.Rat).SetFrac(new(big.Int).Sub(scale, low), scale).FloatString(digits)
		if a == b {
			return a
		}
		// The exact result is enclosed. Outside the ties handled above,
		// refining the bounds eventually determines a unique rounded value.
	}
}

// trialsFor returns ceil(log(1-q)/log(1-p)); nil means infinity (p=0).
func trialsFor(p *big.Rat, q float64) *big.Rat {
	if p.Sign() <= 0 {
		return nil
	}
	if p.Cmp(big.NewRat(1, 1)) >= 0 {
		return big.NewRat(1, 1)
	}
	pf, _ := p.Float64()
	if pf >= 0.5 {
		n := math.Ceil(math.Log(1-q)/math.Log1p(-pf) - 1e-12)
		if n < 1 {
			n = 1
		}
		return new(big.Rat).SetInt64(int64(n))
	}
	// Rational form so tiny probabilities stay exact in both engines:
	// n = ceil(C / (p * (1 + p/2 + p^2/3 + ... + p^6/7))), C = -log(1-q).
	constants := map[float64]*big.Rat{
		0.5:  new(big.Rat).SetFrac(big.NewInt(693147180559945309), big.NewInt(1000000000000000000)),
		0.9:  new(big.Rat).SetFrac(big.NewInt(2302585092994045684), big.NewInt(1000000000000000000)),
		0.99: new(big.Rat).SetFrac(big.NewInt(4605170185988091368), big.NewInt(1000000000000000000)),
	}
	factor := big.NewRat(1, 1)
	power := big.NewRat(1, 1)
	for k := int64(1); k <= 6; k++ {
		power.Mul(power, p)
		factor.Add(factor, new(big.Rat).Quo(power, new(big.Rat).SetInt64(k+1)))
	}
	ratio := new(big.Rat).Quo(constants[q], new(big.Rat).Mul(p, factor))
	n := new(big.Int).Quo(new(big.Int).Add(ratio.Num(), new(big.Int).Sub(ratio.Denom(), big.NewInt(1))), ratio.Denom())
	if n.Sign() <= 0 {
		n = big.NewInt(1)
	}
	return new(big.Rat).SetInt(n)
}

func (e *CalculationEngine) calculateRule(rule calculationRule, inputs map[string]any) (map[string]any, *trialSpec, error) {
	fail := errors.New("unsupported or unverified definition")
	// A ready assumption-based rule is an unknown premise: the generated
	// document validator rejects it, so neither engine computes it even if
	// such a document is delivered.
	if rule.Assumption || len(rule.Methods) == 0 || len(rule.Prerequisites) == 0 {
		return nil, nil, fail
	}
	values := map[string]calculationValue{}
	// A rule whose methods disagree on the probability gets no spec (trials
	// blocked) without affecting the theoretical result.
	var spec *trialSpec
	specConflict := false
	recordSpec := func(next *trialSpec) {
		if specConflict {
			return
		}
		if spec == nil {
			spec = next
			return
		}
		if spec.kind != "bernoulli" || next.kind != "bernoulli" || spec.probability.Cmp(next.probability) != 0 {
			spec = nil
			specConflict = true
		}
	}
	for _, m := range rule.Methods {
		if len(m.FormulaRefs) > 0 {
			return nil, nil, fail
		}
		for _, ref := range m.ParameterRefs {
			p, ok := e.parameters[ref]
			if !ok || p.RuleID != rule.ID || p.Status != "ready" || !validConfidence(p.Confidence) {
				return nil, nil, fail
			}
			for _, c := range p.FieldConfidence {
				if c == nil || !validConfidence(*c) {
					return nil, nil, fail
				}
			}
		}
		b := m.Bindings
		switch m.Type {
		case "cumulative_probability", "expectation":
			if len(m.ParameterRefs) != 0 {
				return nil, nil, fail
			}
			p, err := operand(b.Probability, inputs)
			if err != nil || p < 0 || p > 1 {
				return nil, nil, fail
			}
			if q, err := rational(p); err == nil {
				recordSpec(&trialSpec{kind: "bernoulli", probability: q})
			}
			if m.Type == "expectation" {
				if b.Distribution != "geometric" || b.ZeroProbability != "infinity" {
					return nil, nil, fail
				}
				if p == 0 {
					values[b.Output] = calculationValue{infinity: true}
				} else {
					q, err := rational(p)
					if err != nil {
						return nil, nil, err
					}
					values[b.Output] = calculationValue{scalar: new(big.Rat).Inv(q)}
				}
			} else {
				n, err := operand(b.Trials, inputs)
				if err != nil || n < 0 || n != math.Trunc(n) {
					return nil, nil, fail
				}
				q, err := rational(p)
				if err != nil {
					return nil, nil, err
				}
				values[b.Output] = calculationValue{probability: q, trials: uint64(n)}
				if len(b.ExtraOutputs) == 6 {
					values[b.ExtraOutputs[0]] = calculationValue{scalar: new(big.Rat).Mul(q, new(big.Rat).SetInt64(int64(n)))}
					for i, quantile := range []float64{0.5, 0.9, 0.99} {
						if v := trialsFor(q, quantile); v != nil {
							values[b.ExtraOutputs[1+i]] = calculationValue{scalar: v}
						} else {
							values[b.ExtraOutputs[1+i]] = calculationValue{infinity: true}
						}
					}
					cost, costErr := operand(b.CostPerTrial, inputs)
					budget, budgetErr := operand(b.Budget, inputs)
					affordable := int64(0)
					if costErr == nil && budgetErr == nil && cost > 0 {
						affordable = int64(budget / cost)
					}
					values[b.ExtraOutputs[4]] = calculationValue{scalar: new(big.Rat).SetInt64(affordable)}
					values[b.ExtraOutputs[5]] = calculationValue{probability: q, trials: uint64(affordable)}
				}
			}
		case "table_lookup", "level_transition":
			if len(m.ParameterRefs) != 1 {
				return nil, nil, fail
			}
			parameter := e.parameters[m.ParameterRefs[0]]
			if b.Rows != parameter.ID+"#/values/rows" || b.Interval != "from_inclusive_to_exclusive" {
				return nil, nil, fail
			}
			rows, ok := parameter.Values["rows"].([]any)
			if !ok || len(rows) == 0 {
				return nil, nil, fail
			}
			from, err := operand(b.From, inputs)
			to, err2 := operand(b.To, inputs)
			if err != nil || err2 != nil || from > to {
				return nil, nil, fail
			}
			first, ok := rows[0].(map[string]any)
			if !ok {
				return nil, nil, fail
			}
			last, ok := rows[len(rows)-1].(map[string]any)
			if !ok {
				return nil, nil, fail
			}
			lo, err := number(first["from"])
			hi, err2 := number(last["to"])
			lowEnhance := parameter.Values["type"] == "equipment_enhancement" && to <= 11
			if err != nil || err2 != nil || (!lowEnhance && (from < lo || to > hi)) {
				return nil, nil, fail
			}
			selected := []map[string]any{}
			for _, raw := range rows {
				row, ok := raw.(map[string]any)
				if !ok {
					return nil, nil, fail
				}
				a, err := number(row["from"])
				z, err2 := number(row["to"])
				if err != nil || err2 != nil {
					return nil, nil, fail
				}
				if a >= from && z <= to {
					if a != from+float64(len(selected)) || z != a+1 {
						return nil, nil, fail
					}
					selected = append(selected, row)
				}
			}
			if !lowEnhance && float64(len(selected)) != to-from {
				return nil, nil, fail
			}
			if m.Type == "table_lookup" {
				if parameter.Values["type"] != "eta_growth" || parameter.Values["failure_behavior"] != "not_applicable" {
					return nil, nil, fail
				}
				var aggregate []string
				if json.Unmarshal(b.Aggregate, &aggregate) != nil || len(aggregate) != len(b.Outputs) {
					return nil, nil, fail
				}
				for i, field := range aggregate {
					if field != b.Outputs[i] {
						return nil, nil, fail
					}
					value := calculationValue{scalar: new(big.Rat)}
					for _, row := range selected {
						if items, ok := row[field].(map[string]any); ok {
							if value.record == nil {
								value.record = map[string]*big.Rat{}
								value.scalar = nil
							}
							for name, n := range items {
								q, err := rational(n)
								if err != nil {
									return nil, nil, err
								}
								if value.record[name] == nil {
									value.record[name] = new(big.Rat)
								}
								value.record[name].Add(value.record[name], q)
							}
						} else {
							if value.scalar == nil {
								return nil, nil, fail
							}
							q, err := rational(row[field])
							if err != nil {
								return nil, nil, err
							}
							value.scalar.Add(value.scalar, q)
						}
					}
					values[field] = value
				}
				if len(selected) == 0 {
					for _, port := range rule.Outputs {
						if port.Type == "record" {
							values[port.Name] = calculationValue{record: map[string]*big.Rat{}}
						}
					}
				}
				if len(b.ExtraOutputs) == 2 {
					ownedSeed, _ := operand(b.OwnedSeed, inputs)
					shortageSeed := new(big.Rat).Sub(values["seed_cost"].scalar, new(big.Rat).SetInt64(int64(ownedSeed)))
					if shortageSeed.Sign() < 0 {
						shortageSeed = new(big.Rat)
					}
					values[b.ExtraOutputs[0]] = calculationValue{scalar: shortageSeed}
					owned := map[string]int64{}
					if entries, ok := inputs["owned_materials"].([]any); ok {
						for _, raw := range entries {
							entry, ok := raw.(string)
							if !ok {
								return nil, nil, fail
							}
							parts := strings.Split(entry, "=")
							if len(parts) != 2 {
								return nil, nil, fail
							}
							qty, err := strconv.ParseInt(parts[1], 10, 64)
							if err != nil || qty < 0 {
								return nil, nil, fail
							}
							owned[parts[0]] = qty
						}
					}
					shortage := map[string]*big.Rat{}
					for name, qty := range values["materials"].record {
						diff := qty.Num().Int64() - owned[name]
						if diff < 0 {
							diff = 0
						}
						shortage[name] = big.NewRat(diff, 1)
					}
					values[b.ExtraOutputs[1]] = calculationValue{record: shortage}
				}
			} else if lowEnhance {
				// +0〜+11: 韓国版で確認した仕様に基づく成功率・下落モデル。
				basePercent := []int64{100, 70, 50, 30, 20, 10, 7, 7, 5, 5, 5}
				dropTo := []int{0, 0, 0, 0, 0, 0, 0, 6, 6, 6, 0}
				luck, _ := operand("input:luck_stones", inputs)
				tags, _ := operand("input:protection_tags", inputs)
				if luck < 0 || luck > 5 || tags < 0 || tags > 5 || luck != math.Trunc(luck) || tags != math.Trunc(tags) {
					return nil, nil, fail
				}
				expected := new(big.Rat)
				if from < to {
					n := int(to)
					matrix := make([][]*big.Rat, n)
					rhs := make([]*big.Rat, n)
					for i := 0; i < n; i++ {
						row := make([]*big.Rat, n)
						for j := range row {
							row[j] = new(big.Rat)
						}
						percent := basePercent[i] + int64(luck)
						if percent > 100 {
							percent = 100
						}
						prob := big.NewRat(percent, 100)
						failProb := new(big.Rat).Sub(big.NewRat(1, 1), prob)
						row[i].SetInt64(1)
						if i+1 < n {
							row[i+1].Sub(row[i+1], prob)
						}
						if i >= 7 {
							drop := new(big.Rat).Mul(failProb, big.NewRat(int64(10-tags), 10))
							row[dropTo[i]].Sub(row[dropTo[i]], drop)
							row[i].Sub(row[i], new(big.Rat).Sub(failProb, drop))
						} else {
							row[i].Sub(row[i], failProb)
						}
						matrix[i] = row
						rhs[i] = big.NewRat(1, 1)
					}
					for c := 0; c < n; c++ {
						pivot := c
						for pivot < n && matrix[pivot][c].Sign() == 0 {
							pivot++
						}
						if pivot == n {
							return nil, nil, fail
						}
						matrix[c], matrix[pivot] = matrix[pivot], matrix[c]
						rhs[c], rhs[pivot] = rhs[pivot], rhs[c]
						for r2 := 0; r2 < n; r2++ {
							if r2 == c || matrix[r2][c].Sign() == 0 {
								continue
							}
							factor := new(big.Rat).Quo(matrix[r2][c], matrix[c][c])
							for j := 0; j < n; j++ {
								matrix[r2][j].Sub(matrix[r2][j], new(big.Rat).Mul(factor, matrix[c][j]))
							}
							rhs[r2].Sub(rhs[r2], new(big.Rat).Mul(factor, rhs[c]))
						}
					}
					expected.Quo(rhs[int(from)], matrix[int(from)][int(from)])
				}
				values[b.AttemptsOutput] = calculationValue{scalar: expected}
				for name := range b.CostFields {
					values[name] = calculationValue{scalar: new(big.Rat)}
				}
				if len(b.ExtraOutputs) == 3 {
					values[b.ExtraOutputs[0]] = calculationValue{scalar: new(big.Rat)}
					values[b.ExtraOutputs[1]] = calculationValue{scalar: big.NewRat(int64(to-from), 1)}
					nextProb := new(big.Rat)
					if from < to {
						percent := basePercent[int(from)] + int64(luck)
						if percent > 100 {
							percent = 100
						}
						nextProb.SetInt64(percent)
					}
					values[b.ExtraOutputs[2]] = calculationValue{scalar: nextProb}
				}
				probabilities := []*big.Rat{}
				if from < to {
					percent := basePercent[int(from)] + int64(luck)
					if percent > 100 {
						percent = 100
					}
					probabilities = append(probabilities, big.NewRat(percent, 100))
				}
				recordSpec(&trialSpec{kind: "level_transition", probabilities: probabilities, expectedTrials: new(big.Rat).Set(expected)})
			} else {
				var aggregate string
				if (parameter.Values["type"] != "equipment_enhancement" && parameter.Values["type"] != "siena_amplification" && parameter.Values["type"] != "core_enhancement") || parameter.Values["failure_behavior"] != "retain_level" || b.FailureBehavior != parameter.ID+"#/values/failure_behavior" || !b.ConsumeOnFailure || b.Discount != "none" || json.Unmarshal(b.Aggregate, &aggregate) != nil || aggregate != "sum_geometric_expectations" {
					return nil, nil, fail
				}
				totals := map[string]*big.Rat{b.AttemptsOutput: new(big.Rat)}
				for name := range b.CostFields {
					totals[name] = new(big.Rat)
				}
				probabilityField := b.ProbabilityField
				if b.ProbabilityFieldByInput != nil {
					selector, err := operand(b.ProbabilityFieldByInput.Input, inputs)
					if err != nil || selector != math.Trunc(selector) || int(selector) < 0 || int(selector) >= len(b.ProbabilityFieldByInput.Fields) {
						return nil, nil, fail
					}
					probabilityField = b.ProbabilityFieldByInput.Fields[int(selector)]
				}
				costTransform := "none"
				if b.CostTransformByInput != nil {
					selector, err := operand(b.CostTransformByInput.Input, inputs)
					if err != nil || selector != math.Trunc(selector) || int(selector) < 0 || int(selector) >= len(b.CostTransformByInput.Transforms) {
						return nil, nil, fail
					}
					costTransform = b.CostTransformByInput.Transforms[int(selector)]
				}
				if costTransform != "none" && costTransform != "floor_half" {
					return nil, nil, fail
				}
				stageProbabilities := []*big.Rat{}
				for _, row := range selected {
					prob, ok := row[probabilityField].(string)
					if !ok {
						return nil, nil, fail
					}
					p, err := rational(prob)
					if err != nil || p.Sign() <= 0 || p.Cmp(big.NewRat(1, 1)) > 0 {
						return nil, nil, fail
					}
					stageProbabilities = append(stageProbabilities, new(big.Rat).Set(p))
					trials := new(big.Rat).Inv(p)
					totals[b.AttemptsOutput].Add(totals[b.AttemptsOutput], trials)
					for name, field := range b.CostFields {
						cost, err := number(row[field])
						if err != nil || cost < 0 || cost != math.Trunc(cost) {
							return nil, nil, fail
						}
						if costTransform == "floor_half" {
							cost = math.Floor(cost / 2)
						}
						q, err := rational(cost)
						if err != nil {
							return nil, nil, err
						}
						totals[name].Add(totals[name], new(big.Rat).Mul(trials, q))
					}
				}
				slotCount := int64(1)
				if v, err := operand(b.SlotCount, inputs); err == nil {
					slotCount = int64(v)
				}
				if slotCount < 1 {
					return nil, nil, fail
				}
				if slotCount != 1 {
					for name := range totals {
						totals[name].Mul(totals[name], big.NewRat(slotCount, 1))
					}
				}
				if v, err := operand(b.DiscountPercent, inputs); err == nil {
					if q, err := rational(v); err == nil {
						factor := new(big.Rat).Sub(big.NewRat(1, 1), new(big.Rat).Mul(q, big.NewRat(1, 100)))
						if seed, ok := totals["expected_seed_cost"]; ok {
							seed.Mul(seed, factor)
						}
					}
				}
				for name, q := range totals {
					values[name] = calculationValue{scalar: q}
				}
				if len(b.ExtraOutputs) == 3 {
					ownedSeed, _ := operand(b.OwnedSeed, inputs)
					shortage := new(big.Rat).Sub(totals["expected_seed_cost"], new(big.Rat).SetInt64(int64(ownedSeed)))
					if shortage.Sign() < 0 {
						shortage = new(big.Rat)
					}
					values[b.ExtraOutputs[0]] = calculationValue{scalar: shortage}
					values[b.ExtraOutputs[1]] = calculationValue{scalar: big.NewRat(int64(len(selected)), 1)}
					nextProb := new(big.Rat)
					if len(stageProbabilities) > 0 {
						nextProb.Mul(stageProbabilities[0], big.NewRat(100, 1))
					}
					values[b.ExtraOutputs[2]] = calculationValue{scalar: nextProb}
				}
				recordSpec(&trialSpec{kind: "level_transition", probabilities: stageProbabilities, expectedTrials: new(big.Rat).Set(totals[b.AttemptsOutput])})
			}
		case "linear_expression":
			if len(m.ParameterRefs) != 0 || len(b.Terms) == 0 {
				return nil, nil, fail
			}
			sum := new(big.Rat)
			for _, term := range b.Terms {
				value, err := operand(term.Input, inputs)
				if err != nil || value != math.Trunc(value) {
					return nil, nil, fail
				}
				sum.Add(sum, new(big.Rat).SetInt64(int64(value)*term.Coefficient))
			}
			values[b.Output] = calculationValue{scalar: sum}
		case "inherit_count":
			if len(m.ParameterRefs) != 0 {
				return nil, nil, fail
			}
			kind, err := operand(b.Kind, inputs)
			if err != nil || kind != math.Trunc(kind) {
				return nil, nil, fail
			}
			var count int64
			if kind == 0 {
				successes, err1 := operand(b.CurrentSuccesses, inputs)
				total, err2 := operand(b.EnchantTotal, inputs)
				targetLevel, err3 := operand(b.TargetLevel, inputs)
				if err1 != nil || err2 != nil || err3 != nil || successes < 0 || total < 0 || targetLevel < 0 || successes != math.Trunc(successes) || total != math.Trunc(total) || targetLevel != math.Trunc(targetLevel) {
					return nil, nil, fail
				}
				if successes <= 1 {
					count = 1
					if total >= 19 {
						count++
					}
				} else {
					count = int64(successes)
					if total >= 25+(successes-2)*6 {
						count++
					}
				}
				if targetLevel >= 301 {
					count *= 2
				}
			} else if kind == 1 {
				stage, err := operand(b.EnhancementStage, inputs)
				if err != nil || stage != math.Trunc(stage) || stage < 1 || stage > 11 {
					return nil, nil, fail
				}
				switch {
				case stage <= 8:
					count = 1
				case stage <= 10:
					count = 2
				default:
					count = 3
				}
			} else {
				return nil, nil, fail
			}
			values[b.Output] = calculationValue{scalar: big.NewRat(count, 1)}
			if len(b.ExtraOutputs) == 2 {
				var inherited, distance int64
				if kind == 0 {
					value, _ := operand(b.CurrentEnchant, inputs)
					isEffect, _ := operand(b.IsEffect, inputs)
					targetLevel, _ := operand(b.TargetLevel, inputs)
					inherited = int64(value)
					if isEffect == 1 && targetLevel >= 301 {
						inherited = int64(value) * 70 / 100
					}
					successes, _ := operand(b.CurrentSuccesses, inputs)
					total, _ := operand(b.EnchantTotal, inputs)
					threshold := 19.0
					if successes > 1 {
						threshold = 25 + (successes-2)*6
					}
					if threshold > total {
						distance = int64(threshold - total)
					}
				} else {
					stage, _ := operand(b.EnhancementStage, inputs)
					inherited = int64(stage)
				}
				values[b.ExtraOutputs[0]] = calculationValue{scalar: big.NewRat(inherited, 1)}
				values[b.ExtraOutputs[1]] = calculationValue{scalar: big.NewRat(distance, 1)}
			}
		case "declared_calculation":
			if len(m.ParameterRefs) > 1 {
				return nil, nil, fail
			}
			inp := func(key string) (*big.Rat, error) {
				v, err := operand(b.Inputs[key], inputs)
				if err != nil {
					return nil, err
				}
				return rational(v)
			}
			num := func(key string) (float64, error) { return operand(b.Inputs[key], inputs) }
			floorRat := func(q *big.Rat) *big.Rat {
				f := new(big.Float).SetRat(q)
				i, _ := f.Int(nil)
				if q.Sign() < 0 && new(big.Rat).SetInt(i).Cmp(q) != 0 {
					i.Sub(i, big.NewInt(1))
				}
				return new(big.Rat).SetInt(i)
			}
			set := func(i int, q *big.Rat) { values[b.Outputs[i]] = calculationValue{scalar: q} }
			// A conflicting, duplicated, or unknown buff name is the caller's
			// input error (buff_conflict_or_unknown, as in engine.ts); a
			// malformed category table is an unsupported definition.
			combatBuffs := func() (int64, int64, error) {
				rawSelected, _ := inputs["combat_buffs"].([]any)
				if len(rawSelected) == 0 {
					return 0, 0, nil
				}
				if len(m.ParameterRefs) != 1 {
					return 0, 0, fail
				}
				categories, ok := e.parameters[m.ParameterRefs[0]].Values["categories"].([]any)
				if !ok {
					return 0, 0, fail
				}
				sums := map[string]int64{}
				usedGroups := map[string]bool{}
				seen := map[string]bool{}
				for _, rawName := range rawSelected {
					name, ok := rawName.(string)
					if !ok || seen[name] {
						return 0, 0, errors.New("buff_conflict_or_unknown")
					}
					seen[name] = true
					found := 0
					for _, rawCategory := range categories {
						category, ok := rawCategory.(map[string]any)
						if !ok {
							return 0, 0, fail
						}
						buffs, _ := category["buffs"].([]any)
						for _, rawBuff := range buffs {
							buff, ok := rawBuff.(map[string]any)
							if !ok || buff["name"] != name {
								continue
							}
							found++
							group, _ := buff["exclusive_group"].(string)
							for _, letter := range group {
								key, _ := category["category"].(string)
								key += ":" + string(letter)
								if usedGroups[key] {
									return 0, 0, errors.New("buff_conflict_or_unknown")
								}
								usedGroups[key] = true
							}
							add, err := number(buff["add_percent"])
							if err != nil || add < 0 || add != float64(int64(add)) {
								return 0, 0, fail
							}
							categoryName, _ := category["category"].(string)
							sums[categoryName] += int64(add)
						}
					}
					if found != 1 {
						return 0, 0, errors.New("buff_conflict_or_unknown")
					}
				}
				var attack, final int64
				for _, rawCategory := range categories {
					category, _ := rawCategory.(map[string]any)
					name, _ := category["category"].(string)
					capped := sums[name]
					if capValue, err := number(category["cap_percent"]); err == nil && capped > int64(capValue) {
						capped = int64(capValue)
					}
					if strings.HasPrefix(name, "attack_") {
						attack += capped
					} else if name == "final_damage" {
						final += capped
					} else if _, present := sums[name]; present {
						return 0, 0, fail
					}
				}
				return attack, final, nil
			}
			switch b.Formula {
			case "damage_coefficient", "damage_estimate":
				power, err1 := inp("power_percent")
				crit, err2 := inp("critical_percent")
				if err1 != nil || err2 != nil {
					return nil, nil, fail
				}
				set(0, new(big.Rat).Mul(new(big.Rat).Mul(power, crit), big.NewRat(1, 100)))
			if b.Formula == "damage_estimate" {
				kind, err := num("calculation_kind")
				if err != nil {
					return nil, nil, fail
				}
				if kind == 1 {
					attack, e1 := num("attack_power")
					defense, e2 := num("defense")
					hits, e3 := num("hits")
					elemDiff, e4 := num("element_difference")
					combo, e5 := num("combo")
					weapon, e6 := num("weapon_additional_total")
					skillInc, e7 := inp("skill_increase_percent")
					skillFixed, e8 := inp("skill_fixed_percent")
					critInc, e9 := inp("critical_increase_percent")
					other, e10 := inp("other_multiplier_percent")
					if e1 != nil || e2 != nil || e3 != nil || e4 != nil || e5 != nil || e6 != nil || e7 != nil || e8 != nil || e9 != nil || e10 != nil || hits < 1 {
						return nil, nil, fail
					}
					trunc2 := func(q *big.Rat) *big.Rat {
						scaled := new(big.Rat).Mul(q, big.NewRat(100, 1))
						return new(big.Rat).SetFrac(new(big.Int).Quo(scaled.Num(), scaled.Denom()), big.NewInt(100))
					}
					d := trunc2(new(big.Rat).Add(new(big.Rat).Mul(new(big.Rat).Mul(power, big.NewRat(1, 100)), new(big.Rat).Add(big.NewRat(1, 1), new(big.Rat).Mul(skillInc, big.NewRat(1, 100)))), new(big.Rat).Mul(skillFixed, big.NewRat(1, 100))))
					f := trunc2(new(big.Rat).Mul(new(big.Rat).Mul(crit, big.NewRat(1, 100)), new(big.Rat).Add(big.NewRat(1, 1), new(big.Rat).Mul(critInc, big.NewRat(1, 100)))))
					elem := elemDiff
					if elem < 0 {
						elem = 0
					}
					if elem > 80 {
						elem = 80
					}
					base := attack - defense
					if base < 0 {
						base = 0
					}
					per := big.NewRat(int64(base), 1)
					buffAttack, buffFinal, buffErr := combatBuffs()
					if buffErr != nil {
						return nil, nil, buffErr
					}
					if v, err := num("attack_damage_percent"); err == nil {
						buffAttack += int64(v)
						if buffAttack > 290 {
							buffAttack = 290
						}
					}
					if v, err := num("final_damage_percent"); err == nil {
						buffFinal += int64(v)
						if buffFinal > 45 {
							buffFinal = 45
						}
					}
					for _, m := range []*big.Rat{d, f, big.NewRat(int64(100000+elem*625), 100000), new(big.Rat).Mul(other, big.NewRat(1, 100)), big.NewRat(100+buffAttack, 100), big.NewRat(100+buffFinal, 100)} {
						per.Mul(per, m)
					}
					if combo == 1 {
						per.Mul(per, big.NewRat(115, 100))
					}
					perHit := floorRat(per)
					total := new(big.Rat).Add(new(big.Rat).Mul(perHit, big.NewRat(int64(hits), 1)), big.NewRat(int64(int(weapon)/int(hits)*int(hits)), 1))
					set(1, perHit)
					set(2, total)
					set(3, new(big.Rat).Mul(new(big.Rat).Mul(power, crit), big.NewRat(int64(hits), 100)))
					noncrit := perHit
					if f.Sign() != 0 {
						noncrit = floorRat(new(big.Rat).Quo(per, f))
					}
					set(4, noncrit)
					critRate := big.NewRat(100, 1)
					if v, err := inp("critical_rate_percent"); err == nil {
						critRate = v
					}
					weaponAdd := int64(int(weapon) / int(hits) * int(hits))
					noncritTotal := new(big.Rat).Add(new(big.Rat).Mul(noncrit, big.NewRat(int64(hits), 1)), big.NewRat(weaponAdd, 1))
					set(5, new(big.Rat).Add(noncritTotal, new(big.Rat).Mul(new(big.Rat).Quo(critRate, big.NewRat(100, 1)), new(big.Rat).Sub(total, noncritTotal))))
					targetTotal, _ := num("target_total_damage")
					denom := new(big.Rat).Mul(d, f)
					denom.Mul(denom, big.NewRat(int64(100000+elem*625), 100000))
					denom.Mul(denom, new(big.Rat).Mul(other, big.NewRat(1, 100)))
					denom.Mul(denom, big.NewRat(100+buffAttack, 100))
					denom.Mul(denom, big.NewRat(100+buffFinal, 100))
					if combo == 1 {
						denom.Mul(denom, big.NewRat(115, 100))
					}
					neededBase := new(big.Rat)
					if int64(targetTotal) > weaponAdd && denom.Sign() != 0 {
						neededBase = new(big.Rat).Quo(big.NewRat(int64(targetTotal)-weaponAdd, int64(hits)), denom)
					}
					needed := new(big.Rat)
					if targetTotal != 0 {
						needed.Add(neededBase, big.NewRat(int64(defense), 1))
					}
					ceil := new(big.Int).Quo(needed.Num(), needed.Denom())
					if new(big.Int).Rem(needed.Num(), needed.Denom()).Sign() != 0 {
						ceil.Add(ceil, big.NewInt(1))
					}
					set(6, new(big.Rat).SetInt(ceil))
				} else {
					set(3, new(big.Rat).Mul(new(big.Rat).Mul(power, crit), big.NewRat(1, 100)))
				}
			}
			case "weapon_damage":
				seriesIdx, err1 := num("series")
				stage, err2 := num("stage")
				mainStat, err3 := inp("main_stat")
				subStat, err4 := inp("sub_stat")
				seriesList, ok1 := b.Table["series"].([]any)
				bandsByStage, _ := b.Table["bands"].(map[string]any)
				fixedByStage, _ := b.Table["fixed"].(map[string]any)
				if err1 != nil || err2 != nil || err3 != nil || err4 != nil || !ok1 || int(seriesIdx) < 0 || int(seriesIdx) >= len(seriesList) {
					return nil, nil, fail
				}
				series, ok := seriesList[int(seriesIdx)].([]any)
				if !ok || len(series) != 2 {
					return nil, nil, fail
				}
				c0, err1 := rational(series[0])
				c1, err2 := rational(series[1])
				if err1 != nil || err2 != nil {
					return nil, nil, fail
				}
				correction := floorRat(new(big.Rat).Add(new(big.Rat).Mul(mainStat, c0), new(big.Rat).Mul(subStat, c1)))
				apply := func(mult *big.Rat) *big.Rat {
					v := floorRat(new(big.Rat).Mul(correction, mult))
					if new(big.Int).Mod(v.Num(), big.NewInt(2)).Sign() != 0 {
						v.Sub(v, big.NewRat(1, 1))
					}
					return v
				}
				// Optional own damage: which band it falls in (0=lowest ..
				// 4=highest, 5=outside any band or no band below +12,
				// -1=not entered).
				ownBand := func(bandValues []*big.Rat) *big.Rat {
					ownRaw, present := inputs["own_damage"]
					if !present {
						return big.NewRat(-1, 1)
					}
					own, ownErr := number(ownRaw)
					if ownErr != nil || bandValues == nil {
						return big.NewRat(5, 1)
					}
					for band := 0; band < 5; band++ {
						lo := float64(bandValues[band*2].Num().Int64())
						hi := float64(bandValues[band*2+1].Num().Int64())
						if own >= lo && own <= hi {
							return big.NewRat(int64(band), 1)
						}
					}
					return big.NewRat(5, 1)
				}
				if fixedRaw, hasFixed := fixedByStage[strconv.Itoa(int(stage))]; hasFixed {
					fixed, err := rational(fixedRaw)
					if err != nil {
						return nil, nil, fail
					}
					value := apply(fixed)
					for i := 0; i < 13; i++ {
						set(i, new(big.Rat).Set(value))
					}
					set(13, ownBand(nil))
				} else {
					bands, okB := bandsByStage[strconv.Itoa(int(stage))].([]any)
					if !okB || len(bands) == 0 {
						return nil, nil, fail
					}
					// +12〜+15: 強化定数は区分内で整数一様。倍率は定数/5。
					expected := new(big.Rat)
					var bandValues []*big.Rat
					for i := len(bands) - 1; i >= 0; i-- {
						band, ok := bands[i].([]any)
						if !ok || len(band) != 3 {
							return nil, nil, fail
						}
						prob, e1 := rational(band[0])
						lo, e2 := rational(band[1])
						hi, e3 := rational(band[2])
						if e1 != nil || e2 != nil || e3 != nil {
							return nil, nil, fail
						}
						loK := new(big.Rat).Mul(lo, big.NewRat(5, 1))
						hiK := new(big.Rat).Mul(hi, big.NewRat(5, 1))
						if !loK.IsInt() || !hiK.IsInt() {
							return nil, nil, fail
						}
						loInt, hiInt := loK.Num().Int64(), hiK.Num().Int64()
						bandValues = append(bandValues, apply(big.NewRat(loInt, 5)), apply(big.NewRat(hiInt, 5)))
						sum := new(big.Rat)
						for k := loInt; k <= hiInt; k++ {
							sum.Add(sum, apply(big.NewRat(k, 5)))
						}
						mean := new(big.Rat).Mul(sum, big.NewRat(1, hiInt-loInt+1))
						expected.Add(expected, new(big.Rat).Mul(prob, mean))
					}
					set(0, expected)
					set(1, bandValues[0])
					set(2, bandValues[len(bandValues)-1])
					for i, value := range bandValues {
						set(3+i, value)
					}
					set(13, ownBand(bandValues))
				}
				expectedFor := func(stageValue int) *big.Rat {
					if fixedRaw, hasFixed := fixedByStage[strconv.Itoa(stageValue)]; hasFixed {
						fixed, err := rational(fixedRaw)
						if err != nil {
							return new(big.Rat)
						}
						return apply(fixed)
					}
					bands, okB := bandsByStage[strconv.Itoa(stageValue)].([]any)
					if !okB {
						return new(big.Rat)
					}
					expected := new(big.Rat)
					for _, raw := range bands {
						band, ok := raw.([]any)
						if !ok || len(band) != 3 {
							continue
						}
						prob, e1 := rational(band[0])
						lo, e2 := rational(band[1])
						hi, e3 := rational(band[2])
						if e1 != nil || e2 != nil || e3 != nil {
							continue
						}
						loInt := new(big.Rat).Mul(lo, big.NewRat(5, 1)).Num().Int64()
						hiInt := new(big.Rat).Mul(hi, big.NewRat(5, 1)).Num().Int64()
						sum := new(big.Rat)
						for k := loInt; k <= hiInt; k++ {
							sum.Add(sum, apply(big.NewRat(k, 5)))
						}
						mean := new(big.Rat).Mul(sum, big.NewRat(1, hiInt-loInt+1))
						expected.Add(expected, new(big.Rat).Mul(prob, mean))
					}
					return expected
				}
				expected := expectedFor(int(stage))
				hitsValue := 1.0
				if v, err := num("hits"); err == nil {
					hitsValue = v
				}
				if hitsValue < 1 {
					hitsValue = 1
				}
				link := big.NewRat(1, 1)
				if v, err := inp("soul_link_percent"); err == nil {
					link.Add(link, new(big.Rat).Mul(v, big.NewRat(1, 100)))
				}
				totalExpected := new(big.Rat).Mul(expected, link)
				set(14, floorRat(new(big.Rat).Quo(totalExpected, big.NewRat(int64(hitsValue), 1))))
				set(15, totalExpected)
				nextExpected := expected
				if stage < 15 {
					nextExpected = expectedFor(int(stage) + 1)
				}
				set(16, nextExpected)
				set(17, new(big.Rat).Sub(nextExpected, expected))
			case "one_kill":
				mode, err := num("mode")
				if err != nil {
					return nil, nil, fail
				}
				perHitKey := "measured_per_hit"
				if mode == 0 {
					perHitKey = "eta_cap_per_hit"
				}
				perHit, e1 := inp(perHitKey)
				hits, e2 := inp("hits")
				weapon, e3 := inp("weapon_additional")
				correctionPct, e4 := inp("correction_percent")
				enemyHP, e5 := inp("enemy_hp")
				if e1 != nil || e2 != nil || e3 != nil || e4 != nil || e5 != nil {
					return nil, nil, fail
				}
				useBuffs, e6 := num("use_combat_buffs")
				if e6 != nil {
					return nil, nil, fail
				}
				if useBuffs == 1 {
					buffAttack, buffFinal, buffErr := combatBuffs()
					if buffErr != nil {
						return nil, nil, buffErr
					}
					correctionPct = new(big.Rat).Add(correctionPct, big.NewRat((100+buffAttack)*(100+buffFinal)-10000, 100))
				}
				base := new(big.Rat).Add(new(big.Rat).Mul(perHit, hits), weapon)
				total := new(big.Rat).Add(base, floorRat(new(big.Rat).Mul(base, new(big.Rat).Mul(correctionPct, big.NewRat(1, 100)))))
				set(0, total)
				if total.Cmp(enemyHP) >= 0 {
					set(1, big.NewRat(1, 1))
				} else {
					set(1, new(big.Rat))
				}
				hitsNum, _ := num("hits")
				if hitsNum < 1 {
					hitsNum = 1
				}
				required := new(big.Rat).Sub(enemyHP, weapon)
				set(2, new(big.Rat).Mul(required, new(big.Rat).SetFrac64(1, int64(hitsNum))))
				diff := new(big.Rat).Sub(total, enemyHP)
				if diff.Sign() < 0 {
					set(3, new(big.Rat).Neg(diff))
				} else {
					set(3, new(big.Rat))
				}
				if enemyHP.Sign() == 0 {
					set(4, new(big.Rat))
				} else {
					set(4, new(big.Rat).Mul(new(big.Rat).Quo(diff, enemyHP), big.NewRat(100, 1)))
				}
				if base.Sign() == 0 {
					set(5, new(big.Rat))
				} else {
					set(5, new(big.Rat).Mul(new(big.Rat).Sub(new(big.Rat).Quo(enemyHP, base), big.NewRat(1, 1)), big.NewRat(100, 1)))
				}
			case "redistribution":
				level, e1 := num("level")
				bonus, e2 := num("bonus_points")
				allocated, e3 := num("allocated_points")
				intervals, ok := b.Table["intervals"].([]any)
				if e1 != nil || e2 != nil || e3 != nil || !ok {
					return nil, nil, fail
				}
				points := 0.0
				for _, raw := range intervals {
					row, ok := raw.([]any)
					if !ok || len(row) != 3 {
						return nil, nil, fail
					}
					from, _ := number(row[0])
					to, _ := number(row[1])
					per, _ := number(row[2])
					hi := level
					if hi > to {
						hi = to
					}
					if hi >= from {
						points += (hi - from + 1) * per
					}
				}
				total := points + bonus
				set(0, new(big.Rat).SetInt64(int64(total)))
				set(1, new(big.Rat).SetInt64(int64(total-allocated)))
				set(2, new(big.Rat).SetInt64(int64(points)))
				over := allocated - total
				if over < 0 {
					over = 0
				}
				set(3, new(big.Rat).SetInt64(int64(over)))
				typeChange, _ := num("type_change")
				useScroll, _ := num("use_scroll")
				costPoints := int64(0)
				if useScroll == 1 {
					costPoints = 50000
				} else if level >= 310 {
					if typeChange == 1 {
						costPoints = 12493
					} else {
						costPoints = 9610
					}
				}
				set(4, new(big.Rat).SetInt64(costPoints))
			case "hammer_reroll":
				// ロックしていない全スロットが設定確率で選び直され、種類も変わり得る。
				// 帯内の値は等確率。武器/盾とその他部位で表が異なる。
				kindIndex, e2 := num("target_kind")
				target, e3 := num("target_value")
				slots, e4 := num("slot_count")
				lockCount, _ := num("lock_count")
				kinds, ok := b.Table["kinds"].([]any)
				if e2 != nil || e3 != nil || e4 != nil || !ok ||
					kindIndex < 0 || int(kindIndex) >= len(kinds) || slots < 1 || slots > 10 ||
					lockCount < 0 || lockCount > 9 || lockCount+slots > 10 {
					return nil, nil, errors.New("invalid_hammer_input")
				}
				kind, ok := kinds[int(kindIndex)].([]any)
				if !ok || len(kind) != 2 {
					return nil, nil, fail
				}
				bands, ok := kind[1].([]any)
				if !ok {
					return nil, nil, fail
				}
				perSlot := new(big.Rat)
				for _, raw := range bands {
					band, ok := raw.([]any)
					if !ok || len(band) != 3 {
						return nil, nil, fail
					}
					lo, _ := number(band[0])
					hi, _ := number(band[1])
					prob, err := rational(band[2])
					if err != nil {
						return nil, nil, fail
					}
					favorable := hi - math.Max(lo, target) + 1
					if favorable > 0 {
						perSlot.Add(perSlot, new(big.Rat).Mul(prob, big.NewRat(int64(favorable), int64(hi-lo+1))))
					}
				}
				miss := big.NewRat(1, 1)
				missOne := new(big.Rat).Sub(big.NewRat(1, 1), perSlot)
				for i := 0; i < int(slots); i++ {
					miss.Mul(miss, missOne)
				}
				anySlot := new(big.Rat).Sub(big.NewRat(1, 1), miss)
				hammers := int64((int(lockCount) + 2) / 2)
				seed := int64((int(lockCount) + 1) * 1000000)
				set(0, perSlot)
				set(1, anySlot)
				if anySlot.Sign() == 0 {
					values[b.Outputs[2]] = calculationValue{infinity: true}
					values[b.Outputs[5]] = calculationValue{infinity: true}
					values[b.Outputs[6]] = calculationValue{infinity: true}
				} else {
					trials := new(big.Rat).Inv(anySlot)
					set(2, trials)
					set(5, new(big.Rat).Mul(trials, big.NewRat(hammers, 1)))
					set(6, new(big.Rat).Mul(trials, big.NewRat(seed, 1)))
				}
				set(3, big.NewRat(hammers, 1))
				set(4, big.NewRat(seed, 1))
			case "relic_success":
				series, e1 := num("series")
				stage, e2 := num("stage")
				difficulty, e3 := num("difficulty")
				kinds, e4 := num("remaining_kinds")
				if e1 != nil || e2 != nil || e3 != nil || e4 != nil {
					return nil, nil, fail
				}
				diff := int(difficulty) - (int(series)*10 + int(stage))
				percent := 0
				switch {
				case diff <= -3:
					percent = 0
				case diff <= -1:
					percent = 10
				case diff <= 2:
					percent = 20
				default:
					percent = 16 + 2*diff
				}
				if percent <= 0 {
					return nil, nil, fail
				}
				set(0, big.NewRat(int64(percent), 1))
				set(1, big.NewRat(100, int64(percent)))
				set(2, big.NewRat(int64(100*int(kinds)), int64(percent)))
				specific := big.NewRat(int64(percent), int64(100*int(kinds)))
				set(3, trialsFor(specific, 0.5))
				set(4, trialsFor(specific, 0.9))
				remainingTotal, _ := num("remaining_total")
				expectedAll := new(big.Rat).Mul(big.NewRat(int64(100*int(remainingTotal)), int64(percent)), big.NewRat(1, 1))
				set(5, expectedAll)
				costPerTrial, _ := num("cost_per_trial")
				set(6, new(big.Rat).Mul(expectedAll, new(big.Rat).SetInt64(int64(costPerTrial))))
				costs := []int64{0, 0, 0, 0}
				if int(series) == 0 {
					if rawCosts, ok := b.Table["shincho_costs"].([]any); ok && int(stage) >= 1 && int(stage) <= len(rawCosts) {
						if row, ok := rawCosts[int(stage)-1].([]any); ok && len(row) == 4 {
							for i := range costs {
								v, _ := number(row[i])
								costs[i] = int64(v)
							}
						}
					}
				}
				set(7, big.NewRat(costs[0], 1))
				set(8, big.NewRat(costs[1], 1))
				set(9, big.NewRat(costs[2], 1))
				set(10, big.NewRat(costs[3], 1))
			case "encrypt_optimization":
				scrolls, ok := b.Table["scrolls"].([]any)
				if !ok {
					return nil, nil, fail
				}
				// 1回のエンチャント上昇値は呪文書の種類と段階で決まる固定値であり、
				// 任意の値を無限に上げられる前提にはしない。在庫・予算・期間は後追い。
				// MRとINTのように異なる能力値の呪文書を組み合わせられるため、
				// 種類が一致しないこと自体はエラーにしない。
				type statResult struct {
					enchants, reached, truncated, lastMinGain, feasible int
					trials, cost                                        *big.Rat
				}
				statPlan := func(prefix string) (statResult, bool) {
					var r statResult
					kind, e0 := num(prefix + "scroll_kind")
					if e0 != nil || int(kind) < 0 || int(kind) >= len(scrolls) {
						return r, false
					}
					scroll, ok := scrolls[int(kind)].([]any)
					if !ok || len(scroll) != 3 {
						return r, false
					}
					gain, _ := number(scroll[0])
					rate, err := rational(scroll[1])
					consumable, _ := number(scroll[2])
					current, e1 := num(prefix + "current_value")
					target, e2 := num(prefix + "target_value")
					capValue, e3 := num(prefix + "cap_value")
					price, e4 := inp(prefix + "scroll_price")
					currentKind, e5 := num(prefix + "current_scroll_kind")
					scrollStat, e6 := num(prefix + "scroll_stat")
					currentStat, e7 := num(prefix + "current_scroll_stat")
					if err != nil || e1 != nil || e2 != nil || e3 != nil || e4 != nil || e5 != nil || e6 != nil || e7 != nil || current > capValue || currentKind < 0 || currentKind > 5 || scrollStat < 0 || scrollStat > 4 || currentStat < 0 || currentStat > 5 || (currentKind == 5) != (currentStat == 5) {
						return r, false
					}
					effectiveTarget := target
					if effectiveTarget > capValue {
						effectiveTarget = capValue
					}
					if current < effectiveTarget {
						r.enchants = int(math.Ceil((effectiveTarget - current) / gain))
					}
					r.reached = int(math.Min(capValue, current+float64(r.enchants)*gain))
					r.trials = new(big.Rat).Quo(big.NewRat(int64(r.enchants), 1), rate)
					r.cost = new(big.Rat)
					if consumable == 1 {
						r.cost.Mul(r.trials, price)
					} else if r.enchants > 0 {
						r.cost.Set(price)
					}
					r.truncated = int(current) + r.enchants*int(gain) - int(capValue)
					if r.truncated < 0 {
						r.truncated = 0
					}
					if r.enchants > 0 {
						r.lastMinGain = int(effectiveTarget) - (int(current) + (r.enchants-1)*int(gain))
						if r.lastMinGain < 0 {
							r.lastMinGain = 0
						}
					}
					if r.reached >= int(target) {
						r.feasible = 1
					}
					return r, true
				}
				primary, ok1 := statPlan("")
				secondEnabled, eSecond := 0.0, error(nil)
				if _, present := inputs["second_enabled"]; present {
					secondEnabled, eSecond = num("second_enabled")
				}
				second := statResult{trials: new(big.Rat), cost: new(big.Rat), feasible: 1}
				ok2 := true
				if secondEnabled == 1 {
					second, ok2 = statPlan("second_")
				}
				mix, e4 := num("mix_count")
				successes, e5 := num("current_successes")
				etaEligible, e6 := num("eta_eligible")
				bianuFeeRaw, e7 := num("bianu_fee")
				discount, e8 := num("discount")
				mixMax := 4.0 // 合成回数上限はどの装備でも4で固定
				if !ok1 || !ok2 || eSecond != nil || (secondEnabled != 0 && secondEnabled != 1) || e4 != nil || e5 != nil || e6 != nil || e7 != nil || e8 != nil || mix < 1 || mix > mixMax {
					return nil, nil, fail
				}
				mixNow := int(mix)
				increments := 0
				for i := 0; i < primary.enchants+second.enchants; i++ {
					if mixNow >= int(mixMax) {
						mixNow--
						increments++
					}
					mixNow++
				}
				used := increments
				finalMix := mixNow
				scrollTrials := new(big.Rat).Add(primary.trials, second.trials)
				scrollCost := new(big.Rat).Add(primary.cost, second.cost)
				bianuTrials := new(big.Rat)
				for i := 0; i < used; i++ {
					step := int(successes) + i
					if step > 12 {
						step = 12
					}
					bianuTrials.Add(bianuTrials, big.NewRat(20000, int64(14-step)))
				}
				discountFee := func(fee float64) int64 {
					if discount == 1 {
						return int64(fee) * 4 / 5
					}
					return int64(fee)
				}
				minFee, _ := number(b.Table["bianu_min_fee"])
				bianuFee := discountFee(bianuFeeRaw)
				if bianuFee < int64(minFee) {
					bianuFee = int64(minFee)
				}
				bianuSeed := new(big.Rat).Mul(bianuTrials, big.NewRat(bianuFee, 1))
				etaAvailable := 0
				etaTrials := new(big.Rat)
				etaSeed := new(big.Rat)
				etaElso := new(big.Rat)
				if etaEligible == 1 {
					etaAvailable = 1
					etaFeeRaw, err := num("eta_fee")
					if err != nil {
						return nil, nil, fail
					}
					etaScrollSeed, _ := number(b.Table["eta_scroll_seed"])
					etaScrollElso, _ := number(b.Table["eta_scroll_elso"])
					etaTrials.SetInt64(int64(used * 100))
					etaSeed.Mul(etaTrials, big.NewRat(discountFee(etaFeeRaw)+int64(etaScrollSeed), 1))
					etaElso.Mul(etaTrials, big.NewRat(int64(etaScrollElso)+(discountFee(etaFeeRaw)*3+19999)/20000, 1))
				}
				recommended := 0
				if used > 0 {
					if etaAvailable == 0 || bianuSeed.Cmp(etaSeed) <= 0 {
						recommended = 1
					} else {
						recommended = 2
					}
				}
				seedDiff := new(big.Rat)
				if etaAvailable == 1 {
					seedDiff.Sub(bianuSeed, etaSeed)
				}
				set(0, big.NewRat(int64(primary.enchants), 1))
				set(1, big.NewRat(int64(increments), 1))
				set(2, big.NewRat(int64(primary.reached), 1))
				set(3, scrollTrials)
				set(4, scrollCost)
				set(5, bianuTrials)
				set(6, bianuSeed)
				set(7, big.NewRat(int64(etaAvailable), 1))
				set(8, etaTrials)
				set(9, etaSeed)
				set(10, etaElso)
				set(11, big.NewRat(int64(recommended), 1))
				set(12, seedDiff)
				set(13, big.NewRat(int64(finalMix), 1))
				set(14, big.NewRat(int64(primary.feasible), 1))
				set(15, big.NewRat(int64(primary.truncated), 1))
				set(16, big.NewRat(int64(primary.lastMinGain), 1))
				set(17, big.NewRat(int64(second.enchants), 1))
				set(18, big.NewRat(int64(second.reached), 1))
				set(19, big.NewRat(int64(second.feasible), 1))
				set(20, big.NewRat(int64(second.truncated), 1))
				set(21, big.NewRat(int64(second.lastMinGain), 1))
				bianuTotal := new(big.Rat).Add(bianuSeed, scrollCost)
				etaTotal := new(big.Rat)
				if etaAvailable == 1 {
					etaTotal.Add(etaSeed, scrollCost)
				}
				set(22, bianuTotal)
				set(23, etaTotal)
				if recommended == 2 {
					set(24, etaTotal)
				} else {
					set(24, bianuTotal)
				}
			case "equipment_materials":
				if len(m.ParameterRefs) != 1 {
					return nil, nil, fail
				}
				parameter := e.parameters[m.ParameterRefs[0]]
				recipes, ok := parameter.Values["recipes"].([]any)
				recipeName, _ := inputs["recipe_name"].(string)
				if !ok || recipeName == "" {
					return nil, nil, fail
				}
				var materials []any
				routeType := ""
				for _, raw := range recipes {
					recipe, ok := raw.(map[string]any)
					if ok && recipe["name"] == recipeName {
						materials, _ = recipe["materials"].([]any)
						routeType, _ = recipe["route_type"].(string)
						break
					}
				}
				if materials == nil {
					return nil, nil, fail
				}
				required := map[string]*big.Rat{}
				type mat struct {
					name string
					qty  int64
				}
				var mats []mat
				for _, raw := range materials {
					entry, ok := raw.(map[string]any)
					if !ok {
						return nil, nil, fail
					}
					name, _ := entry["name"].(string)
					qty, err := rational(entry["quantity"])
					if name == "" || err != nil || !qty.IsInt() {
						return nil, nil, fail
					}
						mats = append(mats, mat{name, qty.Num().Int64()})
					}
					craftCount := int64(1)
					if v, err := num("craft_count"); err == nil {
						craftCount = int64(v)
					}
					if craftCount < 1 {
						return nil, nil, fail
					}
					totalCount := int64(0)
					for _, m := range mats {
						required[m.name] = big.NewRat(m.qty*craftCount, 1)
						totalCount += m.qty * craftCount
				}
				values[b.Outputs[0]] = calculationValue{record: required}
					values[b.Outputs[3]] = calculationValue{scalar: big.NewRat(int64(len(mats)), 1)}
					values[b.Outputs[4]] = calculationValue{scalar: big.NewRat(totalCount, 1)}
				preEvolution := int64(0)
				if routeType == "evolution" {
					preEvolution = craftCount
				}
				values[b.Outputs[5]] = calculationValue{scalar: big.NewRat(preEvolution, 1)}
				kind, err := num("calculation_kind")
				if err != nil {
					return nil, nil, fail
				}
				if kind == 1 {
					owned := map[string]int64{}
					entries, ok := inputs["owned_materials"].([]any)
					if !ok {
						return nil, nil, fail
					}
					for _, raw := range entries {
						entry, ok := raw.(string)
						if !ok {
							return nil, nil, fail
						}
						parts := strings.Split(entry, "=")
						if len(parts) != 2 {
							return nil, nil, fail
						}
						qty, err := strconv.ParseInt(parts[1], 10, 64)
						if err != nil || qty < 0 {
							return nil, nil, fail
						}
						owned[parts[0]] = qty
					}
					shortage := map[string]*big.Rat{}
					surplus := map[string]*big.Rat{}
					for _, m := range mats {
						diff := m.qty*craftCount - owned[m.name]
						if diff < 0 {
							diff = 0
						}
						shortage[m.name] = big.NewRat(diff, 1)
						extra := owned[m.name] - m.qty*craftCount
						if extra < 0 {
							extra = 0
						}
						surplus[m.name] = big.NewRat(extra, 1)
					}
					values[b.Outputs[1]] = calculationValue{record: shortage}
					values[b.Outputs[2]] = calculationValue{record: surplus}
				}
			case "hit_value":
				dex, e1 := num("final_dex")
				correction, e2 := num("hit_correction")
				if e1 != nil || e2 != nil {
					return nil, nil, fail
				}
				opt := func(key string, fallback float64) float64 {
					if v, err := num(key); err == nil {
						return v
					}
					return fallback
				}
				skill := 0.0
				if _, present := inputs["skill_hit"]; present {
					skill = opt("skill_hit", 0) + 15
				}
				inner := dex + correction + skill + opt("dependency_bonus", 0) - opt("dependency_penalty", 0) + opt("hit_p_increase", 0)
				ratio := opt("hit_ratio_percent", 100)
				hitP := int64(math.Floor(inner*ratio/100)) + int64(opt("random_option", 0))
				set(0, big.NewRat(hitP, 1))
				if _, present := inputs["enemy_agi_total"]; present {
					agi, err := num("enemy_agi_total")
					if err != nil || agi < 0 || agi != math.Trunc(agi) {
						return nil, nil, fail
					}
					// 回避P = floor(15 + AGI合計 × 1.2 + 回避補正), 必中命中P = 回避P + 100
					evasion := int64(150+int64(agi)*12)/10 + int64(opt("enemy_evasion_correction", 0))
					set(1, big.NewRat(evasion, 1))
					set(2, big.NewRat(evasion+100, 1))
					set(3, big.NewRat(hitP-evasion, 1))
					shortfall := evasion + 100 - hitP
					if shortfall < 0 {
						shortfall = 0
					}
					set(4, big.NewRat(shortfall, 1))
					dexShortfall := shortfall
					if ratio > 0 {
						dexShortfall = int64(math.Ceil(float64(shortfall) * 100 / ratio))
					}
					set(5, big.NewRat(dexShortfall, 1))
				}
			case "material_shortage":
				required, e1 := num("required_count")
				owned, e2 := num("owned_count")
				if e1 != nil || e2 != nil {
					return nil, nil, fail
				}
				shortage := required - owned
				if shortage < 0 {
					shortage = 0
				}
				surplus := owned - required
				if surplus < 0 {
					surplus = 0
				}
				set(0, new(big.Rat).SetInt64(int64(shortage)))
				set(1, new(big.Rat).SetInt64(int64(surplus)))
			default:
				return nil, nil, fail
			}
		case "encrypt_probability", "exclusive_draw", "buff_composition":
			if len(m.ParameterRefs) != 1 {
				return nil, nil, fail
			}
			parameter := e.parameters[m.ParameterRefs[0]]
			if m.Type == "encrypt_probability" {
				modes, ok := parameter.Values["modes"].(map[string]any)
				if !ok {
					return nil, nil, fail
				}
				// JSON object order is not preserved; mode names are fixed by
				// the canonical parameter contract (0=ビアヌ, 1=エタ).
				modeValue, err := operand(b.Mode, inputs)
				modeNames := []string{"ビアヌのインクリ", "エタインクリ", "ロードのインクリ", "加護のインクリ", "祝福のインクリ", "王室のインクリ"}
				if err != nil || modeValue < 0 || int(modeValue) >= len(modeNames) || modeValue != math.Trunc(modeValue) {
					return nil, nil, fail
				}
				modeName := modeNames[int(modeValue)]
				modeData, ok := modes[modeName].(map[string]any)
				if !ok {
					return nil, nil, fail
				}
				rows, ok := modeData["rows"].([]any)
				if !ok || len(rows) == 0 {
					return nil, nil, fail
				}
				successes, err := operand(b.CurrentSuccesses, inputs)
				if err != nil {
					return nil, nil, fail
				}
				var probability *big.Rat
				for _, raw := range rows {
					row, ok := raw.(map[string]any)
					if !ok {
						return nil, nil, fail
					}
					stage, err := number(row["stage"])
					if err != nil {
						return nil, nil, fail
					}
					if stage <= successes {
						probText, ok := row["probability"].(string)
						if !ok {
							return nil, nil, fail
						}
						probability, err = rational(probText)
						if err != nil {
							return nil, nil, err
						}
					}
				}
				trials, err := operand(b.Trials, inputs)
				if probability == nil || probability.Sign() <= 0 || probability.Cmp(big.NewRat(1, 1)) > 0 || err != nil || trials < 0 || trials != math.Trunc(trials) || (len(b.Outputs) != 3 && len(b.Outputs) != 6 && len(b.Outputs) != 8) {
					return nil, nil, fail
				}
				recordSpec(&trialSpec{kind: "bernoulli", probability: new(big.Rat).Set(probability)})
				values[b.Outputs[0]] = calculationValue{scalar: probability}
				values[b.Outputs[1]] = calculationValue{probability: probability, trials: uint64(trials)}
				values[b.Outputs[2]] = calculationValue{scalar: new(big.Rat).Inv(probability)}
				if len(b.Outputs) >= 6 {
					for i, quantile := range []float64{0.5, 0.9, 0.99} {
						values[b.Outputs[3+i]] = calculationValue{scalar: trialsFor(probability, quantile)}
					}
				}
				if len(b.Outputs) == 8 {
					capValue, _ := number(modeData["protection_cap"])
					scrolls, _ := operand("input:protection_scrolls", inputs)
					if scrolls < 0 || scrolls != math.Trunc(scrolls) {
						return nil, nil, fail
					}
					destruction := new(big.Rat)
					if modeData["destruction_on_failure"] == true {
						used := math.Min(scrolls, capValue)
						destruction.Mul(new(big.Rat).Sub(big.NewRat(1, 1), probability), big.NewRat(int64(100-used), 100))
					}
					values[b.Outputs[6]] = calculationValue{scalar: destruction}
					values[b.Outputs[7]] = calculationValue{scalar: big.NewRat(int64(capValue), 1)}
				}
			} else if m.Type == "exclusive_draw" {
				existing, ok := inputs[strings.TrimPrefix(b.Existing, "input:")].([]any)
				if !ok {
					return nil, nil, fail
				}
				target, ok := inputs[strings.TrimPrefix(b.Target, "input:")].(string)
				if !ok {
					return nil, nil, fail
				}
				rows, ok := parameter.Values["rows"].([]any)
				if !ok {
					return nil, nil, fail
				}
				probability := new(big.Rat)
				excluded := new(big.Rat)
				found := false
				targetBand := 0.0
				if v, err := operand(b.TargetBand, inputs); err == nil {
					targetBand = v
				}
				if targetBand != 0 && targetBand != 1 && targetBand != 2 {
					return nil, nil, fail
				}
				targetIndex := -1
				for _, raw := range rows {
					row, ok := raw.(map[string]any)
					if !ok {
						return nil, nil, fail
					}
					if row["name"] == target {
						targetIndex++
						if targetBand == 1 && targetIndex < 1 || targetBand == 2 && targetIndex < 2 {
							continue
						}
						found = true
						probText, ok := row["probability"].(string)
						if !ok {
							return nil, nil, fail
						}
						q, err := rational(probText)
						if err != nil {
							return nil, nil, err
						}
						probability.Add(probability, q)
					}
				}
				for _, rawName := range existing {
					name, ok := rawName.(string)
					if !ok || name == target {
						return nil, nil, fail
					}
					matched := false
					for _, raw := range rows {
						row, ok := raw.(map[string]any)
						if !ok {
							return nil, nil, fail
						}
						if row["name"] == name {
							matched = true
							probText, ok := row["probability"].(string)
							if !ok {
								return nil, nil, fail
							}
							q, err := rational(probText)
							if err != nil {
								return nil, nil, err
							}
							excluded.Add(excluded, q)
						}
					}
					if !matched {
						return nil, nil, fail
					}
				}
				rest := new(big.Rat).Sub(big.NewRat(1, 1), excluded)
				if rest.Sign() <= 0 {
					return nil, nil, fail
				}
				probability.Quo(probability, rest)
				trials, err := operand(b.Trials, inputs)
				if !found || probability.Sign() <= 0 || probability.Cmp(big.NewRat(1, 1)) > 0 || err != nil || trials < 0 || trials != math.Trunc(trials) || (len(b.Outputs) != 3 && len(b.Outputs) != 6 && len(b.Outputs) != 9) {
					return nil, nil, fail
				}
				recordSpec(&trialSpec{kind: "bernoulli", probability: new(big.Rat).Set(probability)})
				values[b.Outputs[0]] = calculationValue{scalar: probability}
				values[b.Outputs[1]] = calculationValue{probability: probability, trials: uint64(trials)}
				values[b.Outputs[2]] = calculationValue{scalar: new(big.Rat).Inv(probability)}
				if len(b.Outputs) >= 6 {
					for i, quantile := range []float64{0.5, 0.9, 0.99} {
						values[b.Outputs[3+i]] = calculationValue{scalar: trialsFor(probability, quantile)}
					}
				}
				if len(b.Outputs) == 9 {
					resetKind, _ := operand("input:reset_kind", inputs)
					if resetKind != 0 && resetKind != 1 {
						return nil, nil, fail
					}
					expectedBooks := new(big.Rat).Inv(probability)
					points := int64(90)
					seedPrice := int64(150000000)
					if resetKind == 1 {
						points = 200
						seedPrice = 0
					}
					values[b.Outputs[6]] = calculationValue{scalar: expectedBooks}
					values[b.Outputs[7]] = calculationValue{scalar: new(big.Rat).Mul(expectedBooks, big.NewRat(points, 1))}
					values[b.Outputs[8]] = calculationValue{scalar: big.NewRat(seedPrice, 1)}
				}
			} else {
				selected, ok := inputs[strings.TrimPrefix(b.Buffs, "input:")].([]any)
				if !ok || len(selected) == 0 {
					return nil, nil, fail
				}
				blocks, ok := parameter.Values["blocks"].([]any)
				if !ok {
					return nil, nil, fail
				}
				total := int64(0)
				usedBlocks := map[string]bool{}
				for _, rawName := range selected {
					name, ok := rawName.(string)
					if !ok {
						return nil, nil, fail
					}
					found := 0
					for _, rawBlock := range blocks {
						block, ok := rawBlock.(map[string]any)
						if !ok {
							return nil, nil, fail
						}
						buffs, ok := block["buffs"].([]any)
						if !ok {
							return nil, nil, fail
						}
						for _, rawBuff := range buffs {
							buff, ok := rawBuff.(map[string]any)
							if !ok {
								return nil, nil, fail
							}
							if buff["name"] == name {
								found++
								blockName, _ := block["block"].(string)
								if usedBlocks[blockName] {
									return nil, nil, errors.New("buff_conflict_or_unknown")
								}
								usedBlocks[blockName] = true
								// add_percent is a validated non-negative integer;
								// keep the multiplier an exact rational below
								// instead of routing it through float64.
								add, err := number(buff["add_percent"])
								if err != nil || add < 0 || add != math.Trunc(add) {
									return nil, nil, fail
								}
								total += int64(add)
							}
						}
					}
					if found != 1 {
						return nil, nil, errors.New("buff_conflict_or_unknown")
					}
				}
				categoryA := new(big.Rat).SetFrac64(100+total, 100)
				values[b.Output] = calculationValue{scalar: categoryA}
				if len(b.ExtraOutputs) == 3 {
					other := big.NewRat(1, 1)
					if v, err := operand(b.OtherCategory, inputs); err == nil {
						if q, err := rational(v); err == nil {
							other = new(big.Rat).Mul(q, big.NewRat(1, 100))
						}
					}
					totalMultiplier := new(big.Rat).Mul(categoryA, other)
					values[b.ExtraOutputs[0]] = calculationValue{scalar: totalMultiplier}
					baseAmount := new(big.Rat)
					if v, err := operand(b.BaseAmount, inputs); err == nil {
						if q, err := rational(v); err == nil {
							baseAmount = q
						}
					}
					values[b.ExtraOutputs[1]] = calculationValue{scalar: new(big.Rat).Mul(baseAmount, totalMultiplier)}
					values[b.ExtraOutputs[2]] = calculationValue{scalar: big.NewRat(int64(len(selected)), 1)}
				}
			}
		default:
			return nil, nil, fail
		}
	}
	if len(values) == 0 || len(values) > len(rule.Outputs) {
		return nil, nil, fail
	}
	outputs := map[string]any{}
	for _, port := range rule.Outputs {
		value, ok := values[port.Name]
		if !ok {
			continue
		}
		r := port.Rounding
		if r == nil || r.Mode != "half_up" || r.Digits == nil || *r.Digits < 0 || *r.Digits > 12 {
			return nil, nil, fail
		}
		switch {
		case value.probability != nil:
			outputs[port.Name] = formatCumulative(value.probability, value.trials, *r.Digits)
		case value.infinity:
			if port.Type != "decimal_or_infinity" {
				return nil, nil, fail
			}
			outputs[port.Name] = map[string]string{"kind": "infinity"}
		case value.record != nil:
			items := map[string]string{}
			for name, q := range value.record {
				items[name] = q.FloatString(*r.Digits)
			}
			outputs[port.Name] = items
		case value.scalar != nil:
			outputs[port.Name] = value.scalar.FloatString(*r.Digits)
		default:
			return nil, nil, fail
		}
	}
	return outputs, spec, nil
}
