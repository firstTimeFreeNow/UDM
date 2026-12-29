/** Pure interpretation of shared declarations; no feature IDs or numeric game
 * values. Random trials use only a caller-supplied seed and the deterministic
 * PRNG below, so the same definition, inputs and seed reproduce the summary. */
export type CalculationDocument = { schema_version: number; version: string; sha256: string; payload: string };
/** Resolved canonical item context; do not derive this from model output. */
export type CalculationEquipment = { slot: string; level: number };
type Port = { name: string; type: string; unit: string; range?: { min: number | null; max: number | null }; required?: boolean; required_when?: { input: string; equals: number }; default?: unknown; repeated?: boolean; rounding?: { mode: string; digits: number | null } };
type Method = { type: string; parameter_refs: string[]; formula_refs: string[]; bindings: Record<string, unknown> };
type Rule = { id: string; status: string; blocked_reasons: string[]; assumption: boolean; inputs: Port[]; outputs: Port[]; prerequisites: {status: string; condition: {type: string; left?: string; right?: string; absent?: number}}[]; methods: Method[] };
type Parameter = { id: string; rule_id: string; region: string; status: string; confidence: string; field_confidence: Record<string, string | null>; values: Record<string, unknown> };
type Payload = { registry: unknown[]; rules: Rule[]; parameter_sets: Parameter[]; formulas: unknown[] };
export type CalculationResult = { status: "ok" | "blocked" | "invalid_input" | "unavailable"; rule_id: string; version: string; sha256: string; outputs: Record<string, unknown>; reasons: string[] };
/** Initial, adjustable random-trial caps. They are separate constants so the
 * chat and simulator surfaces can be tuned independently after measurement;
 * neither value is a measured optimum. Keep in sync with calculation.go. */
export const CHAT_RANDOM_TRIAL_LIMIT = 10000;
export const SIMULATOR_RANDOM_TRIAL_LIMIT = 10000;
export type RandomTrialSurface = "chat" | "simulator";
export type RandomTrialOptions = { surface: RandomTrialSurface; trials: number; seed: string; equipment?: CalculationEquipment; /** Caller-configured cap replacing the surface default when positive. */ limit?: number };
export type RandomTrialTheoretical = {
  /** Per-trial probability (bernoulli rules only), half_up to 6 digits. */
  probability?: string;
  /** trials x probability (bernoulli rules only), half_up to 6 digits. */
  expected_successes?: string;
  /** Probability of at least one success in `trials` draws, 6 digits. */
  cumulative_probability?: string;
  /** Bernoulli: expected draws to the first success. Level transition:
   * expected attempts to reach the target. Half_up to 2 digits, or infinity
   * when the bernoulli probability is 0. */
  expected_trials?: string | { kind: "infinity" };
  /** Per-stage probabilities in order (level-transition rules only). */
  stage_probabilities?: string[];
};
export type RandomTrialResult = {
  status: CalculationResult["status"]; rule_id: string; version: string; sha256: string;
  /** Only Japanese parameters are ever loaded; there is no Korean-reference mode. */
  region: "jp";
  kind: "bernoulli" | "level_transition" | null;
  /** Normalized unsigned 64-bit decimal seed actually used. */
  seed: string;
  requested_trials: number;
  /** Draws actually executed. Level transitions stop early at the target. */
  trials: number;
  /** Bernoulli: successful draws. Level transition: stages advanced. */
  successes: number;
  /** Bernoulli: the requested draws all ran. Level transition: target reached. */
  completed: boolean;
  theoretical: RandomTrialTheoretical;
  reasons: string[];
};
export type CalculationEngine = {
  (ruleId: string, inputs: Record<string, unknown>, equipment?: CalculationEquipment): CalculationResult;
  /** Summary only; never returns the individual draws. */
  runRandomTrials(ruleId: string, inputs: Record<string, unknown>, options: RandomTrialOptions): RandomTrialResult;
  /** Ready rules whose probability this engine can derive. Inputs and
   * equipment context are still validated by runRandomTrials itself. */
  supportsRandomTrials(ruleId: string): boolean;
};
const ZERO = BigInt(0), ONE = BigInt(1), TEN = BigInt(10);
type Rational = [bigint, bigint];
type Cumulative = { probability: Rational; trials: number };
function rational(value: number | string): Rational {
  const text = String(value);
  const match = /^([+-]?)(\d+)(?:\.(\d+))?(?:e([+-]?\d+))?$/i.exec(text);
  if (!match || text.length > 400) throw Error("invalid number");
  const exponent = Number(match[4] || 0) - (match[3]?.length || 0);
  if (Math.abs(exponent) > 400) throw Error("invalid exponent");
  let n = BigInt(match[2] + (match[3] || "")) * (match[1] === "-" ? -ONE : ONE), d = ONE;
  if (exponent >= 0) n *= TEN ** BigInt(exponent); else d = TEN ** BigInt(-exponent);
  return [n, d];
}
function gcd(a: bigint, b: bigint): bigint { while (b !== ZERO) [a, b] = [b, a % b]; return a < ZERO ? -a : a; }
function add(a: Rational, b: Rational): Rational { const n = a[0]*b[1]+b[0]*a[1], d=a[1]*b[1], g=gcd(n,d); return [n/g,d/g]; }
function mul(a: Rational, b: Rational): Rational { const n=a[0]*b[0], d=a[1]*b[1], g=gcd(n,d); return [n/g,d/g]; }
function sub(a: Rational, b: Rational): Rational { return add(a, [-b[0], b[1]]); }
function divRat(a: Rational, b: Rational): Rational { if (b[0] === ZERO) throw Error("division by zero"); const n=a[0]*b[1], d=a[1]*b[0], g=gcd(n,d); return d < ZERO ? [-n/g,-d/g] : [n/g,d/g]; }
function floorRat(a: Rational): Rational { const q = a[0] >= ZERO ? a[0]/a[1] : -((-a[0]+a[1]-ONE)/a[1]); return [q, ONE]; }
function format(value: Rational, digits: number): string {
  // Negative results are legitimate (e.g. a hit value below zero). Round the
  // magnitude half-up and reapply the sign, matching Go big.Rat.FloatString
  // (half away from zero, sign kept even when the magnitude rounds to zero),
  // so both engines print the same string.
  if (value[1] <= ZERO) throw Error("nonfinite result");
  const scale = TEN ** BigInt(digits), n = (value[0] < ZERO ? -value[0] : value[0]) * scale;
  const rounded = n / value[1] + ((n % value[1]) * BigInt(2) >= value[1] ? ONE : ZERO);
  const text = rounded.toString().padStart(digits + 1, "0");
  const body = digits ? text.slice(0, -digits) + "." + text.slice(-digits) : text;
  return value[0] < ZERO ? "-" + body : body;
}
/** Round only when rigorous bounds agree. All operands use their decimal
 * representation, as in the other methods; binary floating point never decides
 * which side of a half-up boundary the result lies on. */
function formatCumulative({probability: [p, d], trials}: Cumulative, digits: number): string {
  if (trials === 0 || p === ZERO) return format([ZERO, ONE], digits);
  if (p === d) return format([ONE, ONE], digits);
  const n = BigInt(trials), q = d-p;
  // A decimal rational raised to n can equal a rounding midpoint only if
  // n <= digits+1: its reduced denominator's powers of 2/5 must divide
  // 2*10^digits. Evaluate those small powers exactly, including every tie.
  if (trials <= digits+1) {
    const denominator = d ** n;
    return format([denominator-q ** n, denominator], digits);
  }
  for (let precision = 32; ; precision *= 2) {
    const scale = TEN ** BigInt(precision);
    const ceil = (a: bigint) => (a+scale-ONE)/scale;
    let lower = q*scale/d, upper = (q*scale+d-ONE)/d;
    let low = scale, high = scale;
    for (let exponent = n; exponent > ZERO; exponent /= BigInt(2)) {
      if (exponent % BigInt(2) !== ZERO) {
        low = low*lower/scale; high = ceil(high*upper);
      }
      lower = lower*lower/scale; upper = ceil(upper*upper);
    }
    const a = format([scale-high, scale], digits), b = format([scale-low, scale], digits);
    if (a === b) return a;
    // Outward integer bounds contain the exact result. Refinement terminates
    // since the only possible exact midpoints were handled above.
  }
}
/** Trials needed for cumulative probability q: ceil(log(1-q)/log(1-p)).
 * p=0 never reaches it (infinity); p=1 reaches it in one trial. */
function trialsFor(probability: Rational, q: number): Rational | "infinity" {
  if (probability[0] === ZERO) return "infinity";
  if (probability[0] >= probability[1]) return [ONE, ONE];
  const pf = Number(probability[0]) / Number(probability[1]);
  if (pf >= 0.5) {
    const n = Math.ceil(Math.log(1 - q) / Math.log1p(-pf) - 1e-12);
    return [BigInt(Math.max(1, n)), ONE];
  }
  // Rational form so tiny probabilities stay exact in both engines:
  // n = ceil(C / (p * (1 + p/2 + p^2/3 + ... + p^6/7))), C = -log(1-q).
  const constants: Record<number, Rational> = {
    0.5: [BigInt("693147180559945309"), BigInt("1000000000000000000")],
    0.9: [BigInt("2302585092994045684"), BigInt("1000000000000000000")],
    0.99: [BigInt("4605170185988091368"), BigInt("1000000000000000000")],
  };
  let factor: Rational = [ONE, ONE];
  let power: Rational = [ONE, ONE];
  for (let k = 1; k <= 6; k++) {
    power = mul(power, probability);
    factor = add(factor, [power[0], power[1] * BigInt(k + 1)]);
  }
  const denom = mul(probability, factor);
  const ratio = mul(constants[q], [denom[1], denom[0]]);
  const n = (ratio[0] + ratio[1] - ONE) / ratio[1];
  return [n < ONE ? ONE : n, ONE];
}
function object(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw Error("expected object");
  return value as Record<string, unknown>;
}
function numeric(value: unknown): number {
  if (typeof value !== "number" || !Number.isFinite(value) || Math.abs(value) > Number.MAX_SAFE_INTEGER) throw Error("invalid numeric input");
  return value;
}
function text(value: unknown): string { if (typeof value !== "string") throw Error("invalid reference"); return value; }
function resolve(reference: unknown, inputs: Record<string, unknown>): number {
  const ref = text(reference);
  if (!ref.startsWith("input:") || !Object.hasOwn(inputs, ref.slice(6))) throw Error("missing operand");
  return numeric(inputs[ref.slice(6)]);
}
const supported = new Set(["table_lookup", "level_transition", "cumulative_probability", "expectation", "encrypt_probability", "exclusive_draw", "buff_composition", "linear_expression", "inherit_count", "declared_calculation"]);
const randomTrialMethods = new Set(["cumulative_probability", "expectation", "encrypt_probability", "exclusive_draw", "level_transition"]);
type TrialSpec =
  | { kind: "bernoulli"; probability: Rational }
  | { kind: "level_transition"; probabilities: Rational[]; expectedTrials: Rational };
const UINT64_MASK = (ONE << BigInt(64)) - ONE;
/** splitmix64. Identical arithmetic in calculation.go (uint64 overflow there,
 * explicit masking here); seed 0 yields 0xe220a8397b1dcdaf first. */
function splitmix64(seed: bigint): () => bigint {
  let state = seed & UINT64_MASK;
  return () => {
    state = (state + BigInt("0x9e3779b97f4a7c15")) & UINT64_MASK;
    let z = state;
    z = ((z ^ (z >> BigInt(30))) * BigInt("0xbf58476d1ce4e5b9")) & UINT64_MASK;
    z = ((z ^ (z >> BigInt(27))) * BigInt("0x94d049bb133111eb")) & UINT64_MASK;
    return (z ^ (z >> BigInt(31))) & UINT64_MASK;
  };
}
function parseSeed(seed: unknown): bigint | null {
  if (typeof seed !== "string" || !/^\d+$/.test(seed)) return null;
  const value = BigInt(seed);
  return value <= UINT64_MASK ? value : null;
}
/** Exact success test without floating point: draw/2^64 < n/d. */
function drawSucceeds(draw: bigint, [n, d]: Rational): boolean {
  return draw * d < n * (ONE << BigInt(64));
}

/** Create only after the loader has checked payload SHA-256. Kept separately so
 * pure tests and the engine have no dependency on fetch, crypto or the clock. */
export function createCalculationEngine(document: CalculationDocument): CalculationEngine {
  if (document.schema_version !== 1 || !document.version || !/^[a-f0-9]{64}$/.test(document.sha256)) throw Error("invalid definitions");
  const payload = JSON.parse(document.payload) as Payload;
  if (!Array.isArray(payload.rules) || !payload.rules.length || !Array.isArray(payload.parameter_sets)) throw Error("empty definitions");
  const parameters = new Map<string, Parameter>();
  for (const p of payload.parameter_sets) {
    if (p.region !== "jp" || !p.id.startsWith("jp:") || parameters.has(p.id)) throw Error("non-JP/duplicate parameters");
    parameters.set(p.id, p);
  }
  const rules = new Map<string, Rule>();
  for (const rule of payload.rules) {
    if (rules.has(rule.id) || !["ready", "blocked"].includes(rule.status) || Boolean(rule.blocked_reasons.length) !== (rule.status === "blocked")) throw Error("invalid rule");
    rules.set(rule.id, rule);
  }
  const calculate = (ruleId: string, inputs: Record<string, unknown>, equipment?: CalculationEquipment): { result: CalculationResult; spec: TrialSpec | null } => {
    const result: CalculationResult = { status: "unavailable", rule_id: ruleId, version: document.version, sha256: document.sha256, outputs: {}, reasons: [] };
    // Probability derived while computing the theoretical outputs, reused by
    // runRandomTrials so trials never re-derive it by a second path. A rule
    // whose methods disagree on the probability gets no spec (trials blocked)
    // without affecting the theoretical result.
    let spec: TrialSpec | null = null;
    let specConflict = false;
    const recordSpec = (next: TrialSpec) => {
      if (specConflict) return;
      if (!spec) { spec = next; return; }
      const same = spec.kind === "bernoulli" && next.kind === "bernoulli" &&
        spec.probability[0] * next.probability[1] === next.probability[0] * spec.probability[1];
      if (!same) { spec = null; specConflict = true; }
    };
    const rule = rules.get(ruleId);
    if (!rule) { result.reasons = ["unknown_rule"]; return { result, spec }; }
    if (rule.status !== "ready") { result.status = "blocked"; result.reasons = [...rule.blocked_reasons]; return { result, spec }; }
    try {
      object(inputs);
      const allowed = new Set(rule.inputs.map(p => p.name));
      if (Object.keys(inputs).some(key => !allowed.has(key))) throw Error("unknown_input");
      for (const port of rule.inputs) {
        // Conditionally required inputs apply only when the selector input
        // equals the declared value. An unrelated input may be absent, and
        // a supplied unrelated value is ignored rather than demanded as 0.
        const applicable = port.required === true ||
          (port.required_when !== undefined && inputs[port.required_when.input] === port.required_when.equals);
        if (!applicable) continue;
        if (!Object.hasOwn(inputs, port.name)) throw Error("missing_input");
        if (port.default !== null) throw Error("invalid_input");
        if (port.type === "string") {
          const value = inputs[port.name];
          const values = port.repeated ? value : [value];
          if (!Array.isArray(values) || values.some(v => typeof v !== "string" || !v.trim()) || new Set(values).size !== values.length) throw Error("invalid_input");
          continue;
        }
        const value = numeric(inputs[port.name]);
        if (!["integer", "decimal"].includes(port.type) || port.repeated || (port.type === "integer" && !Number.isSafeInteger(value)) ||
            !port.range || (port.range.min !== null && value < port.range.min) || (port.range.max !== null && value > port.range.max)) throw Error("invalid_input");
      }
      for (const p of rule.prerequisites) {
        if (p.status !== "required") throw Error("unknown_premise");
        if (p.condition.type === "less_than_or_equal") {
          if (resolve(p.condition.left, inputs) > resolve(p.condition.right, inputs)) throw Error("reversed_range");
        } else if (p.condition.type === "equal_or_absent" || p.condition.type === "absent_together") {
          const left = resolve(p.condition.left, inputs), right = resolve(p.condition.right, inputs), absent = p.condition.absent;
          if (!Number.isSafeInteger(absent)) throw Error("unknown_premise");
          const holds = p.condition.type === "equal_or_absent"
            ? left === absent || left === right
            : (left === absent) === (right === absent);
          if (!holds) throw Error("premise_not_met");
        } else if (!["independent_constant_probability", "mode_applicability", "same_block_exclusive", "definition", "empty_repeated"].includes(p.condition.type)) throw Error("unknown_premise");
      }
    } catch { result.status = "invalid_input"; result.reasons = ["invalid_input"]; return { result, spec }; }
    try {
      // Missing context fails closed even for callers outside the chat UI.
      const equipmentParameters = rule.methods.flatMap(m => m.parameter_refs.map(ref => parameters.get(ref)))
        .filter(p => p?.values.type === "equipment_enhancement");
      if (equipmentParameters.length) {
        let reason = "";
        if (!equipment || !equipment.slot) reason = "equipment_required";
        else if (!["武器", "鎧"].includes(equipment.slot)) reason = "equipment_not_supported";
        else if (!Number.isSafeInteger(equipment.level) || equipment.level <= 0) reason = "equipment_required";
        else if (equipmentParameters.some(p => !Number.isSafeInteger(p!.values.equipment_level) || Number(p!.values.equipment_level) <= 0 || p!.values.equipment_level !== equipment.level)) reason = "equipment_level_unavailable";
        if (reason) { result.status = "blocked"; result.reasons = [reason]; return { result, spec }; }
      }
      // A ready assumption-based rule is an unknown premise: the generated
      // document validator (calc_definitions.py) rejects it, so neither
      // engine computes it even if such a document is delivered.
      if (rule.assumption || !rule.methods.length || !rule.prerequisites.length) throw Error("unknown_premise");
      const outputs = new Map<string, Rational | Cumulative | Map<string, Rational> | "infinity">();
      for (const method of rule.methods) {
        if (!supported.has(method.type) || method.formula_refs.length) throw Error("unsupported_method");
        const b = object(method.bindings);
        for (const ref of method.parameter_refs) {
          const p = parameters.get(ref);
          if (!p || p.rule_id !== rule.id || p.status !== "ready" || !["confirmed", "observed"].includes(p.confidence) || Object.values(p.field_confidence).some(v => !["confirmed", "observed"].includes(v || ""))) throw Error("unverified_parameters");
        }
        if (method.type === "cumulative_probability" || method.type === "expectation") {
          if (method.parameter_refs.length) throw Error("invalid_probability_method");
          const p = resolve(b.probability, inputs);
          if (p < 0 || p > 1) throw Error("invalid_probability");
          recordSpec({ kind: "bernoulli", probability: rational(p) });
          if (method.type === "expectation") {
            if (b.distribution !== "geometric" || b.zero_probability !== "infinity") throw Error("unsupported_expectation");
            const [n,d] = rational(p); outputs.set(text(b.output), p === 0 ? "infinity" : [d,n]);
          } else {
            const n = resolve(b.trials, inputs);
            if (!Number.isSafeInteger(n) || n < 0) throw Error("invalid_trials");
            outputs.set(text(b.output), {probability:rational(p), trials:n});
            const extra = b.extra_outputs as string[] | undefined;
            if (extra) {
              if (extra.length !== 6) throw Error("invalid_extra_outputs");
              outputs.set(extra[0], mul(rational(p), [BigInt(n), ONE]));
              outputs.set(extra[1], trialsFor(rational(p), 0.5));
              outputs.set(extra[2], trialsFor(rational(p), 0.9));
              outputs.set(extra[3], trialsFor(rational(p), 0.99));
              const cost = inputs.cost_per_trial, budget = inputs.budget;
              const affordable = typeof cost === "number" && typeof budget === "number" && cost > 0
                ? Math.floor(budget / cost) : 0;
              outputs.set(extra[4], [BigInt(affordable), ONE]);
              outputs.set(extra[5], {probability:rational(p), trials:affordable});
            }
          }
        } else if (method.type === "linear_expression") {
          if (method.parameter_refs.length) throw Error("invalid_linear");
          let sum: Rational = [ZERO, ONE];
          for (const term of b.terms as {input: string; coefficient: number}[]) {
            const v = resolve(term.input, inputs);
            if (!Number.isSafeInteger(v) || !Number.isSafeInteger(term.coefficient)) throw Error("invalid_linear");
            sum = add(sum, [BigInt(v) * BigInt(term.coefficient), ONE]);
          }
          outputs.set(text(b.output), sum);
        } else if (method.type === "inherit_count") {
          if (method.parameter_refs.length) throw Error("invalid_inherit");
          const kind = resolve(b.kind, inputs);
          let count: number;
          if (kind === 0) {
            const successes = resolve(b.current_successes, inputs);
            const total = resolve(b.enchant_total, inputs);
            const targetLevel = resolve(b.target_level, inputs);
            if (![successes, total, targetLevel].every(v => Number.isSafeInteger(v) && v >= 0)) throw Error("invalid_inherit");
            count = successes <= 1 ? 1 + (total >= 19 ? 1 : 0)
              : successes + (total >= 25 + (successes - 2) * 6 ? 1 : 0);
            if (targetLevel >= 301) count *= 2;
          } else if (kind === 1) {
            const stage = resolve(b.enhancement_stage, inputs);
            if (!Number.isSafeInteger(stage) || stage < 1 || stage > 11) throw Error("inherit_not_possible");
            count = stage <= 8 ? 1 : stage <= 10 ? 2 : 3;
          } else throw Error("invalid_inherit_kind");
          outputs.set(text(b.output), [BigInt(count), ONE]);
          const extra = b.extra_outputs as string[] | undefined;
          if (extra) {
            let inherited = 0, distance = 0;
            if (kind === 0) {
              const value = inputs.current_enchant_value === undefined ? 0 : numeric(inputs.current_enchant_value);
              const isEffect = inputs.is_effect === undefined ? 0 : numeric(inputs.is_effect);
              inherited = isEffect === 1 && resolve(b.target_level, inputs) >= 301 ? Math.floor(value * 70 / 100) : value;
              const successes = resolve(b.current_successes, inputs), total = resolve(b.enchant_total, inputs);
              const threshold = successes <= 1 ? 19 : 25 + (successes - 2) * 6;
              distance = Math.max(0, threshold - total);
            } else {
              inherited = resolve(b.enhancement_stage, inputs);
            }
            outputs.set(extra[0], [BigInt(inherited), ONE]);
            outputs.set(extra[1], [BigInt(distance), ONE]);
          }
        } else if (method.type === "declared_calculation") {
          if (method.parameter_refs.length > 1) throw Error("invalid_declared");
          const formula = text(b.formula), bound = object(b.inputs), table = object(b.table);
          const names = b.outputs as string[];
          const inp = (key: string) => rational(resolve(bound[key], inputs));
          const num = (key: string) => resolve(bound[key], inputs);
          const set = (i: number, v: Rational) => outputs.set(names[i], v);
          const combatBuffs = (): {attack: number; final: number} => {
            const selected = inputs.combat_buffs as string[] | undefined;
            if (!selected || !selected.length) return {attack: 0, final: 0};
            const parameter = parameters.get(method.parameter_refs[0]);
            const categories = parameter?.values.categories as {category: string; cap_percent: number | null; buffs: {name: string; add_percent: number; exclusive_group?: string}[]}[] | undefined;
            if (!categories) throw Error("combat_buffs_unresolved");
            const sums = new Map<string, number>(), usedGroups = new Set<string>(), seen = new Set<string>();
            for (const name of selected) {
              if (seen.has(name)) throw Error("buff_conflict_or_unknown");
              seen.add(name);
              const found = categories.flatMap(c => c.buffs.filter(b => b.name === name).map(b => ({category: c, buff: b})));
              if (found.length !== 1) throw Error("buff_conflict_or_unknown");
              const {category, buff} = found[0];
              for (const letter of buff.exclusive_group || "") {
                const key = category.category + ":" + letter;
                if (usedGroups.has(key)) throw Error("buff_conflict_or_unknown");
                usedGroups.add(key);
              }
              if (!Number.isSafeInteger(buff.add_percent) || buff.add_percent < 0) throw Error("invalid_buff_percent");
              sums.set(category.category, (sums.get(category.category) || 0) + buff.add_percent);
            }
            let attack = 0, final = 0;
            for (const category of categories) {
              const capped = Math.min(sums.get(category.category) || 0, category.cap_percent ?? Number.MAX_SAFE_INTEGER);
              if (category.category.startsWith("attack_")) attack += capped;
              else if (category.category === "final_damage") final += capped;
              else if (sums.has(category.category)) throw Error("buff_not_damage");
            }
            return {attack, final};
          };
          if (formula === "damage_coefficient" || formula === "damage_estimate") {
            set(0, mul(mul(inp("power_percent"), inp("critical_percent")), [ONE, BigInt(100)]));
            if (formula === "damage_estimate" && num("calculation_kind") === 1) {
              const trunc2 = (q: Rational): Rational => [q[0] * BigInt(100) / q[1], BigInt(100)];
              const d = trunc2(add(mul(mul(inp("power_percent"), [ONE, BigInt(100)]), add([ONE, ONE], mul(inp("skill_increase_percent"), [ONE, BigInt(100)]))), mul(inp("skill_fixed_percent"), [ONE, BigInt(100)])));
              const f = trunc2(mul(mul(inp("critical_percent"), [ONE, BigInt(100)]), add([ONE, ONE], mul(inp("critical_increase_percent"), [ONE, BigInt(100)]))));
              const elem = Math.min(Math.max(num("element_difference"), 0), 80);
              const iMul: Rational = [BigInt(100000 + elem * 625), BigInt(100000)];
              const hMul: Rational = num("combo") === 1 ? [BigInt(115), BigInt(100)] : [ONE, ONE];
              const base = Math.max(num("attack_power") - num("defense"), 0);
              let per: Rational = [BigInt(base), ONE];
              const buff = combatBuffs();
              buff.attack = Math.min(290, buff.attack + (inputs.attack_damage_percent === undefined ? 0 : numeric(inputs.attack_damage_percent)));
              buff.final = Math.min(45, buff.final + (inputs.final_damage_percent === undefined ? 0 : numeric(inputs.final_damage_percent)));
              for (const m of [d, f, iMul, hMul, mul(inp("other_multiplier_percent"), [ONE, BigInt(100)]), [BigInt(100 + buff.attack), BigInt(100)] as Rational, [BigInt(100 + buff.final), BigInt(100)] as Rational]) per = mul(per, m);
              const perHit = floorRat(per);
              const hits = num("hits");
              const total = add(mul(perHit, [BigInt(hits), ONE]), [BigInt(Math.floor(num("weapon_additional_total") / hits) * hits), ONE]);
              set(1, perHit); set(2, total);
              set(3, mul(mul(inp("power_percent"), inp("critical_percent")), [BigInt(hits), BigInt(100)]));
              const noncrit = f[0] === ZERO ? perHit : floorRat(divRat(per, f));
              set(4, noncrit);
              const critRate = inputs.critical_rate_percent === undefined ? [BigInt(100), ONE] as Rational : inp("critical_rate_percent");
              const weaponAdd = Math.floor(num("weapon_additional_total") / hits) * hits;
              const noncritTotal = add(mul(noncrit, [BigInt(hits), ONE]), [BigInt(weaponAdd), ONE]);
              set(5, add(noncritTotal, mul(divRat(critRate, [BigInt(100), ONE]), add(total, mul(noncritTotal, [-ONE, ONE])))));
              const targetTotal = inputs.target_total_damage === undefined ? 0 : num("target_total_damage");
              const denom = mul(mul(d, f), mul(iMul, mul(hMul, mul(mul(inp("other_multiplier_percent"), [ONE, BigInt(100)]), mul([BigInt(100 + buff.attack), BigInt(100)] as Rational, [BigInt(100 + buff.final), BigInt(100)] as Rational)))));
              const neededBase = targetTotal <= weaponAdd || denom[0] === ZERO ? [ZERO, ONE] as Rational
                : divRat([BigInt(targetTotal - weaponAdd), BigInt(hits)], denom);
              const needed = targetTotal === 0 ? [ZERO, ONE] as Rational : add(neededBase, [BigInt(num("defense")), ONE]);
              set(6, [needed[0] / needed[1] + (needed[0] % needed[1] === ZERO ? ZERO : ONE), ONE]);
            } else {
              set(3, mul(mul(inp("power_percent"), inp("critical_percent")), [ONE, BigInt(100)]));
            }
          } else if (formula === "weapon_damage") {
            const series = (table.series as string[][])[num("series")];
            const bands = (table.bands as Record<string, string[][]>)[String(num("stage"))];
            const fixed = (table.fixed as Record<string, string> | undefined)?.[String(num("stage"))];
            if (!series || (!bands && !fixed)) throw Error("invalid_weapon");
            const correction = floorRat(add(mul(inp("main_stat"), rational(series[0])), mul(inp("sub_stat"), rational(series[1]))));
            const apply = (mult: Rational) => { const v = floorRat(mul(correction, mult)); return v[0] % BigInt(2) !== ZERO ? [v[0]-ONE, ONE] as Rational : v; };
            // Optional own damage: which band it falls in (0=lowest ..
            // 4=highest, 5=outside any band or no band below +12,
            // -1=not entered).
            const ownBand = (bandValues: Rational[] | null): Rational => {
              if (inputs.own_damage === undefined) return [-ONE, ONE];
              const own = num("own_damage");
              if (!bandValues) return [BigInt(5), ONE];
              for (let band = 0; band < 5; band++) {
                const lo = Number(bandValues[band * 2][0]), hi = Number(bandValues[band * 2 + 1][0]);
                if (own >= lo && own <= hi) return [BigInt(band), ONE];
              }
              return [BigInt(5), ONE];
            };
            if (fixed) {
              const value = apply(rational(fixed));
              for (let i = 0; i < 13; i++) set(i, value);
              set(13, ownBand(null));
            } else if (bands) {
              // +12〜+15: 強化定数は区分内で整数一様。倍率は定数/5。
              let expected: Rational = [ZERO, ONE];
              const bandValues: Rational[] = [];
              for (const [prob, lo, hi] of [...bands].reverse()) {
                const loK = Math.round(Number(lo) * 5), hiK = Math.round(Number(hi) * 5);
                bandValues.push(apply([BigInt(loK), BigInt(5)]), apply([BigInt(hiK), BigInt(5)]));
                let sum: Rational = [ZERO, ONE];
                for (let k = loK; k <= hiK; k++) sum = add(sum, apply([BigInt(k), BigInt(5)]));
                expected = add(expected, mul(rational(prob), mul(sum, [ONE, BigInt(hiK - loK + 1)])));
              }
              set(0, expected);
              set(1, bandValues[0]);
              set(2, bandValues[bandValues.length - 1]);
              bandValues.forEach((value, i) => set(3 + i, value));
              set(13, ownBand(bandValues));
            }
            const expectedFor = (stage: number): Rational => {
              const stageBands = (table.bands as Record<string, string[][]>)[String(stage)];
              const stageFixed = (table.fixed as Record<string, string> | undefined)?.[String(stage)];
              if (stageFixed) return apply(rational(stageFixed));
              if (!stageBands) return [ZERO, ONE];
              let sum: Rational = [ZERO, ONE];
              for (const [prob, lo, hi] of stageBands) {
                const loK = Math.round(Number(lo) * 5), hiK = Math.round(Number(hi) * 5);
                let bandSum: Rational = [ZERO, ONE];
                for (let k = loK; k <= hiK; k++) bandSum = add(bandSum, apply([BigInt(k), BigInt(5)]));
                sum = add(sum, mul(rational(prob), mul(bandSum, [ONE, BigInt(hiK - loK + 1)])));
              }
              return sum;
            };
            const stage = num("stage");
            const expected = expectedFor(stage);
            const hits = inputs.hits === undefined ? 1 : num("hits");
            const link = inputs.soul_link_percent === undefined ? [ONE, ONE] as Rational
              : add([ONE, ONE], mul(rational(inputs.soul_link_percent as number), [ONE, BigInt(100)]));
            const totalExpected = mul(expected, link);
            set(14, floorRat(divRat(totalExpected, [BigInt(Math.max(1, hits)), ONE])));
            set(15, totalExpected);
            const nextExpected = stage < 15 ? expectedFor(stage + 1) : expected;
            set(16, nextExpected);
            set(17, add(nextExpected, mul(expected, [-ONE, ONE])));
          } else if (formula === "one_kill") {
            const perHit = num("mode") === 0 ? inp("eta_cap_per_hit") : inp("measured_per_hit");
            const base = add(mul(perHit, inp("hits")), inp("weapon_additional"));
            const buff = num("use_combat_buffs") === 1 ? combatBuffs() : {attack: 0, final: 0};
            const buffPercent: Rational = [BigInt((100 + buff.attack) * (100 + buff.final) - 10000), BigInt(100)];
            const correction = add(inp("correction_percent"), buffPercent);
            const total = add(base, floorRat(mul(base, mul(correction, [ONE, BigInt(100)]))));
            set(0, total);
            set(1, total[0] * rational(num("enemy_hp"))[1] >= rational(num("enemy_hp"))[0] * total[1] ? [ONE, ONE] : [ZERO, ONE]);
            const required = add(inp("enemy_hp"), mul(inp("weapon_additional"), [-ONE, ONE]));
            set(2, mul(required, [ONE, BigInt(Math.max(1, num("hits")))]));
            const hp = inp("enemy_hp");
            const diff = add(total, mul(hp, [-ONE, ONE]));
            set(3, diff[0] < ZERO ? mul(diff, [-ONE, ONE]) : [ZERO, ONE]);
            set(4, hp[0] === ZERO ? [ZERO, ONE] : mul(divRat(diff, hp), [BigInt(100), ONE]));
            set(5, base[0] === ZERO ? [ZERO, ONE] : mul(add(divRat(hp, base), [-ONE, ONE]), [BigInt(100), ONE]));
          } else if (formula === "redistribution") {
            const level = num("level");
            let points = 0;
            for (const [from, to, per] of table.intervals as number[][]) {
              const hi = Math.min(level, to);
              if (hi >= from) points += (hi - from + 1) * per;
            }
            const total = points + num("bonus_points");
            set(0, [BigInt(total), ONE]);
            set(1, [BigInt(total - num("allocated_points")), ONE]);
            set(2, [BigInt(points), ONE]);
            set(3, [BigInt(Math.max(0, num("allocated_points") - total)), ONE]);
            const typeChange = inputs.type_change === undefined ? 0 : num("type_change");
            const useScroll = inputs.use_scroll === undefined ? 0 : num("use_scroll");
            const costPoints = useScroll === 1 ? 50000 : level <= 309 ? 0 : typeChange === 1 ? 12493 : 9610;
            set(4, [BigInt(costPoints), ONE]);
          } else if (formula === "hammer_reroll") {
            // ロックしていない全スロットが設定確率で選び直され、種類も変わり得る。
            // 帯内の値は等確率。武器/盾とその他部位で表が異なる。
            const kindIndex = num("target_kind");
            const target = num("target_value"), slots = num("slot_count");
            const lockCount = inputs.lock_count === undefined ? 0 : num("lock_count");
            const kinds = table.kinds as [number, [number, number, string][]][];
            const kind = kinds[kindIndex];
            if (!kind || slots < 1 || slots > 10 ||
                lockCount < 0 || lockCount > 9 || lockCount + slots > 10) throw Error("invalid_hammer_input");
            let perSlot: Rational = [ZERO, ONE];
            for (const [lo, hi, prob] of kind[1]) {
              const favorable = Math.max(0, hi - Math.max(lo, target) + 1);
              if (favorable > 0) perSlot = add(perSlot, mul(rational(prob), [BigInt(favorable), BigInt(hi - lo + 1)]));
            }
            let miss: Rational = [ONE, ONE];
            const missOne = sub([ONE, ONE], perSlot);
            for (let i = 0; i < slots; i++) miss = mul(miss, missOne);
            const anySlot = sub([ONE, ONE], miss);
            const hammers = Math.ceil((lockCount + 1) / 2), seed = (lockCount + 1) * 1000000;
            set(0, perSlot); set(1, anySlot);
            if (anySlot[0] === ZERO) {
              set(2, "infinity" as unknown as Rational);
              set(5, "infinity" as unknown as Rational);
              set(6, "infinity" as unknown as Rational);
            } else {
              const trials: Rational = [anySlot[1], anySlot[0]];
              set(2, trials);
              set(5, mul(trials, [BigInt(hammers), ONE]));
              set(6, mul(trials, [BigInt(seed), ONE]));
            }
            set(3, [BigInt(hammers), ONE]); set(4, [BigInt(seed), ONE]);
          } else if (formula === "relic_success") {
            const seriesIndex = num("series") * 10 + num("stage");
            const diff = num("difficulty") - seriesIndex;
            const percent = diff <= -3 ? 0 : diff <= -1 ? 10 : diff <= 2 ? 20 : 16 + 2 * diff;
            if (percent <= 0) throw Error("relic_success_zero");
            const kinds = num("remaining_kinds");
            set(0, [BigInt(percent), ONE]);
            set(1, [BigInt(100), BigInt(percent)]);
            set(2, [BigInt(100 * kinds), BigInt(percent)]);
            const specific: Rational = [BigInt(percent), BigInt(100 * kinds)];
            set(3, trialsFor(specific, 0.5) as Rational);
            set(4, trialsFor(specific, 0.9) as Rational);
            const remainingTotal = inputs.remaining_total === undefined ? 0 : num("remaining_total");
            const expectedAll: Rational = [BigInt(100 * remainingTotal), BigInt(percent)];
            set(5, expectedAll);
            const costPerTrial = inputs.cost_per_trial === undefined ? 0 : num("cost_per_trial");
            set(6, mul(expectedAll, [BigInt(costPerTrial), ONE]));
            const costs = num("series") === 0 ? (table.shincho_costs as number[][])[num("stage") - 1] : [0, 0, 0, 0];
            set(7, [BigInt(costs[0]), ONE]); set(8, [BigInt(costs[1]), ONE]);
            set(9, [BigInt(costs[2]), ONE]); set(10, [BigInt(costs[3]), ONE]);
          } else if (formula === "encrypt_optimization") {
            const scrolls = table.scrolls as [number, string, number][];
            // 1回のエンチャント上昇値は呪文書の種類と段階で決まる固定値であり、
            // 任意の値を無限に上げられる前提にはしない。在庫・予算・期間は後追い。
            // MRとINTのように異なる能力値の呪文書を組み合わせられるため、
            // 種類が一致しないこと自体はエラーにしない。
            const statPlan = (prefix: string) => {
              const scroll = scrolls[num(prefix + "scroll_kind")];
              if (!scroll) throw Error("invalid_scroll_kind");
              const [gain, rateText, consumable] = scroll;
              const currentKind = num(prefix + "current_scroll_kind");
              const scrollStat = num(prefix + "scroll_stat"), currentStat = num(prefix + "current_scroll_stat");
              if (scrollStat < 0 || scrollStat > 4 || currentStat < 0 || currentStat > 5 ||
                  currentKind < 0 || currentKind > 5 ||
                  (currentKind === 5) !== (currentStat === 5)) throw Error("scroll_stat_mismatch");
              const current = num(prefix + "current_value"), target = num(prefix + "target_value"), cap = num(prefix + "cap_value");
              if (current > cap) throw Error("current_over_cap");
              const effectiveTarget = Math.min(target, cap);
              const enchants = current >= effectiveTarget ? 0 : Math.ceil((effectiveTarget - current) / gain);
              const reached = Math.min(cap, current + enchants * gain);
              const trials = mul([BigInt(enchants), ONE], divRat([ONE, ONE], rational(rateText)));
              const cost = consumable ? mul(trials, inp(prefix + "scroll_price")) : (enchants > 0 ? inp(prefix + "scroll_price") : [ZERO, ONE] as Rational);
              const truncated = Math.max(0, current + enchants * gain - cap);
              const lastMinGain = enchants === 0 ? 0 : Math.max(0, effectiveTarget - (current + (enchants - 1) * gain));
              return {enchants, reached, trials, cost, truncated, lastMinGain, feasible: reached >= target ? 1 : 0};
            };
            const primary = statPlan("");
            const secondEnabled = inputs.second_enabled === undefined ? 0 : num("second_enabled");
            if (secondEnabled !== 0 && secondEnabled !== 1) throw Error("invalid_second_enabled");
            const second = secondEnabled === 1 ? statPlan("second_")
              : {enchants: 0, reached: 0, trials: [ZERO, ONE] as Rational, cost: [ZERO, ONE] as Rational, truncated: 0, lastMinGain: 0, feasible: 1};
            const mixMax = 4; // 合成回数上限はどの装備でも4で固定
            if (num("mix_count") < 1 || num("mix_count") > mixMax) throw Error("invalid_mix_count");
            let mix = num("mix_count"), increments = 0;
            for (let i = 0; i < primary.enchants + second.enchants; i++) {
              if (mix >= mixMax) { mix--; increments++; }
              mix++;
            }
            const finalMix = mix, used = increments;
            const feasible = primary.feasible;
            const scrollTrials = add(primary.trials, second.trials);
            const scrollCost = add(primary.cost, second.cost);
            let bianuTrials: Rational = [ZERO, ONE];
            for (let i = 0; i < used; i++) {
              const step = Math.min(num("current_successes") + i, 12);
              bianuTrials = add(bianuTrials, [BigInt(20000), BigInt(14 - step)]);
            }
            const discountFee = (fee: number) => num("discount") === 1 ? Math.floor(fee * 4 / 5) : fee;
            const bianuFee = Math.max(discountFee(num("bianu_fee")), Number(table.bianu_min_fee));
            const bianuSeed = mul(bianuTrials, [BigInt(bianuFee), ONE]);
            const etaAvailable = num("eta_eligible") === 1 ? 1 : 0;
            const etaTrials: Rational = etaAvailable ? [BigInt(used * 100), ONE] : [ZERO, ONE];
            const etaSeed = etaAvailable ? mul(etaTrials, [BigInt(discountFee(num("eta_fee")) + Number(table.eta_scroll_seed)), ONE]) : [ZERO, ONE] as Rational;
            const etaElso = etaAvailable ? mul(etaTrials, [BigInt(Number(table.eta_scroll_elso) + Math.ceil(discountFee(num("eta_fee")) * 3 / 20000)), ONE]) : [ZERO, ONE] as Rational;
            const recommended = used === 0 ? 0 : (!etaAvailable || bianuSeed[0] * etaSeed[1] <= etaSeed[0] * bianuSeed[1] ? 1 : 2);
            const seedDiff = etaAvailable ? add(bianuSeed, mul(etaSeed, [-ONE, ONE])) : [ZERO, ONE] as Rational;
            set(0, [BigInt(primary.enchants), ONE]); set(1, [BigInt(increments), ONE]); set(2, [BigInt(primary.reached), ONE]);
            set(3, scrollTrials); set(4, scrollCost); set(5, bianuTrials); set(6, bianuSeed);
            set(7, [BigInt(etaAvailable), ONE]); set(8, etaTrials); set(9, etaSeed); set(10, etaElso);
            set(11, [BigInt(recommended), ONE]); set(12, seedDiff);
            set(13, [BigInt(finalMix), ONE]); set(14, [BigInt(feasible), ONE]);
            set(15, [BigInt(primary.truncated), ONE]); set(16, [BigInt(primary.lastMinGain), ONE]);
            set(17, [BigInt(second.enchants), ONE]); set(18, [BigInt(second.reached), ONE]);
            set(19, [BigInt(second.feasible), ONE]); set(20, [BigInt(second.truncated), ONE]);
            set(21, [BigInt(second.lastMinGain), ONE]);
            const bianuTotal = add(bianuSeed, scrollCost);
            const etaTotal = etaAvailable ? add(etaSeed, scrollCost) : [ZERO, ONE] as Rational;
            set(22, bianuTotal); set(23, etaTotal);
            set(24, recommended === 2 ? etaTotal : bianuTotal);
          } else if (formula === "equipment_materials") {
            const parameter = parameters.get(method.parameter_refs[0]);
            const recipes = parameter?.values.recipes as {name: string; route_type?: string; materials: {name: string; quantity: number}[]}[] | undefined;
            const recipe = recipes?.find(r => r.name === inputs.recipe_name);
            if (!recipe) throw Error("unknown_recipe");
            const craftCount = inputs.craft_count === undefined ? 1 : num("craft_count");
            if (!Number.isSafeInteger(craftCount) || craftCount < 1) throw Error("invalid_craft_count");
            const required = new Map<string, Rational>();
            for (const m of recipe.materials) required.set(m.name, [BigInt(m.quantity * craftCount), ONE]);
            outputs.set(names[0], required);
            outputs.set(names[3], [BigInt(recipe.materials.length), ONE]);
            outputs.set(names[4], [BigInt(recipe.materials.reduce((sum, m) => sum + m.quantity * craftCount, 0)), ONE]);
            outputs.set(names[5], [BigInt(recipe.route_type === "evolution" ? craftCount : 0), ONE]);
            if (num("calculation_kind") === 1) {
              const owned = new Map<string, number>();
              for (const entry of inputs.owned_materials as string[]) {
                const [name, qty] = entry.split("=");
                if (!name || !/^\d+$/.test(qty || "")) throw Error("invalid_owned");
                owned.set(name, Number(qty));
              }
              const shortage = new Map<string, Rational>();
              const surplus = new Map<string, Rational>();
              for (const m of recipe.materials) {
                shortage.set(m.name, [BigInt(Math.max(0, m.quantity * craftCount - (owned.get(m.name) || 0))), ONE]);
                surplus.set(m.name, [BigInt(Math.max(0, (owned.get(m.name) || 0) - m.quantity * craftCount)), ONE]);
              }
              outputs.set(names[1], shortage);
              outputs.set(names[2], surplus);
            }
          } else if (formula === "hit_value") {
            const opt = (key: string, fallback = 0) => inputs[key] === undefined ? fallback : num(key);
            const skill = inputs.skill_hit === undefined ? 0 : num("skill_hit") + 15;
            const inner = num("final_dex") + num("hit_correction") + skill
              + opt("dependency_bonus") - opt("dependency_penalty") + opt("hit_p_increase");
            const ratio = opt("hit_ratio_percent", 100);
            const hitP = Math.floor(inner * ratio / 100) + opt("random_option");
            set(0, [BigInt(hitP), ONE]);
            if (Object.hasOwn(inputs, "enemy_agi_total")) {
              const agi = num("enemy_agi_total");
              if (!Number.isSafeInteger(agi) || agi < 0) throw Error("invalid_agi");
              // 回避P = floor(15 + AGI合計 × 1.2 + 回避補正), 必中命中P = 回避P + 100
              const evasion = Math.floor((150 + agi * 12) / 10) + opt("enemy_evasion_correction");
              set(1, [BigInt(evasion), ONE]);
              set(2, [BigInt(evasion + 100), ONE]);
              set(3, [BigInt(hitP - evasion), ONE]);
              const shortfall = Math.max(0, evasion + 100 - hitP);
              set(4, [BigInt(shortfall), ONE]);
              set(5, [BigInt(ratio > 0 ? Math.ceil(shortfall * 100 / ratio) : shortfall), ONE]);
            }
          } else if (formula === "material_shortage") {
            const required = num("required_count"), owned = num("owned_count");
            set(0, [BigInt(Math.max(0, required - owned)), ONE]);
            set(1, [BigInt(Math.max(0, owned - required)), ONE]);
          } else throw Error("unknown_declared_formula");
        } else if (method.type === "encrypt_probability" || method.type === "exclusive_draw" || method.type === "buff_composition") {
          if (method.parameter_refs.length !== 1) throw Error("invalid_parameter_method");
          const parameter = parameters.get(method.parameter_refs[0])!;
          const values = parameter.values;
          if (method.type === "encrypt_probability") {
            const modes = object(values.modes);
            const modeNames = ["ビアヌのインクリ", "エタインクリ", "ロードのインクリ", "加護のインクリ", "祝福のインクリ", "王室のインクリ"];
            const mode = modeNames[resolve(b.mode, inputs)];
            if (!mode) throw Error("invalid_mode");
            const modeData = object(modes[mode]);
            const rows = modeData.rows as Record<string, unknown>[];
            const successes = resolve(b.current_successes, inputs);
            const row = rows.filter(r => numeric(r.stage) <= successes).at(-1);
            if (!row) throw Error("uncovered_stage");
            const probability = rational(text(row.probability));
            if (probability[0] <= ZERO || probability[0] > probability[1]) throw Error("invalid_probability");
            recordSpec({ kind: "bernoulli", probability });
            const trials = resolve(b.trials, inputs);
            if (!Number.isSafeInteger(trials) || trials < 0) throw Error("invalid_trials");
            const names = b.outputs as string[];
            outputs.set(names[0], probability);
            outputs.set(names[1], {probability, trials});
            outputs.set(names[2], [probability[1], probability[0]]);
            if (names.length >= 6) {
              outputs.set(names[3], trialsFor(probability, 0.5));
              outputs.set(names[4], trialsFor(probability, 0.9));
              outputs.set(names[5], trialsFor(probability, 0.99));
            }
            if (names.length === 8) {
              const cap = typeof modeData.protection_cap === "number" ? modeData.protection_cap : 0;
              const scrolls = inputs.protection_scrolls === undefined ? 0 : numeric(inputs.protection_scrolls);
              if (!Number.isSafeInteger(scrolls) || scrolls < 0) throw Error("invalid_protection_scrolls");
              const destruction = modeData.destruction_on_failure === true
                ? mul(add([ONE, ONE], mul(probability, [-ONE, ONE])), [BigInt(100 - Math.min(scrolls, cap)), BigInt(100)])
                : [ZERO, ONE] as Rational;
              outputs.set(names[6], destruction);
              outputs.set(names[7], [BigInt(cap), ONE]);
            }
          } else if (method.type === "exclusive_draw") {
            const existing = inputs[text(b.existing).slice(6)] as string[];
            if (!Array.isArray(existing)) throw Error("existing_options_unresolved");
            const target = inputs[text(b.target).slice(6)];
            if (existing.includes(target as string)) throw Error("target_already_existing");
            const allRows = values.rows as Record<string, unknown>[];
            const targetBand = inputs.target_band === undefined ? 0 : numeric(inputs.target_band);
            if (![0, 1, 2].includes(targetBand)) throw Error("invalid_target_band");
            const targetRows = allRows.filter(r => r.name === target);
            const rows = targetRows.filter((_, index) => targetBand === 0 || (targetBand === 1 ? index >= 1 : index >= 2));
            if (!rows.length) throw Error("unknown_option");
            let targetProbability: Rational = [ZERO, ONE];
            for (const row of rows) targetProbability = add(targetProbability, rational(text(row.probability)));
            let excluded: Rational = [ZERO, ONE];
            for (const name of existing) {
              const matched = allRows.filter(r => r.name === name);
              if (!matched.length) throw Error("unknown_existing_option");
              for (const row of matched) excluded = add(excluded, rational(text(row.probability)));
            }
            const rest = add([ONE, ONE], mul(excluded, [-ONE, ONE]));
            if (rest[0] <= ZERO) throw Error("existing_options_unresolved");
            const probability = divRat(targetProbability, rest);
            if (probability[0] <= ZERO || probability[0] > probability[1]) throw Error("invalid_probability");
            recordSpec({ kind: "bernoulli", probability });
            const trials = resolve(b.trials, inputs);
            if (!Number.isSafeInteger(trials) || trials < 0) throw Error("invalid_trials");
            const names = b.outputs as string[];
            outputs.set(names[0], probability);
            outputs.set(names[1], {probability, trials});
            outputs.set(names[2], [probability[1], probability[0]]);
            if (names.length >= 6) {
              outputs.set(names[3], trialsFor(probability, 0.5));
              outputs.set(names[4], trialsFor(probability, 0.9));
              outputs.set(names[5], trialsFor(probability, 0.99));
            }
            if (names.length === 9) {
              const resetKind = inputs.reset_kind === undefined ? 0 : numeric(inputs.reset_kind);
              if (![0, 1].includes(resetKind)) throw Error("invalid_reset_kind");
              const expectedBooks: Rational = [probability[1], probability[0]];
              outputs.set(names[6], expectedBooks);
              outputs.set(names[7], mul(expectedBooks, [BigInt(resetKind === 0 ? 90 : 200), ONE]));
              outputs.set(names[8], [BigInt(resetKind === 0 ? 150000000 : 0), ONE]);
            }
          } else {
            const selected = inputs[text(b.buffs).slice(6)] as string[];
            if (!Array.isArray(selected) || !selected.length) throw Error("no_buffs");
            const blocks = values.blocks as {block: string; buffs: {name: string; add_percent: number}[]}[];
            let total = 0;
            const usedBlocks = new Set<string>();
            for (const name of selected) {
              const found = blocks.flatMap(block => block.buffs.filter(buff => buff.name === name).map(buff => ({block: block.block, buff})));
              if (found.length !== 1 || usedBlocks.has(found[0].block)) throw Error("buff_conflict_or_unknown");
              usedBlocks.add(found[0].block);
              // add_percent is a validated non-negative integer; keep the
              // multiplier an exact rational (100 + total) / 100 instead of
              // routing it through binary floating point.
              if (!Number.isSafeInteger(found[0].buff.add_percent) || found[0].buff.add_percent < 0) throw Error("invalid_buff_percent");
              total += found[0].buff.add_percent;
              if (!Number.isSafeInteger(total)) throw Error("invalid_buff_percent");
            }
            const categoryA: Rational = [BigInt(100 + total), BigInt(100)];
            outputs.set(text(b.output), categoryA);
            const extra = b.extra_outputs as string[] | undefined;
            if (extra) {
              const other = inputs.other_category_multiplier_percent === undefined
                ? [ONE, ONE] as Rational : mul(rational(inputs.other_category_multiplier_percent as number), [ONE, BigInt(100)]);
              const totalMultiplier = mul(categoryA, other);
              outputs.set(extra[0], totalMultiplier);
              const baseAmount = inputs.base_amount === undefined ? [ZERO, ONE] as Rational : rational(inputs.base_amount as number);
              outputs.set(extra[1], mul(baseAmount, totalMultiplier));
              outputs.set(extra[2], [BigInt(selected.length), ONE]);
            }
          }
        } else {
          if (method.parameter_refs.length !== 1) throw Error("invalid_table");
          const parameter = parameters.get(method.parameter_refs[0])!;
          if (b.rows !== parameter.id + "#/values/rows" || b.interval !== "from_inclusive_to_exclusive") throw Error("invalid_table_pointer");
          const values = parameter.values;
          const rows = values.rows as Record<string, unknown>[];
          if (!Array.isArray(rows) || !rows.length) throw Error("empty_table");
          const from = resolve(b.from, inputs), to = resolve(b.to, inputs);
          const lowEnhance = values.type === "equipment_enhancement" && to <= 11;
          if (from > to || (!lowEnhance && (from < numeric(rows[0].from) || to > numeric(rows.at(-1)!.to)))) throw Error("uncovered_range");
          const selected = lowEnhance ? [] : rows.filter(r => numeric(r.from) >= from && numeric(r.to) <= to);
          if (!lowEnhance && (selected.length !== to-from || selected.some((r,i) => numeric(r.from) !== from+i || numeric(r.to) !== from+i+1))) throw Error("table_gap");
          if (method.type === "table_lookup") {
            if (values.type !== "eta_growth" || values.failure_behavior !== "not_applicable") throw Error("unknown_table");
            const aggregate = b.aggregate as string[];
            if (!Array.isArray(aggregate) || JSON.stringify(aggregate) !== JSON.stringify(b.outputs)) throw Error("invalid_aggregate");
            for (const field of aggregate) {
              if (selected.some(r => typeof r[field] === "object")) {
                const totals = new Map<string,Rational>();
                for (const row of selected) for (const [name,value] of Object.entries(object(row[field]))) totals.set(name, add(totals.get(name) || [ZERO,ONE], rational(numeric(value))));
                outputs.set(field, totals);
              } else outputs.set(field, selected.reduce<Rational>((sum,row)=>add(sum,rational(numeric(row[field]))), [ZERO,ONE]));
            }
            // Preserve the material record's type for the zero-length interval.
            if (!selected.length) for (const port of rule.outputs) if (port.type === "record") outputs.set(port.name, new Map());
            const extra = b.extra_outputs as string[] | undefined;
            if (extra) {
              const seedTotal = outputs.get("seed_cost") as Rational;
              const ownedSeed = inputs.owned_seed === undefined ? 0 : numeric(inputs.owned_seed);
              const shortageSeed = add(seedTotal, [BigInt(-ownedSeed), ONE]);
              outputs.set(extra[0], shortageSeed[0] < ZERO ? [ZERO, ONE] : shortageSeed);
              const owned = new Map<string, number>();
              for (const entry of (inputs.owned_materials as string[] | undefined) || []) {
                const [name, qty] = entry.split("=");
                if (!name || !/^\d+$/.test(qty || "")) throw Error("invalid_owned");
                owned.set(name, Number(qty));
              }
              const materials = outputs.get("materials") as Map<string, Rational>;
              const shortage = new Map<string, Rational>();
              for (const [name, qty] of materials) {
                const need = Number(qty[0] / qty[1]);
                shortage.set(name, [BigInt(Math.max(0, need - (owned.get(name) || 0))), ONE]);
              }
              outputs.set(extra[1], shortage);
            }
          } else if (values.type === "equipment_enhancement" && to <= 11) {
            // +0〜+11: 韓国版で確認した仕様に基づく成功率・下落モデル。
            // 失敗時は+7以上でのみ下落し、幸運石は成功率+1%/個（最大5）、
            // 札はペナルティ発生確率-10%/個（最大5）。
            const basePercent = [100, 70, 50, 30, 20, 10, 7, 7, 5, 5, 5];
            const dropTo = [0, 0, 0, 0, 0, 0, 0, 6, 6, 6, 0];
            const luck = inputs.luck_stones === undefined ? 0 : numeric(inputs.luck_stones);
            const tags = inputs.protection_tags === undefined ? 0 : numeric(inputs.protection_tags);
            if (![luck, tags].every(v => Number.isSafeInteger(v) && v >= 0 && v <= 5)) throw Error("invalid_enhance_items");
            const attempts = text(b.attempts_output);
            let expected: Rational = [ZERO, ONE];
            if (from < to) {
              const n = to;
              const matrix: Rational[][] = [], rhs: Rational[] = [];
              for (let i = 0; i < n; i++) {
                const row: Rational[] = Array.from({length: n}, () => [ZERO, ONE] as Rational);
                const p: Rational = [BigInt(Math.min(100, basePercent[i] + luck)), BigInt(100)];
                const fail = add([ONE, ONE], mul(p, [-ONE, ONE]));
                row[i] = [ONE, ONE];
                if (i + 1 < n) row[i + 1] = add(row[i + 1], mul(p, [-ONE, ONE]));
                if (i >= 7) {
                  const drop = mul(fail, [BigInt(10 - tags), BigInt(10)]);
                  row[dropTo[i]] = add(row[dropTo[i]], mul(drop, [-ONE, ONE]));
                  row[i] = add(row[i], mul(add(fail, mul(drop, [-ONE, ONE])), [-ONE, ONE]));
                } else {
                  row[i] = add(row[i], mul(fail, [-ONE, ONE]));
                }
                matrix.push(row); rhs.push([ONE, ONE]);
              }
              for (let c = 0; c < n; c++) {
                let pivot = c;
                while (pivot < n && matrix[pivot][c][0] === ZERO) pivot++;
                if (pivot === n) throw Error("enhance_solve_failed");
                [matrix[c], matrix[pivot]] = [matrix[pivot], matrix[c]];
                [rhs[c], rhs[pivot]] = [rhs[pivot], rhs[c]];
                for (let r2 = 0; r2 < n; r2++) {
                  if (r2 === c || matrix[r2][c][0] === ZERO) continue;
                  const factor = divRat(matrix[r2][c], matrix[c][c]);
                  matrix[r2] = matrix[r2].map((v, j) => add(v, mul(factor, mul(matrix[c][j], [-ONE, ONE]))));
                  rhs[r2] = add(rhs[r2], mul(factor, mul(rhs[c], [-ONE, ONE])));
                }
              }
              expected = divRat(rhs[from], matrix[from][from]);
            }
            outputs.set(attempts, expected);
            for (const name of Object.keys(object(b.cost_fields))) outputs.set(name, [ZERO, ONE]);
            const extra = b.extra_outputs as string[] | undefined;
            if (extra) {
              outputs.set(extra[0], [ZERO, ONE]);
              outputs.set(extra[1], [BigInt(to - from), ONE]);
              outputs.set(extra[2], from < to ? [BigInt(Math.min(100, basePercent[from] + luck)), ONE] : [ZERO, ONE]);
            }
            recordSpec({ kind: "level_transition", probabilities: from < to ? [[BigInt(Math.min(100, basePercent[from] + luck)), BigInt(100)] as Rational] : [], expectedTrials: expected });
          } else {
            if (!["equipment_enhancement", "siena_amplification", "core_enhancement"].includes(String(values.type)) || values.failure_behavior !== "retain_level" || b.failure_behavior !== parameter.id + "#/values/failure_behavior" || b.consume_on_failure !== true || b.discount !== "none" || b.aggregate !== "sum_geometric_expectations") throw Error("unknown_transition");
            const costs = object(b.cost_fields), attempts = text(b.attempts_output);
            outputs.set(attempts,[ZERO,ONE]);
            for (const name of Object.keys(costs)) outputs.set(name,[ZERO,ONE]);
            const probSelector = b.probability_field_by_input as {input: string; fields: string[]} | undefined;
            const probField = probSelector ? probSelector.fields[resolve(probSelector.input, inputs)] : text(b.probability_field);
            const costSelector = b.cost_transform_by_input as {input: string; transforms: string[]} | undefined;
            const costTransform = costSelector ? costSelector.transforms[resolve(costSelector.input, inputs)] : "none";
            if (!probField || !["none", "floor_half"].includes(costTransform)) throw Error("invalid_selector");
            const stageProbabilities: Rational[] = [];
            for (const row of selected) {
              const probability = text(row[probField]), [n,d] = rational(probability);
              if (n <= ZERO || n > d) throw Error("invalid_probability");
              stageProbabilities.push([n, d]);
              outputs.set(attempts,add(outputs.get(attempts) as Rational,[d,n]));
              for (const [name,field] of Object.entries(costs)) {
                let cost = numeric(row[text(field)]);
                if (!Number.isSafeInteger(cost) || cost < 0) throw Error("invalid_cost");
                if (costTransform === "floor_half") cost = Math.floor(cost / 2);
                outputs.set(name,add(outputs.get(name) as Rational,[BigInt(cost)*d,n]));
              }
            }
            const slotCount = inputs.slot_count === undefined ? 1 : numeric(inputs.slot_count);
            if (!Number.isSafeInteger(slotCount) || slotCount < 1) throw Error("invalid_slot_count");
            if (slotCount !== 1) {
              outputs.set(attempts, mul(outputs.get(attempts) as Rational, [BigInt(slotCount), ONE]));
              for (const name of Object.keys(costs)) outputs.set(name, mul(outputs.get(name) as Rational, [BigInt(slotCount), ONE]));
            }
            const discountPercent = inputs.discount_percent === undefined ? [ZERO, ONE] as Rational : rational(inputs.discount_percent as number);
            if (outputs.has("expected_seed_cost")) {
              outputs.set("expected_seed_cost", mul(outputs.get("expected_seed_cost") as Rational,
                add([ONE, ONE], mul(discountPercent, [-ONE, BigInt(100)]))));
            }
            const extra = b.extra_outputs as string[] | undefined;
            if (extra) {
              const ownedSeed = inputs.owned_seed === undefined ? 0 : numeric(inputs.owned_seed);
              const seedCost = outputs.get("expected_seed_cost") as Rational;
              const shortage = add(seedCost, [BigInt(-ownedSeed), ONE]);
              outputs.set(extra[0], shortage[0] < ZERO ? [ZERO, ONE] : shortage);
              outputs.set(extra[1], [BigInt(selected.length), ONE]);
              outputs.set(extra[2], selected.length ? mul(stageProbabilities[0], [BigInt(100), ONE]) : [ZERO, ONE]);
            }
            recordSpec({ kind: "level_transition", probabilities: stageProbabilities, expectedTrials: outputs.get(attempts) as Rational });
          }
        }
      }
      if (!outputs.size || outputs.size > rule.outputs.length || [...outputs.keys()].some(k => !rule.outputs.some(p => p.name === k))) throw Error("output_mismatch");
      const formatted = rule.outputs.filter(port => outputs.has(port.name)).map(port => {
        const value = outputs.get(port.name), rounding = port.rounding;
        if (!value || rounding?.mode !== "half_up" || rounding.digits === null || !Number.isInteger(rounding.digits) || rounding.digits < 0 || rounding.digits > 12) throw Error("invalid_output");
        if (value === "infinity") {
          if (port.type !== "decimal_or_infinity") throw Error("unexpected_infinity");
          return [port.name,{kind:"infinity"}];
        }
        if (value instanceof Map) return [port.name,Object.fromEntries([...value].sort(([a],[b])=>a < b ? -1 : a > b ? 1 : 0).map(([name,q])=>[name,format(q,rounding.digits!)]))];
        if (!Array.isArray(value)) return [port.name,formatCumulative(value,rounding.digits)];
        return [port.name,format(value,rounding.digits)];
      });
      result.outputs = Object.fromEntries(formatted); result.status = "ok";
    } catch (error) {
      // A conflicting or unknown buff name is the caller's input error,
      // not an unsupported definition.
      if (error instanceof Error && (error.message === "buff_conflict_or_unknown" || error.message === "invalid_hammer_input")) {
        result.status = "invalid_input"; result.reasons = ["invalid_input"];
      } else {
        result.status = "blocked"; result.reasons = ["unsupported_or_unverified_definition"];
      }
      result.outputs = {}; spec = null;
    }
    return { result, spec };
  };
  const engine = ((ruleId: string, inputs: Record<string, unknown>, equipment?: CalculationEquipment) =>
    calculate(ruleId, inputs, equipment).result) as CalculationEngine;
  engine.supportsRandomTrials = (ruleId) => {
    const rule = rules.get(ruleId);
    return Boolean(rule && rule.status === "ready" && rule.methods.length &&
      rule.methods.every(method => randomTrialMethods.has(method.type)));
  };
  engine.runRandomTrials = (ruleId, inputs, options) => {
    const summary: RandomTrialResult = {
      status: "unavailable", rule_id: ruleId, version: document.version, sha256: document.sha256,
      region: "jp", kind: null, seed: typeof options?.seed === "string" ? options.seed : "",
      requested_trials: Number.isSafeInteger(options?.trials) ? options.trials : 0,
      trials: 0, successes: 0, completed: false, theoretical: {}, reasons: [],
    };
    const rule = rules.get(ruleId);
    if (!rule) { summary.reasons = ["unknown_rule"]; return summary; }
    if (rule.status !== "ready") { summary.status = "blocked"; summary.reasons = [...rule.blocked_reasons]; return summary; }
    const surfaceLimit = options?.surface === "chat" ? CHAT_RANDOM_TRIAL_LIMIT
      : options?.surface === "simulator" ? SIMULATOR_RANDOM_TRIAL_LIMIT : null;
    const limit = surfaceLimit !== null && Number.isSafeInteger(options?.limit) && (options?.limit ?? 0) > 0
      ? options.limit! : surfaceLimit;
    const seed = parseSeed(options?.seed);
    if (limit === null || seed === null || !Number.isSafeInteger(options.trials) ||
        options.trials < 1 || options.trials > limit) {
      summary.status = "invalid_input"; summary.reasons = ["invalid_input"]; return summary;
    }
    summary.seed = seed.toString();
    const { result, spec } = calculate(ruleId, inputs, options.equipment);
    if (result.status !== "ok") { summary.status = result.status; summary.reasons = [...result.reasons]; return summary; }
    if (!spec) { summary.status = "blocked"; summary.reasons = ["random_trials_not_supported"]; return summary; }
    const next = splitmix64(seed);
    summary.kind = spec.kind;
    if (spec.kind === "bernoulli") {
      const [n, d] = spec.probability;
      for (let i = 0; i < options.trials; i++) if (drawSucceeds(next(), spec.probability)) summary.successes++;
      summary.trials = options.trials;
      summary.completed = true;
      summary.theoretical = {
        probability: format(spec.probability, 6),
        expected_successes: format([n * BigInt(options.trials), d], 6),
        cumulative_probability: formatCumulative({ probability: spec.probability, trials: options.trials }, 6),
        expected_trials: n === ZERO ? { kind: "infinity" } : format([d, n], 2),
      };
    } else {
      // Failure retains the stage (already enforced for the theoretical
      // result); a success advances one stage. Stop as soon as the target
      // stage is reached, so `trials` can be below the requested budget.
      while (summary.trials < options.trials && summary.successes < spec.probabilities.length) {
        summary.trials++;
        if (drawSucceeds(next(), spec.probabilities[summary.successes])) summary.successes++;
      }
      summary.completed = summary.successes === spec.probabilities.length;
      summary.theoretical = {
        expected_trials: format(spec.expectedTrials, 2),
        stage_probabilities: spec.probabilities.map(probability => format(probability, 6)),
      };
    }
    summary.status = "ok";
    return summary;
  };
  return engine;
}
