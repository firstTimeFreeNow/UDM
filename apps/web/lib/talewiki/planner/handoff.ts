import { outsideValue } from "./abilities.ts";
import { EQUIPMENT, SLOTS, STAT_LABELS, emptyGear } from "./data.ts";
import { withBase, withCap, withMix } from "./enchantment.ts";
import type { Gear, PlannerInput, Slot, Stat } from "./types.ts";

/**
 * チャット・知識ビュー・検索から装備条件・強化計画へ引き継ぐ入力。
 * クエリ名は計算規則の入力名に合わせ、部位（slot）と能力値（stat）だけ
 * 規則に無い引き継ぎ専用の名前を足す。plannerに受け皿の無い入力
 * （呪文書価格・試行回数など）はここへ入れない。
 */
export type PlannerHandoff = {
  slot?: Slot;
  stat?: Stat;
  secondStat?: Stat;
  /** インクリ方式。plannerが扱うビアヌ／エタだけ method に入る。 */
  method?: Gear["method"];
  /** 通常方式（ロード等）の表示名。plannerでは未反映として知らせる。 */
  unappliedMethod?: string;
  increments?: number;
  mix?: number;
  currentValue?: number;
  targetValue?: number;
  capValue?: number;
  secondCurrentValue?: number;
  secondTargetValue?: number;
  secondCapValue?: number;
  etaEligible?: boolean;
  bianuFee?: number;
  etaFee?: number;
  discount?: boolean;
};

export const PLANNER_HANDOFF_KEYS = [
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
] as const;

const SLOT_ALIASES = new Map<string, Slot>([
  ...SLOTS.map((s) => [s.id, s.id] as const),
  ...SLOTS.map((s) => [s.label, s.id] as const),
]);

const STAT_ALIASES = new Map<string, Stat>([
  ["S", "S"],
  ["H", "H"],
  ["I", "I"],
  ["M", "M"],
  ["STAB", "S"],
  ["HACK", "H"],
  ["INT", "I"],
  ["MR", "M"],
]);

/** 呪文書の能力値種類（0=刺突、1=斬撃、2=硬化、3=魔力、4=抗魔）。硬化はplannerの能力値に無い。 */
const SCROLL_STAT: Record<number, Stat | undefined> = {
  0: "S",
  1: "H",
  3: "I",
  4: "M",
};

const NORMAL_METHODS: Record<number, string> = {
  2: "ロード",
  3: "加護",
  4: "祝福",
  5: "王室",
};

function integer(
  params: URLSearchParams,
  name: string,
  min: number,
  max: number,
): number | undefined {
  const text = params.get(name);
  if (text === null || !/^-?\d+$/.test(text.trim())) return undefined;
  const value = Number(text);
  return value >= min && value <= max ? value : undefined;
}

function statOf(params: URLSearchParams, name: string): Stat | undefined {
  const text = params.get(name)?.trim().toUpperCase();
  return text ? STAT_ALIASES.get(text) : undefined;
}

export function parsePlannerHandoff(
  params: URLSearchParams,
): PlannerHandoff | null {
  const handoff: PlannerHandoff = {};
  const slotText = params.get("slot")?.trim();
  if (slotText) handoff.slot = SLOT_ALIASES.get(slotText);
  handoff.stat =
    statOf(params, "stat") ??
    SCROLL_STAT[integer(params, "scroll_stat", 0, 4) ?? -1];
  handoff.secondStat =
    statOf(params, "second_stat") ??
    SCROLL_STAT[integer(params, "second_scroll_stat", 0, 4) ?? -1];
  const mode = integer(params, "mode", 0, 5);
  if (mode === 0) handoff.method = "bianu";
  else if (mode === 1) handoff.method = "eta";
  else if (mode !== undefined) handoff.unappliedMethod = NORMAL_METHODS[mode];
  handoff.increments = integer(params, "current_successes", 0, 999);
  handoff.mix = integer(params, "mix_count", 1, 4);
  handoff.currentValue = integer(params, "current_value", 0, 1_000_000);
  handoff.targetValue = integer(params, "target_value", 0, 1_000_000);
  handoff.capValue = integer(params, "cap_value", 0, 1_000_000);
  handoff.secondCurrentValue = integer(
    params,
    "second_current_value",
    0,
    1_000_000,
  );
  handoff.secondTargetValue = integer(
    params,
    "second_target_value",
    0,
    1_000_000,
  );
  handoff.secondCapValue = integer(params, "second_cap_value", 0, 1_000_000);
  const etaEligible = integer(params, "eta_eligible", 0, 1);
  if (etaEligible !== undefined) handoff.etaEligible = etaEligible === 1;
  handoff.bianuFee = integer(params, "bianu_fee", 0, 1e14);
  handoff.etaFee = integer(params, "eta_fee", 0, 1e14);
  const discount = integer(params, "discount", 0, 1);
  if (discount !== undefined) handoff.discount = discount === 1;
  for (const key of Object.keys(handoff) as (keyof PlannerHandoff)[]) {
    if (handoff[key] === undefined) delete handoff[key];
  }
  return Object.keys(handoff).length > 0 ? handoff : null;
}

/** 確認画面に出す引き継ぎ内容。利用者に必要な項目だけを言葉にする。 */
export function describePlannerHandoff(handoff: PlannerHandoff): string[] {
  const lines: string[] = [];
  if (handoff.method)
    lines.push(
      `インクリ方式：${handoff.method === "eta" ? "エタ" : "ビアヌ"}`,
    );
  if (handoff.unappliedMethod)
    lines.push(
      `インクリ方式：${handoff.unappliedMethod}（この画面ではビアヌ／エタのみのため未反映）`,
    );
  if (handoff.increments !== undefined)
    lines.push(`成功済みインクリ回数：${handoff.increments}回`);
  if (handoff.mix !== undefined) lines.push(`現在の合成回数：${handoff.mix} / 4`);
  const values = (
    stat: Stat | undefined,
    current?: number,
    target?: number,
    cap?: number,
  ) => {
    if (!stat) return;
    if (current !== undefined)
      lines.push(`${STAT_LABELS[stat]} 現在値：${current}`);
    if (target !== undefined)
      lines.push(`${STAT_LABELS[stat]} 目標値：${target}`);
    if (cap !== undefined) lines.push(`${STAT_LABELS[stat]} 上限値：${cap}`);
  };
  values(handoff.stat, handoff.currentValue, handoff.targetValue, handoff.capValue);
  values(
    handoff.secondStat,
    handoff.secondCurrentValue,
    handoff.secondTargetValue,
    handoff.secondCapValue,
  );
  if (!handoff.stat && handoff.currentValue !== undefined)
    lines.push(`現在値：${handoff.currentValue}（能力値が不明なため未反映）`);
  if (handoff.bianuFee !== undefined)
    lines.push(`ビアヌ手数料：${handoff.bianuFee.toLocaleString("ja-JP")} SEED`);
  if (handoff.etaFee !== undefined)
    lines.push(`エタ手数料：${handoff.etaFee.toLocaleString("ja-JP")} SEED`);
  return lines;
}

function applyValues(
  gear: Gear,
  stat: Stat | undefined,
  current?: number,
  target?: number,
  cap?: number,
): Gear {
  if (!stat) return gear;
  let next = gear;
  if (cap !== undefined) next = withCap(next, stat, cap);
  if (current !== undefined) {
    // 現在値はエンチャント込みの実数値。基礎値を逆算して実数値を合わせる。
    const base = Math.max(
      0,
      current - next.enchant[stat] - outsideValue(next, stat),
    );
    next = withBase(next, stat, base);
  }
  if (target !== undefined) {
    next = {
      ...next,
      target: { ...(next.target ?? { S: 0, H: 0, I: 0, M: 0 }), [stat]: target },
    };
  }
  return next;
}

/**
 * 引き継ぎを指定部位へ適用する。未選択の部位は手入力の装備として含め、
 * 選択済みの装備はそのままに該当項目だけを上書きする。
 */
export function applyPlannerHandoff(
  input: PlannerInput,
  handoff: PlannerHandoff,
  slot: Slot,
): PlannerInput {
  const index = input.gear.findIndex((g) => g.slot === slot);
  if (index < 0) return input;
  let gear = input.gear[index];
  if (!gear.included) {
    gear = {
      ...emptyGear(slot),
      equipmentId: "manual",
      name: "手入力の装備",
      included: true,
      upgradable: true,
    };
  }
  if (handoff.etaEligible !== undefined) gear = { ...gear, eta: handoff.etaEligible };
  if (handoff.method === "eta") gear = { ...gear, eta: true, method: "eta" };
  else if (handoff.method === "bianu") gear = { ...gear, method: "bianu" };
  if (handoff.bianuFee !== undefined)
    gear = { ...gear, bianuFee: handoff.bianuFee };
  if (handoff.etaFee !== undefined) gear = { ...gear, etaFee: handoff.etaFee };
  const selected = EQUIPMENT.find((e) => e.id === gear.equipmentId);
  const initialMix = gear.initialMix ?? selected?.mix ?? 1;
  if (handoff.mix !== undefined || handoff.increments !== undefined) {
    gear = withMix(
      gear,
      {
        ...(handoff.mix !== undefined ? { mix: handoff.mix } : {}),
        ...(handoff.increments !== undefined
          ? { increments: handoff.increments }
          : {}),
      },
      initialMix,
    );
  }
  gear = applyValues(
    gear,
    handoff.stat,
    handoff.currentValue,
    handoff.targetValue,
    handoff.capValue,
  );
  gear = applyValues(
    gear,
    handoff.secondStat,
    handoff.secondCurrentValue,
    handoff.secondTargetValue,
    handoff.secondCapValue,
  );
  return {
    ...input,
    ...(handoff.discount !== undefined ? { discount: handoff.discount } : {}),
    gear: input.gear.map((g, i) => (i === index ? gear : g)),
  };
}
