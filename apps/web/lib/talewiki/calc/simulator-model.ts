import type { CalculationDocument, CalculationResult, RandomTrialResult } from "./engine.ts";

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
  /** Japanese label declared in the rule definition (single source). */
  label?: string;
  type: string;
  unit: string;
  range?: { min: number | null; max: number | null };
  required?: boolean;
  /** Applicable only when the selector input equals this value. */
  requiredWhen?: { input: string; equals: number };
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
  requiresEquipment: boolean;
  /** Display hint only: the engine re-derives support in runRandomTrials. */
  randomTrialsSupported: boolean;
};

export type SimulatorCatalog = {
  version: string;
  sha256: string;
  rules: SimulatorRule[];
};

const EXCLUDED_SIMULATOR_IDS = new Set(["avatar", "simstats"]);
/** Method types whose probability the engine can derive for random trials.
 * Mirrors randomTrialMethods in engine.ts; keep the two in sync. */
const RANDOM_TRIAL_METHODS = new Set(["cumulative_probability", "expectation", "encrypt_probability", "exclusive_draw", "level_transition"]);
const RULE_LABELS: Record<string, string> = {
  "calculator:equipment": "装備材料", "calculator:inherit": "継承書", "calculator:encrypt": "インクリ最適化",
  "calculator:weapon": "武器強化ダメージ", "calculator:eta": "エタの意志", "calculator:damage": "係数・ダメージ",
  "calculator:hit": "命中", "calculator:onekill": "狩場1キル", "calculator:exp": "経験値バフ", "calculator:rare": "レアバフ",
  "simulator:redistribution": "ステータス再配分", "simulator:encrypt": "インクリ", "simulator:core": "テシスコア強化",
  "simulator:relic": "神鳥レリック", "simulator:enhance": "装備強化", "simulator:siena": "シエナのオーラ増幅",
  "simulator:sienaaura": "シエナのオーラ追加オプション", "simulator:hammer": "エイラのハンマー",
  "simulator:kit": "トゥートゥー箱", "term:cumulative-probability": "累積確率の一般式",
};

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
    label: text(port.label) || undefined,
    type: text(port.type),
    unit: text(port.unit),
    range: isRecord(port.range)
      ? {
          min: typeof port.range.min === "number" ? port.range.min : null,
          max: typeof port.range.max === "number" ? port.range.max : null,
        }
      : undefined,
    required: port.required === true,
    requiredWhen: isRecord(port.required_when) && typeof port.required_when.input === "string" && typeof port.required_when.equals === "number"
      ? { input: port.required_when.input, equals: port.required_when.equals }
      : undefined,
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
    const label = entry ? text(entry.label) : "";
    const ruleName = text(raw.name);
    const nameUnconfirmed = !jpName;
    const prefix = raw.id.split(":")[0];
    rules.push({
      id: raw.id,
      displayName: jpName ?? RULE_LABELS[raw.id] ?? label ?? (ruleName && ruleName !== raw.id ? ruleName : "名称未確定の計算"),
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
      requiresEquipment: Array.isArray(raw.methods) && raw.methods.some((m) => isRecord(m) && Array.isArray(m.parameter_refs) && m.parameter_refs.includes("jp:equipment-enhancement")),
      randomTrialsSupported:
        text(raw.status) === "ready" &&
        Array.isArray(raw.methods) &&
        raw.methods.length > 0 &&
        raw.methods.every((m) => isRecord(m) && typeof m.type === "string" && RANDOM_TRIAL_METHODS.has(m.type)),
    });
  }
  return { version: document.version, sha256: document.sha256, rules };
}

/** Inputs the current engine contract can accept from a plain form. */
export function unsupportedInputs(rule: SimulatorRule): SimulatorPort[] {
  return rule.inputs.filter((port) => !["integer", "decimal", "string"].includes(port.type));
}

const UNIT_LABELS: Record<string, string> = {
  stage: "段階", level: "レベル", levels: "レベル区間", trials: "回", probability: "確率", SEED: "SEED", items: "個",
  multiplier: "倍", hit: "命中", DEX: "DEX", successes: "回", name: "名称", option: "オプション", buff: "バフ",
  mode: "区分", category: "区分", class: "区分", experience: "経験値", points: "ポイント",
  damage: "ダメージ", stable_key: "対象", equipment: "装備", conditions: "条件",
};
export function portLabel(port: SimulatorPort): string { return port.label ?? "入力項目"; }
export function unitLabel(unit: string): string { return UNIT_LABELS[unit] ?? ""; }

export type CoercedInputs =
  | { ok: true; values: Record<string, number | string | string[]> }
  | { ok: false; errors: Record<string, string> };

/** Inputs applicable for the current selector values. A conditionally
 * required input is shown and demanded only for its declared selector
 * value; before the selector is chosen only unconditional inputs apply. */
export function applicableInputs(rule: SimulatorRule, raw: Record<string, string>): SimulatorPort[] {
  return rule.inputs.filter((port) => {
    if (!port.requiredWhen) return true;
    const selector = (raw[port.requiredWhen.input] ?? "").trim();
    return selector !== "" && Number(selector) === port.requiredWhen.equals;
  });
}

export function coerceInputs(rule: SimulatorRule, raw: Record<string, string>): CoercedInputs {
  const values: Record<string, number | string | string[]> = {};
  const errors: Record<string, string> = {};
  for (const port of applicableInputs(rule, raw)) {
    const required = port.required === true || port.requiredWhen !== undefined;
    const value = (raw[port.name] ?? "").trim();
    if (port.type === "string") {
      if (port.repeated) {
        values[port.name] = value ? value.split(/[、,\n]/).map((v) => v.trim()).filter(Boolean) : [];
      } else if (!value) {
        if (required) errors[port.name] = "必須項目です。";
      } else {
        values[port.name] = value;
      }
      continue;
    }
    if (!value) {
      if (required) errors[port.name] = "必須項目です。";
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
    random_trials_not_supported: "この計算は確率を導出できないため、乱数試行の対象外です。",
  };
  return result.reasons.map((reason) => labels[reason] ?? reason);
}

export function randomTrialReasonLines(rule: SimulatorRule, result: RandomTrialResult): string[] {
  if (result.status === "ok") return [];
  return resultReasonLines(rule, { ...result, outputs: {} });
}

export function needsEquipmentContext(result: CalculationResult | null): boolean {
  return Boolean(result && result.reasons.some((reason) => reason.startsWith("equipment_")));
}
