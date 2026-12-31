package talewiki

import (
	"encoding/json"
	"strings"
	"testing"
)

func TestAskRequestRepeatedStringInputs(t *testing.T) {
	for _, example := range []struct {
		name  string
		value any
		valid bool
	}{
		{"buffs", []any{"バフA", "バフB"}, true},
		{"empty-options", []any{}, true},
		{"non-string", []any{1}, false},
		{"nested", []any{[]any{"バフA"}}, false},
		{"too-long", []any{strings.Repeat("あ", 201)}, false},
		{"too-many", make([]string, 21), false},
	} {
		t.Run(example.name, func(t *testing.T) {
			raw, err := json.Marshal(map[string]any{"question": "計算してください", "inputs": map[string]any{"buffs": example.value}})
			if err != nil {
				t.Fatal(err)
			}
			var request AskRequest
			if err := json.Unmarshal(raw, &request); err != nil {
				t.Fatal(err)
			}
			if request.validate() != example.valid {
				t.Fatalf("valid=%v, want %v", request.validate(), example.valid)
			}
		})
	}
}
