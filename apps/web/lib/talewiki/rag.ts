// TaleWiki RAG検索（Gemini BYOK）。
// 軽量インデックスで候補を絞り、候補ページの本文だけを読み込んで
// 利用者自身のAPIキーでGeminiに質問する。キーはlocalStorageのみに保存し、
// コード・データ・リポジトリには含めない。埋め込みベクトルは使わない。
//
// 回答品質の方針（Wikiのテンプレート踏襲ではなく、LLMが収集しやすい形）:
// - 質問の意図（入手・作成・場所など）を関連語へ展開して候補を選ぶ
// - 候補のDescriptionにある「入手元」等から入手経路ページへ二段探索する
// - 本文は見出し単位のセクションに分け、質問に関連する部分だけを
//   見出し付きで渡す（表は行単位で保持する）
// - プロンプトは複数出典の合成と部分回答を促し、全面拒否に倒れない
// - 出典ごとに種別・鮮度・実用度・出典URL・見出し構成・関係を明示し、
//   知識構造（種別テンプレートと関係グラフ）がLLMに伝わる形で渡す
// - 本文内の内部リンクは関係グラフとして辿り、入手先・進化先などの
//   関係先ページを二段探索で補う

import {
  fetchBundle,
  fetchKnowledgeBundle,
  fetchKnowledgeIndex,
  freshnessScore,
  type TaleWikiPageMeta,
  type TaleWikiRelated,
} from "./types";

export const RAG_KEY_STORAGE = "talewiki-gemini-api-key";
export const RAG_MODEL_STORAGE = "talewiki-gemini-model";
export const DEFAULT_MODEL = "gemini-3.5-flash-lite";
export const MODEL_OPTIONS = [
  { value: "gemini-3.5-flash-lite", label: "gemini-3.5-flash-lite（推奨・無料ティア）" },
  { value: "gemini-3.8-flash", label: "gemini-3.8-flash（高性能・無料枠は少なめ）" },
] as const;

const HISTORY_URL = "/UDM/talewiki-data/history.txt";
const CANDIDATE_LIMIT = 12;
const HOP_LIMIT = 4;
const PER_PAGE_CHAR_LIMIT = 5500;
const TOTAL_CHAR_LIMIT = 64000;

export type RagSettings = { apiKey: string; model: string };

export function loadSettings(): RagSettings {
  if (typeof window === "undefined") return { apiKey: "", model: DEFAULT_MODEL };
  const storedModel = window.localStorage.getItem(RAG_MODEL_STORAGE);
  // 提供終了した旧モデル（gemini-2.5-* 等）が保存されていたら新デフォルトへ移行する
  const model = MODEL_OPTIONS.some((option) => option.value === storedModel)
    ? (storedModel as string)
    : DEFAULT_MODEL;
  if (storedModel && storedModel !== model) {
    window.localStorage.setItem(RAG_MODEL_STORAGE, model);
  }
  return {
    apiKey: window.localStorage.getItem(RAG_KEY_STORAGE) ?? "",
    model,
  };
}

export function saveSettings(settings: RagSettings): void {
  if (settings.apiKey) {
    window.localStorage.setItem(RAG_KEY_STORAGE, settings.apiKey);
  } else {
    window.localStorage.removeItem(RAG_KEY_STORAGE);
  }
  window.localStorage.setItem(RAG_MODEL_STORAGE, settings.model);
}

export function clearApiKey(): void {
  window.localStorage.removeItem(RAG_KEY_STORAGE);
}

/* ---------------- 質問の解析 ---------------- */

/** 質問文から検索語を取り出す（空白区切り＋文字種の連なり） */
export function questionTerms(question: string): string[] {
  const terms = new Set<string>();
  for (const part of question.toLowerCase().split(/[\s　、。？?！!・,./／()（）「」『』]+/)) {
    if (part.length >= 2) terms.add(part);
  }
  const runs = question.match(/[ァ-ヶー]{2,}|[一-龠々]{2,}|[a-zA-Z0-9]{2,}/g) ?? [];
  for (const run of runs) terms.add(run.toLowerCase());
  // 助詞・疑問表現など、絞り込みに効かない語を落とす
  const stop = new Set([
    "について", "ください", "ですか", "ますか", "したい", "できる",
    "どこ", "なに", "何が", "何を", "どう", "教えて", "知りたい",
    "おすすめ", "方法", "やり方",
  ]);
  // 1〜2桁の数字は日付等に誤ヒットするため除く（Lv310等の3桁以上は残す）
  return [...terms].filter((t) => !stop.has(t) && !/^\d{1,2}$/.test(t));
}

/**
 * 質問の意図から関連語を展開する。
 * 例: 「アビス装備をそろえるには？」→ 入手経路の語（進化・合成・素材…）を
 * 足すことで、コンテンツ名のページだけでなく入手方法のページも候補に入る。
 */
const INTENT_GROUPS: { pattern: RegExp; terms: string[] }[] = [
  {
    pattern: /そろえ|揃え|入手|集め|作り方|作成|合成|進化|ドロップ|手に入|買[いうえ]|交換|稼[ぐぎ]|金策/,
    terms: ["進化", "合成", "素材", "入手", "作成", "ドロップ", "交換", "報酬", "必要素材"],
  },
  {
    pattern: /どこ|場所|行き方|入場|出現/,
    terms: ["出現", "入場", "場所", "ダンジョン", "クエスト"],
  },
  {
    pattern: /攻略|倒し方|ボス|弱点|対策/,
    terms: ["攻略", "攻撃", "弱点", "対策", "注意"],
  },
  {
    pattern: /上げ方|育成|レベル|経験値|効率/,
    terms: ["経験値", "育成", "効率", "クエスト"],
  },
  {
    pattern: /効果|ステータス|性能|強い|おすすめ/,
    terms: ["効果", "ステータス", "性能"],
  },
  {
    // 習得・MAXまでの道筋は、習得クエストと段階表のページも候補に入れる
    pattern: /習得|取得方法|MAX|最大レベル|ライセンス|スキル.*上げ|上げ.*スキル/,
    terms: ["習得", "クエスト", "レベル", "必要素材", "ライセンススキル"],
  },
  {
    // 計算・概算の質問は、計算式ページと対象コンテンツの両方を候補に入れる
    pattern: /ダメージ|計算|概算|どれくらい|いくら|MR|STAB|HACK|INT|DEF|攻撃力|防御力/,
    terms: ["計算式", "与ダメージ計算式", "攻撃力計算式", "ステータス", "防御力", "スキル倍率", "エクリプスダンジョン", "討伐戦"],
  },
];

export function expandedTerms(question: string): string[] {
  const core = new Set(questionTerms(question));
  const out = new Set<string>();
  for (const group of INTENT_GROUPS) {
    if (group.pattern.test(question)) {
      for (const term of group.terms) {
        if (!core.has(term)) out.add(term);
      }
    }
  }
  return [...out];
}

function bigrams(text: string): Set<string> {
  const s = text.toLowerCase().replace(/[\s　]+/g, "");
  const out = new Set<string>();
  for (let i = 0; i + 1 < s.length; i++) out.add(s.slice(i, i + 2));
  return out;
}

/* ---------------- 候補絞り込み ---------------- */

export type RagCandidate = { page: TaleWikiPageMeta; score: number };

export function selectCandidates(
  pages: TaleWikiPageMeta[],
  question: string,
  limit = CANDIDATE_LIMIT,
): RagCandidate[] {
  const terms = questionTerms(question);
  const expansion = expandedTerms(question);
  const qBigrams = bigrams(question);
  const wantsTopTier = /エタ\s*(41|61|81)|最上位|テネブリス|セイクリッド/.test(question);
  const wantsCalculation =
    /ダメージ|計算|概算|どれくらい|MR|STAB|HACK|INT|DEF|攻撃力|防御力/.test(question);

  const scored: RagCandidate[] = [];
  for (const page of pages) {
    const title = page.title.toLowerCase();
    const name = page.name.toLowerCase();
    const description = (page.description ?? "").toLowerCase();
    const headings = page.headings.join("\n").toLowerCase();
    const excerpt = page.excerpt.toLowerCase();
    let score = 0;
    let coreHit = false;
    for (const term of terms) {
      let hit = 0;
      if (title === term) hit += 40;
      else if (title.includes(term)) hit += 18;
      if (name.includes(term)) hit += 8;
      if (headings.includes(term)) hit += 6;
      if (description.includes(term)) hit += 5;
      if (excerpt.includes(term)) hit += 2;
      if (hit > 0) coreHit = true;
      score += hit;
    }
    // 意図展開語は補助的に効かせる（単独では候補にしない）
    if (coreHit) {
      for (const term of expansion) {
        if (title === term) score += 14;
        else if (title.includes(term)) score += 6;
        if (headings.includes(term)) score += 3;
        if (description.includes(term)) score += 3;
        if (excerpt.includes(term)) score += 1;
      }
    }
    if (score === 0 && qBigrams.size > 0) {
      // 語が取れない質問はタイトル・Descriptionとの2-gram重なりで拾う
      const target = bigrams(`${page.title}${page.description ?? ""}`);
      let overlap = 0;
      for (const bg of qBigrams) if (target.has(bg)) overlap++;
      score = overlap * 0.5;
    }
    // 計算・概算の質問では計算式の出典ページを必ず候補に入れる
    if (
      wantsCalculation &&
      (page.title === "ステータス" || page.title === "計算式まとめ")
    ) {
      score += 60;
      coreHit = true;
    }
    // キャラ名を含む計算質問では、そのキャラのスキルページ（依存・倍率・Cri倍）を必ず候補に入れる。
    // 依存ステータスはキャラごとに異なるため、MR前提で扱わない。
    if (
      wantsCalculation &&
      page.name.startsWith("Skill/") &&
      question.includes(page.title)
    ) {
      score += 60;
      coreHit = true;
    }
    // キャラ名を含む計算質問では、キャラクター知識ビュー（依存・倍率・Cri倍）も必ず候補に入れる
    if (
      wantsCalculation &&
      page.source === "knowledge" &&
      page.kind === "キャラクター" &&
      question.includes(page.title)
    ) {
      score += 60;
      coreHit = true;
    }
    if (score <= 0) continue;
    // 知識ビュー（体系化済み・現行情報のみ）を優先し、本番記事は補完として扱う
    if (page.source === "knowledge" && coreHit) score += 10;
    // 鮮度・実用度で順位を調整（旧情報は下げ、主流層を優先）
    score -= freshnessScore(page.freshness) * 2.5;
    if (page.reach === "主流層") score += 3;
    if (page.reach === "最上位層" && !wantsTopTier) score -= 3;
    if (page.entity) score -= 1;
    scored.push({ page, score });
  }
  scored.sort((a, b) => b.score - a.score);
  // 多様性: 同名タイトルは2件まで、生成ページ（アイテム等）は全体の半分まで。
  // 同じ種類のページで枠を埋めず、入手経路・システム等の通常ページを残す。
  const picked: RagCandidate[] = [];
  const titleCount = new Map<string, number>();
  let entityCount = 0;
  let characterCount = 0;
  for (const candidate of scored) {
    if (picked.length >= limit) break;
    const title = candidate.page.title;
    if ((titleCount.get(title) ?? 0) >= 2) continue;
    // 生成ページと知識ビューのアイテム／レシピは同種で枠を埋めないよう上限を設ける
    const entityLike =
      Boolean(candidate.page.entity) ||
      (candidate.page.source === "knowledge" &&
        (candidate.page.kind === "アイテム" || candidate.page.kind === "レシピ"));
    if (entityLike && entityCount >= Math.ceil(limit / 3)) continue;
    // キャラクタービューは質問に名前があるキャラを除き2件まで
    // （全キャラが討伐戦・ダメージ等の語に一致して枠を埋めるのを防ぐ）
    const isCharacter =
      candidate.page.source === "knowledge" &&
      candidate.page.kind === "キャラクター" &&
      !question.includes(title);
    if (isCharacter && characterCount >= 2) continue;
    titleCount.set(title, (titleCount.get(title) ?? 0) + 1);
    if (entityLike) entityCount++;
    if (isCharacter) characterCount++;
    picked.push(candidate);
  }
  // 枠が余れば多様性制限で落とした分から補充する
  if (picked.length < limit) {
    const pickedIds = new Set(picked.map((c) => c.page.id));
    for (const candidate of scored) {
      if (picked.length >= limit) break;
      if (!pickedIds.has(candidate.page.id)) picked.push(candidate);
    }
  }
  return picked;
}

/**
 * 二段探索: 候補のDescriptionにある「入手元 X／取得場所 Y」等から、
 * 入手経路を説明するページ名を取り出す。
 * 例: †アビスアーマー「入手元 装備システム (進化)」→「進化」「装備システム」
 */
export function hopTitlesFromDescriptions(candidates: RagCandidate[]): string[] {
  const titles = new Set<string>();
  for (const { page } of candidates) {
    const description = page.description ?? "";
    for (const match of description.matchAll(
      /(?:入手元|取得場所|掲載ページ|ドロップ|出現場所)\s+([^／]+)/g,
    )) {
      const value = match[1].trim();
      // 「装備システム (進化)」→ 本体と括弧内を両方候補にする
      const paren = value.match(/^(.+?)\s*[（(](.+?)[）)]\s*$/);
      if (paren) {
        titles.add(paren[1].trim());
        titles.add(paren[2].trim());
      } else if (value.length >= 2 && value.length <= 30) {
        titles.add(value);
      }
    }
  }
  return [...titles];
}

/** 二段探索先のページをタイトル一致で引く（既存候補は除く） */
export function findHopPages(
  pages: TaleWikiPageMeta[],
  titles: string[],
  excludeIds: Set<string>,
  limit = HOP_LIMIT,
): TaleWikiPageMeta[] {
  const found: TaleWikiPageMeta[] = [];
  for (const title of titles) {
    if (found.length >= limit) break;
    const exact = pages.filter(
      (p) => p.title === title && !excludeIds.has(p.id) && !p.entity,
    );
    const pool = exact.length > 0
      ? exact
      : pages.filter(
          (p) =>
            p.title.includes(title) && !excludeIds.has(p.id) && !p.entity,
        );
    // 知識ビューを優先し、次に鮮度の良いものを優先
    pool.sort(
      (a, b) =>
        (a.source === "knowledge" ? 0 : 1) - (b.source === "knowledge" ? 0 : 1) ||
        freshnessScore(a.freshness) - freshnessScore(b.freshness),
    );
    if (pool[0]) {
      found.push(pool[0]);
      excludeIds.add(pool[0].id);
    }
  }
  return found;
}

/* ---------------- 本文テキスト化（構造保持） ---------------- */

/**
 * 本文HTMLを、LLMが読み取りやすい構造化テキストへ変換する。
 * 見出しは「## 見出し」、表は行ごとに「セル | セル」、箇条書きは「- 」で保持し、
 * ナビゲーション等の装飾は落とす。
 */
export function htmlToText(html: string): string {
  const doc = new DOMParser().parseFromString(html, "text/html");
  doc
    .querySelectorAll("script, style, img, nav, aside, form, button")
    .forEach((el) => el.remove());

  const lines: string[] = [];
  const push = (line: string) => {
    const cleaned = line.replace(/[ \t　]+/g, " ").trim();
    if (!cleaned) return;
    if (lines[lines.length - 1] === cleaned) return; // 連続重複を落とす
    lines.push(cleaned);
  };
  const cellText = (el: Element) =>
    (el.textContent ?? "").replace(/[ \t　\n]+/g, " ").trim();

  const walk = (node: Node) => {
    for (const child of node.childNodes) {
      if (child.nodeType === Node.TEXT_NODE) {
        const text = (child.textContent ?? "").trim();
        if (text) push(text);
        continue;
      }
      if (child.nodeType !== Node.ELEMENT_NODE) continue;
      const el = child as Element;
      const tag = el.tagName.toLowerCase();
      if (/^h[1-6]$/.test(tag)) {
        push(`## ${cellText(el)}`);
      } else if (tag === "table") {
        for (const row of el.querySelectorAll("tr")) {
          const cells = [...row.querySelectorAll("th, td")]
            .map(cellText)
            .filter((c) => c.length > 0);
          if (cells.length > 0) push(cells.join(" | "));
        }
      } else if (tag === "li") {
        // 入れ子リストは子要素側で処理する
        if (el.querySelector("li")) walk(el);
        else push(`- ${cellText(el)}`);
      } else if (tag === "br") {
        continue;
      } else if (
        ["p", "div", "section", "article", "blockquote", "dd", "dt"].includes(tag)
      ) {
        // ブロック要素: 直下にブロック子要素がなければ1行として出す
        const hasBlockChild = [...el.children].some((c) =>
          ["p", "div", "section", "article", "table", "ul", "ol", "li",
           "h1", "h2", "h3", "h4", "h5", "h6", "blockquote"].includes(
            c.tagName.toLowerCase(),
          ),
        );
        if (hasBlockChild) walk(el);
        else push(cellText(el));
      } else {
        walk(el);
      }
    }
  };
  walk(doc.body);
  // 区切りだけの行・極端に短い装飾行を落とす（見出しと表行は残す）
  return lines
    .filter(
      (line) =>
        line.startsWith("##") ||
        line.includes("|") ||
        line.length >= 4,
    )
    .join("\n");
}

/**
 * 本文を見出し単位のセクション（チャンク）に分け、質問に関連する
 * セクションを優先して上限内に収める。冒頭（要約）は常に入れる。
 */
export function selectChunks(
  text: string,
  coreTerms: string[],
  expansion: string[],
  limit: number,
): string {
  if (text.length <= limit) return text;
  const sections: { heading: string; body: string; index: number }[] = [];
  let heading = "";
  let buffer: string[] = [];
  const flush = () => {
    if (buffer.length > 0) {
      sections.push({ heading, body: buffer.join("\n"), index: sections.length });
      buffer = [];
    }
  };
  for (const line of text.split("\n")) {
    if (line.startsWith("## ")) {
      flush();
      heading = line.slice(3);
      buffer = [line];
    } else {
      buffer.push(line);
      // 長いセクションは段落単位で割る
      if (buffer.join("\n").length > 1600) flush();
    }
  }
  flush();
  if (sections.length <= 1) return text.slice(0, limit);

  const scored = sections.map((section) => {
    const haystack = `${section.heading}\n${section.body}`.toLowerCase();
    let score = section.index === 0 ? 100 : 0; // 冒頭要約は常に入れる
    for (const term of coreTerms) {
      if (section.heading.toLowerCase().includes(term)) score += 8;
      score += Math.min(6, haystack.split(term).length - 1) * 3;
    }
    for (const term of expansion) {
      if (section.heading.toLowerCase().includes(term)) score += 4;
      score += Math.min(4, haystack.split(term).length - 1);
    }
    return { ...section, score };
  });
  const byScore = [...scored].sort((a, b) => b.score - a.score);
  const chosen = new Set<number>();
  let total = 0;
  for (const section of byScore) {
    const length = section.body.length + 4;
    if (total + length > limit && chosen.size > 0) continue;
    chosen.add(section.index);
    total += length;
    if (total >= limit) break;
  }
  return scored
    .filter((s) => chosen.has(s.index))
    .sort((a, b) => a.index - b.index)
    .map((s) => s.body)
    .join("\n…\n")
    .slice(0, limit);
}

/* ---------------- 変更経緯（過去情報） ---------------- */

export type HistoryRecord = {
  page_id: string;
  page_name: string | null;
  topic: string | null;
  old_text: string;
  current_claim: string;
  status: string | null;
  aliases: string[];
  effective_date: string | null;
};

let historyCache: Promise<HistoryRecord[]> | null = null;

function fetchHistory(): Promise<HistoryRecord[]> {
  if (!historyCache) {
    historyCache = (async () => {
      const res = await fetch(HISTORY_URL);
      if (!res.ok) return [];
      const b64 = (await res.text()).trim();
      const binary = atob(b64);
      const bytes = new Uint8Array(binary.length);
      for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
      const stream = new Blob([bytes])
        .stream()
        .pipeThrough(new DecompressionStream("gzip"));
      const data = JSON.parse(await new Response(stream).text()) as {
        records: HistoryRecord[];
      };
      return data.records;
    })().catch(() => []);
  }
  return historyCache;
}

async function relevantHistory(
  candidates: RagCandidate[],
  question: string,
): Promise<HistoryRecord[]> {
  const records = await fetchHistory();
  if (records.length === 0) return [];
  const candidateIds = new Set(candidates.map((c) => c.page.id));
  const terms = questionTerms(question);
  const scored: { record: HistoryRecord; score: number }[] = [];
  for (const r of records) {
    let score = 0;
    // 旧名称そのものを聞かれている場合は最優先、候補ページの経緯が次点。
    // 単なる語の一致はノイズが多いため、2語以上一致した場合だけ拾う。
    if (r.aliases.some((a) => a.length >= 2 && question.includes(a))) score += 10;
    if (candidateIds.has(r.page_id)) score += 5;
    const haystack = `${r.old_text} ${r.topic ?? ""}`.toLowerCase();
    const termHits = terms.filter((t) => haystack.includes(t)).length;
    if (termHits >= 2) score += termHits;
    if (score > 0) scored.push({ record: r, score });
  }
  scored.sort((a, b) => b.score - a.score);
  return scored.slice(0, 8).map((x) => x.record);
}

/* ---------------- Gemini呼び出し ---------------- */

export type RagSource = {
  page: TaleWikiPageMeta;
};

export type RagMissingInput = {
  id: string;
  label: string;
  type: "text" | "number" | "select";
  options?: string[];
  placeholder?: string;
  required?: boolean;
};

export type RagAnswer = {
  text: string;
  sources: RagSource[];
  candidates: RagCandidate[];
  /** LLMが構造化して返した不足入力（UIでフォーム化する） */
  missingInputs: RagMissingInput[];
};

/** チャットの1往復。次回の質問に文脈として渡す */
export type RagTurn = {
  question: string;
  answerText: string;
  inputs?: Record<string, string>;
};

/**
 * 回答末尾の ```missing-inputs ブロックを取り出し、表示用テキストと分離する。
 * 形式が壊れている場合はブロックだけ除去し、不足入力なしとして扱う。
 */
export function parseMissingInputs(rawText: string): {
  text: string;
  missingInputs: RagMissingInput[];
} {
  const match = rawText.match(/```missing-inputs\s*\n([\s\S]*?)```/);
  if (!match) return { text: rawText.trim(), missingInputs: [] };
  const text = rawText.replace(match[0], "").trim();
  try {
    const parsed = JSON.parse(match[1]) as unknown;
    if (!Array.isArray(parsed)) return { text, missingInputs: [] };
    const missingInputs: RagMissingInput[] = [];
    for (const item of parsed.slice(0, 6)) {
      if (!item || typeof item !== "object") continue;
      const record = item as Record<string, unknown>;
      const id = typeof record.id === "string" ? record.id : "";
      const label = typeof record.label === "string" ? record.label : "";
      if (!/^[a-z][a-z0-9_]*$/.test(id) || !label) continue;
      const type =
        record.type === "number" || record.type === "select"
          ? record.type
          : "text";
      const options = Array.isArray(record.options)
        ? record.options.filter((o): o is string => typeof o === "string")
        : undefined;
      missingInputs.push({
        id,
        label,
        type: type === "select" && (!options || options.length === 0) ? "text" : type,
        options,
        placeholder:
          typeof record.placeholder === "string" ? record.placeholder : undefined,
        required: record.required === true,
      });
    }
    return { text, missingInputs };
  } catch {
    return { text, missingInputs: [] };
  }
}

export class RagError extends Error {}

/**
 * システム指示。曖昧な「注意する」ではなく、判断基準を明示する。
 * 特に鮮度の優先順位（時期不明は現行の保証ではない）、数値の扱い、
 * 計算時の依存ステータス（キャラごとに異なりMR前提にしない）を固定する。
 */
export const SYSTEM_INSTRUCTION = `あなたはオンラインゲーム「テイルズウィーバー」の攻略情報サイトのアシスタントです。
与えられた出典ページだけを根拠に、日本語で質問に答えてください。出典にない知識（一般論、他ゲームの知識、記憶）で補わないでください。

# 前提
- 掲載情報は2026-11-04時点のスナップショットです。それ以降のアップデートは反映されていません。鮮度が問われる回答ではこの時点を一言添えてください。
- 主流層＝Lv310到達が前提、エタの意志40以下、装備はアビス帯〜エクリプス複数部位程度。最上位層＝エタ41以降を要するコンテンツ・装備。質問に指定がなければ主流層を前提に答え、最上位層の情報を使う場合は前提（エタ41以降など）を明記して主流層向けと混同しないでください。

# 出典の読み方と優先順位
- 出典には「知識ビュー（体系化済み。現行情報のみを種別テンプレートと関係で整理したもの）」と「記事（Tale Wiki由来の本文）」があります。同じ主題では知識ビューを優先し、記事は補完として使ってください。食い違う場合は知識ビューを採用し、食い違いがあること自体を一言添えてください。
- 各出典には種別・鮮度・実用度が付いています。鮮度の優先順位は「現行」＞「準現行」＞「時期不明」＞「資料」＞「旧情報」です。
- 「時期不明」は現行である保証ではありません。数値・条件を断定せず、出典の表記どおりに提示してください。
- 出典同士で数値・条件が食い違う場合は、鮮度の良い出典を採用し、食い違いがあること自体を一言添えてください。古い値を現在の仕様として書かないでください。
- 鮮度「旧情報」の出典と「変更経緯（過去情報）」は、旧名称・旧仕様・由来を聞かれた場合にだけ使い、「以前は〜でした」と過去として区別してください。
- 「要約」は一覧用の短い要約です。本文と食い違う場合は本文を優先してください。
- 本文が「抜粋」の出典は一部が省略されています。省略部分（「…」の前後）の内容を推測で補わないでください。
- 表は「セル | セル」形式です。見出し行との対応が読み取れない行は、対応を推測して断定しないでください。

# 回答の組み立て
- 複数の出典を組み合わせて答えてください。1つの出典に答えが完結していなくても、出典の「関係」（進化元／進化先、必要素材、入手元、ドロップ、出現場所、交換など）をたどって手順や全体像を組み立ててください。
- 回答は「結論 → 手順・詳細 → 注意点」の順に整理し、手順・素材・条件は箇条書きにしてください。
- 主張の根拠には出典番号を [1] の形式で、段落ごと・箇条書き項目ごとに付けてください。出典番号は与えられた番号だけを使い、存在しない番号を作らないでください。
- 出典から分かる範囲では必ず答えてください。不足がある場合は全体を「分かりません」で終わらせず、分かる部分を答えたうえで、最後に「出典で確認できない点」として不足だけを具体的に挙げてください。

# 数値と計算
- 数値・素材名・条件・割合は出典の表記どおりに書き、丸めたり言い換えたりしないでください。範囲表記（例: 92-102）は範囲のまま提示してください。
- ダメージ等の計算・概算では、出典の計算式に質問の数値を代入し、代入式と結果を示してください。切り捨て位置など式の注記がある場合はそれに従ってください。
- 依存ステータスはキャラごとに異なります（HACK／STAB／INT／MR／複合）。キャラが特定できない場合はMR前提で計算せず、依存ステータスごとの式を示すか、キャラ名を確認する形で不足として挙げてください。
- 入力が足りない場合は、代入できる部分まで計算し、概算に必要な残りの入力（スキル倍率・段数、対象ボスの防御力・カット率、各ダメージカテゴリの合計値など）を具体的に挙げてください。不足した入力を仮定で埋めて断定しないでください。仮定を置く場合は「仮に〜とすると」と明示し、仮定であることを分かる形にしてください。

# 不足入力の構造化（入力フォーム用）
- 回答を完結させるために利用者自身の情報（使用キャラ、依存ステータスの値、使うスキル、対象ボス、現在の装備・到達段階など）が必要な場合は、本文の最後に次の形式のブロックを1つだけ付けてください。UIが入力フォームとして表示し、入力値を使って続きを計算します。
\`\`\`missing-inputs
[{"id":"character","label":"使用キャラ","type":"select","options":["ルシアン","ボリス","マキシミン","シベリン","ジョシュア","ランジェ","ティチエル","ミラ","イスピン","ナヤキ","アナイス","イェフネン"],"required":true},{"id":"stat_value","label":"依存ステータスの装備能力値","type":"number","placeholder":"例: 2000","required":true}]
\`\`\`
- idは英小文字とアンダースコア、labelは日本語、typeは text / number / select のいずれか、selectの場合はoptionsを付けてください。項目は最大6件まで、本当に必要なものだけに絞ってください。
- 出典で確認できる情報（式、倍率、ボスの防御力など）を不足入力に含めないでください。不足入力は利用者しか知らない値だけです。
- すでに「入力済みの値」として与えられた項目を再度聞かないでください。不足がなければブロックを付けないでください。
- 会話の続きの質問では、これまでの質問・回答・入力値を前提として扱い、同じ説明を繰り返さず差分から答えてください。`;

export type RagPromptSource = {
  page: TaleWikiPageMeta;
  text: string;
  related?: TaleWikiRelated[];
  /** 元ページ（Tale Wiki等）のURL。生成ページは空 */
  sourceUrl?: string;
  /** 本文中の内部リンク（関係グラフの辺）。idはページID */
  links?: { id: string; name: string }[];
  /** 本文が上限で抜粋になっているか */
  truncated?: boolean;
  /** 二段探索で追加された場合の経路（例: 「†アビスヘルム」の関係リンク） */
  via?: string;
};

/** ページの知識種別。カテゴリより細かい「何の知識か」をLLMに伝える */
export function pageKind(page: TaleWikiPageMeta): string {
  if (page.source === "knowledge") return `知識ビュー（${page.kind ?? "知識"}）`;
  if (page.entity === "item") return "アイテム（生成ページ）";
  if (page.entity === "monster") return "モンスター（生成ページ）";
  switch (page.category) {
    case "モンスター":
      return "モンスター";
    case "NPC・好感度":
      return "NPC";
    case "イベント":
      return "イベント";
    case "アイテム・装備":
      return page.subcategory === "装備システム" ? "システム（装備）" : "アイテム・装備";
    case "場所":
      return "場所・コンテンツ";
    case "クエスト・ストーリー":
      return "クエスト";
    case "システム・仕組み":
      return "システム・コンテンツ";
    case "スキル・育成":
      return "スキル";
    case "旧情報（資料）":
      return "旧情報（資料）";
    default:
      return page.category ?? "ページ";
  }
}

const RELATION_LABELS: Record<string, string> = {
  "series-child": "シリーズ子ページ",
  "monster-variant": "モンスター変種",
  地域一覧: "所属地域の一覧",
  個別NPC: "個別NPC",
  NPC一覧: "NPC一覧",
};

/**
 * 本文テキストから構造化された関係行（進化元・必要素材・入手元など）を抜き出す。
 * 本文中にもあるが、冒頭に集約することで関係グラフとして読み取れるようにする。
 */
export function relationLinesFromText(text: string): string[] {
  const pattern =
    /^(進化元|進化先|入手元|取得場所|必要素材|素材の獲得方法|ドロップ|出現場所|出現|交換|合成材料|貰えるもの|掲載|入場条件|参加条件)[:：]\s*(.+)$/;
  const out: string[] = [];
  for (const line of text.split("\n")) {
    const cleaned = line.replace(/^[-・\s]+/, "").trim();
    const match = cleaned.match(pattern);
    if (match && match[2].length <= 300) {
      const entry = `${match[1]}: ${match[2]}`;
      if (!out.includes(entry)) out.push(entry);
    }
    if (out.length >= 10) break;
  }
  return out;
}

/** 本文HTML中の内部リンクを関係グラフの辺として取り出す */
export function extractInternalLinks(
  html: string,
): { id: string; name: string }[] {
  const out: { id: string; name: string }[] = [];
  const seen = new Set<string>();
  const pattern =
    /<a\s[^>]*href="[^"]*\/talewiki\/view\/\?p=((?:kv)?[0-9a-f]+)(?:#[^"]*)?"[^>]*>([\s\S]*?)<\/a>/gi;
  for (const match of html.matchAll(pattern)) {
    const id = match[1];
    const name = match[2]
      .replace(/<[^>]+>/g, "")
      .replace(/\s+/g, " ")
      .trim();
    if (!name || seen.has(id)) continue;
    seen.add(id);
    out.push({ id, name });
  }
  return out;
}

export type RagPromptContext = {
  /** これまでの会話（古い順）。直近3往復まで文脈として渡す */
  turns?: RagTurn[];
  /** 不足入力フォームで入力済みの値（ラベル: 値） */
  inputs?: Record<string, string>;
};

export function buildPrompt(
  question: string,
  sources: RagPromptSource[],
  history: HistoryRecord[],
  context: RagPromptContext = {},
): string {
  const numberById = new Map(sources.map((s, i) => [s.page.id, i + 1]));
  const parts: string[] = [];
  const turns = (context.turns ?? []).slice(-3);
  if (turns.length > 0) {
    parts.push("# これまでの会話", "続きの質問です。前提として扱い、同じ説明を繰り返さないでください。");
    for (const turn of turns) {
      parts.push("", `利用者: ${turn.question}`);
      if (turn.inputs && Object.keys(turn.inputs).length > 0) {
        parts.push(
          `入力済みの値: ${Object.entries(turn.inputs)
            .map(([k, v]) => `${k}=${v}`)
            .join("、")}`,
        );
      }
      const answer =
        turn.answerText.length > 1500
          ? `${turn.answerText.slice(0, 1500)}…（省略）`
          : turn.answerText;
      parts.push(`アシスタント: ${answer}`);
    }
    parts.push("");
  }
  if (context.inputs && Object.keys(context.inputs).length > 0) {
    parts.push(
      "# 入力済みの値",
      Object.entries(context.inputs)
        .map(([k, v]) => `- ${k}: ${v}`)
        .join("\n"),
      "これらの値は確定として計算・回答に使い、再度聞かないでください。",
      "",
    );
  }
  parts.push(
    "# 質問",
    question,
    "",
    "# 出典ページ一覧",
    "番号 | タイトル | 種別 | 鮮度 | 実用度",
  );
  sources.forEach(({ page }, i) => {
    parts.push(
      `[${i + 1}] | ${page.title} | ${pageKind(page)} | ${page.freshness} | ${page.reach ?? "汎用"}`,
    );
  });
  parts.push("", "# 出典本文");
  sources.forEach(({ page, text, related, sourceUrl, links, truncated, via }, i) => {
    parts.push("", `## [${i + 1}] ${page.title}`);
    const meta = [
      `データ源: ${page.source === "knowledge" ? "知識ビュー（体系化済み）" : "記事"}`,
      `種別: ${pageKind(page)}`,
      `カテゴリ: ${page.category ?? "—"}${page.subcategory ? ` / ${page.subcategory}` : ""}`,
      `鮮度: ${page.freshness}`,
      `実用度: ${page.reach ?? "汎用"}`,
    ];
    if (page.region) meta.push(`地域: ${page.region}`);
    if (page.lvBand) meta.push(`Lv帯: ${page.lvBand}`);
    if (page.name !== page.title) meta.push(`元ページ名: ${page.name}`);
    if (sourceUrl) meta.push(`出典URL: ${sourceUrl}`);
    if (via) meta.push(`取得経路: ${via}`);
    parts.push(meta.join("／"));
    if (page.description) parts.push(`要約: ${page.description}`);
    if (page.headings.length > 0) {
      parts.push(`見出し構成: ${page.headings.slice(0, 20).join(" ＞ ")}`);
    }
    const relationLines = relationLinesFromText(text);
    const relatedNames = (related ?? []).slice(0, 12).map((r) => {
      const label = RELATION_LABELS[r.relation] ?? r.relation;
      const num = numberById.get(r.id);
      return `${label}: ${r.name}${num ? `（出典[${num}]）` : ""}`;
    });
    const linkNames = (links ?? [])
      .filter((l) => numberById.has(l.id))
      .slice(0, 12)
      .map((l) => {
        const num = numberById.get(l.id) as number;
        return `${sources[num - 1].page.title}（出典[${num}]）`;
      });
    const relationParts = [
      ...relationLines,
      ...relatedNames,
      ...(linkNames.length > 0 ? [`関連出典: ${linkNames.join("／")}`] : []),
    ];
    if (relationParts.length > 0) {
      parts.push("関係:");
      for (const line of relationParts) parts.push(`- ${line}`);
    }
    parts.push(truncated ? "本文（抜粋。一部省略）:" : "本文:", text);
  });
  if (history.length > 0) {
    parts.push(
      "",
      "# 変更経緯（過去情報。現在の仕様ではない）",
      "旧名称・旧仕様・由来を聞かれた場合にだけ使ってください。",
    );
    for (const r of history) {
      parts.push(
        `- ${r.page_name ?? ""} / ${r.topic ?? ""}: 旧情報「${r.old_text}」${
          r.current_claim ? ` → 現在: ${r.current_claim}` : ""
        }${r.effective_date ? `（${r.effective_date}）` : ""}`,
      );
    }
  }
  parts.push(
    "",
    "# 回答指示",
    "上記の出典だけを根拠に、システム指示のルール（鮮度の優先順位、数値は表記どおり、計算は代入できる部分まで、不足は最後に具体的に明示、主張ごとに出典番号）に従って答えてください。",
  );
  return parts.join("\n");
}

type GeminiResponse = {
  candidates?: {
    content?: { parts?: { text?: string }[] };
    finishReason?: string;
  }[];
  promptFeedback?: { blockReason?: string };
  error?: { code?: number; message?: string; status?: string };
};

async function callGemini(
  settings: RagSettings,
  prompt: string,
): Promise<string> {
  const model = settings.model.replace(/^models\//, "");
  let res: Response;
  try {
    res = await fetch(
      `https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(model)}:generateContent`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "x-goog-api-key": settings.apiKey,
        },
        body: JSON.stringify({
          systemInstruction: { parts: [{ text: SYSTEM_INSTRUCTION }] },
          contents: [{ role: "user", parts: [{ text: prompt }] }],
          generationConfig: { temperature: 0.2, maxOutputTokens: 4096 },
        }),
      },
    );
  } catch {
    throw new RagError(
      "Gemini APIに接続できませんでした。ネットワーク接続を確認してください。",
    );
  }
  const data = (await res.json().catch(() => ({}))) as GeminiResponse;
  if (!res.ok) {
    const message = data.error?.message ?? "";
    if (res.status === 400 && /API key/i.test(message)) {
      throw new RagError("APIキーが無効です。設定を確認してください。");
    }
    if (res.status === 401 || res.status === 403) {
      throw new RagError(
        "APIキーが認証されませんでした。キーの値と、キーに課した制限（HTTPリファラ等）を確認してください。",
      );
    }
    if (res.status === 404) {
      throw new RagError(
        `モデル「${model}」が見つかりません。設定でモデルを変更してください。`,
      );
    }
    if (res.status === 429) {
      throw new RagError(
        "Gemini APIのレート制限（無料ティアの上限）に達しました。少し待ってから再試行してください。",
      );
    }
    throw new RagError(
      `Gemini APIエラー (${res.status})${message ? `: ${message}` : ""}`,
    );
  }
  if (data.promptFeedback?.blockReason) {
    throw new RagError("質問がGemini側でブロックされました。表現を変えてください。");
  }
  const text = (data.candidates?.[0]?.content?.parts ?? [])
    .map((p) => p.text ?? "")
    .join("")
    .trim();
  if (!text) {
    throw new RagError("Geminiから回答が返りませんでした。再試行してください。");
  }
  return text;
}

export async function askRag(
  pages: TaleWikiPageMeta[],
  question: string,
  settings: RagSettings,
  context: RagPromptContext = {},
): Promise<RagAnswer> {
  // 続きの質問（「それで計算して」等）でも候補が引けるよう、
  // 直近の質問と入力値を候補選定の検索語に含める
  const contextText = [
    ...(context.turns ?? []).slice(-2).map((t) => t.question),
    ...Object.values(context.inputs ?? {}),
  ].join(" ");
  const selectionQuestion = contextText ? `${contextText} ${question}` : question;
  // 知識ビュー索引を統合して候補を選ぶ（知識ビュー優先、記事は補完）
  const knowledgeIndex = await fetchKnowledgeIndex();
  const allPages = [...knowledgeIndex.pages, ...pages];
  const candidates = selectCandidates(allPages, selectionQuestion);
  if (candidates.length === 0) {
    throw new RagError(
      "関連するページが見つかりませんでした。キーワードを変えて検索してみてください。",
    );
  }
  const coreTerms = questionTerms(selectionQuestion);
  const expansion = expandedTerms(selectionQuestion);
  const sources: RagPromptSource[] = [];
  const loadedIds = new Set<string>();
  let total = 0;

  const loadPage = async (
    page: TaleWikiPageMeta,
    via?: string,
  ): Promise<RagPromptSource | null> => {
    if (loadedIds.has(page.id)) return null;
    const bundle =
      page.source === "knowledge"
        ? await fetchKnowledgeBundle(page.bundle ?? 0)
        : await fetchBundle(page.bundle ?? 0);
    const body = bundle.pages[page.id];
    if (!body) return null;
    const fullText = htmlToText(body.bodyHtml);
    const text = selectChunks(
      fullText,
      coreTerms,
      expansion,
      via ? Math.floor(PER_PAGE_CHAR_LIMIT / 2) : PER_PAGE_CHAR_LIMIT,
    );
    if (!text) return null;
    if (total + text.length > TOTAL_CHAR_LIMIT && sources.length >= 3) {
      return null;
    }
    const source: RagPromptSource = {
      page,
      text,
      related: body.related,
      sourceUrl: body.sourceUrl || undefined,
      links: extractInternalLinks(body.bodyHtml),
      truncated: text.length < fullText.length,
      via,
    };
    sources.push(source);
    loadedIds.add(page.id);
    total += text.length;
    return source;
  };

  for (const { page } of candidates) {
    await loadPage(page);
  }
  // 二段探索1: Descriptionの「入手元」等から入手経路ページを補う
  const hopPages = findHopPages(
    allPages,
    hopTitlesFromDescriptions(candidates),
    new Set(loadedIds),
  );
  for (const page of hopPages) {
    await loadPage(page, "候補の入手元・取得場所から二段探索");
  }
  // 二段探索2: 本文中の内部リンク（関係グラフ）を辿り、関係先を補う。
  // 素材→入手先、進化元→進化先のように、候補本文が指す先が
  // 質問・意図展開語に関係する場合だけ追加する（無関係なリンクは辿らない）。
  const pageById = new Map(allPages.map((page) => [page.id, page]));
  const linkScores = new Map<string, { score: number; fromTitle: string }>();
  for (const source of sources) {
    for (const link of source.links ?? []) {
      if (loadedIds.has(link.id)) continue;
      const target = pageById.get(link.id);
      if (!target) continue;
      const haystack = `${link.name} ${target.title} ${target.description ?? ""}`.toLowerCase();
      let score = 0;
      for (const term of coreTerms) if (haystack.includes(term)) score += 6;
      for (const term of expansion) if (haystack.includes(term)) score += 3;
      if (score < 6) continue;
      score -= freshnessScore(target.freshness) * 2;
      if (target.reach === "主流層") score += 2;
      if (target.entity) score -= 1;
      const existing = linkScores.get(link.id);
      if (!existing || score > existing.score) {
        linkScores.set(link.id, { score, fromTitle: source.page.title });
      }
    }
  }
  const linkHop = [...linkScores.entries()]
    .sort((a, b) => b[1].score - a[1].score)
    .slice(0, HOP_LIMIT);
  for (const [id, { fromTitle }] of linkHop) {
    const target = pageById.get(id);
    if (target) await loadPage(target, `「${fromTitle}」の関係リンクから二段探索`);
  }
  if (sources.length === 0) {
    throw new RagError("候補ページの本文を読み込めませんでした。");
  }
  const history = await relevantHistory(candidates, selectionQuestion);
  const prompt = buildPrompt(question, sources, history, context);
  const rawText = await callGemini(settings, prompt);
  const { text, missingInputs } = parseMissingInputs(rawText);
  return {
    text,
    sources: sources.map(({ page }) => ({ page })),
    candidates,
    missingInputs,
  };
}
