import type { CalculationDocument, CalculationResult } from "../../../lib/talewiki/calc/engine.ts";

/**
 * Display metadata read from the verified calculation document.
 *
 * The engine intentionally exports only the calculation function, so the UI
 * reads rule/registry declarations from the same hash-verified payload the
 * loader accepted. No formula, probability, or cost is interpreted here;
 * calculation stays in lib/talewiki/calc/engine.ts.
 */

export type SimulatorPort = {
  name: string;
  type: string;
  unit: string;
  range?: { min: number | null; max: number | null };
  required?: boolean;
  default?: unknown;
  repeated?: boolean;
};

export type SimulatorSource = { type: string; ref: string };

export type SimulatorRule = {
  id: string;
  /** Japanese name when confirmed; otherwise the stable key, flagged below. */
  displayName: string;
  nameUnconfirmed: boolean;
  kind: "calculator" | "simulator" | "term" | "other";
  status: string;
  blockedReasons: string[];
  scope: string;
  sources: SimulatorSource[];
  inputs: SimulatorPort[];
  outputs: SimulatorPort[];
  assumption: boolean;
};

export type SimulatorCatalog = {
  version: string;
  sha256: string;
  rules: SimulatorRule[];
};

const EXCLUDED_SIMULATOR_IDS = new Set(["avatar", "simstats"]);

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function ports(value: unknown): SimulatorPort[] {
  if (!Array.isArray(value)) return [];
  return value.filter(isRecord).map((port) => ({
    name: text(port.name),
    type: text(port.type),
    unit: text(port.unit),
    range: isRecord(port.range)
      ? {
          min: typeof port.range.min === "number" ? port.range.min : null,
          max: typeof port.range.max === "number" ? port.range.max : null,
        }
      : undefined,
    required: port.required === true,
    default: port.default ?? null,
    repeated: port.repeated === true,
  }));
}

export function parseSimulatorCatalog(document: CalculationDocument): SimulatorCatalog {
  const payload: unknown = JSON.parse(document.payload);
  if (!isRecord(payload) || !Array.isArray(payload.rules) || !Array.isArray(payload.registry)) {
    throw Error("invalid calculation payload");
  }
  const registry = new Map<string, Record<string, unknown>>();
  for (const entry of payload.registry) {
    if (isRecord(entry) && typeof entry.stable_key === "string") registry.set(entry.stable_key, entry);
  }
  const rules: SimulatorRule[] = [];
  for (const raw of payload.rules) {
    if (!isRecord(raw) || typeof raw.id !== "string") continue;
    const entry = registry.get(text(raw.registry_key)) ?? registry.get(raw.id);
    const simulatorId = entry && typeof entry.simulator_id === "string" ? entry.simulator_id : null;
    const registryStatus = entry ? text(entry.status) : "";
    // Avatar fitting and the all-user aggregate are out of scope by decision;
    // deferred/excluded registry entries never become usable screens.
    if ((simulatorId && EXCLUDED_SIMULATOR_IDS.has(simulatorId)) || registryStatus === "deferred" || registryStatus === "excluded") {
      continue;
    }
    const jpName = entry && typeof entry.jp_name === "string" && entry.jp_name ? entry.jp_name : null;
    const ruleName = text(raw.name);
    const nameUnconfirmed = !jpName && (!ruleName || ruleName === raw.id);
    const prefix = raw.id.split(":")[0];
    rules.push({
      id: raw.id,
      displayName: jpName ?? (nameUnconfirmed ? raw.id : ruleName),
      nameUnconfirmed,
      kind: prefix === "calculator" || prefix === "simulator" || prefix === "term" ? prefix : "other",
      status: text(raw.status),
      blockedReasons: Array.isArray(raw.blocked_reasons) ? raw.blocked_reasons.filter((v): v is string => typeof v === "string") : [],
      scope: text(raw.scope),
      sources: Array.isArray(raw.source)
        ? raw.source.filter(isRecord).map((s) => ({ type: text(s.type), ref: text(s.ref) })).filter((s) => s.ref)
        : [],
      inputs: ports(raw.inputs),
      outputs: ports(raw.outputs),
      assumption: raw.assumption === true,
    });
  }
  return { version: document.version, sha256: document.sha256, rules };
}

/** Inputs the current engine contract can accept from a plain form. */
export function unsupportedInputs(rule: SimulatorRule): SimulatorPort[] {
  return rule.inputs.filter((port) => !["integer", "decimal"].includes(port.type) || port.repeated);
}

export type CoercedInputs =
  | { ok: true; values: Record<string, number> }
  | { ok: false; errors: Record<string, string> };

export function coerceInputs(rule: SimulatorRule, raw: Record<string, string>): CoercedInputs {
  const values: Record<string, number> = {};
  const errors: Record<string, string> = {};
  for (const port of rule.inputs) {
    const value = (raw[port.name] ?? "").trim();
    if (!value) {
      if (port.required) errors[port.name] = "必須項目です。";
      continue;
    }
    const parsed = Number(value);
    if (!Number.isFinite(parsed)) {
      errors[port.name] = "数値で入力してください。";
    } else if (port.type === "integer" && !Number.isSafeInteger(parsed)) {
      errors[port.name] = "整数で入力してください。";
    } else if (port.range?.min != null && parsed < port.range.min) {
      errors[port.name] = `${port.range.min}以上で入力してください。`;
    } else if (port.range?.max != null && parsed > port.range.max) {
      errors[port.name] = `${port.range.max}以下で入力してください。`;
    } else {
      values[port.name] = parsed;
    }
  }
  return Object.keys(errors).length ? { ok: false, errors } : { ok: true, values };
}

export function formatOutputValue(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "string" || typeof value === "number") return String(value);
  if (isRecord(value)) {
    if (value.kind === "infinity") return "無限大";
    const entries = Object.entries(value);
    if (!entries.length) return "なし";
    return entries.map(([name, amount]) => `${name}: ${formatOutputValue(amount)}`).join("、");
  }
  return JSON.stringify(value);
}

/** Human-readable reason lines; never fabricate a numeric result. */
export function resultReasonLines(rule: SimulatorRule, result: CalculationResult): string[] {
  if (result.status === "ok") return [];
  if (rule.blockedReasons.length) return rule.blockedReasons;
  const labels: Record<string, string> = {
    equipment_required: "対象装備の部位とレベルが必要です。",
    equipment_not_supported: "この部位は現在の計算定義では対象外です。",
    equipment_level_unavailable: "その装備レベルの日本版定義がありません。",
    invalid_input: "入力値が計算定義の範囲外です。",
    unknown_rule: "この計算は現在の定義に含まれていません。",
    unsupported_or_unverified_definition: "日本版の定義が未確認のため計算できません。",
  };
  return result.reasons.map((reason) => labels[reason] ?? reason);
}

export function needsEquipmentContext(result: CalculationResult | null): boolean {
  return Boolean(result && result.reasons.some((reason) => reason.startsWith("equipment_")));
}
