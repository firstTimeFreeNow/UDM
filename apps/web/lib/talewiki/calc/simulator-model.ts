import type { CalculationDocument, CalculationResult, RandomTrialResult } from "./engine.ts";
import { imagePathOf } from "../image.ts";

/**
 * Display metadata read from the verified calculation document.
 *
 * The engine intentionally exports only the calculation function, so the UI
 * reads rule/registry declarations from the same hash-verified payload the
 * loader accepted. No formula, probability, or cost is interpreted here;
 * calculation stays in lib/talewiki/calc/engine.ts.
 */

export type InputChoice = {
  value: string;
  label: string;
  detail?: string;
  group?: string;
};

export type InputPreset = {
  label: string;
  values: Record<string, string>;
  /** Discriminator appended to the label only when labels collide. */
  detail?: string;
  /** Icon distribution path (talewiki-data relative) when the source row has one. */
  image?: string;
};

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
  /** Choices derived from the verified calculation definitions. */
  choices?: InputChoice[];
  choiceKind?: "select" | "datalist" | "multi";
};

export type SimulatorSource = { type: string; ref: string };

export type SimulatorRule = {
  id: string;
  /** Japanese name when confirmed; otherwise the stable key, flagged below. */
  displayName: string;
  nameUnconfirmed: boolean;
  kind: "calculator" | "simulator" | "term" | "other";
  status: string;
  /** User-facing one-line description; scope stays an internal record. */
  description: string;
  sources: SimulatorSource[];
  inputs: SimulatorPort[];
  outputs: SimulatorPort[];
  assumption: boolean;
  requiresEquipment: boolean;
  /** Display hint only: the engine re-derives support in runRandomTrials. */
  randomTrialsSupported: boolean;
  /** Named data rows that fill several inputs at once (e.g. a skill). */
  presets: InputPreset[];
};

export type SimulatorCatalog = {
  version: string;
  sha256: string;
  rules: SimulatorRule[];
  equipmentSlots: string[];
  equipmentLevels: number[];
};

const EXCLUDED_SIMULATOR_IDS = new Set(["avatar", "simstats"]);
/** Method types whose probability the engine can derive for random trials.
 * Mirrors randomTrialMethods in engine.ts; keep the two in sync. */
const RANDOM_TRIAL_METHODS = new Set(["cumulative_probability", "expectation", "encrypt_probability", "exclusive_draw", "level_transition"]);
/** Declared-calculation rules with a derivable probability; mirrors
 * declaredRandomTrialRules in engine.ts. */
const RANDOM_TRIAL_RULE_IDS = new Set(["calculator:encrypt", "calculator:weapon", "simulator:relic", "simulator:hammer"]);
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

const SELECTOR_LABELS: Record<string, string[]> = {
  // No "mode" entry: encrypt and onekill both declare their modes in the
  // definition label, which enumChoices parses as the single source.
  dungeon_category: ["マーキュリアル／アビス", "その他"],
  core_class: ["火力", "補助"],
  inherit_kind: ["エンチャント継承", "装備強化値継承"],
};

function enumChoices(port: SimulatorPort): InputChoice[] | undefined {
  const label = port.label ?? "";
  const enumerated = [...label.matchAll(/(?:^|[（、。])\s*(\d+)\s*=\s*([^、）]+)/g)]
    .map((match) => ({ value: match[1], label: match[2].split("。")[0].trim() }));
  if (enumerated.length >= 2) return enumerated;
  const known = SELECTOR_LABELS[port.name];
  if (known && port.type === "integer") {
    return known.map((option, index) => ({ value: String(index), label: option }));
  }
  return undefined;
}

type ParameterSet = { id: string; ruleId: string; values: Record<string, unknown> };

function parameterSets(payload: Record<string, unknown>): ParameterSet[] {
  if (!Array.isArray(payload.parameter_sets)) return [];
  return payload.parameter_sets.filter(isRecord).flatMap((set) => {
    const id = text(set.id);
    // Only Japanese definitions feed the screens, matching the engine.
    if (!id.startsWith("jp:") || !isRecord(set.values)) return [];
    return [{ id, ruleId: text(set.rule_id), values: set.values }];
  });
}

function records(value: unknown): Record<string, unknown>[] {
  return Array.isArray(value) ? value.filter(isRecord) : [];
}

function uniqueChoices(choices: InputChoice[]): InputChoice[] {
  const seen = new Set<string>();
  return choices.filter((choice) => {
    const key = `${choice.group ?? ""}\u0000${choice.value}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

/** Choices for one input, read from the same verified definitions the
 * engine calculates with. Manual entry stays possible for datalist and
 * multi inputs; the engine still rejects names the definitions do not
 * declare, so a stale or mistyped name never becomes a silent result. */
function choicesFor(
  ruleId: string,
  port: SimulatorPort,
  parameters: ParameterSet[],
): Pick<SimulatorPort, "choices" | "choiceKind"> {
  const mine = parameters.filter((set) => set.ruleId === ruleId);
  if (port.name === "recipe_name" || port.name === "owned_materials") {
    const recipes = mine.flatMap((set) => records(set.values.recipes));
    if (port.name === "recipe_name" && recipes.length) {
      return {
        choiceKind: "datalist",
        choices: recipes.map((recipe) => ({
          value: text(recipe.name),
          label: text(recipe.name),
          detail: records(recipe.materials)
            .map((material) => `${text(material.name)}×${String(material.quantity ?? "")}`)
            .join("、"),
        })).filter((choice) => choice.value),
      };
    }
    const materials = recipes.flatMap((recipe) => records(recipe.materials).map((m) => text(m.name)));
    if (materials.length) {
      return {
        choiceKind: "datalist",
        choices: uniqueChoices(materials.filter(Boolean).map((name) => ({ value: `${name}=`, label: name }))),
      };
    }
  }
  if (port.name === "buffs") {
    const choices = mine.flatMap((set) =>
      records(set.values.blocks).flatMap((block) =>
        records(block.buffs).map((buff) => ({
          value: text(buff.name),
          label: text(buff.name),
          detail: typeof buff.add_percent === "number" ? `+${buff.add_percent}%` : undefined,
          group: text(block.block) || undefined,
        })),
      ),
    ).filter((choice) => choice.value);
    if (choices.length) return { choiceKind: "multi", choices: uniqueChoices(choices) };
  }
  if (port.name === "combat_buffs") {
    const choices = mine.flatMap((set) =>
      records(set.values.categories).flatMap((category) =>
        records(category.buffs).map((buff) => ({
          value: text(buff.name),
          label: text(buff.name),
          detail: typeof buff.add_percent === "number" ? `+${buff.add_percent}%` : undefined,
          group: text(category.label) || undefined,
        })),
      ),
    ).filter((choice) => choice.value);
    if (choices.length) return { choiceKind: "multi", choices: uniqueChoices(choices) };
  }
  if (port.name === "target_option" || port.name === "existing_options") {
    const rows = mine.flatMap((set) => records(set.values.rows));
    const byName = new Map<string, string[]>();
    for (const row of rows) {
      const name = text(row.name);
      if (!name) continue;
      const band = `${String(row.min ?? "")}〜${String(row.max ?? "")}${row.unit === "percent" ? "%" : ""}`;
      byName.set(name, [...(byName.get(name) ?? []), band]);
    }
    if (byName.size) {
      return {
        choiceKind: port.name === "target_option" ? "datalist" : "multi",
        choices: [...byName].map(([name, bands]) => ({ value: name, label: name, detail: bands.join(" / ") })),
      };
    }
  }
  const enumerated = enumChoices(port);
  if (enumerated) return { choiceKind: "select", choices: enumerated };
  return {};
}

const EQUIPMENT_STAT_PRESETS = [
  { key: "S", label: "STAB", scrollStat: "0" },
  { key: "H", label: "HACK", scrollStat: "1" },
  { key: "I", label: "INT", scrollStat: "3" },
  { key: "M", label: "MR", scrollStat: "4" },
] as const;

function presetsFor(ruleId: string, parameters: ParameterSet[]): InputPreset[] {
  const presets: InputPreset[] = [];
  for (const set of parameters.filter((candidate) => candidate.ruleId === ruleId)) {
    if (set.values.type === "equipment_master" && ruleId === "calculator:encrypt") {
      // One preset per equipment and cap stat: choosing it fills the cap,
      // the initial value, the initial mix count, and the known fees from
      // the shared equipment master. Unknown caps/fees are never filled.
      for (const row of records(set.values.equipment)) {
        const name = text(row.name);
        const base = isRecord(row.base) ? row.base : {};
        const caps = isRecord(row.caps) ? row.caps : {};
        if (!name) continue;
        for (const stat of EQUIPMENT_STAT_PRESETS) {
          const cap = caps[stat.key];
          if (typeof cap !== "number" || cap <= 0) continue;
          const values: Record<string, string> = {
            cap_value: String(cap),
            scroll_stat: stat.scrollStat,
            eta_eligible: row.eta === true ? "1" : "0",
          };
          if (typeof base[stat.key] === "number") values.current_value = String(base[stat.key]);
          if (typeof row.mix === "number") values.mix_count = String(row.mix);
          if (typeof row.bianuFee === "number") values.bianu_fee = String(row.bianuFee);
          if (typeof row.etaFee === "number") values.eta_fee = String(row.etaFee);
          presets.push({
            label: `${name}（${stat.label}）`,
            values,
            detail: `${text(row.slot)}・Lv${String(row.level ?? "")}・初期${String(base[stat.key] ?? "?")}・上限${cap}・合成${String(row.mix ?? "?")}`,
            image: imagePathOf(row.image),
          });
        }
      }
      continue;
    }
    if (set.values.type === "skill_stats_table") {
      // Performance-table values at the listed skill level. Rows whose
      // total-power cross-check disagrees are kept in the canonical data
      // but never offered as a preset.
      for (const row of records(set.values.skills)) {
        if (row.total_check === "mismatch") continue;
        const character = text(row.character);
        const name = text(row.display_name) || text(row.name);
        const power = text(row.power_percent);
        const multiplier = Number(row.critical_multiplier);
        if (!character || !name || !power || !Number.isFinite(multiplier)) continue;
        const values: Record<string, string> = {
          power_percent: power,
          critical_percent: String(Math.round(multiplier * 10000) / 100),
        };
        if (typeof row.hit_count === "number") values.hits = String(row.hit_count);
        presets.push({
          label: `${character}：${name}（SLv${String(row.skill_level ?? "?")}）`,
          values,
          detail: `${text(row.category)}・${text(row.dependency)}・威力${power}%×${String(row.hit_count ?? "?")}段`,
          image: imagePathOf(row.image),
        });
      }
      continue;
    }
    if (set.values.type === "monster_agi") {
      for (const row of records(set.values.monsters)) {
        const name = text(row.name);
        if (!name) continue;
        const values: Record<string, string> = {};
        if (typeof row.agi_total === "number") values.enemy_agi_total = String(row.agi_total);
        if (typeof row.hp === "number") values.enemy_hp = String(row.hp);
        if (!Object.keys(values).length) continue;
        const context = text(row.context) || text(row.section);
        presets.push({
          label: context ? `${name}（${context}）` : name,
          values,
          detail: [
            typeof row.agi_total === "number" ? `AGI合計${row.agi_total}${row.agi_approx ? "（推定）" : ""}` : "",
            typeof row.hp === "number" ? `HP${row.hp.toLocaleString("ja-JP")}` : "",
          ].filter(Boolean).join("・"),
          image: imagePathOf(row.image),
        });
      }
      continue;
    }
    if (set.values.type !== "skill_stats") continue;
    const name = text(set.values.name);
    const power = text(set.values.power_percent);
    const multiplier = Number(set.values.critical_multiplier);
    const hits = set.values.hit_count;
    if (!name || !power || !Number.isFinite(multiplier)) continue;
    const values: Record<string, string> = {
      power_percent: power,
      // Definitions store the multiplier (3.0); the input is percent.
      critical_percent: String(multiplier * 100),
    };
    if (typeof hits === "number") values.hits = String(hits);
    presets.push({ label: name, values, image: imagePathOf(set.values.image) });
  }
  // Identical labels with identical values collapse; identical labels with
  // different values keep their discriminator so search stays unambiguous.
  const byLabel = new Map<string, InputPreset[]>();
  for (const preset of presets) {
    byLabel.set(preset.label, [...(byLabel.get(preset.label) ?? []), preset]);
  }
  const deduped: InputPreset[] = [];
  for (const [label, group] of byLabel) {
    const distinct = new Map<string, InputPreset>();
    for (const preset of group) distinct.set(JSON.stringify(preset.values), preset);
    if (distinct.size === 1) {
      deduped.push([...distinct.values()][0]);
    } else {
      for (const preset of distinct.values()) {
        deduped.push({ ...preset, label: preset.detail ? `${label}［${preset.detail}］` : label });
      }
    }
  }
  return deduped;
}

export function parseSimulatorCatalog(document: CalculationDocument): SimulatorCatalog {
  const payload: unknown = JSON.parse(document.payload);
  if (!isRecord(payload) || !Array.isArray(payload.rules) || !Array.isArray(payload.registry)) {
    throw Error("invalid calculation payload");
  }
  const parameters = parameterSets(payload);
  const registry = new Map<string, Record<string, unknown>>();
  for (const entry of payload.registry) {
    if (isRecord(entry) && typeof entry.stable_key === "string") registry.set(entry.stable_key, entry);
  }
  const rules: SimulatorRule[] = [];
  for (const raw of payload.rules) {
    if (!isRecord(raw) || typeof raw.id !== "string") continue;
    // Bind the narrowed id: property narrowing does not survive into the
    // closures below (choicesFor is called from a map callback).
    const ruleId = raw.id;
    const entry = registry.get(text(raw.registry_key)) ?? registry.get(ruleId);
    const simulatorId = entry && typeof entry.simulator_id === "string" ? entry.simulator_id : null;
    const registryStatus = entry ? text(entry.status) : "";
    // Avatar fitting and the all-user aggregate are out of scope by decision;
    // deferred/excluded registry entries never become usable screens.
    // Rules that are not ready are not listed either, so a direct link to
    // one falls back to the first listed rule instead of a blocked screen.
    if ((simulatorId && EXCLUDED_SIMULATOR_IDS.has(simulatorId)) || registryStatus === "deferred" || registryStatus === "excluded" || text(raw.status) !== "ready") {
      continue;
    }
    const jpName = entry && typeof entry.jp_name === "string" && entry.jp_name ? entry.jp_name : null;
    const label = entry ? text(entry.label) : "";
    const ruleName = text(raw.name);
    const nameUnconfirmed = !jpName;
    const prefix = ruleId.split(":")[0];
    rules.push({
      id: ruleId,
      displayName: jpName ?? RULE_LABELS[ruleId] ?? label ?? (ruleName && ruleName !== ruleId ? ruleName : "名称未確定の計算"),
      nameUnconfirmed,
      kind: prefix === "calculator" || prefix === "simulator" || prefix === "term" ? prefix : "other",
      status: text(raw.status),
      description: text(raw.description),
      sources: Array.isArray(raw.source)
        ? raw.source.filter(isRecord).map((s) => ({ type: text(s.type), ref: text(s.ref) })).filter((s) => s.ref)
        : [],
      inputs: ports(raw.inputs).map((port) => ({ ...port, ...choicesFor(ruleId, port, parameters) })),
      presets: presetsFor(ruleId, parameters),
      outputs: ports(raw.outputs),
      assumption: raw.assumption === true,
      requiresEquipment: Array.isArray(raw.methods) && raw.methods.some((m) => isRecord(m) && Array.isArray(m.parameter_refs) && m.parameter_refs.includes("jp:equipment-enhancement")),
      randomTrialsSupported:
        text(raw.status) === "ready" &&
        Array.isArray(raw.methods) &&
        raw.methods.length > 0 &&
        (raw.methods.every((m) => isRecord(m) && typeof m.type === "string" && RANDOM_TRIAL_METHODS.has(m.type)) ||
          RANDOM_TRIAL_RULE_IDS.has(ruleId)),
    });
  }
  const equipmentLevels = [...new Set(parameters
    .filter((set) => set.values.type === "equipment_enhancement")
    .map((set) => set.values.equipment_level)
    .filter((level): level is number => typeof level === "number"))].sort((a, b) => a - b);
  return {
    version: document.version,
    sha256: document.sha256,
    rules,
    // The engine only accepts these two slots for equipment enhancement.
    equipmentSlots: ["武器", "鎧"],
    equipmentLevels,
  };
}

/** Inputs a plain form can accept. */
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
        // An empty required list is an explicit empty value (e.g. no
        // existing options); an empty optional list is omitted like every
        // other optional input instead of sending a spurious [].
        if (value) values[port.name] = value.split(/[、,\n]/).map((v) => v.trim()).filter(Boolean);
        else if (required) values[port.name] = [];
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
export function resultReasonLines(_rule: SimulatorRule, result: CalculationResult): string[] {
  if (result.status === "ok") return [];
  const labels: Record<string, string> = {
    equipment_required: "対象装備の部位とレベルが必要です。",
    equipment_not_supported: "この部位は対象外です。",
    equipment_level_unavailable: "その装備レベルでは計算できません。",
    invalid_input: "入力値が範囲外です。",
    unknown_rule: "この計算は使えません。",
    unsupported_or_unverified_definition: "この計算は使えません。",
    random_trials_not_supported: "この計算では乱数試行は使えません。",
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

/** Entity lookup that fills inputs from knowledge data. Only values whose
 * label is explicit in a view table are taken; anything else stays manual
 * so an unrelated number on the page never becomes an input. */
export type EntityLookup = {
  entityType: string;
  entityLabel: string;
  fields: { input: string; labels: string[] }[];
};

export const ENTITY_LOOKUPS: Record<string, EntityLookup> = {
  "calculator:onekill": {
    entityType: "monster",
    entityLabel: "モンスター",
    fields: [{ input: "enemy_hp", labels: ["HP", "体力"] }],
  },
  "calculator:damage": {
    entityType: "skill",
    entityLabel: "スキル",
    fields: [
      { input: "power_percent", labels: ["スキル威力", "威力"] },
      { input: "critical_percent", labels: ["クリティカル倍率", "クリティカル"] },
      { input: "hits", labels: ["段数", "ヒット数", "攻撃回数"] },
    ],
  },
};

type ViewBlockLike = {
  kind: string;
  headers?: { text?: string; label?: string }[][];
  rows?: { text?: string; label?: string }[][][];
};
type ViewSectionLike = { blocks?: ViewBlockLike[] };

function cellText(cell: { text?: string; label?: string }[]): string {
  return cell.map((inline) => inline.text ?? inline.label ?? "").join("").trim();
}

function numericCell(text: string): string | null {
  const match = text.replace(/,/g, "").match(/-?\d+(?:\.\d+)?/);
  return match ? match[0] : null;
}

/** Extract labelled values from view tables. A value is taken only when a
 * cell equals one of the field labels and the next cell is numeric, or a
 * header equals the label and the first data row has a numeric cell. */
export function extractEntityValues(
  sections: ViewSectionLike[],
  lookup: EntityLookup,
): Record<string, string> {
  const values: Record<string, string> = {};
  for (const section of sections) {
    for (const block of section.blocks ?? []) {
      if (block.kind !== "table") continue;
      const headers = (block.headers ?? []).map(cellText);
      const rows = (block.rows ?? []).map((row) => row.map(cellText));
      for (const field of lookup.fields) {
        if (values[field.input]) continue;
        const headerIndex = headers.findIndex((header) => field.labels.includes(header));
        if (headerIndex >= 0 && rows.length) {
          const value = numericCell(rows[0][headerIndex] ?? "");
          if (value) values[field.input] = value;
          continue;
        }
        for (const row of rows) {
          const labelIndex = row.findIndex((cell) => field.labels.includes(cell));
          if (labelIndex >= 0 && labelIndex + 1 < row.length) {
            const value = numericCell(row[labelIndex + 1]);
            if (value) values[field.input] = value;
            break;
          }
        }
      }
    }
  }
  return values;
}
