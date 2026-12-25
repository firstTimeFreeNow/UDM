package talewiki

import (
	"context"
	"encoding/json"
	"fmt"
	"log/slog"
	"math"
	"net/url"
	"reflect"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"
	"unicode"

	knowledge "github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain/talewiki"
	"golang.org/x/text/unicode/norm"
)

type CalculationInput struct {
	Name     string `json:"name"`
	Label    string `json:"label"`
	Type     string `json:"type"`
	Unit     string `json:"unit"`
	Required bool   `json:"required"`
	// RequiredWhen: applicable only when the selector input equals Equals.
	RequiredWhen *struct {
		Input  string  `json:"input"`
		Equals float64 `json:"equals"`
	} `json:"required_when"`
	Repeated bool   `json:"repeated"`
	Range    *struct {
		Min *float64 `json:"min"`
		Max *float64 `json:"max"`
	} `json:"range"`
}
type CalculationCandidate struct {
	Scope          string             `json:"scope"`
	ID             string             `json:"id"`
	Name           string             `json:"name"`
	Status         string             `json:"status"`
	SimulatorID    *string            `json:"simulator_id"`
	Guidance       string             `json:"guidance"`
	BlockedReasons []string           `json:"blocked_reasons"`
	Assumption     bool               `json:"assumption"`
	Inputs         []CalculationInput `json:"inputs"`
	Methods        []struct {
		Type          string   `json:"type"`
		ParameterRefs []string `json:"parameter_refs"`
	} `json:"methods"`
	SourceNotes string `json:"-"`
	// StringValues are the declared buff/option names for this rule, used
	// to canonicalize a user-written name to the definition's exact
	// spelling. Not sent to the extractor.
	StringValues []string `json:"-"`
}

// CalculationExtraction is the extractor port contract. Numeric, single
// string, and repeated string inputs are separate maps so the extractor
// cannot smuggle a string value through a numeric port (or vice versa).
// Every supplied value needs evidence that occurs verbatim in the user's
// question; see verifiedExtraction.
type CalculationExtraction struct {
	RuleID               string              `json:"rule_id"`
	Inputs               map[string]float64  `json:"inputs"`
	StringInputs         map[string]string   `json:"string_inputs"`
	RepeatedStringInputs map[string][]string `json:"repeated_string_inputs"`
	Evidence             map[string]string   `json:"evidence"`
	RepeatedEvidence     map[string][]string `json:"repeated_evidence"`
}
type CalculationExtractor interface {
	ExtractCalculation(context.Context, string, []CalculationCandidate) (CalculationExtraction, int, int, error)
}
type calculationCatalog struct {
	Parameters []struct {
		ID         string `json:"id"`
		RuleID     string `json:"rule_id"`
		Confidence string `json:"confidence"`
		Source     []struct {
			URL            string `json:"url"`
			OriginalRegion string `json:"original_region"`
		} `json:"source"`
		// Only display names are read here, to match a question that names a
		// buff or option directly. Numeric parameter values stay in the
		// engine; the chat layer never re-interprets them.
		Values struct {
			Blocks []struct {
				Buffs []struct {
					Name string `json:"name"`
				} `json:"buffs"`
			} `json:"blocks"`
			Rows []struct {
				Name string `json:"name"`
			} `json:"rows"`
			Recipes []struct {
				Name      string `json:"name"`
				Materials []struct {
					Name string `json:"name"`
				} `json:"materials"`
			} `json:"recipes"`
			Categories []struct {
				Buffs []struct {
					Name string `json:"name"`
				} `json:"buffs"`
			} `json:"categories"`
			Equipment []struct {
				Name     string              `json:"name"`
				Slot     string              `json:"slot"`
				Level    float64             `json:"level"`
				Base     map[string]*float64 `json:"base"`
				Caps     map[string]*float64 `json:"caps"`
				Mix      *float64            `json:"mix"`
				BianuFee *float64            `json:"bianuFee"`
				EtaFee   *float64            `json:"etaFee"`
				Eta      bool                `json:"eta"`
			} `json:"equipment"`
			Skills []struct {
				Character          string `json:"character"`
				Name               string `json:"name"`
				DisplayName        string `json:"display_name"`
				PowerPercent       string `json:"power_percent"`
				HitCount           int    `json:"hit_count"`
				CriticalMultiplier string `json:"critical_multiplier"`
				TotalCheck         string `json:"total_check"`
			} `json:"skills"`
			Monsters []struct {
				Name     string   `json:"name"`
				Context  string   `json:"context"`
				AGITotal *float64 `json:"agi_total"`
				HP       *float64 `json:"hp"`
			} `json:"monsters"`
			Modes map[string]json.RawMessage `json:"modes"`
		} `json:"values"`
	} `json:"parameter_sets"`
	Rules    []CalculationCandidate `json:"rules"`
	Registry []struct {
		StableKey      string   `json:"stable_key"`
		JPName         string   `json:"jp_name"`
		EntityRef      string   `json:"entity_ref"`
		VocabularyRefs []string `json:"vocabulary_refs"`
		SimulatorID    *string  `json:"simulator_id"`
	} `json:"registry"`
}
type chatCalculation struct {
	datasetVersion string
	context        string
	sources        []knowledge.EntityRef
	result         knowledge.CalculationResult
	missing        []knowledge.MissingInput
	token, answer  string
	complete       bool
}

// A bare numeric continuation changes the stage, never the target item.
var equipmentStageContinuation = regexp.MustCompile(`^\s*(?:目標(?:強化段階|値)?(?:は|を)?\s*)?[+＋]?[0-9０-９]+(?:です)?[。.!！?？]?\s*$`)

var equipmentCalculationIntent = regexp.MustCompile(`強化|[+＋][0-9０-９]`)
var equipmentStageIntent = regexp.MustCompile(`[+＋][0-9０-９]|[0-9０-９]+(?:から|→)|現在(?:値|強化段階)`)
var equipmentExplicitCalculation = regexp.MustCompile(`計算|期待費用|何回`)

var calculationIntent = regexp.MustCompile(`計算|必要|期待|確率|何回|何個|費用|素材|材料|シミュレータ|計算機`)
var koreanReferenceIntent = regexp.MustCompile(`韓国(?:参考値|版の(?:参考値|値|確率))(?:で|を使)`)
var aggregateCalculationIntent = regexp.MustCompile(`全利用者|全ユーザー|利用者全体|集合実測`)
var randomCalculationIntent = regexp.MustCompile(`乱数|ランダム|試行して|試行実行|シミュレート`)
var inputLiteral = regexp.MustCompile(`[-+]?[0-9][0-9,]*(?:\.[0-9]+)?(?:[eE][-+]?[0-9]+)?(?:%|万|億)?`)
var explanationNumber = regexp.MustCompile(`[\p{N}〇零一二三四五六七八九十百千万億兆]`)

// Encrypt (インクリ) consultation wording that is not a plain calculation
// request. It only opens the calculation path together with インクリ, so a
// knowledge question about the item itself still goes to RAG.
var encryptConsultationIntent = regexp.MustCompile(`相談|どうすれば|どうしたら|優先|通っている|通った|試す|試したら|王室|いくら`)
var legacyEncryptIntent = regexp.MustCompile(`王室`)
var legacyEncryptNegation = regexp.MustCompile(`王室[^。]*?(ではなく|じゃなく|以外|使わない|使わず)`)
var encryptCostIntent = regexp.MustCompile(`費用|いくら|価格|単価|購入|買う|買えば`)
var encryptExplicitProbability = regexp.MustCompile(`確率|期待試行|累積確率|少なくとも|以内に[^。]*成功`)
var explicitAtLeastOneSuccess = regexp.MustCompile(`少なくとも\s*[0-9０-９]*\s*回|1回でも|一回でも|以内に[^。]*成功|次回[^。]*成功|次に成功|累積確率`)
var multiSuccessIntent = regexp.MustCompile(`(?:あと|さらに|連続で?|続けて)\s*[0-9０-９]+\s*回\s*(?:成功|通)|[0-9０-９]+\s*回\s*(?:連続成功|成功させ|通したい|成功したい)`)
var ambiguousTrialPattern = regexp.MustCompile(`([0-9０-９]+)\s*回\s*(?:試す|試したら|試行する|試行したら|やる|回す)`)
var trialCountPattern = regexp.MustCompile(`([0-9０-９]+)\s*回\s*(?:試す|試したら|試行する|試行したら|以内|試行)`)
var currentSuccessesPattern = regexp.MustCompile(`([0-9０-９]+)\s*回\s*(?:通っている|通った|成功している|成功済み|成功した|成功しています)`)
var currentSuccessesPatternAlt = regexp.MustCompile(`成功済み\s*(?:は)?\s*([0-9０-９]+)\s*回`)
var explicitModeNumber = regexp.MustCompile(`(?:方式|モード|種類|mode)\s*[:：=]?\s*[01]`)
var emptyRepeatedEvidence = regexp.MustCompile(`なし|無し|ない|ありません|空`)
var existingOptionsNone = regexp.MustCompile(`(?:既存オプション|既存|オプション)[^。]{0,6}?(?:なし|無し|ない|ありません)|既存なし`)

func calculationQuestionIntent(question string) bool {
	q := norm.NFKC.String(question)
	if calculationIntent.MatchString(q) || randomCalculationIntent.MatchString(q) {
		return true
	}
	return strings.Contains(q, "インクリ") && encryptConsultationIntent.MatchString(q)
}

func (s *Service) loadCalculationCatalog(ctx context.Context) (*knowledge.CalculationEngine, calculationCatalog, error) {
	var catalog calculationCatalog
	if s.calculations == nil {
		return nil, catalog, nil
	}
	raw, err := s.calculations.CalculationDocument(ctx)
	if err != nil || len(raw) == 0 {
		return nil, catalog, err
	}
	engine, err := knowledge.NewCalculationEngine(raw)
	if err != nil {
		return nil, catalog, err
	}
	var document knowledge.CalculationDocument
	if json.Unmarshal(raw, &document) != nil || json.Unmarshal([]byte(document.Payload), &catalog) != nil {
		return nil, catalog, knowledge.Fail("UPSTREAM_UNAVAILABLE")
	}
	for i := range catalog.Rules {
		if catalog.Rules[i].SimulatorID == nil {
			for _, entry := range catalog.Registry {
				if entry.StableKey == catalog.Rules[i].ID && entry.SimulatorID != nil {
					catalog.Rules[i].SimulatorID = entry.SimulatorID
				}
			}
		}
		// Guidance kind is declared per rule; derive it from the declared
		// blocked reasons only when an older payload omits the field, so a
		// Korean-reference-only rule is never presented as a JP result.
		if catalog.Rules[i].Guidance == "" {
			switch {
			case catalog.Rules[i].Assumption:
				catalog.Rules[i].Guidance = "assumption_notice"
			default:
				for _, reason := range catalog.Rules[i].BlockedReasons {
					if strings.Contains(reason, "韓国参考値") {
						catalog.Rules[i].Guidance = "korean_reference_notice"
					}
				}
			}
		}
		for _, parameter := range catalog.Parameters {
			if parameter.RuleID != catalog.Rules[i].ID {
				continue
			}
			for _, block := range parameter.Values.Blocks {
				for _, buff := range block.Buffs {
					if buff.Name != "" {
						catalog.Rules[i].StringValues = append(catalog.Rules[i].StringValues, buff.Name)
					}
				}
			}
			for _, row := range parameter.Values.Rows {
				if row.Name != "" {
					catalog.Rules[i].StringValues = append(catalog.Rules[i].StringValues, row.Name)
				}
			}
			for _, recipe := range parameter.Values.Recipes {
				if recipe.Name != "" {
					catalog.Rules[i].StringValues = append(catalog.Rules[i].StringValues, recipe.Name)
				}
				for _, material := range recipe.Materials {
					if material.Name != "" {
						catalog.Rules[i].StringValues = append(catalog.Rules[i].StringValues, material.Name)
					}
				}
			}
			for _, category := range parameter.Values.Categories {
				for _, buff := range category.Buffs {
					if buff.Name != "" {
						catalog.Rules[i].StringValues = append(catalog.Rules[i].StringValues, buff.Name)
					}
				}
			}
		}
		{
			unique := catalog.Rules[i].StringValues[:0]
			seenValues := map[string]bool{}
			for _, value := range catalog.Rules[i].StringValues {
				if !seenValues[value] {
					seenValues[value] = true
					unique = append(unique, value)
				}
			}
			catalog.Rules[i].StringValues = unique
		}
		seen := map[string]bool{}
		for _, method := range catalog.Rules[i].Methods {
			for _, ref := range method.ParameterRefs {
				for _, parameter := range catalog.Parameters {
					if parameter.ID != ref {
						continue
					}
					for _, source := range parameter.Source {
						if source.URL != "" && !seen[source.URL] {
							kind := "日本版側の資料"
							if source.OriginalRegion == "kr" {
								kind = "韓国公式由来・日本版同等性確認済みの資料"
							}
							if parameter.Confidence == "observed" {
								kind += "（観測）"
							}
							catalog.Rules[i].SourceNotes += "\n出典: " + source.URL + " — " + kind
							seen[source.URL] = true
						}
					}
				}
			}
		}
	}
	return engine, catalog, nil
}

func calculationCandidates(question string, catalog calculationCatalog, ranked []knowledge.Candidate) []CalculationCandidate {
	q := norm.NFKC.String(question)
	if !calculationQuestionIntent(q) {
		return nil
	}
	matched := map[string]bool{}
	for _, entry := range catalog.Registry {
		words := append([]string{entry.JPName}, entry.VocabularyRefs...)
		if _, name, ok := strings.Cut(entry.EntityRef, ":"); ok {
			words = append(words, name)
		}
		for _, word := range words {
			if word != "" && strings.Contains(q, word) {
				matched[entry.StableKey] = true
			}
		}
		for _, candidate := range ranked {
			if entry.EntityRef != "" && (entry.EntityRef == candidate.Type+":"+candidate.Slug || entry.EntityRef == candidate.Type+":"+candidate.Title) {
				matched[entry.StableKey] = true
			}
		}
	}
	// A question that names a buff or an option verbatim matches the rule
	// whose parameter set declares that name. This only widens the
	// candidate list for the extractor; it never fills an input by itself,
	// because mentioning two buffs can also mean comparing them.
	for _, parameter := range catalog.Parameters {
		if parameter.RuleID == "" {
			continue
		}
		names := []string{}
		for _, block := range parameter.Values.Blocks {
			for _, buff := range block.Buffs {
				names = append(names, buff.Name)
			}
		}
		for _, row := range parameter.Values.Rows {
			names = append(names, row.Name)
		}
		for name := range parameter.Values.Modes {
			names = append(names, name)
		}
		for _, name := range names {
			if len([]rune(name)) >= 2 && strings.Contains(q, norm.NFKC.String(name)) {
				matched[parameter.RuleID] = true
			}
		}
	}
	// The rule's own confirmed display name also opens the candidate list,
	// so naming the calculator itself is enough with a calculation intent.
	for _, rule := range catalog.Rules {
		if rule.Name != "" && strings.Contains(q, norm.NFKC.String(rule.Name)) {
			matched[rule.ID] = true
		}
	}
	var result []CalculationCandidate
	for _, rule := range catalog.Rules {
		general := false
		for _, method := range rule.Methods {
			if method.Type == "cumulative_probability" {
				general = strings.Contains(q, "累積確率") || strings.Contains(q, "期待回数") || strings.Contains(q, "%") && strings.Contains(q, "回")
			}
		}
		if matched[rule.ID] || general {
			result = append(result, rule)
		}
	}
	return result
}

func calculationPort(rule CalculationCandidate, name string) *CalculationInput {
	for i := range rule.Inputs {
		if rule.Inputs[i].Name == name {
			return &rule.Inputs[i]
		}
	}
	return nil
}

// Selector ports are integer inputs whose value is chosen by name in the
// question or the form. The label-to-value mapping is fixed here, next to
// the missing-input options, so neither the extractor nor the form can
// invent a different meaning for a number.
var enumeratedOption = regexp.MustCompile(`(?:^|[（、。])\s*(\d+)\s*=\s*([^、）]+)`)

func selectorOptions(port CalculationInput) []string {
	if matches := enumeratedOption.FindAllStringSubmatch(port.Label, -1); len(matches) >= 2 {
		options := make([]string, 0, len(matches))
		for _, match := range matches {
			label := strings.TrimSpace(strings.Split(match[2], "。")[0])
			options = append(options, label)
		}
		return options
	}
	switch port.Name {
	case "mode":
		return []string{"ビアヌのインクリ", "エタインクリ"}
	case "dungeon_category":
		return []string{"マーキュリアル／アビス", "その他"}
	case "core_class":
		return []string{"火力", "補助"}
	case "inherit_kind":
		return []string{"エンチャント継承", "装備強化値継承"}
	}
	return nil
}
func selectorLabelValue(port CalculationInput, label string) (float64, bool) {
	for i, option := range selectorOptions(port) {
		if norm.NFKC.String(label) == norm.NFKC.String(option) {
			return float64(i), true
		}
	}
	return 0, false
}

// canonicalStringValue maps a user-written name to the definition's exact
// spelling when they differ only by character width, e.g. half-width
// parentheses in a buff name. NFKC alone would rewrite the declared
// full-width name into a spelling the engine does not recognize. An
// unmatched name is kept as written; the engine then refuses it instead
// of the chat layer guessing a different name.
func canonicalStringValue(rule CalculationCandidate, value string) string {
	normalized := norm.NFKC.String(value)
	match := ""
	for _, declared := range rule.StringValues {
		if declared == value {
			return declared
		}
		if norm.NFKC.String(declared) == normalized {
			if match != "" && match != declared {
				return value
			}
			match = declared
		}
	}
	if match != "" {
		return match
	}
	return value
}

// selectorEvidenceValue accepts a method name that occurs verbatim in the
// question as evidence for a selector value, e.g. ビアヌ for mode 0. The
// extractor still cannot fabricate a method the user did not name.
func selectorEvidenceValue(port CalculationInput, evidence string) (float64, bool) {
	switch port.Name {
	case "mode":
		switch evidence {
		case "ビアヌ", "ビアヌのインクリ":
			return 0, true
		case "エタインクリ":
			return 1, true
		}
	case "dungeon_category":
		switch evidence {
		case "マーキュリアル", "アビス":
			return 0, true
		}
	case "core_class":
		switch evidence {
		case "火力":
			return 0, true
		case "補助":
			return 1, true
		}
	}
	return 0, false
}

func validCalculationInput(port CalculationInput, value any) bool {
	if port.Type == "string" {
		if port.Repeated {
			raw, ok := value.([]any)
			if !ok || len(raw) == 0 && port.Name != "existing_options" {
				return false
			}
			seen := map[string]bool{}
			for _, item := range raw {
				text, ok := item.(string)
				if !ok || text == "" || text != strings.TrimSpace(text) || seen[text] {
					return false
				}
				seen[text] = true
			}
			return true
		}
		text, ok := value.(string)
		return ok && text != "" && text == strings.TrimSpace(text)
	}
	v, ok := value.(float64)
	return ok && !port.Repeated && !math.IsNaN(v) && !math.IsInf(v, 0) && math.Abs(v) <= 9007199254740991 &&
		(port.Type == "decimal" || port.Type == "integer" && v == math.Trunc(v)) && port.Range != nil &&
		(port.Range.Min == nil || v >= *port.Range.Min) && (port.Range.Max == nil || v <= *port.Range.Max)
}

// normalizeFormInput converts one form value (existing inputs field) to the
// engine's input shape: selector labels to their fixed values, numeric
// strings to numbers, and a repeated string field split on 、, or newline
// exactly like the simulator form. An empty repeated field, or なし for
// existing_options, means an explicitly empty list.
func normalizeFormInput(rule CalculationCandidate, port CalculationInput, value any) (any, bool) {
	if port.Type == "string" {
		if !port.Repeated {
			text, ok := value.(string)
			if !ok {
				return nil, false
			}
			text = canonicalStringValue(rule, strings.TrimSpace(text))
			return text, validCalculationInput(port, text)
		}
		var items []any
		switch v := value.(type) {
		case string:
			text := strings.TrimSpace(v)
			if text == "" || port.Name == "existing_options" && emptyRepeatedEvidence.MatchString(text) && len([]rune(text)) <= 6 {
				items = []any{}
				break
			}
			for _, part := range strings.FieldsFunc(text, func(r rune) bool {
				return r == '、' || r == ',' || r == '\n'
			}) {
				if part = strings.TrimSpace(part); part != "" {
					items = append(items, canonicalStringValue(rule, part))
				}
			}
			if items == nil {
				items = []any{}
			}
		case []string:
			items = []any{}
			for _, item := range v {
				items = append(items, canonicalStringValue(rule, strings.TrimSpace(item)))
			}
		case []any:
			items = []any{}
			for _, item := range v {
				text, ok := item.(string)
				if !ok {
					return nil, false
				}
				items = append(items, canonicalStringValue(rule, strings.TrimSpace(text)))
			}
		default:
			return nil, false
		}
		return items, validCalculationInput(port, items)
	}
	switch v := value.(type) {
	case string:
		text := strings.TrimSpace(norm.NFKC.String(v))
		if selected, ok := selectorLabelValue(port, text); ok {
			return selected, validCalculationInput(port, selected)
		}
		parsed, err := strconv.ParseFloat(text, 64)
		if err != nil {
			return nil, false
		}
		return parsed, validCalculationInput(port, parsed)
	case float64:
		return v, validCalculationInput(port, v)
	case int:
		return float64(v), validCalculationInput(port, float64(v))
	case int64:
		return float64(v), validCalculationInput(port, float64(v))
	case json.Number:
		parsed, err := v.Float64()
		if err != nil {
			return nil, false
		}
		return parsed, validCalculationInput(port, parsed)
	}
	return nil, false
}
func mergeCalculationInputs(rule CalculationCandidate, collected, supplied map[string]any) bool {
	for name, value := range supplied {
		port := calculationPort(rule, name)
		if port == nil {
			return false
		}
		normalized, ok := normalizeFormInput(rule, *port, value)
		if !ok {
			return false
		}
		collected[name] = normalized
	}
	return true
}

// Evidence must occur verbatim in the actual user message, for every input
// kind. A numeric value needs its entire numeric literal (the extractor
// cannot invent values, take part of a larger number, or silently convert
// a percent to a probability incorrectly). A string value must equal its
// evidence and that evidence must be a substring of the question, so the
// extractor cannot invent a buff or option name the user did not write;
// the engine then exact-matches the name against the parameter set. A
// repeated string input needs one such evidence entry per value, in
// order. The only empty repeated value accepted is existing_options with
// evidence that explicitly says there are none.
func verifiedExtraction(question string, candidates []CalculationCandidate, extracted CalculationExtraction) (CalculationCandidate, map[string]any, bool) {
	var rule CalculationCandidate
	for _, candidate := range candidates {
		if candidate.ID == extracted.RuleID {
			rule = candidate
		}
	}
	if rule.ID == "" {
		return rule, nil, false
	}
	normalizedQuestion := strings.ReplaceAll(norm.NFKC.String(question), "−", "-")
	literals := map[string]bool{}
	for _, literal := range inputLiteral.FindAllString(normalizedQuestion, -1) {
		literals[literal] = true
	}
	values := map[string]any{}
	seen := map[string]bool{}
	for name, value := range extracted.Inputs {
		port := calculationPort(rule, name)
		evidence := strings.ReplaceAll(norm.NFKC.String(extracted.Evidence[name]), "−", "-")
		if port == nil || seen[name] || port.Type == "string" || port.Repeated || math.IsNaN(value) || math.IsInf(value, 0) {
			return rule, nil, false
		}
		seen[name] = true
		if selected, ok := selectorEvidenceValue(*port, evidence); ok {
			if !strings.Contains(normalizedQuestion, evidence) || selected != value || !validCalculationInput(*port, value) {
				return rule, nil, false
			}
			values[name] = value
			continue
		}
		if !literals[evidence] {
			return rule, nil, false
		}
		multiplier := 1.0
		if strings.HasSuffix(evidence, "%") {
			multiplier = .01
			evidence = strings.TrimSuffix(evidence, "%")
		}
		if strings.HasSuffix(evidence, "万") {
			multiplier = 10000
			evidence = strings.TrimSuffix(evidence, "万")
		}
		if strings.HasSuffix(evidence, "億") {
			multiplier = 100000000
			evidence = strings.TrimSuffix(evidence, "億")
		}
		literal, err := strconv.ParseFloat(strings.ReplaceAll(evidence, ",", ""), 64)
		// Decimal input such as 29% must compare under the same normal binary64
		// division used by JSON inputs; avoid 29*.01 introducing a second error.
		if multiplier == .01 {
			literal /= 100
		} else {
			literal *= multiplier
		}
		if err != nil || literal != value || !validCalculationInput(*port, value) {
			return rule, nil, false
		}
		values[name] = value
	}
	for name, value := range extracted.StringInputs {
		port := calculationPort(rule, name)
		evidence := norm.NFKC.String(extracted.Evidence[name])
		if port == nil || seen[name] || port.Repeated ||
			norm.NFKC.String(value) != evidence || !strings.Contains(normalizedQuestion, evidence) {
			return rule, nil, false
		}
		// Selector ports are integer inputs chosen by name; the extractor
		// prompt sends the written name, so accept exactly that name (with
		// verbatim evidence) and convert through the fixed label mapping.
		if port.Type != "string" {
			selected, ok := selectorLabelValue(*port, value)
			if !ok {
				if evidenceValue, evidenceOK := selectorEvidenceValue(*port, evidence); evidenceOK {
					selected, ok = evidenceValue, true
				}
			}
			if !ok || !validCalculationInput(*port, selected) {
				return rule, nil, false
			}
			seen[name] = true
			values[name] = selected
			continue
		}
		if !validCalculationInput(*port, value) {
			return rule, nil, false
		}
		seen[name] = true
		values[name] = canonicalStringValue(rule, value)
	}
	for name, list := range extracted.RepeatedStringInputs {
		port := calculationPort(rule, name)
		evidence := extracted.RepeatedEvidence[name]
		if port == nil || seen[name] || port.Type != "string" || !port.Repeated {
			return rule, nil, false
		}
		seen[name] = true
		if len(list) == 0 {
			if port.Name != "existing_options" || len(evidence) != 1 {
				return rule, nil, false
			}
			text := norm.NFKC.String(evidence[0])
			if !strings.Contains(normalizedQuestion, text) || !emptyRepeatedEvidence.MatchString(text) {
				return rule, nil, false
			}
			values[name] = []any{}
			continue
		}
		if len(evidence) != len(list) {
			return rule, nil, false
		}
		items := []any{}
		for i, value := range list {
			text := norm.NFKC.String(evidence[i])
			if norm.NFKC.String(value) != text || !strings.Contains(normalizedQuestion, text) {
				return rule, nil, false
			}
			items = append(items, canonicalStringValue(rule, value))
		}
		if !validCalculationInput(*port, items) {
			return rule, nil, false
		}
		values[name] = items
	}
	// Evidence without a supplied value is not a harmless extra: it would
	// let the extractor claim grounding for inputs it did not declare.
	for name := range extracted.Evidence {
		if !seen[name] {
			return rule, nil, false
		}
	}
	for name := range extracted.RepeatedEvidence {
		if !seen[name] {
			return rule, nil, false
		}
	}
	return rule, values, true
}

func ruleHasMethod(rule CalculationCandidate, methodType string) bool {
	for _, method := range rule.Methods {
		if method.Type == methodType {
			return true
		}
	}
	return false
}
func isEncryptRule(rule CalculationCandidate) bool {
	return ruleHasMethod(rule, "encrypt_probability")
}
func koreanReferenceRule(rule CalculationCandidate) bool {
	if rule.Guidance == "korean_reference_notice" {
		return true
	}
	for _, reason := range rule.BlockedReasons {
		if strings.Contains(reason, "韓国参考値") {
			return true
		}
	}
	return false
}

// simulatorGuidanceLine links to the simulator screen for one rule,
// carrying the already-collected inputs as query parameters named after
// the rule's input ports, which is the form the simulator screen reads.
// Repeated string inputs are joined with 、, the separator its form
// splits on. The link is plain answer text: no new response field.
func simulatorGuidanceLine(rule CalculationCandidate, inputs map[string]any) string {
	if rule.ID == "" {
		return "シミュレータ画面で条件を変えて確認できます: /talewiki/simulator/"
	}
	query := url.Values{}
	query.Set("rule", rule.ID)
	for _, port := range rule.Inputs {
		value, ok := inputs[port.Name]
		if !ok {
			continue
		}
		if text, ok := guidanceInputText(value); ok {
			query.Set(port.Name, text)
		}
	}
	return "シミュレータ画面で条件を変えて確認できます: /talewiki/simulator/?" + query.Encode()
}
func guidanceInputText(value any) (string, bool) {
	switch v := value.(type) {
	case string:
		return v, true
	case float64:
		if math.IsNaN(v) || math.IsInf(v, 0) {
			return "", false
		}
		return strconv.FormatFloat(v, 'f', -1, 64), true
	case int:
		return strconv.Itoa(v), true
	case []string:
		return strings.Join(v, "、"), true
	case []any:
		parts := []string{}
		for _, item := range v {
			text, ok := item.(string)
			if !ok {
				return "", false
			}
			parts = append(parts, text)
		}
		return strings.Join(parts, "、"), true
	}
	return "", false
}
func simulatorGuidanceLines(candidates []CalculationCandidate, inputs map[string]any) string {
	seen := map[string]bool{}
	lines := []string{}
	for _, rule := range candidates {
		if rule.ID == "" || seen[rule.ID] {
			continue
		}
		seen[rule.ID] = true
		lines = append(lines, simulatorGuidanceLine(rule, inputs))
	}
	return strings.Join(lines, "\n")
}
func guidanceLinesOrGeneric(candidates []CalculationCandidate) string {
	if lines := simulatorGuidanceLines(candidates, nil); lines != "" {
		return lines
	}
	return simulatorGuidanceLine(CalculationCandidate{}, nil)
}
func appendSimulatorGuidance(answer string, rule CalculationCandidate, inputs map[string]any) string {
	if strings.Contains(answer, "/talewiki/simulator/") {
		return answer
	}
	if answer != "" && !strings.HasSuffix(answer, "\n") {
		answer += "\n"
	}
	return answer + simulatorGuidanceLine(rule, inputs)
}

// guidanceCalculation is a confirmation or refusal that still names the
// rule and links to its simulator screen with the inputs collected so
// far, within the existing answer/calculation response shape.
func guidanceCalculation(reason, message string, rule CalculationCandidate, inputs map[string]any) *chatCalculation {
	return &chatCalculation{
		result: knowledge.CalculationResult{Status: "unavailable", RuleID: rule.ID, Outputs: map[string]any{}, Reasons: []string{reason}},
		answer: appendSimulatorGuidance(message, rule, inputs),
	}
}

// plannerGuidanceCalculation guides consultations that span a full
// equipment set, budget, period, or inventory to the TalesNote planner
// screen, carrying the inputs collected so far. Single-part, one-or-two
// stat calculations stay in chat; the boundary is whether the question
// is a plan for a whole set rather than a single calculation.
func plannerGuidanceCalculation(reason, message string, rule CalculationCandidate, inputs map[string]any) *chatCalculation {
	query := url.Values{}
	for _, port := range rule.Inputs {
		value, ok := inputs[port.Name]
		if !ok {
			continue
		}
		if text, ok := guidanceInputText(value); ok {
			query.Set(port.Name, text)
		}
	}
	link := "/talewiki/planner/"
	if encoded := query.Encode(); encoded != "" {
		link += "?" + encoded
	}
	return &chatCalculation{
		result: knowledge.CalculationResult{Status: "unavailable", RuleID: rule.ID, Outputs: map[string]any{}, Reasons: []string{reason}},
		answer: message + "\n装備一式・予算・期間・在庫を含めた計画はTalesNoteの装備条件・強化計画で確認できます: " + link,
	}
}

var plannerPlanIntent = regexp.MustCompile(`装備一式|予算|期間|在庫|いつまで|週間収入|到達週|資金計画`)

func capturedInt(pattern *regexp.Regexp, question string) (int, bool) {
	match := pattern.FindStringSubmatch(question)
	if match == nil {
		return 0, false
	}
	value, err := strconv.Atoi(norm.NFKC.String(match[1]))
	return value, err == nil
}

// applyDeterministicCalculationInputs fixes the inputs whose meaning is
// decided by wording, not by extractor judgement: the encrypt method
// (ビアヌ first; エタ only when named), an already-succeeded count such
// as 5回通っている, and an explicitly empty existing_options. When both
// methods are named, or neither is, mode is left missing so the form
// asks instead of the extractor guessing.
func applyDeterministicCalculationInputs(question string, rule CalculationCandidate, values map[string]any) {
	q := norm.NFKC.String(question)
	if isEncryptRule(rule) {
		trimmed := strings.TrimSpace(q)
		hasBianu := strings.Contains(q, "ビアヌ")
		hasEta := strings.Contains(q, "エタインクリ")
		switch {
		case trimmed == "エタ" || trimmed == "エタインクリ":
			values["mode"] = float64(1)
		case trimmed == "ビアヌ" || trimmed == "ビアヌのインクリ":
			values["mode"] = float64(0)
		case hasBianu && hasEta:
			delete(values, "mode")
		case hasBianu:
			values["mode"] = float64(0)
		case hasEta:
			values["mode"] = float64(1)
		case explicitModeNumber.MatchString(q):
			// An explicitly numbered method stays as extracted.
		default:
			delete(values, "mode")
		}
		if successes, ok := capturedInt(currentSuccessesPattern, q); ok {
			values["current_successes"] = float64(successes)
		} else if successes, ok := capturedInt(currentSuccessesPatternAlt, q); ok {
			values["current_successes"] = float64(successes)
		}
	}
	if calculationPort(rule, "existing_options") != nil {
		if _, ok := values["existing_options"]; !ok && existingOptionsNone.MatchString(q) {
			values["existing_options"] = []any{}
		}
	}
}

// applyMasterNameInputs fills inputs from the shared canonical masters
// when the question names an equipment, skill, or monster verbatim. Only
// absent inputs are filled, only unambiguous matches are used, and unknown
// master values (null caps/fees/AGI) stay manual. This mirrors the
// simulator presets so chat and simulator read the same values.
func applyMasterNameInputs(question string, catalog calculationCatalog, rule CalculationCandidate, values map[string]any) {
	q := norm.NFKC.String(question)
	fill := func(name string, value float64) {
		if _, ok := values[name]; !ok && calculationPort(rule, name) != nil {
			values[name] = value
		}
	}
	for _, parameter := range catalog.Parameters {
		if parameter.RuleID != rule.ID {
			continue
		}
		if rule.ID == "calculator:encrypt" && len(parameter.Values.Equipment) > 0 {
			best := ""
			for _, row := range parameter.Values.Equipment {
				if row.Name != "" && strings.Contains(q, norm.NFKC.String(row.Name)) && len(row.Name) > len(best) {
					best = row.Name
				}
			}
			if best == "" {
				continue
			}
			var rows []int
			for i, row := range parameter.Values.Equipment {
				if row.Name == best {
					rows = append(rows, i)
				}
			}
			common := func(get func(int) *float64) (float64, bool) {
				var found *float64
				for _, i := range rows {
					value := get(i)
					if value == nil {
						return 0, false
					}
					if found == nil {
						found = value
					} else if *found != *value {
						return 0, false
					}
				}
				if found == nil {
					return 0, false
				}
				return *found, true
			}
			if value, ok := common(func(i int) *float64 { return parameter.Values.Equipment[i].Mix }); ok {
				fill("mix_count", value)
			}
			if value, ok := common(func(i int) *float64 { return parameter.Values.Equipment[i].BianuFee }); ok {
				fill("bianu_fee", value)
			}
			if value, ok := common(func(i int) *float64 { return parameter.Values.Equipment[i].EtaFee }); ok {
				fill("eta_fee", value)
			}
			eta := parameter.Values.Equipment[rows[0]].Eta
			sameEta := true
			for _, i := range rows {
				if parameter.Values.Equipment[i].Eta != eta {
					sameEta = false
				}
			}
			if sameEta {
				if eta {
					fill("eta_eligible", 1)
				} else {
					fill("eta_eligible", 0)
				}
			}
			stat := ""
			if scrollStat, ok := values["scroll_stat"].(float64); ok {
				stat = map[float64]string{0: "S", 1: "H", 3: "I", 4: "M"}[scrollStat]
			} else {
				for keyword, key := range map[string]string{
					"MR": "M", "抗魔": "M", "INT": "I", "魔力": "I",
					"STAB": "S", "刺突": "S", "HACK": "H", "斬撃": "H",
				} {
					if strings.Contains(q, keyword) {
						if stat != "" && stat != key {
							stat = ""
							break
						}
						stat = key
					}
				}
			}
			if stat != "" {
				if value, ok := common(func(i int) *float64 { return parameter.Values.Equipment[i].Caps[stat] }); ok && value > 0 {
					fill("cap_value", value)
				}
				if value, ok := common(func(i int) *float64 { return parameter.Values.Equipment[i].Base[stat] }); ok {
					fill("current_value", value)
				}
			}
		}
		if rule.ID == "calculator:damage" && len(parameter.Values.Skills) > 0 {
			best := ""
			for _, row := range parameter.Values.Skills {
				name := row.DisplayName
				if name == "" {
					name = row.Name
				}
				if name != "" && strings.Contains(q, norm.NFKC.String(name)) && len(name) > len(best) {
					best = name
				}
			}
			if best == "" {
				continue
			}
			var matched []int
			for i, row := range parameter.Values.Skills {
				name := row.DisplayName
				if name == "" {
					name = row.Name
				}
				if name == best && row.TotalCheck != "mismatch" {
					matched = append(matched, i)
				}
			}
			// Same-name skills across characters need the character named
			// when their values differ; identical values fill directly.
			if len(matched) > 1 {
				var narrowed []int
				for _, i := range matched {
					if strings.Contains(q, norm.NFKC.String(parameter.Values.Skills[i].Character)) {
						narrowed = append(narrowed, i)
					}
				}
				if len(narrowed) > 0 {
					matched = narrowed
				}
			}
			if len(matched) == 0 {
				continue
			}
			first := parameter.Values.Skills[matched[0]]
			same := true
			for _, i := range matched {
				row := parameter.Values.Skills[i]
				if row.PowerPercent != first.PowerPercent || row.HitCount != first.HitCount || row.CriticalMultiplier != first.CriticalMultiplier {
					same = false
				}
			}
			if !same {
				continue
			}
			if power, err := strconv.ParseFloat(first.PowerPercent, 64); err == nil {
				fill("power_percent", power)
			}
			if multiplier, err := strconv.ParseFloat(first.CriticalMultiplier, 64); err == nil {
				fill("critical_percent", math.Round(multiplier*10000)/100)
			}
			fill("hits", float64(first.HitCount))
		}
		if (rule.ID == "calculator:hit" || rule.ID == "calculator:onekill") && len(parameter.Values.Monsters) > 0 {
			best := ""
			for _, row := range parameter.Values.Monsters {
				if row.Name != "" && strings.Contains(q, norm.NFKC.String(row.Name)) && len(row.Name) > len(best) {
					best = row.Name
				}
			}
			if best == "" {
				continue
			}
			var agi, hp *float64
			ambiguous := false
			for _, row := range parameter.Values.Monsters {
				if row.Name != best {
					continue
				}
				if row.Context != "" && !strings.Contains(q, norm.NFKC.String(row.Context)) {
					continue
				}
				if row.AGITotal != nil {
					if agi != nil && *agi != *row.AGITotal {
						ambiguous = true
					}
					agi = row.AGITotal
				}
				if row.HP != nil {
					if hp != nil && *hp != *row.HP {
						ambiguous = true
					}
					hp = row.HP
				}
			}
			if ambiguous {
				continue
			}
			if agi != nil {
				fill("enemy_agi_total", *agi)
			}
			if hp != nil {
				fill("enemy_hp", *hp)
			}
		}
	}
}

var purchaseOptionPatterns = []*regexp.Regexp{
	regexp.MustCompile(`SEED`),
	regexp.MustCompile(`NP`),
	regexp.MustCompile(`円|課金`),
	regexp.MustCompile(`商店`),
	regexp.MustCompile(`マーケット|オークション|取引所`),
}

type encryptConsultation struct {
	result         *chatCalculation
	note           string
	restrictRuleID string
}

// encryptConsultationGuardrail applies the consultation judgements that
// must not be left to extraction: old methods are not standard guidance,
// a trial count with an unstated purpose is confirmed instead of being
// read as consecutive successes, several successes are not the
// next-success cumulative probability, and purchase options are never
// summed into one cost.
func encryptConsultationGuardrail(question string, catalog calculationCatalog, candidates []CalculationCandidate) encryptConsultation {
	q := norm.NFKC.String(question)
	if !strings.Contains(q, "インクリ") {
		return encryptConsultation{}
	}
	var ready *CalculationCandidate
	for i := range candidates {
		if isEncryptRule(candidates[i]) && candidates[i].Status == "ready" {
			ready = &candidates[i]
		}
	}
	if ready == nil {
		for i := range catalog.Rules {
			if isEncryptRule(catalog.Rules[i]) && catalog.Rules[i].Status == "ready" {
				ready = &catalog.Rules[i]
			}
		}
	}
	if ready == nil {
		return encryptConsultation{}
	}
	inputs := map[string]any{}
	applyDeterministicCalculationInputs(q, *ready, inputs)
	if plannerPlanIntent.MatchString(q) {
		return encryptConsultation{result: plannerGuidanceCalculation("planner_plan_guidance",
			"装備一式・予算・期間・在庫が絡む相談は、1部位の単体計算ではなく計画として扱います。",
			*ready, inputs)}
	}
	if trials, ok := capturedInt(trialCountPattern, q); ok {
		inputs["trial_count"] = float64(trials)
	}
	legacy := legacyEncryptIntent.MatchString(q)
	legacyNegated := legacy && legacyEncryptNegation.MatchString(q)
	if legacy && !legacyNegated {
		return encryptConsultation{result: guidanceCalculation("legacy_method_not_standard",
			"王室等の旧方式は現在の標準案内としては扱いません。現在の方式ではビアヌのインクリを優先し、エタインクリはエタレベルが必要な装備向けとして分けて確認してください。どちらの方式で計算するか明示してください。",
			*ready, inputs)}
	}
	if multiSuccessIntent.MatchString(q) {
		return encryptConsultation{result: guidanceCalculation("multi_success_confirmation",
			"あと複数回成功させる話を、試行回数の累積確率には置き換えません。現在の規則で返せるのは次回成功の確率・累積確率・期待試行回数です。少なくとも1回成功する確率を知りたい場合は、その旨を明示してください。",
			*ready, inputs)}
	}
	optionKinds := 0
	for _, pattern := range purchaseOptionPatterns {
		if pattern.MatchString(q) {
			optionKinds++
		}
	}
	multipleOptions := optionKinds >= 2 || strings.Contains(q, "合計") && (strings.Contains(q, "購入方法") || strings.Contains(q, "選択肢"))
	explicitProbability := encryptExplicitProbability.MatchString(q)
	if encryptCostIntent.MatchString(q) && !explicitProbability {
		return encryptConsultation{result: guidanceCalculation("encrypt_cost_confirmation",
			"購入方法ごとの費用は合算しません。SEEDで買う場合と課金・NP等で買う場合は分けて確認してください。現在の規則ではインクリの費用そのものは返せないため、確率と期待試行回数はシミュレータで確認し、費用は購入方法と単価を一つに絞って相談してください。",
			*ready, inputs)}
	}
	if trials, ok := capturedInt(ambiguousTrialPattern, q); ok && !explicitAtLeastOneSuccess.MatchString(q) {
		return encryptConsultation{result: guidanceCalculation("ambiguous_trial_purpose",
			fmt.Sprintf("%d回試す目的を確認させてください。%d回試行して少なくとも1回成功する確率ですか、それともあと%d回成功させる話ですか。後者の複数回成功する確率は、現在の規則では計算できません。前者であれば「少なくとも1回成功する確率」と明示してください。", trials, trials, trials),
			*ready, inputs)}
	}
	consultation := encryptConsultation{}
	if legacyNegated {
		consultation.note = "王室等の旧方式は標準案内として使わず、現在の方式で計算しています。"
	}
	if multipleOptions && explicitProbability {
		consultation.note = "購入方法ごとの費用は合算していません。ここでは確率だけを計算し、費用は購入方法ごとに分けて確認してください。"
	}
	if consultation.note != "" || explicitProbability && !strings.Contains(q, "最適化") {
		consultation.restrictRuleID = ready.ID
	}
	return consultation
}

// deterministicTextContinuation accepts a continuation reply that is
// exactly one declared buff/option name, or a 、-separated list of them,
// for the session's rule. The names come from the parameter set, so a
// reply cannot introduce a string input the definition does not declare.
func deterministicTextContinuation(question string, catalog calculationCatalog, rule CalculationCandidate) map[string]any {
	names := map[string]string{}
	for _, parameter := range catalog.Parameters {
		if parameter.RuleID != rule.ID {
			continue
		}
		for _, block := range parameter.Values.Blocks {
			for _, buff := range block.Buffs {
				names[norm.NFKC.String(buff.Name)] = buff.Name
			}
		}
		for _, row := range parameter.Values.Rows {
			names[norm.NFKC.String(row.Name)] = row.Name
		}
	}
	if len(names) == 0 {
		return nil
	}
	parts := []string{}
	for _, part := range strings.FieldsFunc(norm.NFKC.String(question), func(r rune) bool {
		return r == '、' || r == ',' || r == '\n'
	}) {
		if part = strings.TrimSpace(part); part != "" {
			parts = append(parts, part)
		}
	}
	if len(parts) == 0 {
		return nil
	}
	canonical := []string{}
	for _, part := range parts {
		name, ok := names[part]
		if !ok {
			return nil
		}
		canonical = append(canonical, name)
	}
	parts = canonical
	if port := calculationPort(rule, "buffs"); port != nil && port.Repeated {
		items := []any{}
		seen := map[string]bool{}
		for _, part := range parts {
			if !seen[part] {
				seen[part] = true
				items = append(items, part)
			}
		}
		return map[string]any{"buffs": items}
	}
	if len(parts) == 1 && calculationPort(rule, "target_option") != nil {
		return map[string]any{"target_option": parts[0]}
	}
	return nil
}

func (s *Service) extractCalculation(ctx context.Context, uid, question string, candidates []CalculationCandidate) (CalculationCandidate, map[string]any, bool, bool) {
	ctx, cancel := context.WithTimeout(ctx, 15*time.Second)
	defer cancel()
	if s.calculationExtractor == nil {
		return CalculationCandidate{}, nil, false, true
	}
	extracted, input, output, err := s.calculationExtractor.ExtractCalculation(ctx, question, candidates)
	_ = s.store.RecordTokens(ctx, uid, input, output)
	rule, values, valid := verifiedExtraction(question, candidates, extracted)
	slog.InfoContext(ctx, "Calculation extraction evaluated", "component", "bff", "valid", err == nil && valid)
	return rule, values, err == nil && valid, err != nil || extracted.RuleID != ""
}
func unavailableCalculation(reason, message string) *chatCalculation {
	return &chatCalculation{result: knowledge.CalculationResult{Status: "unavailable", Outputs: map[string]any{}, Reasons: []string{reason}}, answer: message}
}
func (s *Service) prepareCalculation(ctx context.Context, uid string, req AskRequest) (*chatCalculation, error) {
	if !calculationQuestionIntent(req.Question) {
		return nil, nil
	}
	if aggregateCalculationIntent.MatchString(req.Question) {
		return unavailableCalculation("aggregate_excluded", "全利用者の集計は計算の対象外です。独立・一定確率の一般式だけを扱います。"), nil
	}
	koreanReference := koreanReferenceIntent.MatchString(req.Question)
	randomMode := randomCalculationIntent.MatchString(req.Question)
	engine, catalog, err := s.loadCalculationCatalog(ctx)
	if err != nil {
		if koreanReference {
			return unavailableCalculation("korean_reference_not_allowed", "この計算はチャットでは返せません。シミュレータ画面で確認してください。\n"+simulatorGuidanceLine(CalculationCandidate{}, nil)), nil
		}
		return nil, err
	}
	if engine == nil {
		return unavailableCalculation("definitions_unavailable", "計算定義が配信されていないため、計算できません。"), nil
	}
	ranked, datasetVersion, err := s.store.Candidates(ctx, req.Question, nil, s.cfg.EmbeddingModel, false, 12)
	if err != nil {
		return nil, err
	}
	candidates := calculationCandidates(req.Question, catalog, SelectCandidates(ranked, 8))
	// A named equipment question need not contain the system's article title.
	// Add only the equipment-table rule, then resolve its target independently.
	if calculationIntent.MatchString(norm.NFKC.String(req.Question)) && equipmentCalculationIntent.MatchString(req.Question) && (equipmentStageIntent.MatchString(req.Question) || equipmentExplicitCalculation.MatchString(req.Question)) {
		for _, candidate := range catalog.Rules {
			if !engine.RequiresEquipment(candidate.ID) {
				continue
			}
			found := false
			for _, existing := range candidates {
				if existing.ID == candidate.ID {
					found = true
				}
			}
			if !found {
				candidates = append(candidates, candidate)
			}
		}
	}
	if koreanReference {
		// Korean reference values are never JP calculation inputs. Say so,
		// and guide to the simulator screen for the matched rule instead
		// of returning a number derived from them.
		rule := CalculationCandidate{}
		if len(candidates) == 1 {
			rule = candidates[0]
		}
		return &chatCalculation{
			result: knowledge.CalculationResult{Status: "unavailable", RuleID: rule.ID, Outputs: map[string]any{}, Reasons: []string{"korean_reference_not_allowed"}},
			answer: "この計算はチャットでは返せません。韓国版で確認した仕様に基づく対象は、シミュレータ画面で確認してください。\n" + guidanceLinesOrGeneric(candidates),
		}, nil
	}
	consultation := encryptConsultationGuardrail(req.Question, catalog, candidates)
	if consultation.result != nil {
		return consultation.result, nil
	}
	if len(candidates) == 0 {
		return nil, nil
	}
	if consultation.restrictRuleID != "" {
		for _, candidate := range candidates {
			if candidate.ID == consultation.restrictRuleID {
				candidates = []CalculationCandidate{candidate}
			}
		}
	}
	// When equipment enhancement is the sole candidate, refuse an ineligible
	// target before model extraction; an empty model ID must not fall into RAG.
	if len(candidates) == 1 && engine.RequiresEquipment(candidates[0].ID) && equipmentStageIntent.MatchString(req.Question) {
		_, rejected, err := s.calculationEquipment(ctx, req.Question, engine, candidates[0])
		if err != nil {
			return nil, err
		}
		if rejected != nil {
			rejected.answer = appendSimulatorGuidance(rejected.answer, candidates[0], nil)
			return rejected, nil
		}
	}
	rule, values, valid, rejected := s.extractCalculation(ctx, uid, req.Question, candidates)
	if !valid {
		if rejected {
			return &chatCalculation{
				result: knowledge.CalculationResult{Status: "unavailable", Outputs: map[string]any{}, Reasons: []string{"extraction_rejected"}},
				answer: "計算条件を確認できませんでした。対象・数値・単位を明示して質問し直してください。\n" + guidanceLinesOrGeneric(candidates),
			}, nil
		}
		return nil, nil
	} // No fabricated input is sent to the engine.
	applyDeterministicCalculationInputs(req.Question, rule, values)
	applyMasterNameInputs(req.Question, catalog, rule, values)
	if !mergeCalculationInputs(rule, values, req.Inputs) {
		return guidanceCalculation("invalid_inputs", "入力値が計算条件に合いません。数値・範囲を確認してください。", rule, values), nil
	}
	id, err := randomCalculationID()
	if err != nil {
		return nil, err
	}
	now := s.now()
	state := calculationContinuation{ID: id, RuleID: rule.ID, Question: req.Question, Identity: engine.Identity(), Inputs: values, CreatedAt: now, ExpiresAt: now.Add(s.cfg.CalculationTTL)}
	result, err := s.evaluateCalculation(ctx, uid, engine, rule, state, true)
	if randomMode && result != nil && result.complete {
		equipment, _, equipmentErr := s.calculationEquipment(ctx, req.Question, engine, rule)
		if equipmentErr == nil {
			result.answer += "\n" + s.randomTrialSummary(engine, rule, state.Inputs, req.Question, equipment...)
		}
	}
	if result != nil && consultation.note != "" && !strings.Contains(result.answer, consultation.note) {
		result.answer += "\n" + consultation.note
	}
	addCalculationContext(result, req.Question, state.Inputs, ranked, datasetVersion)
	return result, err
}

// randomTrialSummary runs the deterministic engine trial mode and returns a
// summary only. The chat cap is an adjustable initial value, not measured.
func (s *Service) randomTrialSummary(engine *knowledge.CalculationEngine, rule CalculationCandidate, inputs map[string]any, question string, equipment ...knowledge.CalculationEquipment) string {
	// The configured cap is the effective cap; the domain constant is only
	// the default when no configuration was supplied.
	limit := s.cfg.CalculationMaxRandomTrials
	if limit <= 0 {
		limit = knowledge.ChatRandomTrialLimit
	}
	trials := limit
	if value, ok := inputs["trial_count"].(float64); ok && value > 0 {
		trials = int(value)
	}
	seed := "1"
	if match := regexp.MustCompile(`(?:種|seed)\s*[:：=]?\s*([0-9]+)`).FindStringSubmatch(norm.NFKC.String(question)); match != nil {
		seed = match[1]
	}
	if !engine.SupportsRandomTrials(rule.ID) {
		return "この規則は乱数試行の対象外です。理論値を参照するか、シミュレータ画面で条件を確認してください。"
	}
	trial := engine.RunRandomTrialsWithLimit(rule.ID, inputs, "chat", trials, seed, limit, equipment...)
	if trial.Status != "ok" {
		return "乱数試行は実行できませんでした（" + strings.Join(trial.Reasons, ", ") + "）。上限は1回の質問で" + strconv.Itoa(limit) + "回までで、それ以上はシミュレータ画面で試してください。"
	}
	line := fmt.Sprintf("乱数試行（要約のみ、種%s、日本版のみ）: %d回実行して成功%d回。試行結果は確率そのものではありません。", trial.Seed, trial.Trials, trial.Successes)
	if trial.Theoretical.Probability != "" {
		line += "理論上の1回あたり確率は" + trial.Theoretical.Probability + "、累積確率は" + trial.Theoretical.CumulativeProbability + "です。"
	}
	if len(trial.Theoretical.StageProbabilities) > 0 {
		line += "理論上の段階別確率は" + strings.Join(trial.Theoretical.StageProbabilities, "、") + "です。"
	}
	return line
}

func (s *Service) continueCalculation(ctx context.Context, uid string, req AskRequest) (*chatCalculation, *knowledge.Usage, error) {
	if !s.cfg.CalculationEnabled || s.calculationSessions == nil {
		return nil, nil, knowledge.Fail("INVALID_REQUEST")
	}
	state, err := decodeContinuation(req.ContinuationToken)
	if err != nil {
		return nil, nil, err
	}
	nextToken, err := encodeContinuation(state)
	if err != nil {
		return nil, nil, err
	}
	outcome, err := s.calculationSessions.ClaimCalculationSession(ctx, sessionRecord(uid, nextToken, state), tokenDigest(req.ContinuationToken), s.cfg.CalculationMaxContinuations)
	if err != nil {
		return nil, nil, err
	}
	if outcome == "invalid" {
		return nil, nil, knowledge.Fail("INVALID_REQUEST")
	}
	state.ClaimedDigest = tokenDigest(nextToken)
	elapsed := s.now().Sub(state.CreatedAt).Seconds()
	correctedFields := 0
	var usage *knowledge.Usage
	if outcome == "restart" {
		usage, err = s.store.ReserveAsk(ctx, uid, s.cfg.Limits)
	} else {
		usage, err = s.store.Usage(ctx, uid, s.cfg.Limits)
	}
	if err != nil {
		return nil, nil, err
	}
	engine, catalog, err := s.loadCalculationCatalog(ctx)
	if err != nil {
		return nil, nil, err
	}
	if engine == nil || engine.Identity() != state.Identity {
		_ = s.calculationSessions.DeleteCalculationSession(ctx, uid, state.ID)
		return unavailableCalculation("definition_version_mismatch", "計算定義が更新されたため、新しい質問から計算し直してください。"), usage, nil
	}
	var rule CalculationCandidate
	for _, candidate := range catalog.Rules {
		if candidate.ID == state.RuleID {
			rule = candidate
		}
	}
	if rule.ID == "" {
		return nil, nil, knowledge.Fail("INVALID_REQUEST")
	}
	if outcome == "restart" {
		state.ID, err = randomCalculationID()
		if err != nil {
			return nil, nil, err
		}
		state.CreatedAt = s.now()
		state.ExpiresAt = state.CreatedAt.Add(s.cfg.CalculationTTL)
	}
	if req.Question != state.Question {
		// A reply that is only a method name or a buff/option name has no
		// calculation wording and no numeric literal, but it is still a
		// continuation while a string or selector input is unfilled.
		awaitingTextInput := false
		for _, port := range rule.Inputs {
			if _, ok := state.Inputs[port.Name]; !ok && (port.Type == "string" || selectorOptions(port) != nil) {
				awaitingTextInput = true
			}
		}
		if !calculationQuestionIntent(req.Question) && len(inputLiteral.FindAllString(req.Question, -1)) == 0 && !awaitingTextInput {
			_ = s.calculationSessions.DeleteCalculationSession(ctx, uid, state.ID)
			if outcome != "restart" {
				usage, err = s.store.ReserveAsk(ctx, uid, s.cfg.Limits)
			}
			return nil, usage, err
		}
		// A form resubmits the same question. Free text is extracted again;
		// a recognized different topic starts a normally charged question.
		ranked, _, err := s.store.Candidates(ctx, req.Question, nil, s.cfg.EmbeddingModel, false, 12)
		if err != nil {
			return nil, nil, err
		}
		choices := calculationCandidates(req.Question, catalog, SelectCandidates(ranked, 8))
		currentTopic := false
		for _, candidate := range choices {
			if candidate.ID == rule.ID {
				currentTopic = true
			}
		}
		for _, candidate := range choices {
			if !currentTopic && candidate.ID != rule.ID {
				_ = s.calculationSessions.DeleteCalculationSession(ctx, uid, state.ID)
				if outcome != "restart" {
					usage, err = s.store.ReserveAsk(ctx, uid, s.cfg.Limits)
					if err != nil {
						return nil, nil, err
					}
				}
				answer, err := s.prepareCalculation(ctx, uid, req)
				if answer == nil && err == nil {
					answer = unavailableCalculation("topic_changed", "別の質問として送信しました。計算対象を具体的に指定してください。")
				}
				return answer, usage, err
			}
		}
		nextQuestion := req.Question
		if engine.RequiresEquipment(rule.ID) {
			if equipmentStageContinuation.MatchString(req.Question) {
				nextQuestion = state.Question
			}
			_, rejected, err := s.calculationEquipment(ctx, nextQuestion, engine, rule)
			if err != nil {
				return nil, nil, err
			}
			if rejected != nil {
				_ = s.calculationSessions.DeleteCalculationSession(ctx, uid, state.ID)
				rejected.answer = appendSimulatorGuidance(rejected.answer, rule, state.Inputs)
				return rejected, usage, nil
			}
		}
		values := deterministicTextContinuation(req.Question, catalog, rule)
		if values == nil {
			_, extracted, valid, rejected := s.extractCalculation(ctx, uid, req.Question, []CalculationCandidate{rule})
			if !valid {
				// Wording-decided inputs (method name, succeeded count,
				// explicitly no existing options) do not need the
				// extractor to have understood them.
				rescue := map[string]any{}
				applyDeterministicCalculationInputs(req.Question, rule, rescue)
				if len(rescue) == 0 {
					if rejected {
						answer, err := s.evaluateCalculation(ctx, uid, engine, rule, state, outcome == "restart")
						if answer != nil {
							answer.answer = "継続入力を確認できませんでした。フォームに入力してください。\n" + answer.answer
						}
						return answer, usage, err
					}
					_ = s.calculationSessions.DeleteCalculationSession(ctx, uid, state.ID)
					if outcome != "restart" {
						usage, err = s.store.ReserveAsk(ctx, uid, s.cfg.Limits)
					}
					return nil, usage, err
				}
				values = rescue
			} else {
				values = extracted
			}
		}
		applyDeterministicCalculationInputs(req.Question, rule, values)
		applyMasterNameInputs(req.Question, catalog, rule, values)
		for key, value := range values {
			if old, exists := state.Inputs[key]; exists && !reflect.DeepEqual(old, value) {
				correctedFields++
			}
			state.Inputs[key] = value
		}
		state.Question = nextQuestion
	}
	for key, value := range req.Inputs {
		port := calculationPort(rule, key)
		if port == nil {
			continue
		}
		if normalized, ok := normalizeFormInput(rule, *port, value); ok {
			if old, exists := state.Inputs[key]; exists && !reflect.DeepEqual(old, normalized) {
				correctedFields++
			}
		}
	}
	validInputs := mergeCalculationInputs(rule, state.Inputs, req.Inputs)
	result, err := s.evaluateCalculation(ctx, uid, engine, rule, state, outcome == "restart")
	if err == nil && result != nil && result.complete &&
		(randomCalculationIntent.MatchString(state.Question) || randomCalculationIntent.MatchString(req.Question)) {
		equipment, _, equipmentErr := s.calculationEquipment(ctx, state.Question, engine, rule)
		if equipmentErr == nil {
			result.answer += "\n" + s.randomTrialSummary(engine, rule, state.Inputs, state.Question+" "+req.Question, equipment...)
		}
	}
	if result != nil && err == nil {
		ranked, version, lookupErr := s.store.Candidates(ctx, state.Question, nil, s.cfg.EmbeddingModel, false, 12)
		if lookupErr != nil {
			return nil, nil, lookupErr
		}
		addCalculationContext(result, state.Question, state.Inputs, ranked, version)
	}
	if !validInputs && result != nil {
		result.answer = "入力値が計算条件に合いません。入力値・範囲を確認してください。\n" + result.answer
	}
	slog.InfoContext(ctx, "Calculation continuation evaluated", "component", "bff", "outcome", outcome, "elapsedSeconds", elapsed, "formFields", len(req.Inputs), "correctedFields", correctedFields)
	return result, usage, err
}

// calculationInputLabel reads the label declared in the rule definition
// (the single source shared with the simulator screen); the fallback never
// exposes the internal port name or unit code.
func calculationInputLabel(port CalculationInput) string {
	if port.Label != "" {
		return port.Label
	}
	return "入力値"
}

var calculationUnitLabels = map[string]string{
	"stage": "段階", "level": "レベル", "levels": "レベル区間", "trials": "回",
	"probability": "確率", "SEED": "SEED", "items": "個", "multiplier": "倍",
	"hit": "命中", "DEX": "DEX", "successes": "回", "name": "名称",
	"option": "オプション", "buff": "バフ", "mode": "区分", "category": "区分",
	"class": "区分", "experience": "経験値", "points": "ポイント",
	"damage": "ダメージ", "stable_key": "対象", "equipment": "装備",
	"conditions": "条件",
}

func calculationUnitLabel(unit string) string {
	return calculationUnitLabels[unit]
}

// applicableCalculationInput reports whether a port applies for the
// collected selector values. Conditionally required inputs are asked only
// for their declared selector value; before the selector is known, only
// unconditional inputs are asked, so the form never demands a dummy 0.
func applicableCalculationInput(port CalculationInput, inputs map[string]any) bool {
	if port.RequiredWhen == nil {
		return true
	}
	selector, ok := inputs[port.RequiredWhen.Input].(float64)
	return ok && selector == port.RequiredWhen.Equals
}

// missingInputForPort uses the existing missing-input shape: selector
// ports become a select of their fixed labels, string and repeated
// string ports become text, and the rest stay numeric.
func missingInputForPort(rule CalculationCandidate, port CalculationInput) knowledge.MissingInput {
	unit := calculationUnitLabel(port.Unit)
	missing := knowledge.MissingInput{ID: port.Name, Label: calculationInputLabel(port), InputType: "number", Repeated: port.Repeated}
	if unit != "" {
		missing.Unit = &unit
	}
	if options := selectorOptions(port); options != nil {
		missing.InputType = "select"
		missing.Options = options
	} else if port.Type == "string" && len(rule.StringValues) > 0 {
		// Declared names (recipes, materials, buffs, options) become
		// choices so the form offers the same values the simulator does.
		// Repeated ports render as checkboxes; single ports as a select.
		missing.InputType = "select"
		missing.Options = rule.StringValues
	} else if port.Type == "string" {
		missing.InputType = "text"
	}
	return missing
}
func (s *Service) evaluateCalculation(ctx context.Context, uid string, engine *knowledge.CalculationEngine, rule CalculationCandidate, state calculationContinuation, create bool) (*chatCalculation, error) {
	equipment, rejected, err := s.calculationEquipment(ctx, state.Question, engine, rule)
	if err != nil {
		return nil, err
	}
	if rejected != nil {
		if !create && s.calculationSessions != nil {
			_ = s.calculationSessions.DeleteCalculationSession(ctx, uid, state.ID)
		}
		rejected.answer = appendSimulatorGuidance(rejected.answer, rule, state.Inputs)
		return rejected, nil
	}
	result := &chatCalculation{result: engine.Calculate(rule.ID, state.Inputs, equipment...)}
	if rule.Status == "ready" {
		for _, port := range rule.Inputs {
			if _, ok := state.Inputs[port.Name]; !ok && applicableCalculationInput(port, state.Inputs) {
				result.missing = append(result.missing, missingInputForPort(rule, port))
			}
		}
	}
	correction := len(result.missing) == 0 && result.result.Status == "invalid_input" && rule.Status == "ready"
	if correction {
		for _, port := range rule.Inputs {
			if applicableCalculationInput(port, state.Inputs) {
				result.missing = append(result.missing, missingInputForPort(rule, port))
			}
		}
	}
	if len(result.missing) > 0 {
		if s.calculationSessions == nil {
			return guidanceCalculation("sessions_unavailable", "計算の継続機能を利用できません。必要な入力をそろえて新しい質問を送信してください。", rule, state.Inputs), nil
		}
		token, err := encodeContinuation(state)
		if err != nil {
			return nil, err
		}
		record := sessionRecord(uid, token, state)
		if create {
			err = s.calculationSessions.CreateCalculationSession(ctx, record)
		} else {
			// Claim already rotated the digest; install the token containing the
			// newly collected inputs using a second CAS, without another send.
			err = s.calculationSessions.ReplaceCalculationToken(ctx, record, state.ClaimedDigest)
		}
		if err != nil {
			return nil, err
		}
		result.token = token
		result.answer = "不足している入力をまとめて入力してください。この計算の継続入力では質問枠を消費しません。"
		if correction {
			result.answer = "入力値の範囲と現在・目標の順序を確認し、修正してください。継続入力では質問枠を消費しません。"
		}
		if isEncryptRule(rule) {
			for _, missing := range result.missing {
				if missing.ID == "mode" {
					result.answer += "\nインクリの種類は、まずビアヌのインクリを優先して確認してください。エタインクリはエタレベルが必要な装備向けです。"
				}
				if missing.ID == "current_successes" {
					result.answer += "\n現在成功済み回数は、これまでに通っている回数です。"
				}
			}
		}
		result.answer += "\n入力条件: " + strings.ReplaceAll(rule.Scope, "後段", "対象外")
		result.answer = appendSimulatorGuidance(result.answer, rule, state.Inputs)
		return result, nil
	}
	if !create && s.calculationSessions != nil {
		_ = s.calculationSessions.DeleteCalculationSession(ctx, uid, state.ID)
	}
	result.complete = result.result.Status == "ok"
	result.answer = calculationAnswer(result.result)
	if koreanReferenceRule(rule) && result.result.Status == "blocked" {
		result.answer += "\n韓国版で確認した仕様に基づく対象です。シミュレータ画面で確認してください。"
	}
	if (rule.Assumption || rule.Guidance == "assumption_notice") && result.result.Status == "blocked" {
		result.answer += "\n公式式ではなく仮定に基づくため、公式の期待値として返せません。"
	}
	if result.result.Status == "blocked" {
		if existing, ok := state.Inputs["existing_options"].([]any); ok && len(existing) > 0 {
			result.answer += "\n既存オプションがある場合の除外後の再配分は計算対象に含まれません。既存オプションなしの場合だけ計算できます。"
		} else if _, ok := state.Inputs["buffs"]; ok {
			result.answer += "\nバフ名が定義と一致しないか、同じ分類ブロック内で重複している可能性があります。バフ名と組み合わせを確認してください。"
		}
	}
	if result.complete {
		result.answer += "\n適用範囲: " + strings.ReplaceAll(rule.Scope, "後段", "対象外") + rule.SourceNotes
		if isEncryptRule(rule) {
			if mode, ok := state.Inputs["mode"].(float64); ok && mode == 1 {
				result.answer += "\nエタインクリとして計算しています。ビアヌのインクリが使える場合はそちらを優先し、エタインクリはエタレベルが必要な装備向けとして分けてください。"
			} else {
				result.answer += "\nビアヌのインクリとして計算しています。エタインクリはエタレベルが必要な装備向けです。"
			}
		}
	}
	result.answer = appendSimulatorGuidance(result.answer, rule, state.Inputs)
	return result, nil
}

func calculationAnswer(result knowledge.CalculationResult) string {
	if result.Status != "ok" {
		if result.Status == "invalid_input" {
			return "入力値が計算条件に合いません。範囲と現在・目標の順序を確認してください。"
		}
		reasons := make([]string, 0, len(result.Reasons))
		for _, reason := range result.Reasons {
			switch reason {
			case "equipment_required":
				reasons = append(reasons, "対象装備の部位とレベルが必要です。")
			case "equipment_not_supported":
				reasons = append(reasons, "この部位は現在の計算定義では対象外です。")
			case "equipment_level_unavailable":
				reasons = append(reasons, "その装備レベルの日本版定義がありません。")
			case "unsupported_or_unverified_definition":
				reasons = append(reasons, "この計算はまだ利用できません。")
			case "unknown_rule":
				reasons = append(reasons, "この計算は現在の定義に含まれていません。")
			default:
				reasons = append(reasons, reason)
			}
		}
		return "計算できません。" + strings.Join(reasons, " ")
	}
	labels := map[string]string{
		"experience": "必要経験値", "seed_cost": "必要SEED",
		"expected_seed_cost": "期待SEED", "expected_stones": "期待材料数",
		"expected_trials": "期待試行回数", "cumulative_probability": "累積確率（0〜1）",
		"materials": "必要材料", "success_probability": "次回成功確率（0〜1）",
		"appearance_probability": "出現確率（0〜1）", "multiplier": "合成倍率",
		"hit_value": "命中値", "expected_powder": "期待粉消費量",
		"expected_souls": "期待職人の魂消費量", "expected_crystals": "期待結晶消費量",
	}
	var lines []string
	var appendValue func(string, any)
	appendValue = func(label string, value any) {
		switch v := value.(type) {
		case string:
			lines = append(lines, label+": "+v)
		case map[string]string:
			if v["kind"] == "infinity" {
				lines = append(lines, label+": 無限大")
				return
			}
			if len(v) == 0 {
				lines = append(lines, label+": なし")
				return
			}
			for _, key := range sortedKeys(v) {
				appendValue(key, v[key])
			}
		case map[string]any:
			if v["kind"] == "infinity" {
				lines = append(lines, label+": 無限大")
				return
			}
			for _, key := range sortedKeys(v) {
				appendValue(key, v[key])
			}
		}
	}
	for _, name := range sortedKeys(result.Outputs) {
		label := labels[name]
		if label == "" {
			label = "計算結果"
		}
		appendValue(label, result.Outputs[name])
	}
	lines = append(lines, "登録された適用範囲と前提に基づく計算です。確率計算は独立・一定確率の場合の理論値です。")
	return strings.Join(lines, "\n")
}
func sortedKeys[V any](values map[string]V) []string {
	keys := make([]string, 0, len(values))
	for key := range values {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	return keys
}

func addCalculationContext(result *chatCalculation, question string, inputs map[string]any, ranked []knowledge.Candidate, version string) {
	if result == nil {
		return
	}
	result.datasetVersion = version
	candidates := SelectCandidates(ranked, 8)
	for _, candidate := range candidates {
		result.sources = append(result.sources, candidate.EntityRef)
	}
	result.context = BuildPrompt(question, inputs, candidates, false)
}

func (a *AskSession) streamCalculation(ctx context.Context, send func(Event) error) {
	result := a.calculation
	if err := send(Event{Type: "status", Status: "generating"}); err != nil {
		return
	}
	if len(result.sources) > 0 {
		if err := send(Event{Type: "sources", Sources: result.sources}); err != nil {
			return
		}
	}
	answer := result.answer
	if result.complete && a.service.gen != nil {
		generationCtx, cancel := context.WithTimeout(ctx, 15*time.Second)
		defer cancel()
		// Only prose is generated. Numbers are rendered directly from the engine
		// after buffering and rejecting every numeric (including CJK) addition.
		var explanation strings.Builder
		prompt := fmt.Sprintf("質問: %s\n確定した計算結果: %s\n説明用の検索候補:\n%s", a.request.Question, answer, result.context)
		in, out, err := a.service.gen.Generate(generationCtx, "計算結果を変更せず、適用前提だけを短い日本語一文で説明してください。数字・漢数字・数量・別の計算・新しい確率や費用・出典番号は書かないでください。", nil, prompt, func(text string) error {
			if explanation.Len()+len(text) > 8192 {
				return knowledge.Fail("UPSTREAM_UNAVAILABLE")
			}
			explanation.WriteString(text)
			return nil
		})
		_ = a.service.store.RecordTokens(ctx, a.uid, in, out)
		text := strings.TrimSpace(explanation.String())
		if err == nil && text != "" && !explanationNumber.MatchString(text) && !strings.ContainsFunc(text, unicode.IsDigit) {
			answer += "\n" + text
		}
	}
	if err := send(Event{Type: "answer_delta", Text: answer}); err != nil {
		return
	}
	if len(result.missing) > 0 {
		if err := send(Event{Type: "missing_inputs", MissingInputs: result.missing, ContinuationToken: result.token}); err != nil {
			return
		}
	}
	_ = send(Event{Type: "done", Calculation: &result.result, ContinuationToken: result.token, DatasetVersion: result.datasetVersion, Model: a.service.cfg.GeminiModel, RemainingToday: &a.usage.RemainingToday})
}
