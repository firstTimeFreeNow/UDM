// Shared specification for enchantment scrolls and increment probability.
// The equipment planner and the single-part calculation read the same
// values from here so the two screens cannot drift apart. Planning
// premises (budget, period, inventory order, disposable scope, planning
// cap) are not specification and stay in the planner screen.
export const SCROLL_SPEC_SOURCE =
  "日本版公式告知（呪文書の種類・上昇値）／calc正データ jp:encrypt-probability（ビアヌ・エタ確率）";
export const SCROLL_PRICE_SOURCE =
  "相場観測に基づく既定値（2026-12-25確認）。画面で編集でき、入力必須ではない";
export const SCROLL_PRICE_OBSERVED_AT = "2026-12-25";

export type ScrollStat = "S" | "H" | "I" | "M";

// Normal scrolls: fixed gain, 10% success, SEED payment.
// Default prices are market observations, editable in the planner.
export const NORMAL_SCROLL_GAINS = [14, 17, 20] as const;
export const NORMAL_SCROLL_RATE = 0.1;
export const NORMAL_SCROLL_DEFAULT_PRICES: Record<ScrollStat, number[]> = {
  S: [30, 60, 200],
  H: [60, 80, 300],
  I: [60, 80, 300],
  M: [80, 200, 350],
}; // in 100M SEED

// Disposable scrolls: fixed gain, 2% success, ELSO payment.
export const DISPOSABLE_SCROLL_GAINS = [12, 14] as const;
export const DISPOSABLE_SCROLL_RATE = 0.02;
export const DISPOSABLE_SCROLL_DEFAULT_PRICES: Record<number, number> = {
  12: 300,
  14: 37500,
}; // ELSO

// Bianu increment probability falls with the number of successes already
// achieved and bottoms out at 0.010% from 12 successes onward.
// Eta increment is a flat 1% for equipment that requires an Eta level.
export function bianuRate(successCount: number): number {
  return Math.max(0.0001, 0.0007 - Math.min(successCount, 12) * 0.00005);
}
export const ETA_RATE = 0.01;

// Fee discount: 0.8x, truncated, with a floor.
export function discountedFeeValue(
  fee: number,
  discount: boolean,
  minimum = 0,
): number {
  return Math.max(minimum, Math.floor(fee * (discount ? 0.8 : 1)));
}
