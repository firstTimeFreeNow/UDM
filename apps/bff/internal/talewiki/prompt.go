package talewiki

import (
	"encoding/json"
	"fmt"
	"strings"
	"unicode/utf8"
)

// MissingInput is one field the client should ask the user for before the
// question can be answered completely.
type MissingInput struct {
	ID        string   `json:"id"`
	Label     string   `json:"label"`
	InputType string   `json:"inputType"`
	Unit      *string  `json:"unit,omitempty"`
	Options   []string `json:"options,omitempty"`
}

const missingInputsFence = "```missing_inputs"

const systemPrompt = `あなたはテイルズウィーバーの知識アシスタントです。以下のルールを厳守してください。
- 回答は、与えられた知識コンテキストに含まれる情報だけを根拠にすること。コンテキストにない数値・仕様を推測で補わないこと。
- 数値・条件・確率・回数はコンテキストの表記どおりに正確に引用すること。丸めたり換算したりしないこと。
- 最新の仕様のみを現在の仕様として答えること。鮮度が old / archive の情報は、過去の仕様として明示的に区別した場合にのみ触れること。
- キャラクター依存のステータス（MR、STAB、HACK、INT、DEF、MR防御など）は、利用者が提示した入力値がある場合にのみそれを使い、提示がない場合は勝手に仮定しないこと。
- 計算や判定に必要な入力が不足している場合は、可能な範囲で部分回答を先に示し、最後に不足入力ブロックを付けること。
- 不足入力ブロックは次の形式で、回答の最後に1つだけ付けること:
` + "```missing_inputs" + `
[{"id":"stab","label":"STAB","inputType":"number","unit":null,"options":[]}]
` + "```" + `
  inputType は number / text / select のいずれか。不足がない場合はブロックを付けないこと。
- 根拠にした実体は [S1] のような出典番号で示すこと。
- 知識コンテキストに答えがない場合は、その旨を正直に述べ、関連する実体への案内にとどめること。`

func truncateRunes(s string, max int) string {
	if utf8.RuneCountInString(s) <= max {
		return s
	}
	return string([]rune(s)[:max])
}

// BuildPrompt renders candidates as structured context (type, freshness,
// reach, headings, relations, sources) followed by the question and any
// user-supplied input values.
func BuildPrompt(question string, inputs map[string]any, candidates []Candidate, includeOld bool) string {
	var b strings.Builder
	b.WriteString("知識コンテキスト:\n")
	if includeOld {
		b.WriteString("（利用者は過去の仕様について質問しています。old / archive の情報は過去情報として区別して扱ってください）\n")
	}
	total := 0
	for i, c := range candidates {
		fmt.Fprintf(&b, "\n[S%d] %s（種別: %s, 鮮度: %s, 実用度: %s, id: %s）\n",
			i+1, c.Title, c.Type, c.Freshness, c.Reach, c.ID)
		if c.Summary != "" {
			fmt.Fprintf(&b, "概要: %s\n", truncateRunes(c.Summary, 500))
		}
		if len(c.Categories) > 0 {
			fmt.Fprintf(&b, "カテゴリ: %s\n", strings.Join(c.Categories, ", "))
		}
		for _, chunk := range c.Chunks {
			body := truncateRunes(chunk.Body, 1200)
			total += utf8.RuneCountInString(body)
			if total > 24000 {
				break
			}
			heading := chunk.SectionPath
			if heading == "" {
				heading = chunk.Title
			}
			fmt.Fprintf(&b, "## %s（鮮度: %s, 実用度: %s）\n%s\n", heading, chunk.Freshness, chunk.Reach, body)
		}
		for _, rel := range c.Relations {
			arrow := "->"
			if rel.Direction == "in" {
				arrow = "<-"
			}
			fmt.Fprintf(&b, "関係: %s %s %s（%s）", c.Title, arrow, rel.OtherTitle, rel.Kind)
			if rel.QuantityText != "" {
				fmt.Fprintf(&b, " 数量: %s", rel.QuantityText)
			}
			if len(rel.Conditions) > 0 {
				fmt.Fprintf(&b, " 条件: %s", truncateRunes(string(rel.Conditions), 300))
			}
			fmt.Fprintf(&b, " 鮮度: %s\n", rel.Freshness)
		}
		for _, src := range c.Sources {
			fmt.Fprintf(&b, "出典: %s（%s）", src.Title, src.SourceType)
			if src.URL != nil && *src.URL != "" {
				fmt.Fprintf(&b, " %s", *src.URL)
			}
			b.WriteString("\n")
		}
	}
	if len(inputs) > 0 {
		raw, _ := json.Marshal(inputs)
		fmt.Fprintf(&b, "\n利用者が提示した入力値: %s\n", truncateRunes(string(raw), 2000))
	}
	fmt.Fprintf(&b, "\n質問: %s\n", question)
	return b.String()
}

// deltaFilter holds back a trailing partial missing-inputs fence while
// streaming, and captures the fence body once it appears so it is not
// shown as answer text.
type deltaFilter struct {
	pending  string
	captured strings.Builder
	inFence  bool
	emit     func(string) error
}

func (f *deltaFilter) Write(text string) error {
	if f.inFence {
		f.captured.WriteString(text)
		return nil
	}
	f.pending += text
	if idx := strings.Index(f.pending, missingInputsFence); idx >= 0 {
		if idx > 0 {
			if err := f.emit(f.pending[:idx]); err != nil {
				return err
			}
		}
		f.inFence = true
		f.captured.WriteString(f.pending[idx+len(missingInputsFence):])
		f.pending = ""
		return nil
	}
	// Hold back a suffix that could still grow into the fence marker.
	hold := 0
	for n := 1; n < len(missingInputsFence) && n <= len(f.pending); n++ {
		if strings.HasSuffix(f.pending, missingInputsFence[:n]) {
			hold = n
		}
	}
	if hold < len(f.pending) {
		if err := f.emit(f.pending[:len(f.pending)-hold]); err != nil {
			return err
		}
		f.pending = f.pending[len(f.pending)-hold:]
	}
	return nil
}

// Finish flushes held-back text and returns parsed missing inputs, if any.
func (f *deltaFilter) Finish() ([]MissingInput, error) {
	if !f.inFence {
		if f.pending != "" {
			if err := f.emit(f.pending); err != nil {
				return nil, err
			}
			f.pending = ""
		}
		return nil, nil
	}
	return ParseMissingInputs(f.captured.String()), nil
}

// ParseMissingInputs extracts the JSON array inside a missing_inputs fence
// body, validating ids and input types. Invalid entries are dropped.
func ParseMissingInputs(body string) []MissingInput {
	body = strings.TrimSpace(body)
	if idx := strings.Index(body, "```"); idx >= 0 {
		body = strings.TrimSpace(body[:idx])
	}
	start := strings.Index(body, "[")
	end := strings.LastIndex(body, "]")
	if start < 0 || end <= start {
		return nil
	}
	var raw []MissingInput
	if json.Unmarshal([]byte(body[start:end+1]), &raw) != nil {
		return nil
	}
	out := make([]MissingInput, 0, len(raw))
	for _, item := range raw {
		item.ID = strings.TrimSpace(item.ID)
		item.Label = truncateRunes(strings.TrimSpace(item.Label), 100)
		if item.ID == "" || len(item.ID) > 64 || item.Label == "" {
			continue
		}
		switch item.InputType {
		case "number", "text", "select":
		default:
			continue
		}
		if len(item.Options) > 20 {
			item.Options = item.Options[:20]
		}
		out = append(out, item)
		if len(out) >= 10 {
			break
		}
	}
	if len(out) == 0 {
		return nil
	}
	return out
}
