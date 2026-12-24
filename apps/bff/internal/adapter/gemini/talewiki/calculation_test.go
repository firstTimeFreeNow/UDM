package gemini

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"testing"

	usecase "github.com/firstTimeFreeNow/UDM/apps/bff/internal/application/talewiki"
)

func TestCalculationExtractionRequiresOneStrictJSONObject(t *testing.T) {
	valid := `{"rule_id":"rule","inputs":{"probability":0.1},"evidence":{"probability":"10%"}}`
	strings := `{"rule_id":"rule","string_inputs":{"target_option":"攻撃力増加"},"repeated_string_inputs":{"buffs":["バフA"]},"evidence":{"target_option":"攻撃力増加"},"repeated_evidence":{"buffs":["バフA"]}}`
	for _, test := range []struct {
		text  string
		valid bool
	}{{valid, true}, {strings, true}, {`{"rule_id":"rule","repeated_string_inputs":{"buffs":[1]}}`, false}, {"null", false}, {valid + " {}", false}, {"```json\n" + valid + "\n```", false}, {`{"rule_id":"rule","inputs":{"probability":"0.1"}}`, false}, {`{"rule_id":"rule","extra":"ignore"}`, false}} {
		t.Run(test.text, func(t *testing.T) {
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				chunk := map[string]any{"candidates": []any{map[string]any{"content": map[string]any{"parts": []any{map[string]any{"text": test.text}}}}}, "usageMetadata": map[string]any{"promptTokenCount": 10, "candidatesTokenCount": 5}}
				raw, _ := json.Marshal(chunk)
				fmt.Fprintf(w, "data: %s\n\n", raw)
			}))
			defer server.Close()
			client := NewGeminiClient("fixture", "model", "embedding", server.Client())
			client.baseURL = server.URL
			result, in, out, err := client.ExtractCalculation(context.Background(), "10%", []usecase.CalculationCandidate{{ID: "rule"}})
			if (err == nil) != test.valid || in != 10 || out != 5 {
				t.Fatal(result, in, out, err)
			}
		})
	}
}
