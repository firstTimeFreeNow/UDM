// TaleWiki 本番データ（apps/web/public/talewiki-data/）の型と共通ロジック。
// データ生成は別工程が担当し、実行時は静的 JSON を fetch して読み込む。

export type TaleWikiPageMeta = {
  id: string;
  /** 元ページ名（フルパス）。検索用に保持し、表示には使わない */
  name: string;
  /** Prefix除去済みの表示タイトル */
  title: string;
  /** 一覧カード用サマリ */
  description?: string;
  category: string | null;
  subcategory: string | null;
  region: string | null;
  lvBand: string | null;
  freshness: string;
  reach: string | null;
  headings: string[];
  excerpt: string;
  /** gzip+base64 バンドルファイルの番号 */
  bundle?: number;
  /** 生成ページの種別（"item" | "monster"）。通常ページは未設定 */
  entity?: string;
  /** データ源。"knowledge" は知識ビュー（体系化済み）、未設定は本番記事 */
  source?: "article" | "knowledge";
  /** 知識ビューの種別（キャラクター／コンテンツ／アイテム／レシピ等） */
  kind?: string;
  /** 知識ビューの出典URL（公式・Tale Wiki等） */
  sourceUrl?: string;
};

export type TaleWikiIndex = {
  snapshot: string;
  count: number;
  pages: TaleWikiPageMeta[];
};

export type TaleWikiRelated = {
  id: string;
  name: string;
  relation: string;
};

export type TaleWikiPageBody = {
  bodyHtml: string;
  sourceUrl: string;
  related: TaleWikiRelated[];
  sectionNote: string | null;
  mergeNote: string | null;
};

export type TaleWikiShard = {
  pages: Record<string, TaleWikiPageBody>;
};

/** トップに並べる9分類（表示順はこの順序で固定する） */
export const TALEWIKI_CATEGORIES = [
  "モンスター",
  "NPC・好感度",
  "イベント",
  "アイテム・装備",
  "場所",
  "クエスト・ストーリー",
  "システム・仕組み",
  "スキル・育成",
  "旧情報（資料）",
] as const;

export const INDEX_URL = "/UDM/talewiki-data/index.txt";
export const KNOWLEDGE_INDEX_URL = "/UDM/talewiki-data/knowledge-index.txt";

export function bundleUrl(bundle: number): string {
  return `/UDM/talewiki-data/bundles/bundle-${String(bundle).padStart(3, "0")}.txt`;
}

export function knowledgeBundleUrl(bundle: number): string {
  return `/UDM/talewiki-data/knowledge/bundle-${String(bundle).padStart(3, "0")}.txt`;
}

export function articleHref(id: string): string {
  return `/talewiki/view/?p=${encodeURIComponent(id)}`;
}

/**
 * 鮮度スコア（小さいほど上位）。
 * 現行と時期不明（中立）を最上位にし、準現行、資料系、旧情報の順に下げる。
 */
export function freshnessScore(freshness: string): number {
  switch (freshness) {
    case "現行":
      return 0;
    case "時期不明":
      return 0;
    case "準現行":
      return 1;
    case "資料（精度：高）":
      return 2;
    case "資料（精度：中）":
      return 3;
    case "資料（精度：低）":
      return 4;
    case "旧情報（資料）":
      return 5;
    case "旧情報":
      return 6;
    default:
      return 0;
  }
}

/** 結果一覧の並び順：鮮度スコア昇順、同スコア内は通常ページを生成ページより先に、名前順 */
export function comparePages(a: TaleWikiPageMeta, b: TaleWikiPageMeta): number {
  const diff = freshnessScore(a.freshness) - freshnessScore(b.freshness);
  if (diff !== 0) return diff;
  const entityDiff = (a.entity ? 1 : 0) - (b.entity ? 1 : 0);
  if (entityDiff !== 0) return entityDiff;
  return a.name.localeCompare(b.name, "ja");
}

/** gzip+base64 テキストを展開して JSON として読む */
async function fetchGzipJson<T>(url: string, label: string): Promise<T> {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${label} の読み込みに失敗しました (${res.status})`);
  const b64 = (await res.text()).trim();
  const binary = atob(b64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"));
  const text = await new Response(stream).text();
  return JSON.parse(text) as T;
}

let indexCache: Promise<TaleWikiIndex> | null = null;

export function fetchIndex(): Promise<TaleWikiIndex> {
  if (!indexCache) {
    indexCache = fetchGzipJson<TaleWikiIndex>(INDEX_URL, "index.txt");
  }
  return indexCache;
}

const bundleCache = new Map<number, Promise<TaleWikiShard>>();

/** バンドルは base64(gzip(JSON)) のテキスト */
export function fetchBundle(bundle: number): Promise<TaleWikiShard> {
  const cached = bundleCache.get(bundle);
  if (cached) return cached;
  const promise = fetchGzipJson<TaleWikiShard>(
    bundleUrl(bundle),
    `bundle-${bundle}`,
  );
  bundleCache.set(bundle, promise);
  return promise;
}

/** ページのメタ情報から本文データを取得する */
export async function fetchPageBody(meta: TaleWikiPageMeta): Promise<TaleWikiPageBody> {
  const data = await fetchBundle(meta.bundle ?? 0);
  const body = data.pages[meta.id];
  if (!body) throw new Error("本文データが見つかりませんでした");
  return body;
}

let knowledgeIndexCache: Promise<TaleWikiIndex> | null = null;

/** 知識ビュー索引（RAG用）。取得できない環境では空索引として扱う */
export function fetchKnowledgeIndex(): Promise<TaleWikiIndex> {
  if (!knowledgeIndexCache) {
    knowledgeIndexCache = fetchGzipJson<TaleWikiIndex>(
      KNOWLEDGE_INDEX_URL,
      "knowledge-index.txt",
    ).catch(() => ({ snapshot: "", count: 0, pages: [] }));
  }
  return knowledgeIndexCache;
}

const knowledgeBundleCache = new Map<number, Promise<TaleWikiShard>>();

export function fetchKnowledgeBundle(bundle: number): Promise<TaleWikiShard> {
  const cached = knowledgeBundleCache.get(bundle);
  if (cached) return cached;
  const promise = fetchGzipJson<TaleWikiShard>(
    knowledgeBundleUrl(bundle),
    `knowledge/bundle-${bundle}`,
  );
  knowledgeBundleCache.set(bundle, promise);
  return promise;
}
