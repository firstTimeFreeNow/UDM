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

import {
  fetchBundle,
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
    if (score <= 0) continue;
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
  for (const candidate of scored) {
    if (picked.length >= limit) break;
    const title = candidate.page.title;
    if ((titleCount.get(title) ?? 0) >= 2) continue;
    if (candidate.page.entity && entityCount >= Math.ceil(limit / 2)) continue;
    titleCount.set(title, (titleCount.get(title) ?? 0) + 1);
    if (candidate.page.entity) entityCount++;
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
    // 鮮度の良いものを優先
    pool.sort(
      (a, b) => freshnessScore(a.freshness) - freshnessScore(b.freshness),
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
  const picked: HistoryRecord[] = [];
  for (const r of records) {
    const aliasHit = r.aliases.some((a) => question.includes(a));
    const termHit =
      terms.length > 0 &&
      terms.some(
        (t) =>
          r.old_text.toLowerCase().includes(t) ||
          (r.topic ?? "").toLowerCase().includes(t),
      );
    if (candidateIds.has(r.page_id) || aliasHit || termHit) picked.push(r);
    if (picked.length >= 12) break;
  }
  return picked;
}

/* ---------------- Gemini呼び出し ---------------- */

export type RagSource = {
  page: TaleWikiPageMeta;
};

export type RagAnswer = {
  text: string;
  sources: RagSource[];
  candidates: RagCandidate[];
};

export class RagError extends Error {}

const SYSTEM_INSTRUCTION = `あなたはオンラインゲーム「テイルズウィーバー」の攻略情報サイトのアシスタントです。
与えられた出典ページの内容を根拠に、日本語で質問に答えてください。

ルール:
- 複数の出典を組み合わせて答える。1つの出典に答えが完結していなくても、出典同士の関係（入手元、素材、進化先、出現場所など）をたどって手順や全体像を組み立てる。
- 出典から分かる範囲では必ず答える。分からない部分がある場合は、全体を「分かりません」で終わらせず、分かる部分を答えたうえで、不足している点だけを最後に明示する。
- 出典にない情報は推測で補わない。数値・素材名・条件は出典の表記どおりに書く。
- 主張の根拠には出典番号を [1] の形式で付ける。出典番号は与えられた番号だけを使う。
- 回答は「結論 → 手順・詳細 → 注意点」の順に整理する。手順や素材は箇条書きにする。
- 情報の鮮度に注意する。鮮度が「旧情報」の出典は現在の仕様として書かず、「以前は〜でした」のように過去として区別する。「現行」「準現行」「時期不明」を優先する。
- 掲載情報は2026-11-04時点のスナップショットであることを、必要に応じて一言添える。
- 実用度が「最上位層」の情報は、前提（エタ41以降など）を明記し、主流層向けの情報と混同しない。主流層＝Lv310前提、エタ40以下、アビス装備〜エクリプス複数部位程度の到達範囲。
- 「変更経緯（過去情報）」は旧名称・旧仕様・由来の質問にだけ使い、現在の情報として書かない。`;

export type RagPromptSource = {
  page: TaleWikiPageMeta;
  text: string;
  related?: TaleWikiRelated[];
};

export function buildPrompt(
  question: string,
  sources: RagPromptSource[],
  history: HistoryRecord[],
): string {
  const parts: string[] = [`質問: ${question}`, "", "出典ページ:"];
  sources.forEach(({ page, text, related }, i) => {
    parts.push(
      "",
      `[${i + 1}] ${page.title}（カテゴリ: ${page.category ?? "—"}${
        page.subcategory ? ` / ${page.subcategory}` : ""
      }、鮮度: ${page.freshness}、実用度: ${page.reach ?? "汎用"}${
        page.region ? `、地域: ${page.region}` : ""
      }）`,
    );
    if (page.description) parts.push(`要約: ${page.description}`);
    if (related && related.length > 0) {
      const names = related
        .slice(0, 12)
        .map((r) => `${r.relation}: ${r.name}`)
        .join("／");
      parts.push(`関連: ${names}`);
    }
    parts.push(text);
  });
  if (history.length > 0) {
    parts.push("", "変更経緯（過去情報。現在の仕様ではない）:");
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
    "上記の出典を組み合わせて質問に答えてください。分かる範囲で答え、不足する点だけを最後に明示してください。",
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
): Promise<RagAnswer> {
  const candidates = selectCandidates(pages, question);
  if (candidates.length === 0) {
    throw new RagError(
      "関連するページが見つかりませんでした。キーワードを変えて検索してみてください。",
    );
  }
  const coreTerms = questionTerms(question);
  const expansion = expandedTerms(question);
  const sources: RagPromptSource[] = [];
  const loadedIds = new Set<string>();
  let total = 0;

  const loadPage = async (page: TaleWikiPageMeta): Promise<boolean> => {
    if (loadedIds.has(page.id)) return false;
    const bundle = await fetchBundle(page.bundle ?? 0);
    const body = bundle.pages[page.id];
    if (!body) return false;
    const text = selectChunks(
      htmlToText(body.bodyHtml),
      coreTerms,
      expansion,
      PER_PAGE_CHAR_LIMIT,
    );
    if (!text) return false;
    if (total + text.length > TOTAL_CHAR_LIMIT && sources.length >= 3) {
      return false;
    }
    sources.push({ page, text, related: body.related });
    loadedIds.add(page.id);
    total += text.length;
    return true;
  };

  for (const { page } of candidates) {
    await loadPage(page);
  }
  // 二段探索: 入手元などの経路ページを追加で読み込む
  const hopPages = findHopPages(
    pages,
    hopTitlesFromDescriptions(candidates),
    new Set(loadedIds),
  );
  for (const page of hopPages) {
    await loadPage(page);
  }
  if (sources.length === 0) {
    throw new RagError("候補ページの本文を読み込めませんでした。");
  }
  const history = await relevantHistory(candidates, question);
  const prompt = buildPrompt(question, sources, history);
  const text = await callGemini(settings, prompt);
  return {
    text,
    sources: sources.map(({ page }) => ({ page })),
    candidates,
  };
}
