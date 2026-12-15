// TaleWiki RAG検索（Gemini BYOK）。
// 軽量インデックスで候補を絞り、候補ページの本文だけを読み込んで
// 利用者自身のAPIキーでGeminiに質問する。キーはlocalStorageのみに保存し、
// コード・データ・リポジトリには含めない。埋め込みベクトルは使わない。

import {
  fetchBundle,
  freshnessScore,
  type TaleWikiPageMeta,
} from "./types";

export const RAG_KEY_STORAGE = "talewiki-gemini-api-key";
export const RAG_MODEL_STORAGE = "talewiki-gemini-model";
export const DEFAULT_MODEL = "gemini-3.5-flash-lite";
export const MODEL_OPTIONS = [
  { value: "gemini-3.5-flash-lite", label: "gemini-3.5-flash-lite（推奨・無料ティア）"},
  { value: "gemini-3.8-flash", label: "gemini-3.8-flash（高性能・無料枠は少なめ）"},
] as const;

const HISTORY_URL = "/UDM/talewiki-data/history.txt";
const CANDIDATE_LIMIT = 8;
const PER_PAGE_CHAR_LIMIT = 6000;
const TOTAL_CHAR_LIMIT = 42000;

export type RagSettings = { apiKey: string; model: string};

export function loadSettings(): RagSettings {
  if (typeof window === "undefined") return { apiKey: "", model: DEFAULT_MODEL};
  const storedModel = window.localStorage.getItem(RAG_MODEL_STORAGE);
  // 提供終了した旧モデル（gemini-2.5-* 等）が保存されていたら新デフォルトへ移行する
  const model = MODEL_OPTIONS.some((option) => option.value === storedModel)
    ? (storedModel as string)
    : DEFAULT_MODEL;
  if (storedModel && storedModel !== model) {
    window.localStorage.setItem(RAG_MODEL_STORAGE, model);
  }
  return {
    apiKey: window.localStorage.getItem(RAG_KEY_STORAGE)?? "",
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

/* ---------------- 候補絞り込み ---------------- */

/** 質問文から検索語を取り出す（空白区切り＋文字種の連なり） */
function questionTerms(question: string): string[] {
  const terms = new Set<string>();
  for (const part of question.toLowerCase().split(/[\s　、。？?！!・,./／()（）「」『』]+/)) {
    if (part.length >= 2) terms.add(part);
  }
  const runs = question.match(/[ァ-ヶー]{2,}|[一-龠々]{2,}|[a-zA-Z0-9]{2,}/g)?? [];
  for (const run of runs) terms.add(run.toLowerCase());
  // 助詞・疑問表現など、絞り込みに効かない語を落とす
  const stop = new Set([
      "について", "ください", "ですか", "ますか", "したい", "できる",
      "どこ", "なに", "何が", "何を", "どう", "教えて", "知りたい",
      "おすすめ", "方法", "やり方", "入手", "場所", "条件", "効果",
    ]);
  // 1〜2桁の数字は日付等に誤ヒットするため除く（Lv310等の3桁以上は残す）
  return [...terms].filter((t) => !stop.has(t) && !/^\d{1,2}$/.test(t));
}

function bigrams(text: string): Set<string> {
  const s = text.toLowerCase().replace(/[\s　]+/g, "");
  const out = new Set<string>();
  for (let i = 0; i + 1 < s.length; i++) out.add(s.slice(i, i + 2));
  return out;
}

export type RagCandidate = { page: TaleWikiPageMeta; score: number};

export function selectCandidates(
  pages: TaleWikiPageMeta[],
  question: string,
  limit = CANDIDATE_LIMIT,
): RagCandidate[] {
  const terms = questionTerms(question);
  const qBigrams = bigrams(question);
  const wantsTopTier = /エタ\s*(41|61|81)|最上位|テネブリス|セイクリッド/.test(question);

  const scored: RagCandidate[] = [];
  for (const page of pages) {
    const title = page.title.toLowerCase();
    const name = page.name.toLowerCase();
    const description = (page.description?? "").toLowerCase();
    const headings = page.headings.join("\n").toLowerCase();
    const excerpt = page.excerpt.toLowerCase();
    let score = 0;
    for (const term of terms) {
      if (title === term) score += 40;
      else if (title.includes(term)) score += 18;
      if (name.includes(term)) score += 8;
      if (headings.includes(term)) score += 6;
      if (description.includes(term)) score += 5;
      if (excerpt.includes(term)) score += 2;
    }
    if (score === 0 && qBigrams.size > 0) {
      // 語が取れない質問はタイトル・Descriptionとの2-gram重なりで拾う
      const target = bigrams(`${page.title}${page.description?? ""}`);
      let overlap = 0;
      for (const bg of qBigrams) if (target.has(bg)) overlap++;
      score = overlap * 0.5;
    }
    if (score <= 0) continue;
    // 鮮度・実用度で順位を調整（旧情報は下げ、主流層を優先）
    score -= freshnessScore(page.freshness) * 2.5;
    if (page.reach === "主流層") score += 3;
    if (page.reach === "最上位層" &&!wantsTopTier) score -= 3;
    if (page.entity) score -= 1;
    scored.push({ page, score});
  }
  return scored.sort((a, b) => b.score - a.score).slice(0, limit);
}

/* ---------------- 本文テキスト化 ---------------- */

export function htmlToText(html: string): string {
  const doc = new DOMParser().parseFromString(html, "text/html");
  doc.querySelectorAll("script, style, img").forEach((el) => el.remove());
  doc.querySelectorAll("br").forEach((el) => el.replaceWith("\n"));
  doc
  .querySelectorAll("p, div, li, tr, h1, h2, h3, h4, h5, h6, section, article")
  .forEach((el) => el.append("\n"));
  doc.querySelectorAll("td, th").forEach((el) => el.append(" | "));
  const text = doc.body.textContent?? "";
  return text
  .replace(/[ \t　]+/g, " ")
  .replace(/\n{3,}/g, "\n\n")
  .trim();
}

/** 長い本文は質問語の周辺だけを切り取る（巨大ページのチャンク分割） */
function excerptAroundTerms(text: string, terms: string[], limit: number): string {
  if (text.length <= limit) return text;
  const lower = text.toLowerCase();
  const windows: { start: number; end: number}[] = [];
  for (const term of terms) {
    let idx = lower.indexOf(term);
    while (idx >= 0 && windows.length < 12) {
      windows.push({
          start: Math.max(0, idx - 500),
          end: Math.min(text.length, idx + 900),
        });
      idx = lower.indexOf(term, idx + term.length);
    }
  }
  if (windows.length === 0) return text.slice(0, limit);
  windows.sort((a, b) => a.start - b.start);
  const merged: { start: number; end: number}[] = [];
  for (const w of windows) {
    const last = merged[merged.length - 1];
    if (last && w.start <= last.end) last.end = Math.max(last.end, w.end);
    else merged.push({...w});
  }
  let out = "";
  for (const w of merged) {
    const chunk = text.slice(w.start, w.end);
    if (out.length + chunk.length > limit) {
      out += chunk.slice(0, Math.max(0, limit - out.length));
      break;
    }
    out += (out? "\n…\n": "") + chunk;
  }
  return out;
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
      (r.topic?? "").toLowerCase().includes(t),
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
与えられた出典ページの内容だけを根拠に、日本語で質問に答えてください。

ルール:
- 出典にない情報は推測で補わない。根拠が不足する場合は「このサイトの情報では分かりません」と明言する。
- 主張の根拠には出典番号を [1] の形式で付ける。出典番号は与えられた番号だけを使う。
- 情報の鮮度に注意する。鮮度が「旧情報」の出典は現在の仕様として書かず、「以前は〜でした」のように過去として区別する。「現行」「準現行」「時期不明」を優先する。
- 掲載情報は2026-11-04時点のスナップショットであることを、必要に応じて一言添える。
- 実用度が「最上位層」の情報は、前提（エタ41以降など）を明記し、主流層向けの情報と混同しない。主流層＝Lv310前提、エタ40以下、アビス装備〜エクリプス複数部位程度の到達範囲。
- 「変更経緯（過去情報）」は旧名称・旧仕様・由来の質問にだけ使い、現在の情報として書かない。
- 回答は簡潔に。箇条書きを使ってよい。`;

function buildPrompt(
  question: string,
  sources: { page: TaleWikiPageMeta; text: string}[],
  history: HistoryRecord[],
): string {
  const parts: string[] = [`質問: ${question}`, "", "出典ページ:"];
  sources.forEach(({ page, text}, i) => {
      parts.push(
        "",
        `[${i + 1}] ${page.title}（カテゴリ: ${page.category?? "—"}${
page.subcategory? ` / ${page.subcategory}`: ""
}、鮮度: ${page.freshness}、実用度: ${page.reach?? "汎用"}${
page.region? `、地域: ${page.region}`: ""
}）`,
        text,
      );
    });
  if (history.length > 0) {
    parts.push("", "変更経緯（過去情報。現在の仕様ではない）:");
    for (const r of history) {
      parts.push(
        `- ${r.page_name?? ""} / ${r.topic?? ""}: 旧情報「${r.old_text}」${
r.current_claim? ` → 現在: ${r.current_claim}`: ""
}${r.effective_date? `（${r.effective_date}）`: ""}`,
      );
    }
  }
  return parts.join("\n");
}

type GeminiResponse = {
  candidates?: {
    content?: { parts?: { text?: string}[]};
    finishReason?: string;
  }[];
  promptFeedback?: { blockReason?: string};
  error?: { code?: number; message?: string; status?: string};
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
            systemInstruction: { parts: [{ text: SYSTEM_INSTRUCTION}]},
            contents: [{ role: "user", parts: [{ text: prompt}]}],
            generationConfig: { temperature: 0.2, maxOutputTokens: 2048},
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
    const message = data.error?.message?? "";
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
      `Gemini APIエラー (${res.status})${message? `: ${message}`: ""}`,
    );
  }
  if (data.promptFeedback?.blockReason) {
    throw new RagError("質問がGemini側でブロックされました。表現を変えてください。");
  }
  const text = (data.candidates?.[0]?.content?.parts?? [])
  .map((p) => p.text?? "")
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
  const terms = questionTerms(question);
  const sources: { page: TaleWikiPageMeta; text: string}[] = [];
  let total = 0;
  for (const { page} of candidates) {
    const bundle = await fetchBundle(page.bundle?? 0);
    const body = bundle.pages[page.id];
    if (!body) continue;
    const text = excerptAroundTerms(
      htmlToText(body.bodyHtml),
      terms,
      PER_PAGE_CHAR_LIMIT,
    );
    if (!text) continue;
    if (total + text.length > TOTAL_CHAR_LIMIT && sources.length >= 3) break;
    sources.push({ page, text});
    total += text.length;
  }
  if (sources.length === 0) {
    throw new RagError("候補ページの本文を読み込めませんでした。");
  }
  const history = await relevantHistory(candidates, question);
  const prompt = buildPrompt(question, sources, history);
  const text = await callGemini(settings, prompt);
  return {
    text,
    sources: sources.map(({ page}) => ({ page})),
    candidates,
  };
}
