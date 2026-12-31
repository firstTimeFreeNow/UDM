package talewiki

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	knowledge "github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain/talewiki"
)

type chatStore struct {
	equipment    []CalculationEquipmentRecord
	equipmentErr error

	Store
	mu                    sync.Mutex
	reservations, records int
}

func (s *chatStore) ReserveAsk(context.Context, string, knowledge.Limits) (*knowledge.Usage, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.reservations++
	return &knowledge.Usage{UsageData: knowledge.UsageData{RemainingToday: 100 - s.reservations}}, nil
}
func (s *chatStore) Usage(context.Context, string, knowledge.Limits) (*knowledge.Usage, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	return &knowledge.Usage{UsageData: knowledge.UsageData{RemainingToday: 100 - s.reservations}}, nil
}
func (s *chatStore) RecordTokens(context.Context, string, int, int) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.records++
	return nil
}
func (s *chatStore) Candidates(context.Context, string, []float32, string, bool, int) ([]knowledge.Candidate, string, error) {
	return nil, "fixture", nil
}

func (s *chatStore) CalculationEquipment(_ context.Context, question string) ([]CalculationEquipmentRecord, error) {
	if s.equipmentErr != nil {
		return nil, s.equipmentErr
	}
	_, terms := knowledge.QueryTerms(question)
	var matches []CalculationEquipmentRecord
	for _, item := range s.equipment {
		for _, term := range terms {
			if term == knowledge.Normalize(item.Entity.Title) {
				matches = append(matches, item)
				break
			}
		}
	}
	return matches, nil
}

type extractionStub struct {
	mu     sync.Mutex
	calls  int
	result CalculationExtraction
	err    error
}

func (s *extractionStub) ExtractCalculation(context.Context, string, []CalculationCandidate) (CalculationExtraction, int, int, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.calls++
	return s.result, 10, 5, s.err
}

type explanationStub struct {
	calls int
	text  string
}

func (s *explanationStub) Embed(context.Context, string) ([]float32, error) { return nil, nil }
func (s *explanationStub) Generate(_ context.Context, _ string, _ []knowledge.HistoryItem, _ string, emit func(string) error) (int, int, error) {
	s.calls++
	return 10, 10, emit(s.text)
}

type sessionMemory struct {
	mu   sync.Mutex
	rows map[string]CalculationSessionRecord
	now  time.Time
}

func (s *sessionMemory) CreateCalculationSession(_ context.Context, r CalculationSessionRecord) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.rows[r.ID] = r
	return nil
}
func (s *sessionMemory) ClaimCalculationSession(_ context.Context, r CalculationSessionRecord, old string, max int) (string, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	v, ok := s.rows[r.ID]
	if !ok || v.UID != r.UID || v.TokenSHA256 != old {
		return "invalid", nil
	}
	if !s.now.Before(v.ExpiresAt) || v.Continuations >= max {
		delete(s.rows, r.ID)
		return "restart", nil
	}
	v.TokenSHA256 = r.TokenSHA256
	v.Continuations++
	s.rows[r.ID] = v
	return "continued", nil
}
func (s *sessionMemory) ReplaceCalculationToken(_ context.Context, r CalculationSessionRecord, old string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	v, ok := s.rows[r.ID]
	if !ok || v.UID != r.UID || v.TokenSHA256 != old {
		return knowledge.Fail("INVALID_REQUEST")
	}
	v.TokenSHA256 = r.TokenSHA256
	s.rows[r.ID] = v
	return nil
}
func (s *sessionMemory) DeleteCalculationSession(_ context.Context, uid, id string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.rows[id].UID == uid {
		delete(s.rows, id)
	}
	return nil
}

func chatFixture(t *testing.T) (*Service, *chatStore, *sessionMemory, *extractionStub) {
	t.Helper()
	raw, err := exec.Command("python3", filepath.Join("..", "..", "..", "..", "..", "tests/talewiki/calculation_fixture.py")).CombinedOutput()
	if err != nil {
		t.Fatal(err, string(raw))
	}
	store := &chatStore{equipment: []CalculationEquipmentRecord{equipmentRecord("アビスアーマー", `{"slot":"鎧","条件":"Lv310 Def78"}`)}}
	memory := &sessionMemory{rows: map[string]CalculationSessionRecord{}, now: time.Date(2026, 12, 23, 12, 0, 0, 0, time.UTC)}
	extractor := &extractionStub{result: CalculationExtraction{RuleID: "term:cumulative-probability", Inputs: map[string]float64{"probability": .1}, Evidence: map[string]string{"probability": "10%"}}}
	service := New(Options{Enabled: true, QuestionEnabled: true, CalculationEnabled: true, AskRatePerMinute: 1000}, store, nil, nil).WithCalculations(calculationReader{raw: raw}).WithCalculationChat(memory, extractor)
	service.calculations = equipmentCalculationReader{CalculationStore: service.calculations, CalculationEquipmentStore: store}
	service.now = func() time.Time { return memory.now }
	return service, store, memory, extractor
}
func runChat(t *testing.T, s *Service, uid string, req AskRequest) (Event, string) {
	t.Helper()
	session, err := s.PrepareAsk(context.Background(), uid, req)
	if err != nil {
		t.Fatal(err)
	}
	var done Event
	var answer strings.Builder
	session.Stream(context.Background(), func(event Event) error {
		if event.Type == "done" {
			done = event
		}
		if event.Type == "answer_delta" {
			answer.WriteString(event.Text)
		}
		return nil
	})
	return done, answer.String()
}

const partialProbabilityQuestion = "成功確率10%の累積確率を計算してください"

// This is an application evaluation set with a stub extractor, not a claim
// about real Gemini extraction accuracy or unseen-language generalization.
func TestRepresentativeCalculationQuestions(t *testing.T) {
	raw, err := os.ReadFile(filepath.Join("..", "..", "..", "..", "..", "tests/talewiki/calculation_questions.json"))
	if err != nil {
		t.Fatal(err)
	}
	var fixture struct {
		Cases []struct {
			ID, Question string
			Extraction   CalculationExtraction
			Status       string         `json:"expected_status"`
			Outputs      map[string]any `json:"expected_outputs"`
		}
	}
	if err = json.Unmarshal(raw, &fixture); err != nil || len(fixture.Cases) == 0 {
		t.Fatal(err)
	}
	for _, example := range fixture.Cases {
		t.Run(example.ID, func(t *testing.T) {
			s, store, _, extractor := chatFixture(t)
			extractor.result = example.Extraction
			done, _ := runChat(t, s, "u", AskRequest{Question: example.Question})
			if example.Status == "rag" {
				if done.Calculation != nil || extractor.calls != 0 {
					t.Fatal(done)
				}
				return
			}
			if done.Calculation == nil || done.Calculation.Status != example.Status {
				t.Fatal(done.Calculation)
			}
			actual, _ := json.Marshal(done.Calculation.Outputs)
			expected, _ := json.Marshal(example.Outputs)
			if string(actual) != string(expected) || store.reservations != 1 {
				t.Fatal(string(actual), string(expected), store.reservations)
			}
			if example.Status == "invalid_input" && done.ContinuationToken == "" {
				t.Fatal("missing form continuation")
			}
		})
	}
}

func TestChatFormDoesNotCallExtractorOrConsumeAnotherAsk(t *testing.T) {
	s, store, memory, extractor := chatFixture(t)
	first, _ := runChat(t, s, "u", AskRequest{Question: partialProbabilityQuestion})
	if first.ContinuationToken == "" || first.Calculation.Status != "invalid_input" {
		t.Fatal(first)
	}
	second, text := runChat(t, s, "u", AskRequest{Question: partialProbabilityQuestion, ContinuationToken: first.ContinuationToken, Inputs: map[string]any{"trial_count": float64(2)}})
	if second.Calculation.Status != "ok" || second.Calculation.Outputs["cumulative_probability"] != "0.190000" || !strings.Contains(text, "0.190000") {
		t.Fatal(second, text)
	}
	if second.DatasetVersion != "fixture" || second.DatasetVersion == second.Calculation.Version {
		t.Fatal("dataset and definition versions were conflated", second)
	}
	if store.reservations != 1 || extractor.calls != 1 || len(memory.rows) != 0 || second.ContinuationToken != "" {
		t.Fatal("session was not consumed exactly once")
	}
	if _, err := s.PrepareAsk(context.Background(), "u", AskRequest{Question: partialProbabilityQuestion, ContinuationToken: first.ContinuationToken}); knowledge.CodeOf(err) != "INVALID_REQUEST" {
		t.Fatal("replay accepted", err)
	}
}
func TestChatContinuationRejectsTamperingOtherUsersAndConcurrentReplays(t *testing.T) {
	s, store, memory, extractor := chatFixture(t)
	first, _ := runChat(t, s, "u", AskRequest{Question: partialProbabilityQuestion})
	for _, req := range []struct{ uid, token string }{{"other", first.ContinuationToken}, {"u", base64.RawURLEncoding.EncodeToString([]byte(`{"id":"forged"}`))}} {
		if _, err := s.PrepareAsk(context.Background(), req.uid, AskRequest{Question: partialProbabilityQuestion, ContinuationToken: req.token}); knowledge.CodeOf(err) != "INVALID_REQUEST" {
			t.Fatal(err)
		}
	}
	state, _ := decodeContinuation(first.ContinuationToken)
	state.Inputs["probability"] = .9
	tampered, _ := encodeContinuation(state)
	if _, err := s.PrepareAsk(context.Background(), "u", AskRequest{Question: partialProbabilityQuestion, ContinuationToken: tampered}); knowledge.CodeOf(err) != "INVALID_REQUEST" {
		t.Fatal("modified token accepted")
	}
	other := New(s.cfg, store, nil, nil).WithCalculations(s.calculations).WithCalculationChat(memory, extractor)
	var wg sync.WaitGroup
	success := make(chan bool, 2)
	for _, service := range []*Service{s, other} {
		wg.Add(1)
		go func(service *Service) {
			defer wg.Done()
			prepared, err := service.PrepareAsk(context.Background(), "u", AskRequest{Question: partialProbabilityQuestion, ContinuationToken: first.ContinuationToken, Inputs: map[string]any{"trial_count": float64(2)}})
			if err == nil {
				prepared.Close()
			}
			success <- err == nil
		}(service)
	}
	wg.Wait()
	close(success)
	count := 0
	for ok := range success {
		if ok {
			count++
		}
	}
	if count != 1 || store.reservations != 1 || extractor.calls != 1 {
		t.Fatal("concurrent replay", count)
	}
}
func TestChatContinuationLimitsAndExpiryStartOneNewAsk(t *testing.T) {
	for _, expire := range []bool{false, true} {
		t.Run(map[bool]string{true: "expiry", false: "count"}[expire], func(t *testing.T) {
			s, store, memory, extractor := chatFixture(t)
			done, _ := runChat(t, s, "u", AskRequest{Question: partialProbabilityQuestion})
			if expire {
				memory.now = memory.now.Add(60 * time.Minute)
			} else {
				for i := 0; i < 10; i++ {
					done, _ = runChat(t, s, "u", AskRequest{Question: partialProbabilityQuestion, ContinuationToken: done.ContinuationToken})
					if store.reservations != 1 {
						t.Fatal("charged before limit")
					}
				}
			}
			done, _ = runChat(t, s, "u", AskRequest{Question: partialProbabilityQuestion, ContinuationToken: done.ContinuationToken})
			if store.reservations != 2 || extractor.calls != 1 || done.ContinuationToken == "" {
				t.Fatal("not restarted once")
			}
		})
	}
}
func TestChatFreeTextContinuationAndTopicChange(t *testing.T) {
	s, store, _, extractor := chatFixture(t)
	first, _ := runChat(t, s, "u", AskRequest{Question: partialProbabilityQuestion})
	extractor.result = CalculationExtraction{RuleID: "term:cumulative-probability", Inputs: map[string]float64{"trial_count": 2}, Evidence: map[string]string{"trial_count": "2"}}
	done, _ := runChat(t, s, "u", AskRequest{Question: "2回です", ContinuationToken: first.ContinuationToken})
	if done.Calculation.Status != "ok" || store.reservations != 1 || extractor.calls != 2 {
		t.Fatal(done)
	}
	extractor.result = CalculationExtraction{RuleID: "term:cumulative-probability", Inputs: map[string]float64{"probability": .1}, Evidence: map[string]string{"probability": "10%"}}
	first, _ = runChat(t, s, "v", AskRequest{Question: partialProbabilityQuestion})
	extractor.result = CalculationExtraction{RuleID: "calculator:eta", Inputs: map[string]float64{"current_level": 1, "target_level": 2}, Evidence: map[string]string{"current_level": "1", "target_level": "2"}}
	done, _ = runChat(t, s, "v", AskRequest{Question: "エタの意志のレベル1から2までの材料を計算", ContinuationToken: first.ContinuationToken})
	if done.Calculation.Status != "ok" || store.reservations != 3 {
		t.Fatal("topic change not charged", done, store.reservations)
	}
}
func TestChatVersionChangeAndRejectedExtractionNeverProduceNumbers(t *testing.T) {
	s, store, _, extractor := chatFixture(t)
	first, _ := runChat(t, s, "u", AskRequest{Question: partialProbabilityQuestion})
	reader := s.calculations.(equipmentCalculationReader).CalculationStore.(calculationReader)
	var doc knowledge.CalculationDocument
	_ = json.Unmarshal(reader.raw, &doc)
	doc.Version = "updated"
	reader.raw, _ = json.Marshal(doc)
	s.calculations = reader
	done, _ := runChat(t, s, "u", AskRequest{Question: partialProbabilityQuestion, ContinuationToken: first.ContinuationToken, Inputs: map[string]any{"trial_count": float64(2)}})
	if done.Calculation.Status != "unavailable" || len(done.Calculation.Outputs) != 0 || store.reservations != 1 {
		t.Fatal(done)
	}
	extractor.result.Inputs["probability"] = .9
	done, _ = runChat(t, s, "u", AskRequest{Question: partialProbabilityQuestion})
	if done.Calculation.Status != "unavailable" || len(done.Calculation.Outputs) != 0 {
		t.Fatal("invented value calculated", done)
	}
}
func TestChatAnswerDoesNotGenerateExplanation(t *testing.T) {
	s, _, _, extractor := chatFixture(t)
	extractor.result.Inputs["trial_count"] = 2
	extractor.result.Evidence["trial_count"] = "2"
	gen := &explanationStub{text: "成功率は9999です"}
	s.gen = gen
	done, answer := runChat(t, s, "u", AskRequest{Question: "10%で2回の累積確率を計算"})
	if done.Calculation.Status != "ok" || strings.Contains(answer, "9999") || !strings.Contains(answer, "0.190000") || gen.calls != 0 {
		t.Fatal(answer)
	}
}

func TestChatZeroProbabilityAndDeclaredScopeRemainVisible(t *testing.T) {
	s, _, _, extractor := chatFixture(t)
	extractor.result = CalculationExtraction{RuleID: "term:cumulative-probability", Inputs: map[string]float64{"probability": 0, "trial_count": 2}, Evidence: map[string]string{"probability": "0%", "trial_count": "2"}}
	_, answer := runChat(t, s, "u", AskRequest{Question: "0%で2回の累積確率を計算"})
	if !strings.Contains(answer, "無限大") || strings.Contains(answer, "kind:") {
		t.Fatal(answer)
	}
	extractor.result = CalculationExtraction{RuleID: "simulator:enhance", Inputs: map[string]float64{"current_stage": 12, "target_stage": 13}, Evidence: map[string]string{"current_stage": "＋12", "target_stage": "＋13"}}
	_, answer = runChat(t, s, "u", AskRequest{Question: "アビスアーマーを＋12から＋13にする期待費用を計算"})
	if !strings.Contains(answer, "韓国版で確認した仕様") || !strings.Contains(answer, "出典:") {
		t.Fatal(answer)
	}
}

func TestCalculationBudgetLivesUntilSessionClose(t *testing.T) {
	s, _, _, _ := chatFixture(t)
	prepared, err := s.PrepareAsk(context.Background(), "u", AskRequest{Question: partialProbabilityQuestion})
	if err != nil {
		t.Fatal(err)
	}
	if prepared.calculationContext.Err() != nil {
		t.Fatal("preparation canceled the streaming budget")
	}
	if deadline, ok := prepared.calculationContext.Deadline(); !ok || time.Until(deadline) > 40*time.Second {
		t.Fatal("missing request budget")
	}
	prepared.Close()
	if prepared.calculationContext.Err() != context.Canceled {
		t.Fatal("close did not cancel the request")
	}
}

func TestInvalidOrderedInputsCanBeCorrectedWithinTheSameAsk(t *testing.T) {
	s, store, _, extractor := chatFixture(t)
	extractor.result = CalculationExtraction{RuleID: "calculator:eta", Inputs: map[string]float64{"current_level": 2, "target_level": 1}, Evidence: map[string]string{"current_level": "2", "target_level": "1"}}
	question := "エタの意志をレベル2から1までの材料を計算"
	done, _ := runChat(t, s, "u", AskRequest{Question: question})
	if done.ContinuationToken == "" || done.Calculation.Status != "invalid_input" {
		t.Fatal(done)
	}
	done, _ = runChat(t, s, "u", AskRequest{Question: question, ContinuationToken: done.ContinuationToken, Inputs: map[string]any{"current_level": float64(1), "target_level": float64(2)}})
	if done.Calculation.Status != "ok" || store.reservations != 1 || extractor.calls != 1 {
		t.Fatal(done)
	}
}
func TestExtractionRequiresWholeLiteralCorrectUnitsAndSupportedInput(t *testing.T) {
	_, catalog, err := func() (*knowledge.CalculationEngine, calculationCatalog, error) {
		s, _, _, _ := chatFixture(t)
		return s.loadCalculationCatalog(context.Background())
	}()
	if err != nil {
		t.Fatal(err)
	}
	var rules []CalculationCandidate
	for _, r := range catalog.Rules {
		if r.ID == "term:cumulative-probability" {
			rules = append(rules, r)
		}
	}
	for _, example := range []struct {
		q, evidence string
		value       float64
		valid       bool
	}{
		{"29%", "29%", .29, true}, {"10%", "10%", 10, false}, {"110%", "10%", .1, false}, {"-5%", "5%", .05, false}, {"-5%", "-5%", -.05, false}, {"0.2", "0.2", .2, true}, {"10%", "10%", .9, false},
	} {
		_, _, ok := verifiedExtraction(example.q, rules, CalculationExtraction{RuleID: rules[0].ID, Inputs: map[string]float64{"probability": example.value}, Evidence: map[string]string{"probability": example.evidence}})
		if ok != example.valid {
			t.Fatal(example, ok)
		}
	}
}

func TestCalculationResultNotesFailureBehaviour(t *testing.T) {
	enhanceNote := "+12〜+15は失敗しても段階を維持し、+7〜+11は失敗で段階が下がる場合があります。"
	encryptNote := "通常方式は失敗で装備が破壊される場合があります（保護呪文書で軽減できます）。"
	for _, example := range []struct {
		ruleID string
		inputs map[string]any
		want   string
		absent string
	}{
		{"simulator:enhance", nil, enhanceNote, ""},
		{"simulator:encrypt", map[string]any{"mode": float64(2)}, encryptNote, ""},
		{"simulator:encrypt", map[string]any{"mode": float64(5)}, encryptNote, ""},
		{"simulator:encrypt", map[string]any{"mode": float64(0)}, "", encryptNote},
		{"simulator:encrypt", map[string]any{"mode": float64(1)}, "", encryptNote},
		{"simulator:core", nil, "失敗時は段階維持です。", ""},
		{"simulator:siena", nil, "失敗時は段階維持です。", ""},
	} {
		notes := strings.Join(calculationResultNotes(CalculationCandidate{ID: example.ruleID}, example.inputs, true), "\n")
		if example.want != "" && !strings.Contains(notes, example.want) {
			t.Fatal(example.ruleID, example.inputs, notes)
		}
		if example.absent != "" && strings.Contains(notes, example.absent) {
			t.Fatal(example.ruleID, example.inputs, notes)
		}
	}
	// Incomplete results keep only the basis and assumption notes.
	if notes := calculationResultNotes(CalculationCandidate{ID: "simulator:enhance"}, nil, false); len(notes) != 0 {
		t.Fatal(notes)
	}
}

func TestPlannerGuidanceCarriesHandoffInputsOnly(t *testing.T) {
	inputs := map[string]any{
		"mode": float64(0), "current_successes": float64(5),
		"scroll_price": float64(100), "trial_count": float64(10),
	}
	applyPlannerHandoffInputs("武器のSTAB現在値358目標400合成回数3/4で装備一式の予算を計画したい", inputs)
	result := plannerGuidanceCalculation("planner_plan_guidance", "", CalculationCandidate{ID: "simulator:encrypt"}, inputs)
	for _, want := range []string{
		"slot=weapon", "stat=STAB", "current_value=358",
		"target_value=400", "mix_count=3", "current_successes=5", "mode=0",
	} {
		if !strings.Contains(result.answer, want) {
			t.Fatal(want, result.answer)
		}
	}
	for _, absent := range []string{"scroll_price", "trial_count"} {
		if strings.Contains(result.answer, absent) {
			t.Fatal(absent, result.answer)
		}
	}
}
