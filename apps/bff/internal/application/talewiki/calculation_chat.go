package talewiki

import (
	"context"
	"encoding/json"
	"fmt"
	"log/slog"
	"math"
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
	Name  string `json:"name"`
	Type  string `json:"type"`
	Unit  string `json:"unit"`
	Range *struct {
		Min *float64 `json:"min"`
		Max *float64 `json:"max"`
	} `json:"range"`
}
type CalculationCandidate struct {
	Scope   string             `json:"scope"`
	ID      string             `json:"id"`
	Name    string             `json:"name"`
	Status  string             `json:"status"`
	Inputs  []CalculationInput `json:"inputs"`
	Methods []struct {
		Type          string   `json:"type"`
		ParameterRefs []string `json:"parameter_refs"`
	} `json:"methods"`
	SourceNotes string `json:"-"`
}
type CalculationExtraction struct {
	RuleID   string             `json:"rule_id"`
	Inputs   map[string]float64 `json:"inputs"`
	Evidence map[string]string  `json:"evidence"`
}
type CalculationExtractor interface {
	ExtractCalculation(context.Context, string, []CalculationCandidate) (CalculationExtraction, int, int, error)
}
type calculationCatalog struct {
	Parameters []struct {
		ID         string `json:"id"`
		Confidence string `json:"confidence"`
		Source     []struct {
			URL            string `json:"url"`
			OriginalRegion string `json:"original_region"`
		} `json:"source"`
	} `json:"parameter_sets"`
	Rules    []CalculationCandidate `json:"rules"`
	Registry []struct {
		StableKey      string   `json:"stable_key"`
		JPName         string   `json:"jp_name"`
		EntityRef      string   `json:"entity_ref"`
		VocabularyRefs []string `json:"vocabulary_refs"`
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

var calculationIntent = regexp.MustCompile(`計算|必要|期待|確率|何回|何個|費用|素材|材料`)
var koreanReferenceIntent = regexp.MustCompile(`韓国(?:参考値|版の(?:参考値|値|確率))(?:で|を使)`)
var aggregateCalculationIntent = regexp.MustCompile(`全利用者|全ユーザー|利用者全体|集合実測`)
var randomCalculationIntent = regexp.MustCompile(`乱数|ランダム|試行して|試行実行|シミュレート`)
var inputLiteral = regexp.MustCompile(`[-+]?[0-9][0-9,]*(?:\.[0-9]+)?(?:[eE][-+]?[0-9]+)?(?:%|万|億)?`)
var explanationNumber = regexp.MustCompile(`[\p{N}〇零一二三四五六七八九十百千万億兆]`)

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
	if !calculationIntent.MatchString(q) {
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

// Evidence must be an entire numeric literal in the actual user message.
// The extractor cannot invent values, take part of a larger number, or silently
// convert a percent to a probability incorrectly.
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
	literals := map[string]bool{}
	for _, literal := range inputLiteral.FindAllString(strings.ReplaceAll(norm.NFKC.String(question), "−", "-"), -1) {
		literals[literal] = true
	}
	values := map[string]any{}
	for name, value := range extracted.Inputs {
		var port *CalculationInput
		for i := range rule.Inputs {
			if rule.Inputs[i].Name == name {
				port = &rule.Inputs[i]
			}
		}
		evidence := strings.ReplaceAll(norm.NFKC.String(extracted.Evidence[name]), "−", "-")
		if port == nil || !literals[evidence] || math.IsNaN(value) || math.IsInf(value, 0) {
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
	return rule, values, true
}
func validCalculationInput(port CalculationInput, value any) bool {
	v, ok := value.(float64)
	return ok && !math.IsNaN(v) && !math.IsInf(v, 0) && math.Abs(v) <= 9007199254740991 &&
		(port.Type == "decimal" || port.Type == "integer" && v == math.Trunc(v)) && port.Range != nil &&
		(port.Range.Min == nil || v >= *port.Range.Min) && (port.Range.Max == nil || v <= *port.Range.Max)
}
func mergeCalculationInputs(rule CalculationCandidate, collected, supplied map[string]any) bool {
	for name, value := range supplied {
		found := false
		for _, port := range rule.Inputs {
			if port.Name == name && validCalculationInput(port, value) {
				found = true
			}
		}
		if !found {
			return false
		}
		collected[name] = value
	}
	return true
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
	if !calculationIntent.MatchString(req.Question) {
		return nil, nil
	}
	if koreanReferenceIntent.MatchString(req.Question) {
		return unavailableCalculation("korean_reference_not_allowed", "韓国参考値による計算結果はチャットでは返せません。日本版の値と前提が確認できる範囲で計算してください。"), nil
	}
	if aggregateCalculationIntent.MatchString(req.Question) {
		return unavailableCalculation("aggregate_excluded", "全利用者の集計は計算の対象外です。独立・一定確率の一般式だけを扱います。"), nil
	}
	if randomCalculationIntent.MatchString(req.Question) {
		return unavailableCalculation("random_mode_unavailable", "乱数試行モードはまだ利用できません。理論値の期待回数・累積確率として質問してください。"), nil
	}
	engine, catalog, err := s.loadCalculationCatalog(ctx)
	if err != nil {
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
	if len(candidates) == 0 {
		return nil, nil
	}
	// When equipment enhancement is the sole candidate, refuse an ineligible
	// target before model extraction; an empty model ID must not fall into RAG.
	if len(candidates) == 1 && engine.RequiresEquipment(candidates[0].ID) && equipmentStageIntent.MatchString(req.Question) {
		_, rejected, err := s.calculationEquipment(ctx, req.Question, engine, candidates[0])
		if err != nil {
			return nil, err
		}
		if rejected != nil {
			return rejected, nil
		}
	}
	rule, values, valid, rejected := s.extractCalculation(ctx, uid, req.Question, candidates)
	if !valid {
		if rejected {
			return unavailableCalculation("extraction_rejected", "計算条件を確認できませんでした。対象・数値・単位を明示して質問し直してください。"), nil
		}
		return nil, nil
	} // No fabricated input is sent to the engine.
	if !mergeCalculationInputs(rule, values, req.Inputs) {
		return unavailableCalculation("invalid_inputs", "入力値が計算条件に合いません。数値・範囲を確認してください。"), nil
	}
	id, err := randomCalculationID()
	if err != nil {
		return nil, err
	}
	now := s.now()
	state := calculationContinuation{ID: id, RuleID: rule.ID, Question: req.Question, Identity: engine.Identity(), Inputs: values, CreatedAt: now, ExpiresAt: now.Add(s.cfg.CalculationTTL)}
	result, err := s.evaluateCalculation(ctx, uid, engine, rule, state, true)
	addCalculationContext(result, req.Question, state.Inputs, ranked, datasetVersion)
	return result, err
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
		if !calculationIntent.MatchString(req.Question) && len(inputLiteral.FindAllString(req.Question, -1)) == 0 {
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
				return rejected, usage, nil
			}
		}
		_, values, valid, rejected := s.extractCalculation(ctx, uid, req.Question, []CalculationCandidate{rule})
		if !valid {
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
		for key, value := range values {
			if old, exists := state.Inputs[key]; exists && old != value {
				correctedFields++
			}
			state.Inputs[key] = value
		}
		state.Question = nextQuestion
	}
	for key, value := range req.Inputs {
		if old, exists := state.Inputs[key]; exists && old != value {
			correctedFields++
		}
	}
	validInputs := mergeCalculationInputs(rule, state.Inputs, req.Inputs)
	result, err := s.evaluateCalculation(ctx, uid, engine, rule, state, outcome == "restart")
	if result != nil && err == nil {
		ranked, version, lookupErr := s.store.Candidates(ctx, state.Question, nil, s.cfg.EmbeddingModel, false, 12)
		if lookupErr != nil {
			return nil, nil, lookupErr
		}
		addCalculationContext(result, state.Question, state.Inputs, ranked, version)
	}
	if !validInputs && result != nil {
		result.answer = "入力値が計算条件に合いません。数値・範囲を確認してください。\n" + result.answer
	}
	slog.InfoContext(ctx, "Calculation continuation evaluated", "component", "bff", "outcome", outcome, "elapsedSeconds", elapsed, "formFields", len(req.Inputs), "correctedFields", correctedFields)
	return result, usage, err
}

func calculationInputLabel(port CalculationInput) string {
	labels := map[string]string{"current_level": "現在レベル", "target_level": "目標レベル", "current_stage": "現在強化段階", "target_stage": "目標強化段階", "probability": "成功確率（0〜1）", "trial_count": "試行回数"}
	if label := labels[port.Name]; label != "" {
		return label
	}
	return "入力値（" + port.Unit + "）"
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
		return rejected, nil
	}
	result := &chatCalculation{result: engine.Calculate(rule.ID, state.Inputs, equipment...)}
	if rule.Status == "ready" {
		for _, port := range rule.Inputs {
			if _, ok := state.Inputs[port.Name]; !ok {
				unit := port.Unit
				result.missing = append(result.missing, knowledge.MissingInput{ID: port.Name, Label: calculationInputLabel(port), InputType: "number", Unit: &unit})
			}
		}
	}
	correction := len(result.missing) == 0 && result.result.Status == "invalid_input" && rule.Status == "ready"
	if correction {
		for _, port := range rule.Inputs {
			unit := port.Unit
			result.missing = append(result.missing, knowledge.MissingInput{ID: port.Name, Label: calculationInputLabel(port), InputType: "number", Unit: &unit})
		}
	}
	if len(result.missing) > 0 {
		if s.calculationSessions == nil {
			return unavailableCalculation("sessions_unavailable", "計算の継続機能を利用できません。必要な入力をそろえて新しい質問を送信してください。"), nil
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
		result.answer += "\n入力条件: " + strings.ReplaceAll(rule.Scope, "後段", "対象外")
		return result, nil
	}
	if !create && s.calculationSessions != nil {
		_ = s.calculationSessions.DeleteCalculationSession(ctx, uid, state.ID)
	}
	result.complete = result.result.Status == "ok"
	result.answer = calculationAnswer(result.result)
	if result.complete {
		result.answer += "\n適用範囲: " + strings.ReplaceAll(rule.Scope, "後段", "対象外") + rule.SourceNotes
	}
	return result, nil
}

func calculationAnswer(result knowledge.CalculationResult) string {
	if result.Status != "ok" {
		if result.Status == "invalid_input" {
			return "入力値が計算条件に合いません。範囲と現在・目標の順序を確認してください。"
		}
		return "計算できません。" + strings.Join(result.Reasons, " ")
	}
	labels := map[string]string{"experience": "必要経験値", "seed_cost": "必要SEED", "expected_seed_cost": "期待SEED", "expected_stones": "期待材料数", "expected_trials": "期待試行回数", "cumulative_probability": "累積確率（0〜1）", "materials": "必要材料"}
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
