// TaleWiki BFF クライアント。
// TaleWikiの検索・閲覧・質問はBFFを使用する。
// 接続先は既存BFFと同じ NEXT_PUBLIC_UDM_API_URL（オリジンのみ）を再利用する。
// 検索・ビューは公開、質問・利用状況・フィードバックは Firebase IDトークン必須。
// APIキーの入力・保存はこの経路では一切行わない。
import type { TalewikiAskRequest } from "@udm/contracts/talewiki";

import type {
  BffCalculation,
  BffAskEvent,
  BffAskSource,
  BffBlock,
  BffCategoryCount,
  BffEntityRef,
  BffFeedback,
  BffHistoryMessage,
  BffInline,
  BffMissingInput,
  BffRelated,
  BffSearchResponse,
  BffSection,
  BffSimulatorGuidance,
  BffSource,
  BffUsage,
  BffViewResponse,
} from "./types.ts";
import { displayTitle, simulatorHref } from "./types.ts";
import { imagePathOf } from "../image.ts";

/**
 * BFFオリジンの検証。既存クライアント（lib/udm-api）と同じ条件:
 * https必須（開発時のみ loopback の http 可）、パス・クエリ・認証情報なし。
 */
export function bffBaseUrl(
  value: string | undefined = process.env.NEXT_PUBLIC_UDM_API_URL,
  allowLoopback: boolean = process.env.NODE_ENV === "development",
): string | null {
  if (!value) return null;
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    return null;
  }
  const local =
    allowLoopback &&
    url.protocol === "http:" &&
    ["localhost", "127.0.0.1"].includes(url.hostname);
  if (
    (url.protocol !== "https:" && !local) ||
    url.username ||
    url.password ||
    url.search ||
    url.hash ||
    url.pathname !== "/"
  ) {
    return null;
  }
  return url.origin;
}

const ERROR_MESSAGES: Record<string, string> = {
  AUTH_REQUIRED: "質問するにはGoogleログインが必要です。",
  RATE_LIMITED: "短時間に質問が集中しています。少し待ってからもう一度お試しください。",
  DAILY_LIMIT_EXCEEDED: "今日の質問回数の上限に達しました。明日またお試しください。",
  GLOBAL_LIMIT_EXCEEDED: "現在、質問が集中しているため受け付けを止めています。時間をおいてお試しください。",
  QUESTION_DISABLED: "質問機能は現在停止中です。",
  NOT_FOUND: "指定されたページは見つかりませんでした。",
  INVALID_REQUEST: "入力内容を確認してください。",
  DATABASE_ERROR: "時間をおいてもう一度お試しください。",
  UPSTREAM_UNAVAILABLE:
    "サーバーに接続できませんでした。時間をおいてもう一度お試しください。検索と閲覧も使えない場合は、しばらく待ってから再読み込みしてください。",
  CONFIG_REQUIRED: "時間をおいてもう一度お試しください。",
  NETWORK_ERROR:
    "サーバーに接続できませんでした。通信環境を確認して、もう一度お試しください。",
  INVALID_RESPONSE: "時間をおいてもう一度お試しください。",
};

export function errorMessageForCode(code: string): string {
  return ERROR_MESSAGES[code] ?? ERROR_MESSAGES.INVALID_RESPONSE;
}

type ErrorSource = "frontend" | "bff" | "database" | "network";
type ErrorDetails = { requestId?: string; status?: number; source?: ErrorSource };

export class BffError extends Error {
  readonly code: string;
  readonly source: ErrorSource;
  readonly requestId?: string;
  readonly status?: number;

  constructor(code: string, details: ErrorDetails = {}) {
    super(errorMessageForCode(code));
    this.name = "BffError";
    this.code = code;
    this.source = code === "DATABASE_ERROR" ? "database"
      : details.source ?? (code === "NETWORK_ERROR" ? "network" : "frontend");
    this.requestId = safeRequestId(details.requestId);
    this.status = details.status;
    // Only safe metadata and JS call sites: never response bodies, tokens,
    // question text or a raw fetch error (which may contain request data).
    if (!details.status || details.status >= 500 || code === "DATABASE_ERROR" || code === "UPSTREAM_UNAVAILABLE") {
      console.error("TaleWiki request failed", {
        component: this.source, code, requestId: this.requestId,
        httpStatus: this.status, stack: this.stack,
      });
    }
  }
}

function safeRequestId(value: unknown): string | undefined {
  return typeof value === "string" && /^[A-Za-z0-9_-]{8,80}$/.test(value) ? value : undefined;
}

function responseError(body: unknown, status: number, fallbackId?: string): BffError {
  const requestId = isRecord(body) ? safeRequestId(body.requestId) : undefined;
  return new BffError(errorCodeFromBody(body, status), {
    requestId: requestId ?? fallbackId, status, source: "bff",
  });
}

function codeForStatus(status: number): string {
  if (status === 401 || status === 403) return "AUTH_REQUIRED";
  if (status === 404) return "NOT_FOUND";
  if (status === 429) return "RATE_LIMITED";
  if (status === 400 || status === 422) return "INVALID_REQUEST";
  if (status >= 500) return "UPSTREAM_UNAVAILABLE";
  return "INVALID_RESPONSE";
}

/** エラー応答JSON（{error:{code}} / {code} の両形）からコードを取り出す。 */
export function errorCodeFromBody(body: unknown, status: number): string {
  if (body && typeof body === "object") {
    const record = body as Record<string, unknown>;
    const nested = record.error;
    if (nested && typeof nested === "object") {
      const code = (nested as Record<string, unknown>).code;
      if (typeof code === "string" && code) return code;
    }
    if (typeof record.code === "string" && record.code) return record.code;
  }
  return codeForStatus(status);
}

// ---- 正規化ヘルパー ----

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function str(value: unknown): string | undefined {
  return typeof value === "string" && value.length > 0 ? value : undefined;
}

function num(value: unknown): number | undefined {
  return typeof value === "number" && Number.isFinite(value) ? value : undefined;
}

function firstStr(record: Record<string, unknown>, keys: string[]): string | undefined {
  for (const key of keys) {
    const value = str(record[key]);
    if (value) return value;
  }
  return undefined;
}

function httpUrl(value: unknown): string | undefined {
  const url = str(value);
  if (!url) return undefined;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" || parsed.protocol === "http:"
      ? parsed.href
      : undefined;
  } catch {
    return undefined;
  }
}

/** 関係コード → 表示名。未知の英字コードは表示しない（内部用語を出さない）。 */
const RELATION_LABELS: Record<string, string> = {
  related: "関連",
  drops_from: "ドロップ元",
  dropped_by: "ドロップ元",
  drops: "ドロップ",
  evolves_to: "進化先",
  evolves_from: "進化元",
  evolution_of: "進化元",
  requires: "必要",
  required_for: "必要になる",
  obtained_from: "入手先",
  sold_at: "販売場所",
  sells: "販売",
  located_at: "場所",
  location_of: "ここにある",
  reward_of: "報酬",
  rewards: "報酬",
  part_of: "含まれる",
  contains: "含む",
  appears_in: "出現場所",
  spawns: "出現",
  npc_at: "いる場所",
  quest_from: "依頼主",
  teaches: "教えてくれる",
  crafted_by: "作り方",
  ingredient_of: "材料になる",
  uses_ingredient: "材料",
};

export function relationLabel(value: unknown): string | undefined {
  const label = str(value);
  if (!label) return undefined;
  if (RELATION_LABELS[label]) return RELATION_LABELS[label];
  return /[^\x00-\x7F]/.test(label) ? label : undefined;
}

const SOURCE_KIND_LABELS: Record<string, string> = {
  official: "公式",
  wiki: "TaleWiki",
  talewiki: "TaleWiki",
  community: "コミュニティ",
  guide: "攻略情報",
  observation: "観測",
};

export function sourceKindLabel(value: unknown): string | undefined {
  const label = str(value);
  if (!label) return undefined;
  if (SOURCE_KIND_LABELS[label]) return SOURCE_KIND_LABELS[label];
  return /[^\x00-\x7F]/.test(label) ? label : undefined;
}

export function normalizeEntity(value: unknown): BffEntityRef | null {
  if (!isRecord(value)) return null;
  // {entity: {...}} の入れ子も受ける
  const record = isRecord(value.entity) ? { ...value, ...value.entity } : value;
  const title = firstStr(record, ["title", "name", "label"]);
  const type = str(record.type) ?? "";
  const slug = str(record.slug) ?? "";
  const id = str(record.id) ?? (type && slug ? `${type}:${slug}` : "");
  if (!title || !id) return null;
  const categories = Array.isArray(record.categories)
    ? record.categories.filter((c): c is string => typeof c === "string")
    : str(record.category)
      ? [str(record.category) as string]
      : [];
  return {
    id,
    type,
    slug,
    title: displayTitle(title),
    summary: firstStr(record, ["summary", "description"]),
    freshness: str(record.freshness),
    reach: str(record.reach),
    categories,
    image: imagePathOf(record.image),
  };
}

export function normalizeSource(value: unknown): BffSource | null {
  if (!isRecord(value)) return null;
  const record = isRecord(value.source) ? { ...value, ...value.source } : value;
  const title = firstStr(record, ["title", "name", "label"]);
  const url = httpUrl(record.url ?? record.href);
  if (!title && !url) return null;
  return {
    id: str(record.id) ?? url ?? title ?? "",
    title: title ? displayTitle(title) : (url as string),
    url,
    kindLabel: sourceKindLabel(
      record.sourceType ?? record.kind ?? record.type ?? record.kindLabel,
    ),
    retrievedAt: firstStr(record, ["retrievedAt", "fetchedAt", "observedAt"]),
  };
}

function normalizeRelated(value: unknown): BffRelated | null {
  const entity = normalizeEntity(value);
  if (!entity || !isRecord(value)) return null;
  return {
    ...entity,
    relationLabel: relationLabel(
      value.relationLabel ?? value.relation ?? value.kind ?? value.relationKind,
    ),
  };
}

// ---- 構造化ドキュメントの正規化 ----

type DocumentRefs = {
  entities: Map<string, BffEntityRef>;
  sources: Map<string, BffSource>;
};

const EMPTY_REFS: DocumentRefs = { entities: new Map(), sources: new Map() };

/** entityId（"skill:chogo" 形式）だけの参照を、関連実体・本文参照一覧で解決する */
function resolveEntityId(
  id: string,
  refs: DocumentRefs,
  label?: string,
): BffEntityRef | null {
  const known = refs.entities.get(id);
  if (known) return known;
  const separator = id.indexOf(":");
  if (separator <= 0) return null;
  const type = id.slice(0, separator);
  const slug = id.slice(separator + 1);
  if (!slug) return null;
  return { id, type, slug, title: label ?? slug, categories: [] };
}

function normalizeInlines(value: unknown, refs: DocumentRefs = EMPTY_REFS): BffInline[] {
  if (typeof value === "string") return value ? [{ kind: "text", text: value }] : [];
  if (!Array.isArray(value)) return [];
  const inlines: BffInline[] = [];
  for (const item of value) {
    if (typeof item === "string") {
      if (item) inlines.push({ kind: "text", text: item });
      continue;
    }
    if (!isRecord(item)) continue;
    const kind = str(item.type) ?? str(item.kind) ?? "";
    if (kind === "entity_ref" || kind === "entityRef" || kind === "entity") {
      const label = firstStr(item, ["label", "text"]);
      const entityId = str(item.entityId) ?? str(item.entity_id);
      const entity =
        normalizeEntity(item) ??
        (entityId ? resolveEntityId(entityId, refs, label) : null);
      if (entity) {
        inlines.push({
          kind: "entity",
          entity,
          label: label ?? entity.title,
        });
        continue;
      }
    }
    if (kind === "source_ref" || kind === "sourceRef" || kind === "source") {
      const source = normalizeSource(item);
      if (source) {
        inlines.push({
          kind: "source",
          source,
          label: firstStr(item, ["label", "text"]) ?? source.title,
        });
        continue;
      }
    }
    const text = firstStr(item, ["text", "label", "value"]);
    if (text) inlines.push({ kind: "text", text });
  }
  return inlines;
}

function blockTextInlines(
  record: Record<string, unknown>,
  refs: DocumentRefs = EMPTY_REFS,
): BffInline[] {
  const segments = record.segments ?? record.inlines ?? record.children;
  const inlines = normalizeInlines(segments, refs);
  if (inlines.length > 0) return inlines;
  return normalizeInlines(record.text ?? record.body ?? record.value, refs);
}

function blockSourceInlines(
  record: Record<string, unknown>,
  refs: DocumentRefs,
): BffInline[] {
  const ids = Array.isArray(record.sourceIds) ? record.sourceIds : [];
  return ids.flatMap((id) => {
    const source = typeof id === "string" ? refs.sources.get(id) : undefined;
    return source
      ? [{ kind: "source" as const, source, label: source.title }]
      : [];
  });
}

function normalizeBlock(value: unknown, refs: DocumentRefs): BffBlock | null {
  if (typeof value === "string") {
    return value ? { kind: "paragraph", inlines: [{ kind: "text", text: value }] } : null;
  }
  if (!isRecord(value)) return null;
  const kind = (str(value.type) ?? str(value.kind) ?? "paragraph").toLowerCase();
  switch (kind) {
    case "heading": {
      const text = firstStr(value, ["text", "title", "heading"]);
      return text
        ? { kind: "heading", level: num(value.level) ?? 3, text }
        : null;
    }
    case "list":
    case "bullets":
    case "ordered_list":
    case "unordered_list": {
      const rawItems = Array.isArray(value.items) ? value.items : [];
      const items = rawItems
        .map((item) =>
          isRecord(item) ? blockTextInlines(item, refs) : normalizeInlines(item, refs),
        )
        .filter((item) => item.length > 0);
      if (items.length === 0) return null;
      return {
        kind: "list",
        ordered: kind === "ordered_list" || value.ordered === true,
        items,
      };
    }
    case "table": {
      const rawHeaders = value.headers ?? value.columns ?? value.header;
      const headers = Array.isArray(rawHeaders)
        ? rawHeaders.map((cell) =>
            isRecord(cell) ? blockTextInlines(cell, refs) : normalizeInlines(cell, refs),
          )
        : [];
      const rawRows = Array.isArray(value.rows) ? value.rows : [];
      const rows = rawRows
        .filter((row): row is unknown[] => Array.isArray(row))
        .map((row) =>
          row.map((cell) =>
            isRecord(cell) ? blockTextInlines(cell, refs) : normalizeInlines(cell, refs),
          ),
        )
        .filter((row) => row.length > 0);
      if (headers.length === 0 && rows.length === 0) return null;
      return { kind: "table", headers, rows };
    }
    case "entity_ref":
    case "entityref":
    case "entity": {
      const label = firstStr(value, ["label", "text"]);
      const ids = [
        ...(str(value.entityId) ? [str(value.entityId) as string] : []),
        ...(Array.isArray(value.entityIds)
          ? value.entityIds.filter(
              (id): id is string => typeof id === "string",
            )
          : []),
      ];
      const entities = ids
        .map((id) => resolveEntityId(id, refs, ids.length === 1 ? label : undefined))
        .filter((entity): entity is BffEntityRef => entity !== null);
      if (entities.length === 0) {
        const entity = normalizeEntity(value);
        if (!entity) return null;
        entities.push(entity);
      }
      if (entities.length > 1) {
        return {
          kind: "list",
          ordered: false,
          items: entities.map((entity) => [
            { kind: "entity" as const, entity, label: entity.title },
          ]),
        };
      }
      return {
        kind: "entity",
        entity: entities[0],
        label,
        relationLabel: relationLabel(
          value.relationLabel ?? value.relation ?? value.relationKind,
        ),
      };
    }
    case "source_ref":
    case "sourceref":
    case "source": {
      const source = normalizeSource(value);
      if (!source) return null;
      return { kind: "source", source, label: firstStr(value, ["label"]) };
    }
    case "note":
    case "callout": {
      const inlines = [
        ...blockTextInlines(value, refs),
        ...blockSourceInlines(value, refs),
      ];
      return inlines.length > 0 ? { kind: "note", inlines } : null;
    }
    default: {
      // paragraph および未知のブロックは、本文テキストがあれば段落として出す。
      // テキストが無い未知ブロックは内部構造を晒さず落とす。
      const inlines = [
        ...blockTextInlines(value, refs),
        ...blockSourceInlines(value, refs),
      ];
      return inlines.length > 0 ? { kind: "paragraph", inlines } : null;
    }
  }
}

export function normalizeSections(
  document: unknown,
  refs: DocumentRefs = { entities: new Map(), sources: new Map() },
): BffSection[] {
  const rawSections = isRecord(document)
    ? Array.isArray(document.sections)
      ? document.sections
      : []
    : Array.isArray(document)
      ? document
      : [];
  const sections: BffSection[] = [];
  rawSections.forEach((raw, index) => {
    if (!isRecord(raw)) return;
    const rawBlocks = Array.isArray(raw.blocks)
      ? raw.blocks
      : Array.isArray(raw.children)
        ? raw.children
        : [];
    const blocks = rawBlocks
      .map((block) => normalizeBlock(block, refs))
      .filter((block): block is BffBlock => block !== null);
    // セクション自体が本文を持つ形（blocksなし）も受ける
    if (blocks.length === 0) {
      const single = normalizeBlock(
        { ...raw, type: str(raw.type) ?? "paragraph" },
        refs,
      );
      if (single && single.kind !== "heading") blocks.push(single);
    }
    if (blocks.length === 0) return; // 空セクションは出さない
    sections.push({
      id: str(raw.id) ?? `section-${index}`,
      title: firstStr(raw, ["title", "heading", "label"]),
      level: num(raw.level) ?? 2,
      blocks,
    });
  });
  return sections;
}

// ---- レスポンス正規化 ----

/**
 * シミュレータ案内の正規化。ruleId があれば案内先が決まるため、
 * simulatorId が無い計算機の規則も落とさない。入力値の引き継ぎが
 * 付いていればリンクへ含める。案内だけから検索候補は作らない
 * （表示名をクライアントで推測しないため）。
 */
export function normalizeSimulatorGuidance(value: unknown): BffSimulatorGuidance[] {
  const raw = Array.isArray(value) ? value : isRecord(value) ? [value] : [];
  const seen = new Set<string>();
  const guidance: BffSimulatorGuidance[] = [];
  for (const item of raw) {
    if (!isRecord(item)) continue;
    const ruleId = str(item.ruleId) ?? str(item.rule_id);
    if (!ruleId || seen.has(ruleId)) continue;
    seen.add(ruleId);
    const inputs: Record<string, string | number | string[]> = {};
    if (isRecord(item.inputs)) {
      for (const [name, input] of Object.entries(item.inputs)) {
        if (typeof input === "string" || typeof input === "number") {
          inputs[name] = input;
        } else if (Array.isArray(input)) {
          const list = input.filter((v): v is string => typeof v === "string");
          if (list.length > 0) inputs[name] = list;
        }
      }
    }
    guidance.push({
      ruleId,
      ruleName: str(item.ruleName) ?? str(item.rule_name),
      inputs,
      simulatorId: str(item.simulatorId) ?? str(item.simulator_id),
      href: simulatorHref(ruleId, inputs),
      failureBehavior: str(item.failureBehavior),
      failureBasis: str(item.failureBasis),
      failureStatement: str(item.failureStatement),
    });
  }
  return guidance;
}

export function normalizeSearchResponse(body: unknown, query: string): BffSearchResponse {
  if (!isRecord(body)) throw new BffError("INVALID_RESPONSE");
  const rawResults = Array.isArray(body.results) ? body.results : [];
  const results = rawResults.flatMap((raw) => {
    const entity = normalizeEntity(raw);
    if (!entity) return [];
    const record = isRecord(raw) ? raw : {};
    const guidance = normalizeSimulatorGuidance(
      record.simulatorGuidance ??
        record.simulator_guidance ??
        (str(record.ruleId) || str(record.rule_id)
          ? [{ ruleId: str(record.ruleId) ?? str(record.rule_id), simulatorId: record.simulatorId ?? record.simulator_id, inputs: record.inputs }]
          : []),
    );
    return [{ ...entity, ...(guidance.length > 0 ? { simulatorGuidance: guidance } : {}) }];
  });
  const categories: BffCategoryCount[] = (Array.isArray(body.categories)
    ? body.categories
    : []
  )
    .filter(isRecord)
    .map((category) => ({
      path: str(category.path) ?? str(category.category) ?? "",
      count: num(category.count) ?? 0,
    }))
    .filter((category) => category.path.length > 0);
  const simulatorGuidance = normalizeSimulatorGuidance(
    body.simulatorGuidance ?? body.simulator_guidance ?? body.simulators,
  );
  return {
    datasetVersion: str(body.datasetVersion),
    query: str(body.query) ?? query,
    results,
    categories,
    ...(simulatorGuidance.length > 0 ? { simulatorGuidance } : {}),
  };
}

export function normalizeViewResponse(body: unknown): BffViewResponse {
  if (!isRecord(body)) throw new BffError("INVALID_RESPONSE");
  const entity = normalizeEntity(body.entity ?? body);
  if (!entity) throw new BffError("INVALID_RESPONSE");
  const related = (Array.isArray(body.related) ? body.related : [])
    .map(normalizeRelated)
    .filter((item): item is BffRelated => item !== null);
  const sources = (Array.isArray(body.sources) ? body.sources : [])
    .map(normalizeSource)
    .filter((source): source is BffSource => source !== null);
  const simulatorGuidance = normalizeSimulatorGuidance(body.simulatorGuidance);
  // 本文の entity_ref 解決先は、実体自身・関連実体・サーバーが解決した
  // 本文参照（references）の和集合。題名とアイコンはここから付く。
  const references = (Array.isArray(body.references) ? body.references : [])
    .map(normalizeEntity)
    .filter((item): item is BffEntityRef => item !== null);
  return {
    datasetVersion: str(body.datasetVersion),
    entity,
    simulatorGuidance,
    sections: normalizeSections(body.document, {
      entities: new Map(
        [entity, ...related, ...references].map((item) => [item.id, item]),
      ),
      sources: new Map(sources.map((source) => [source.id, source])),
    }),
    related,
    sources,
  };
}

export function normalizeUsage(body: unknown): BffUsage {
  if (!isRecord(body)) throw new BffError("INVALID_RESPONSE");
  const record = isRecord(body.usage) ? { ...body, ...body.usage } : body;
  return {
    role: str(record.role),
    usedToday: num(record.usedToday) ?? num(record.askCount) ?? num(record.used),
    dailyLimit: num(record.dailyLimit) ?? num(record.limit),
    remaining: num(record.remainingToday) ?? num(record.remaining),
  };
}

export function normalizeMissingInputs(value: unknown): BffMissingInput[] {
  const raw = Array.isArray(value)
    ? value
    : isRecord(value) && Array.isArray(value.inputs)
      ? value.inputs
      : isRecord(value) && Array.isArray(value.fields)
        ? value.fields
        : isRecord(value) && Array.isArray(value.missingInputs)
          ? value.missingInputs
          : [];
  return raw.filter(isRecord).flatMap((field) => {
    const id = str(field.id);
    const label = firstStr(field, ["label", "name", "title"]);
    if (!id || !label) return [];
    const rawType = (str(field.inputType) ?? str(field.type) ?? "text").toLowerCase();
    const options = Array.isArray(field.options)
      ? field.options.flatMap((option) => {
          if (typeof option === "string") return [option];
          if (isRecord(option)) {
            const optionLabel = firstStr(option, ["label", "value", "name"]);
            return optionLabel ? [optionLabel] : [];
          }
          return [];
        })
      : undefined;
    return [
      {
        id,
        label,
        type:
          rawType === "number" || rawType === "integer"
            ? ("number" as const)
            : rawType === "select" || (options && options.length > 0)
              ? ("select" as const)
              : ("text" as const),
        unit: str(field.unit),
        options: options && options.length > 0 ? options : undefined,
        required: field.required !== false,
        repeated: field.repeated === true,
        placeholder: str(field.placeholder),
      },
    ];
  });
}

function normalizeAskSources(value: unknown): BffAskSource[] {
  const raw = Array.isArray(value)
    ? value
    : isRecord(value) && Array.isArray(value.sources)
      ? value.sources
      : isRecord(value) && Array.isArray(value.candidates)
        ? value.candidates
        : [];
  return raw.flatMap((item) => {
    const entity = normalizeEntity(item);
    if (!entity) return [];
    return [{ ...entity, url: isRecord(item) ? httpUrl(item.url) : undefined }];
  });
}

// ---- SSE ----

/**
 * SSEテキストをイベント単位に切り分ける。未完の末尾は rest として返す。
 * data行が複数ある場合は改行で連結し、JSONとして読めないイベントは落とす。
 */
export function splitSseEvents(buffer: string): {
  events: { event: string; data: unknown }[];
  rest: string;
} {
  const events: { event: string; data: unknown }[] = [];
  const normalized = buffer.replace(/\r\n/g, "\n");
  const parts = normalized.split("\n\n");
  const rest = parts.pop() ?? "";
  for (const part of parts) {
    let event = "message";
    const dataLines: string[] = [];
    for (const line of part.split("\n")) {
      if (!line || line.startsWith(":")) continue;
      if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("data:")) dataLines.push(line.slice(5).replace(/^ /, ""));
    }
    if (dataLines.length === 0) continue;
    const raw = dataLines.join("\n");
    try {
      events.push({ event, data: JSON.parse(raw) });
    } catch {
      // JSONでないdata（プレーンテキストの差分等）はそのまま文字列で渡す
      events.push({ event, data: raw });
    }
  }
  return { events, rest };
}

function normalizeCalculation(value: unknown): BffCalculation | undefined {
  if (!isRecord(value) || !["ok","blocked","invalid_input","unavailable"].includes(String(value.status)) ||
      typeof value.rule_id!=="string" || typeof value.version!=="string" || typeof value.sha256!=="string" ||
      !isRecord(value.outputs) || !Array.isArray(value.reasons) || !value.reasons.every(r=>typeof r==="string") ||
      value.status!=="ok" && Object.keys(value.outputs).length>0) return undefined;
  return value as BffCalculation;
}
export function toAskEvent(event: string, data: unknown): BffAskEvent | null {
  const record = isRecord(data) ? data : {};
  const continuationToken=str(record.continuationToken);
  const calculation=normalizeCalculation(record.calculation);
  // 契約ではイベント種別は data 内の type に入る。SSEの event 名でも受ける。
  const kind = str(record.type) ?? event;
  switch (kind) {
    case "status":
      return {
        type: "status",
        stage: firstStr(record, ["status", "stage", "state", "phase"]),
        message: str(record.message),
      };
    case "sources":
      return { type: "sources", sources: normalizeAskSources(data) };
    case "answer_delta": {
      const text =
        typeof data === "string"
          ? data
          : (firstStr(record, ["text", "delta", "content"]) ?? "");
      return text ? { type: "answer_delta", text } : null;
    }
    case "missing_inputs":
      return {
        type: "missing_inputs",
        inputs: normalizeMissingInputs(record.missingInputs ?? data),
        ...(continuationToken ? {continuationToken} : {}),
      };
    case "done": {
      const usage = isRecord(record.usage) ? record.usage : {};
      return {
        type: "done",
        datasetVersion: str(record.datasetVersion),
        model: str(record.model),
        remaining:
          num(record.remainingToday) ??
          num(record.remaining) ??
          num(usage.remaining),
        degraded: record.degraded === true || record.sourcesOnly === true,
        ...(calculation ? {calculation} : {}),
        ...(continuationToken ? {continuationToken} : {}),
      };
    }
    case "error": {
      const nested = isRecord(record.error) ? record.error : record;
      return {
        type: "error",
        code: str(nested.errorCode) ?? str(nested.code) ?? "UPSTREAM_UNAVAILABLE",
        message: str(nested.message),
      };
    }
    default:
      return null;
  }
}

/** 会話履歴は直近3往復までをブラウザ側で保持して送る（サーバーへ保存しない）。 */
export function trimHistory(
  turns: { question: string; answerText: string }[],
  maxRounds = 3,
): BffHistoryMessage[] {
  return turns
    .filter((turn) => turn.question && turn.answerText)
    .slice(-maxRounds)
    .flatMap((turn) => [
      { role: "user" as const, text: turn.question.slice(0, 4000) },
      { role: "assistant" as const, text: turn.answerText.slice(0, 4000) },
    ]);
}

// ---- API呼び出し ----

type FetchImpl = typeof fetch;

/** 既存BFFの応答エンベロープ {version, requestId, ok, data} を展開する */
export function unwrapEnvelope(body: unknown, status: number, requestId?: string): unknown {
  if (isRecord(body) && typeof body.ok === "boolean") {
    if (!body.ok) throw responseError(body, status, requestId);
    if (!("data" in body)) throw new BffError("INVALID_RESPONSE", { requestId: safeRequestId(body.requestId) ?? requestId, status, source: "bff" });
    return body.data;
  }
  return body;
}

async function requestJson(
  path: string,
  init: RequestInit,
  fetchImpl: FetchImpl,
): Promise<unknown> {
  const base = bffBaseUrl();
  if (!base) throw new BffError("CONFIG_REQUIRED");
  const requestId = crypto.randomUUID();
  let response: Response;
  try {
    response = await fetchImpl(`${base}${path}`, {
      ...init,
      mode: "cors",
      credentials: "omit",
      cache: "no-store",
      headers: { "X-Request-Id": requestId, ...init.headers },
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new BffError("NETWORK_ERROR", { requestId });
  }
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) throw responseError(body, response.status, requestId);
  if (body === null) throw new BffError("INVALID_RESPONSE", { requestId, status: response.status, source: "bff" });
  return unwrapEnvelope(body, response.status, requestId);
}

export async function searchTalewiki(
  query: string,
  options: { type?: string; limit?: number; signal?: AbortSignal; fetchImpl?: FetchImpl } = {},
): Promise<BffSearchResponse> {
  const params = new URLSearchParams({ q: query.slice(0, 200) });
  if (options.type) params.set("type", options.type);
  if (options.limit) params.set("limit", String(Math.min(50, Math.max(1, options.limit))));
  const body = await requestJson(
    `/v1/talewiki/search?${params.toString()}`,
    { method: "GET", signal: options.signal },
    options.fetchImpl ?? fetch,
  );
  return normalizeSearchResponse(body, query);
}

export async function fetchTalewikiView(
  type: string,
  slug: string,
  options: { signal?: AbortSignal; fetchImpl?: FetchImpl } = {},
): Promise<BffViewResponse> {
  const body = await requestJson(
    `/v1/talewiki/views/${encodeURIComponent(type)}/${encodeURIComponent(slug)}`,
    { method: "GET", signal: options.signal },
    options.fetchImpl ?? fetch,
  );
  return normalizeViewResponse(body);
}

export async function fetchTalewikiUsage(
  getIdToken: () => Promise<string>,
  options: { fetchImpl?: FetchImpl } = {},
): Promise<BffUsage> {
  const idToken = await getIdToken().catch(() => {
    throw new BffError("AUTH_REQUIRED");
  });
  const body = await requestJson(
    "/v1/talewiki/me/usage",
    { method: "GET", headers: { Authorization: `Bearer ${idToken}` } },
    options.fetchImpl ?? fetch,
  );
  return normalizeUsage(body);
}

export async function postTalewikiFeedback(
  feedback: BffFeedback,
  getIdToken: () => Promise<string>,
  options: { fetchImpl?: FetchImpl } = {},
): Promise<void> {
  const idToken = await getIdToken().catch(() => {
    throw new BffError("AUTH_REQUIRED");
  });
  const base = bffBaseUrl();
  if (!base) throw new BffError("CONFIG_REQUIRED");
  const requestId = crypto.randomUUID();
  let response: Response;
  try {
    response = await (options.fetchImpl ?? fetch)(`${base}/v1/talewiki/feedback`, {
      method: "POST",
      mode: "cors",
      credentials: "omit",
      cache: "no-store",
      headers: {
        "Content-Type": "application/json",
        "X-Request-Id": requestId,
        Authorization: `Bearer ${idToken}`,
      },
      body: JSON.stringify({
        rating: feedback.rating,
        ...(feedback.category ? { category: feedback.category } : {}),
        ...(feedback.comment
          ? { comment: feedback.comment.slice(0, 2000) }
          : {}),
        candidateEntityIds: feedback.candidateEntityIds.slice(0, 32),
        ...(feedback.datasetVersion
          ? { datasetVersion: feedback.datasetVersion }
          : {}),
        // 質問・回答本文は利用者が明示的に添付を選んだ場合だけ送る
        ...(feedback.question
          ? { includedQuestion: feedback.question.slice(0, 1000) }
          : {}),
        ...(feedback.answer
          ? { includedAnswer: feedback.answer.slice(0, 20000) }
          : {}),
      }),
    });
  } catch {
    throw new BffError("NETWORK_ERROR", { requestId });
  }
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null);
    throw responseError(body, response.status, requestId);
  }
}

export type AskRequest = Pick<TalewikiAskRequest,"continuationToken"> & {
  question: string;
  history: BffHistoryMessage[];
  inputs?: Record<string, string | number | string[]>;
};

/**
 * 質問API（SSE）。イベントを順に onEvent へ渡す。
 * HTTPエラー（上限・認証等）は BffError、ストリーム中の error イベントは
 * onEvent 経由で渡し、出典だけの劣化回答を画面側で組み立てられるようにする。
 */
export async function askTalewiki(
  request: AskRequest,
  getIdToken: () => Promise<string>,
  onEvent: (event: BffAskEvent) => void,
  options: { signal?: AbortSignal; fetchImpl?: FetchImpl } = {},
): Promise<void> {
  const base = bffBaseUrl();
  if (!base) throw new BffError("CONFIG_REQUIRED");
  const idToken = await getIdToken().catch(() => {
    throw new BffError("AUTH_REQUIRED");
  });
  const requestId = crypto.randomUUID();
  let response: Response;
  try {
    response = await (options.fetchImpl ?? fetch)(`${base}/v1/talewiki/ask`, {
      method: "POST",
      mode: "cors",
      credentials: "omit",
      cache: "no-store",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
        "X-Request-Id": requestId,
        Authorization: `Bearer ${idToken}`,
      },
      body: JSON.stringify({
        question: request.question.slice(0, 1000),
        history: request.history,
        ...(request.continuationToken ? {continuationToken:request.continuationToken} : {}),
        ...(request.inputs && Object.keys(request.inputs).length > 0
          ? { inputs: request.inputs }
          : {}),
      }),
      signal: options.signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new BffError("NETWORK_ERROR", { requestId });
  }
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null);
    throw responseError(body, response.status, requestId);
  }
  if (!response.body) throw new BffError("INVALID_RESPONSE", { requestId, status: response.status, source: "bff" });

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  const dispatch = (chunk: string) => {
    const { events, rest } = splitSseEvents(chunk);
    buffer = rest;
    for (const { event, data } of events) {
      const askEvent = toAskEvent(event, data);
      if (askEvent?.type === "error") {
        new BffError(askEvent.code, { requestId, source: "bff" });
      }
      if (askEvent) onEvent(askEvent);
    }
  };
  try {
    for (;;) {
      let chunk: ReadableStreamReadResult<Uint8Array>;
      try {
        chunk = await reader.read();
      } catch (error) {
        if (error instanceof DOMException && error.name === "AbortError") throw error;
        throw new BffError("NETWORK_ERROR", { requestId });
      }
      if (chunk.done) break;
      dispatch(buffer + decoder.decode(chunk.value, { stream: true }));
    }
    const tail = buffer + decoder.decode();
    if (tail.trim()) dispatch(`${tail}\n\n`);
  } finally {
    reader.releaseLock();
  }
}
