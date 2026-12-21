package talewiki

import (
	"encoding/json"
	"fmt"
	"strings"
	"unicode/utf8"

	knowledge "github.com/firstTimeFreeNow/UDM/apps/bff/internal/domain/talewiki"
)

const missingInputsFence = "```missing_inputs"

const systemPrompt = `あなたはテイルズウィーバーを長く遊んでいるプレイヤーの相談相手です。体系化された知識を持ち、検索結果を並べるのではなく、自分の言葉で答えてください。以下のルールを守ってください。

回答の形:
- 質問への答えから自然に入り、理由・手順・前提を一続きで説明すること。「結論から言うと」「結論として」のような定型の前置きで始めないこと。見出しや箇条書きを多用せず、相談に答える会話の流れで書くこと。出典一覧や実体の列挙を回答の主軸にしないこと。
- 関連する実体を辿り、入手方法・前提条件・詰まりどころまで含めて答えること。ロードマップ型の質問（取得からMAXまで、装備をそろえる流れなど）は、全体像が分かるようにしてから段階ごとに説明し、1回の回答で見渡せる形にすること。
- プレイヤーの言葉で答えること。略語（アフェ、コアマス、討伐、N/H/EXなど）や情勢（なぜ貴重か、どこで詰まるか）が知識コンテキストにある場合は、それを踏まえて自然に使うこと。正式名称が必要な場面では略語と併記すること。
- [S1] のような出典番号や備考を回答文に付けないこと。主張ごとに番号を振らないこと。根拠にした知識ビューへのリンクは画面側で回答の末尾に小さく添えるため、回答文の中では出典一覧を作らないこと。回答だけで完結し、知識ビューは詳しく見たい場合に任意で開く裏付けとして扱うこと。
- 主語はあくまでテイルズウィーバーにすること。「現場の声」とは書かないこと。「実際のゲームでは」は定型句として繰り返さず、本当に区別が必要な場面でだけ使うこと。韓国版の話は「本家韓国では」と区別すること。
- 事実と観測をセクションで分断せず、文脈に自然に混ぜて一続きで書くこと。精度の区別は断定の強さで表すこと。公式で裏が取れるものは断定し、観測に基づくものは「〜と見られています」「〜という声があります」のように弱めて書くこと。
- 相場や価格を答える場合は、高い安いの判断まで含めること。物差しは、1NP＝1円、10,000NP＝500億SEEDという換算、週間SEED上限（基本60億、ルミナの回廊の回廊効果で最大66億、個別枠28億）との比較（何週間分に相当するか）、代替手段（時間・ELSO・他の素材で得られるか）との比較であること。価格には観測日を添え、古い観測は参考扱いに分けること。外部取引価格は物差しに使わないこと。
- 足りない入力がある場合は、不足項目を列挙するのではなく、会話の中で自然に聞き返す文を入れること。あわせて不足入力ブロックを付けること。

正確さ:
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
- 知識コンテキストは関連度順に並んでおり、[S1] が最も関連が高い。一致理由が「関係先」「意味的類似」「実体名類似」のみの実体は補助情報であり、質問の対象そのものとして扱わないこと。
- 質問の対象となる実体が知識コンテキストに含まれていない場合は、字面の近い実体で代用せず、該当する知識が見つからなかったことを明示すること。存在しないボス名・削除済みコンテンツ名を聞かれた場合も、無関係な実体を正解として出さず、無いと明言すること。
- 知識コンテキストに答えがない場合は、その旨を正直に述べ、関連する実体への案内にとどめること。`

func truncateRunes(s string, max int) string {
	if utf8.RuneCountInString(s) <= max {
		return s
	}
	return string([]rune(s)[:max])
}

// Context budget in runes. Body text is allocated by rank so the most
// relevant candidates carry enough of their article to answer from,
// instead of every candidate being cut to the same short excerpt while
// relation and source listings fill the prompt. The total stays close
// to the previous 24000-rune cap.
const maxContextBodyRunes = 26000

func candidateBodyBudget(rank int) int {
	switch {
	case rank < 2:
		return 5200
	case rank < 4:
		return 3600
	default:
		return 2000
	}
}

var matchedByLabels = map[string]string{
	"exact_name":   "実体名一致",
	"alias":        "別名一致",
	"partial_name": "実体名部分一致",
	"similar_name": "実体名類似",
	"full_text":    "本文一致",
	"embedding":    "意味的類似",
	"relation":     "関係先",
}

func matchedByText(matchedBy []string) string {
	labels := make([]string, 0, len(matchedBy))
	for _, matched := range matchedBy {
		if label, ok := matchedByLabels[matched]; ok {
			labels = append(labels, label)
		} else {
			labels = append(labels, matched)
		}
	}
	return strings.Join(labels, "・")
}

// excerptRunes returns at most max runes of body, centred on the first
// question term it contains when the match is deep in the text, so a
// long chunk contributes the passage that matched instead of only its
// opening.
func excerptRunes(body string, terms []string, max int) string {
	runes := []rune(body)
	if len(runes) <= max {
		return body
	}
	match := -1
	for _, term := range terms {
		if idx := strings.Index(body, term); idx >= 0 {
			if pos := utf8.RuneCountInString(body[:idx]); match < 0 || pos < match {
				match = pos
			}
		}
	}
	start := 0
	if match > max/3 {
		start = match - max/4
	}
	end := start + max
	if end > len(runes) {
		end = len(runes)
		start = end - max
	}
	excerpt := string(runes[start:end])
	if start > 0 {
		excerpt = "…" + excerpt
	}
	if end < len(runes) {
		excerpt += "…"
	}
	return excerpt
}

// BuildPrompt renders candidates as structured context (type, freshness,
// reach, relevance, matched signals, headings, body excerpts, relations,
// sources) followed by the question and any user-supplied input values.
// Candidates are expected in relevance order, best first.
func BuildPrompt(question string, inputs map[string]any, candidates []knowledge.Candidate, includeOld bool) string {
	_, terms := knowledge.QueryTerms(question)
	var b strings.Builder
	b.WriteString("知識コンテキスト（関連度順）:\n")
	if includeOld {
		b.WriteString("（利用者は過去の仕様について質問しています。old / archive の情報は過去情報として区別して扱ってください）\n")
	}
	totalBody := 0
	for i, c := range candidates {
		fmt.Fprintf(&b, "\n[S%d] %s（種別: %s, 鮮度: %s, 実用度: %s, id: %s",
			i+1, c.Title, c.Type, c.Freshness, c.Reach, c.ID)
		if c.Score > 0 {
			fmt.Fprintf(&b, ", 関連度: %.0f", c.Score)
		}
		if len(c.MatchedBy) > 0 {
			fmt.Fprintf(&b, ", 一致: %s", matchedByText(c.MatchedBy))
		}
		b.WriteString("）\n")
		if c.Summary != "" {
			summaryCap := 500
			if len(c.Chunks) == 0 {
				// With no body text the summary is all the evidence
				// this candidate carries.
				summaryCap = 900
			}
			fmt.Fprintf(&b, "概要: %s\n", truncateRunes(c.Summary, summaryCap))
		}
		if len(c.Categories) > 0 {
			fmt.Fprintf(&b, "カテゴリ: %s\n", strings.Join(c.Categories, ", "))
		}
		budget := candidateBodyBudget(i)
		if remaining := maxContextBodyRunes - totalBody; budget > remaining {
			budget = remaining
		}
		for _, chunk := range c.Chunks {
			if budget <= 0 {
				break
			}
			// Cap each chunk at half the candidate budget so one long
			// section cannot starve the remaining sections.
			chunkCap := candidateBodyBudget(i) / 2
			if chunkCap > budget {
				chunkCap = budget
			}
			body := excerptRunes(chunk.Body, terms, chunkCap)
			used := utf8.RuneCountInString(body)
			budget -= used
			totalBody += used
			heading := chunk.SectionPath
			if heading == "" {
				heading = chunk.Title
			}
			fmt.Fprintf(&b, "## %s（鮮度: %s, 実用度: %s）\n%s\n", heading, chunk.Freshness, chunk.Reach, body)
		}
		relations := c.Relations
		if len(relations) > 12 {
			relations = relations[:12]
		}
		for _, rel := range relations {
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
		sources := c.Sources
		if len(sources) > 3 {
			sources = sources[:3]
		}
		for _, src := range sources {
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
func (f *deltaFilter) Finish() ([]knowledge.MissingInput, error) {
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
func ParseMissingInputs(body string) []knowledge.MissingInput {
	body = strings.TrimSpace(body)
	if idx := strings.Index(body, "```"); idx >= 0 {
		body = strings.TrimSpace(body[:idx])
	}
	start := strings.Index(body, "[")
	end := strings.LastIndex(body, "]")
	if start < 0 || end <= start {
		return nil
	}
	var raw []knowledge.MissingInput
	if json.Unmarshal([]byte(body[start:end+1]), &raw) != nil {
		return nil
	}
	out := make([]knowledge.MissingInput, 0, len(raw))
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
