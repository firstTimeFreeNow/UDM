// TaleWiki BFF（再設計）APIのローカル型。
// packages/contracts へ契約が入るまではここで持ち、表示用に正規化した形だけを画面へ渡す。
// サーバー応答の生フィールド名の揺れは client.ts の正規化で吸収する。

export type BffEntityRef = {
  id: string;
  type: string;
  slug: string;
  title: string;
  summary?: string;
  /** 鮮度コード（current 等）または日本語ラベルそのもの */
  freshness?: string;
  /** 実用度コード（mainstream 等）または日本語ラベルそのもの */
  reach?: string;
  categories: string[];
  /** アイコンの配布パス（talewiki-data相対）。無い実体はアイコンなし */
  image?: string;
};

export type BffSearchResult = BffEntityRef & {
  /** この実体に関連するシミュレータ案内（サーバーが返した場合のみ） */
  simulatorGuidance?: BffSimulatorGuidance[];
};

export type BffCategoryCount = {
  path: string;
  count: number;
};

export type BffSearchResponse = {
  datasetVersion?: string;
  query: string;
  results: BffSearchResult[];
  categories: BffCategoryCount[];
  /**
   * 検索語に関連するシミュレータ案内。サーバーが検索応答に含めた場合だけ
   * 正規化して保持する。クライアント側で規則を推測して候補は作らない。
   */
  simulatorGuidance?: BffSimulatorGuidance[];
};

export type BffRelated = BffEntityRef & {
  /** 関係の表示名（日本語）。内部コードしか無い場合は undefined */
  relationLabel?: string;
};

export type BffSource = {
  id: string;
  title: string;
  url?: string;
  /** 出典種別の表示名（日本語）。内部コードしか無い場合は undefined */
  kindLabel?: string;
  retrievedAt?: string;
};

/** 構造化ドキュメントの描画モデル。HTML文字列は受け取らない。 */
export type BffInline =
  | { kind: "text"; text: string }
  | { kind: "entity"; entity: BffEntityRef; label: string }
  | { kind: "source"; source: BffSource; label: string };

export type BffBlock =
  | { kind: "paragraph"; inlines: BffInline[] }
  | { kind: "heading"; level: number; text: string }
  | { kind: "list"; ordered: boolean; items: BffInline[][] }
  | { kind: "table"; headers: BffInline[][]; rows: BffInline[][][] }
  | { kind: "entity"; entity: BffEntityRef; label?: string; relationLabel?: string }
  | { kind: "source"; source: BffSource; label?: string }
  | { kind: "note"; inlines: BffInline[] };

export type BffSection = {
  id: string;
  title?: string;
  level: number;
  blocks: BffBlock[];
};

export type BffSimulatorGuidance = Omit<NonNullable<TalewikiViewData["simulatorGuidance"]>[number], "simulatorId" | "inputs"> & {
  simulatorId?: string;
  /** シミュレータ画面へ引き継ぐ初期入力値 */
  inputs: Record<string, string | number | string[]>;
  /** Derived local link, including collected inputs. */
  href: string;
};

/**
 * シミュレータ画面へのリンク。規則IDと入力名のクエリで初期値を引き継ぐ
 * 形式はシミュレータ画面が読む形に合わせる。繰り返し入力は読点区切り。
 */
export function simulatorHref(
  ruleId: string,
  inputs?: Record<string, string | number | string[]>,
): string {
  const params = new URLSearchParams({ rule: ruleId });
  for (const [name, value] of Object.entries(inputs ?? {})) {
    params.set(name, Array.isArray(value) ? value.join("、") : String(value));
  }
  return `/talewiki/simulator/?${params.toString()}`;
}

/** TalesNoteの装備条件・強化計画（equipment-planner）へのリンク。 */
export const PLANNER_HREF = "/talewiki/planner/";

/**
 * 装備一式・予算・期間・在庫の計画へつながる規則。
 * 知識ビュー・検索では、サーバーが付けたシミュレータ案内の規則IDから
 * planner案内の要否を決める。実体の題名などからクライアントで推測しない。
 */
const PLANNER_GUIDANCE_RULE_IDS = new Set([
  "calculator:equipment",
  "calculator:encrypt",
  "simulator:encrypt",
  "simulator:enhance",
  "simulator:core",
]);

export function hasPlannerGuidance(
  guidance?: readonly { ruleId: string }[] | null,
): boolean {
  return Boolean(guidance?.some((item) => PLANNER_GUIDANCE_RULE_IDS.has(item.ruleId)));
}

/** plannerへ引き継げる入力名。planner画面が読むクエリに合わせる。 */
const PLANNER_HANDOFF_KEYS = new Set([
  "slot",
  "stat",
  "second_stat",
  "mode",
  "current_successes",
  "mix_count",
  "current_value",
  "target_value",
  "cap_value",
  "second_current_value",
  "second_target_value",
  "second_cap_value",
  "scroll_stat",
  "second_scroll_stat",
  "eta_eligible",
  "bianu_fee",
  "eta_fee",
  "discount",
]);

/**
 * plannerへのリンク。案内に入力があれば、引き継げる項目だけをクエリで
 * 渡す。入力が無ければ素のリンクを返す。
 */
export function plannerHref(
  guidance?: readonly {
    ruleId: string;
    inputs?: Record<string, string | number | string[]>;
  }[] | null,
): string {
  const item = guidance?.find((g) => PLANNER_GUIDANCE_RULE_IDS.has(g.ruleId));
  if (!item?.inputs) return PLANNER_HREF;
  const params = new URLSearchParams();
  for (const [name, value] of Object.entries(item.inputs)) {
    if (PLANNER_HANDOFF_KEYS.has(name) && !Array.isArray(value)) {
      params.set(name, String(value));
    }
  }
  const query = params.toString();
  return query ? `${PLANNER_HREF}?${query}` : PLANNER_HREF;
}

export type BffViewResponse = {
  datasetVersion?: string;
  entity: BffEntityRef;
  sections: BffSection[];
  related: BffRelated[];
  sources: BffSource[];
  simulatorGuidance: BffSimulatorGuidance[];
};

export type BffMissingInput = {
  id: string;
  label: string;
  type: "text" | "number" | "select";
  unit?: string;
  options?: string[];
  required: boolean;
  repeated?: boolean;
  placeholder?: string;
};

export type BffAskSource = BffEntityRef & { url?: string };

export type BffUsage = {
  role?: string;
  usedToday?: number;
  dailyLimit?: number;
  remaining?: number;
};

export type BffHistoryMessage = { role: "user" | "assistant"; text: string };

import type { TalewikiAskEvent, TalewikiViewData } from "@udm/contracts/talewiki";
export type BffCalculation = NonNullable<TalewikiAskEvent["calculation"]>;
export type BffAskEvent = (
  | { type: "status"; stage?: string; message?: string }
  | { type: "sources"; sources: BffAskSource[] }
  | { type: "answer_delta"; text: string }
  | { type: "missing_inputs"; inputs: BffMissingInput[] }
  | {
      type: "done";
      datasetVersion?: string;
      model?: string;
      remaining?: number;
      degraded: boolean;
    }
  | { type: "error"; code: string; message?: string }) & Pick<TalewikiAskEvent,"continuationToken"|"calculation">;

export type BffFeedbackCategory = "missing" | "wrong" | "old" | "citation" | "other";

export type BffFeedback = {
  rating: "good" | "bad";
  category?: BffFeedbackCategory;
  comment?: string;
  candidateEntityIds: string[];
  datasetVersion?: string;
  /** 利用者が明示的に添付を選んだ場合だけ入れる */
  question?: string;
  answer?: string;
};

/** 種別コード → 表示名。内部用語は出さず、利用者が探す言葉で出す。 */
const TYPE_LABELS: Record<string, string> = {
  item: "アイテム",
  monster: "モンスター",
  npc: "NPC",
  place: "場所",
  content: "コンテンツ",
  system: "システム",
  skill: "スキル",
  quest: "クエスト",
  recipe: "レシピ",
  character: "キャラクター",
};

export function typeLabel(type: string): string | undefined {
  if (!type) return undefined;
  if (TYPE_LABELS[type]) return TYPE_LABELS[type];
  // 日本語ラベルがそのまま来た場合はそれを使う。未知の英字コードは出さない。
  return /[^\x00-\x7F]/.test(type) ? type : undefined;
}

const FRESHNESS_LABELS: Record<string, string> = {
  current: "現行",
  near_current: "準現行",
  unknown: "時期不明",
  old: "旧情報",
  archive: "資料",
};

export function freshnessLabel(freshness?: string): string | undefined {
  if (!freshness) return undefined;
  if (FRESHNESS_LABELS[freshness]) return FRESHNESS_LABELS[freshness];
  return /[^\x00-\x7F]/.test(freshness) ? freshness : undefined;
}

const REACH_LABELS: Record<string, string> = {
  mainstream: "主流層",
  top: "最上位層",
  general: "汎用",
  archive: "資料",
};

export function reachLabel(reach?: string): string | undefined {
  if (!reach) return undefined;
  if (REACH_LABELS[reach]) return REACH_LABELS[reach];
  return /[^\x00-\x7F]/.test(reach) ? reach : undefined;
}

/** カテゴリパス（例 skill/license）の各要素の表示名。未知の英字要素は落とす。 */
const CATEGORY_SEGMENT_LABELS: Record<string, string> = {
  ...TYPE_LABELS,
  license: "ライセンススキル",
  weapon: "武器",
  armor: "防具",
  accessory: "アクセサリ",
  material: "素材",
  consumable: "消耗品",
  dungeon: "ダンジョン",
  field: "フィールド",
  town: "街",
  boss: "ボス",
  event: "イベント",
  daily: "日課",
  weekly: "週課",
};

export function categoryLabel(path: string): string | undefined {
  const labels = path
    .split("/")
    .map((segment) => segment.trim())
    .filter(Boolean)
    .map((segment) =>
      CATEGORY_SEGMENT_LABELS[segment]
        ? CATEGORY_SEGMENT_LABELS[segment]
        : /[^\x00-\x7F]/.test(segment)
          ? segment
          : undefined,
    )
    .filter((label): label is string => Boolean(label));
  return labels.length > 0 ? labels.join(" / ") : undefined;
}

/** カテゴリパスの先頭が種別コードなら、その種別で検索を絞れる。 */
export function categoryType(path: string): string | undefined {
  const head = path.split("/")[0]?.trim();
  return head && TYPE_LABELS[head] ? head : undefined;
}

/** 表示タイトルから「Dungeon/XXX」のような英字Prefixを落とす（サーバー側でも除去済みの想定）。 */
export function displayTitle(title: string): string {
  const match = title.match(/^[A-Za-z][A-Za-z0-9_-]*\/(.+)$/);
  return match ? match[1] : title;
}

export function viewHref(type: string, slug: string): string {
  return `/talewiki/view/?type=${encodeURIComponent(type)}&slug=${encodeURIComponent(slug)}`;
}
