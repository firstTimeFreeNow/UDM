package talewiki

// Pure calculation declarations and interpreter. No network, database, clock,
// randomness or numeric game constants are used by this file.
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
type calculationPort struct {
	Name  string `json:"name"`
	Type  string `json:"type"`
	Unit  string `json:"unit"`
	Range *struct {
		Min *float64 `json:"min"`
		Max *float64 `json:"max"`
	} `json:"range"`
	Required bool            `json:"required"`
	Default  json.RawMessage `json:"default"`
	Repeated bool            `json:"repeated"`
	Rounding *struct {
		Mode   string `json:"mode"`
		Digits *int   `json:"digits"`
	} `json:"rounding"`
}
type calculationCondition struct {
	Type  string `json:"type"`
	Left  string `json:"left"`
	Right string `json:"right"`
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
	FailureBehavior  string            `json:"failure_behavior"`
	ProbabilityField string            `json:"probability_field"`
	CostFields       map[string]string `json:"cost_fields"`
	AttemptsOutput   string            `json:"attempts_output"`
	ConsumeOnFailure bool              `json:"consume_on_failure"`
	Discount         string            `json:"discount"`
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
	if inputs == nil || len(inputs) != len(rule.Inputs) {
		return errors.New("missing/unknown input")
	}
	for _, p := range rule.Inputs {
		value, err := number(inputs[p.Name])
		if err != nil || !p.Required || p.Repeated || string(p.Default) != "null" || p.Range == nil || (p.Type != "integer" && p.Type != "decimal") || p.Type == "integer" && value != math.Trunc(value) {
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
		case "independent_constant_probability":
		case "less_than_or_equal":
			a, err := operand(p.Condition.Left, inputs)
			b, err2 := operand(p.Condition.Right, inputs)
			if err != nil || err2 != nil || a > b {
				return errors.New("reversed range")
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
	result := CalculationResult{Status: "unavailable", RuleID: ruleID, Version: e.document.Version, SHA256: e.document.SHA256, Outputs: map[string]any{}, Reasons: []string{}}
	rule, ok := e.rules[ruleID]
	if !ok {
		result.Reasons = []string{"unknown_rule"}
		return result
	}
	if rule.Status != "ready" {
		result.Status = "blocked"
		result.Reasons = append(result.Reasons, rule.BlockedReasons...)
		return result
	}
	if validateCalculationInputs(rule, inputs) != nil {
		result.Status = "invalid_input"
		result.Reasons = []string{"invalid_input"}
		return result
	}
	if reason := e.EquipmentReason(rule.ID, equipment...); reason != "" {
		result.Status = "blocked"
		result.Reasons = []string{reason}
		return result
	}
	outputs, err := e.calculateRule(rule, inputs)
	if err != nil {
		result.Status = "blocked"
		result.Reasons = []string{"unsupported_or_unverified_definition"}
		return result
	}
	result.Status = "ok"
	result.Outputs = outputs
	return result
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

func (e *CalculationEngine) calculateRule(rule calculationRule, inputs map[string]any) (map[string]any, error) {
	fail := errors.New("unsupported or unverified definition")
	if rule.Assumption || len(rule.Methods) == 0 || len(rule.Prerequisites) == 0 {
		return nil, fail
	}
	values := map[string]calculationValue{}
	for _, m := range rule.Methods {
		if len(m.FormulaRefs) > 0 {
			return nil, fail
		}
		for _, ref := range m.ParameterRefs {
			p, ok := e.parameters[ref]
			if !ok || p.RuleID != rule.ID || p.Status != "ready" || !validConfidence(p.Confidence) {
				return nil, fail
			}
			for _, c := range p.FieldConfidence {
				if c == nil || !validConfidence(*c) {
					return nil, fail
				}
			}
		}
		b := m.Bindings
		switch m.Type {
		case "cumulative_probability", "expectation":
			if len(m.ParameterRefs) != 0 {
				return nil, fail
			}
			p, err := operand(b.Probability, inputs)
			if err != nil || p < 0 || p > 1 {
				return nil, fail
			}
			if m.Type == "expectation" {
				if b.Distribution != "geometric" || b.ZeroProbability != "infinity" {
					return nil, fail
				}
				if p == 0 {
					values[b.Output] = calculationValue{infinity: true}
				} else {
					q, err := rational(p)
					if err != nil {
						return nil, err
					}
					values[b.Output] = calculationValue{scalar: new(big.Rat).Inv(q)}
				}
			} else {
				n, err := operand(b.Trials, inputs)
				if err != nil || n < 0 || n != math.Trunc(n) {
					return nil, fail
				}
				q, err := rational(p)
				if err != nil {
					return nil, err
				}
				values[b.Output] = calculationValue{probability: q, trials: uint64(n)}
			}
		case "table_lookup", "level_transition":
			if len(m.ParameterRefs) != 1 {
				return nil, fail
			}
			parameter := e.parameters[m.ParameterRefs[0]]
			if b.Rows != parameter.ID+"#/values/rows" || b.Interval != "from_inclusive_to_exclusive" {
				return nil, fail
			}
			rows, ok := parameter.Values["rows"].([]any)
			if !ok || len(rows) == 0 {
				return nil, fail
			}
			from, err := operand(b.From, inputs)
			to, err2 := operand(b.To, inputs)
			if err != nil || err2 != nil || from > to {
				return nil, fail
			}
			first, ok := rows[0].(map[string]any)
			if !ok {
				return nil, fail
			}
			last, ok := rows[len(rows)-1].(map[string]any)
			if !ok {
				return nil, fail
			}
			lo, err := number(first["from"])
			hi, err2 := number(last["to"])
			if err != nil || err2 != nil || from < lo || to > hi {
				return nil, fail
			}
			selected := []map[string]any{}
			for _, raw := range rows {
				row, ok := raw.(map[string]any)
				if !ok {
					return nil, fail
				}
				a, err := number(row["from"])
				z, err2 := number(row["to"])
				if err != nil || err2 != nil {
					return nil, fail
				}
				if a >= from && z <= to {
					if a != from+float64(len(selected)) || z != a+1 {
						return nil, fail
					}
					selected = append(selected, row)
				}
			}
			if float64(len(selected)) != to-from {
				return nil, fail
			}
			if m.Type == "table_lookup" {
				if parameter.Values["type"] != "eta_growth" || parameter.Values["failure_behavior"] != "not_applicable" {
					return nil, fail
				}
				var aggregate []string
				if json.Unmarshal(b.Aggregate, &aggregate) != nil || len(aggregate) != len(b.Outputs) {
					return nil, fail
				}
				for i, field := range aggregate {
					if field != b.Outputs[i] {
						return nil, fail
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
									return nil, err
								}
								if value.record[name] == nil {
									value.record[name] = new(big.Rat)
								}
								value.record[name].Add(value.record[name], q)
							}
						} else {
							if value.scalar == nil {
								return nil, fail
							}
							q, err := rational(row[field])
							if err != nil {
								return nil, err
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
			} else {
				var aggregate string
				if parameter.Values["type"] != "equipment_enhancement" || parameter.Values["failure_behavior"] != "retain_level" || b.FailureBehavior != parameter.ID+"#/values/failure_behavior" || !b.ConsumeOnFailure || b.Discount != "none" || json.Unmarshal(b.Aggregate, &aggregate) != nil || aggregate != "sum_geometric_expectations" {
					return nil, fail
				}
				totals := map[string]*big.Rat{b.AttemptsOutput: new(big.Rat)}
				for name := range b.CostFields {
					totals[name] = new(big.Rat)
				}
				for _, row := range selected {
					prob, ok := row[b.ProbabilityField].(string)
					if !ok {
						return nil, fail
					}
					p, err := rational(prob)
					if err != nil || p.Sign() <= 0 || p.Cmp(big.NewRat(1, 1)) > 0 {
						return nil, fail
					}
					trials := new(big.Rat).Inv(p)
					totals[b.AttemptsOutput].Add(totals[b.AttemptsOutput], trials)
					for name, field := range b.CostFields {
						cost, err := number(row[field])
						if err != nil || cost < 0 || cost != math.Trunc(cost) {
							return nil, fail
						}
						q, err := rational(row[field])
						if err != nil {
							return nil, err
						}
						totals[name].Add(totals[name], new(big.Rat).Mul(trials, q))
					}
				}
				for name, q := range totals {
					values[name] = calculationValue{scalar: q}
				}
			}
		default:
			return nil, fail
		}
	}
	if len(values) != len(rule.Outputs) {
		return nil, fail
	}
	outputs := map[string]any{}
	for _, port := range rule.Outputs {
		value, ok := values[port.Name]
		r := port.Rounding
		if !ok || r == nil || r.Mode != "half_up" || r.Digits == nil || *r.Digits < 0 || *r.Digits > 12 {
			return nil, fail
		}
		switch {
		case value.probability != nil:
			outputs[port.Name] = formatCumulative(value.probability, value.trials, *r.Digits)
		case value.infinity:
			if port.Type != "decimal_or_infinity" {
				return nil, fail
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
			return nil, fail
		}
	}
	return outputs, nil
}
