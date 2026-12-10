// TaleWiki 本番データ（apps/web/public/talewiki-data/）の型と共通ロジック。
// データ生成は別工程が担当し、実行時は静的 JSON を fetch して読み込む。

export type TaleWikiPageMeta = {
  id: string;
  name: string;
  title: string;
  category: string | null;
  subcategory: string | null;
  region: string | null;
  lvBand: string | null;
  freshness: string;
  reach: string | null;
  headings: string[];
  excerpt: string;
  shard: number;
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

export const INDEX_URL = "/UDM/talewiki-data/index.json";

export function shardUrl(shard: number): string {
  return `/UDM/talewiki-data/shards/shard-${String(shard).padStart(3, "0")}.json`;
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

/** 結果一覧の並び順：鮮度スコア昇順、同スコア内は名前順 */
export function comparePages(a: TaleWikiPageMeta, b: TaleWikiPageMeta): number {
  const diff = freshnessScore(a.freshness) - freshnessScore(b.freshness);
  if (diff !== 0) return diff;
  return a.name.localeCompare(b.name, "ja");
}

export async function fetchIndex(): Promise<TaleWikiIndex> {
  const res = await fetch(INDEX_URL);
  if (!res.ok) throw new Error(`index.json の読み込みに失敗しました (${res.status})`);
  return (await res.json()) as TaleWikiIndex;
}

export async function fetchShard(shard: number): Promise<TaleWikiShard> {
  const res = await fetch(shardUrl(shard));
  if (!res.ok) throw new Error(`shard-${shard} の読み込みに失敗しました (${res.status})`);
  return (await res.json()) as TaleWikiShard;
}
