"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  createCalculationEngine,
  SIMULATOR_RANDOM_TRIAL_LIMIT,
  type CalculationResult,
  type RandomTrialResult,
} from "../../../lib/talewiki/calc/engine.ts";
import { loadCalculationDocument } from "../../../lib/talewiki/calc/loader.ts";
import { fetchTalewikiView, searchTalewiki } from "../../../lib/talewiki/bff/client.ts";
import {
  applicableInputs,
  ENTITY_LOOKUPS,
  extractEntityValues,
  coerceInputs,
  formatOutputValue,
  needsEquipmentContext,
  parseSimulatorCatalog,
  portLabel,
  randomTrialReasonLines,
  resultReasonLines,
  unitLabel,
  unsupportedInputs,
  type SimulatorCatalog,
  type SimulatorPort,
  type SimulatorRule,
} from "../../../lib/talewiki/calc/simulator-model.ts";
import styles from "./simulator.module.css";

type LoadState =
  | { kind: "loading" }
  | { kind: "unavailable" }
  | { kind: "error" }
  | { kind: "ready"; catalog: SimulatorCatalog; calculate: ReturnType<typeof createCalculationEngine> };

const KIND_LABELS: Record<SimulatorRule["kind"], string> = {
  calculator: "計算機",
  simulator: "シミュレータ",
  term: "一般式",
  other: "その他",
};

export default function SimulatorWorkspace() {
  const [state, setState] = useState<LoadState>({ kind: "loading" });
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [rawInputs, setRawInputs] = useState<Record<string, string>>({});
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [result, setResult] = useState<CalculationResult | null>(null);
  const [equipmentSlot, setEquipmentSlot] = useState("");
  const [equipmentLevel, setEquipmentLevel] = useState("");
  const [trialCount, setTrialCount] = useState("1000");
  const [trialSeed, setTrialSeed] = useState("1");
  const [trialResult, setTrialResult] = useState<RandomTrialResult | null>(null);
  const [trialError, setTrialError] = useState("");
  const [presetQuery, setPresetQuery] = useState("");
  const [lookupQuery, setLookupQuery] = useState("");
  const [lookupResults, setLookupResults] = useState<{ type: string; slug: string; title: string }[]>([]);
  const [lookupNote, setLookupNote] = useState("");

  useEffect(() => {
    let cancelled = false;
    loadCalculationDocument()
      .then((document) => {
        if (cancelled) return;
        if (!document) {
          setState({ kind: "unavailable" });
          return;
        }
        const catalog = parseSimulatorCatalog(document);
        setState({ kind: "ready", catalog, calculate: createCalculationEngine(document) });
        const params = new URLSearchParams(window.location.search);
        const requested = params.get("rule");
        const initial = catalog.rules.some((rule) => rule.id === requested) ? requested : (catalog.rules[0]?.id ?? null);
        setSelectedId(initial);
        const rule = catalog.rules.find((candidate) => candidate.id === initial);
        if (rule) {
          const inputs: Record<string, string> = {};
          for (const port of rule.inputs) {
            const value = params.get(port.name);
            if (value !== null) inputs[port.name] = value;
          }
          setRawInputs(inputs);
        }
      })
      .catch(() => {
        if (!cancelled) setState({ kind: "error" });
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const rule = useMemo(
    () => (state.kind === "ready" ? (state.catalog.rules.find((candidate) => candidate.id === selectedId) ?? null) : null),
    [state, selectedId],
  );

  function select(next: SimulatorRule) {
    setSelectedId(next.id);
    setRawInputs({});
    setFieldErrors({});
    setResult(null);
    setTrialResult(null);
    setTrialError("");
    setEquipmentSlot("");
    setEquipmentLevel("");
    setLookupQuery("");
    setLookupResults([]);
    setLookupNote("");
    setSidebarOpen(false);
    const url = new URL(window.location.href);
    url.searchParams.set("rule", next.id);
    window.history.replaceState(null, "", url);
  }

  function run() {
    if (state.kind !== "ready" || !rule) return;
    const coerced = coerceInputs(rule, rawInputs);
    if (!coerced.ok) {
      setFieldErrors(coerced.errors);
      setResult(null);
      return;
    }
    setFieldErrors({});
    const equipment =
      equipmentSlot && equipmentLevel
        ? { slot: equipmentSlot, level: Number(equipmentLevel) }
        : undefined;
    setResult(state.calculate(rule.id, coerced.values, equipment));
  }

  function runTrials() {
    if (state.kind !== "ready" || !rule) return;
    const trials = Number(trialCount);
    if (!Number.isSafeInteger(trials) || trials < 1 || trials > SIMULATOR_RANDOM_TRIAL_LIMIT) {
      setTrialError(`試行回数は1〜${SIMULATOR_RANDOM_TRIAL_LIMIT.toLocaleString()}回の整数で入力してください。`);
      setTrialResult(null);
      return;
    }
    const seed = trialSeed.trim();
    if (!/^\d+$/.test(seed) || BigInt(seed) > BigInt("18446744073709551615")) {
      setTrialError("種は0〜18446744073709551615の整数で入力してください。同じ種では同じ結果を再現できます。");
      setTrialResult(null);
      return;
    }
    // Rules that also take a theoretical trial_count reuse the random-trial
    // count when that field is blank, so one count drives both summaries.
    const raw = { ...rawInputs };
    if (rule.inputs.some((port) => port.name === "trial_count") && !raw.trial_count?.trim()) {
      raw.trial_count = String(trials);
    }
    const coerced = coerceInputs(rule, raw);
    if (!coerced.ok) {
      setFieldErrors(coerced.errors);
      setTrialResult(null);
      return;
    }
    setFieldErrors({});
    setTrialError("");
    const equipment =
      equipmentSlot && equipmentLevel
        ? { slot: equipmentSlot, level: Number(equipmentLevel) }
        : undefined;
    setTrialResult(
      state.calculate.runRandomTrials(rule.id, coerced.values, {
        surface: "simulator",
        trials,
        seed,
        equipment,
      }),
    );
  }

  function setInput(name: string, value: string) {
    setResult(null);
    setTrialResult(null);
    setRawInputs((current) => ({ ...current, [name]: value }));
  }

  function toggleChoice(port: SimulatorPort, value: string, checked: boolean) {
    const current = (rawInputs[port.name] ?? "").split(/[、,\n]/).map((v) => v.trim()).filter(Boolean);
    const next = checked ? [...new Set([...current, value])] : current.filter((v) => v !== value);
    setInput(port.name, next.join("、"));
  }

  async function runLookup() {
    if (!rule) return;
    const lookup = ENTITY_LOOKUPS[rule.id];
    if (!lookup || !lookupQuery.trim()) return;
    setLookupNote("検索しています。");
    try {
      const response = await searchTalewiki(lookupQuery.trim(), { type: lookup.entityType, limit: 10 });
      setLookupResults(response.results.map((r) => ({ type: r.type, slug: r.slug, title: r.title })));
      setLookupNote(response.results.length ? "" : "見つかりませんでした。手入力してください。");
    } catch {
      setLookupResults([]);
      setLookupNote("検索できませんでした。手入力してください。");
    }
  }

  async function applyLookup(result: { type: string; slug: string; title: string }) {
    if (!rule) return;
    const lookup = ENTITY_LOOKUPS[rule.id];
    if (!lookup) return;
    try {
      const view = await fetchTalewikiView(result.type, result.slug);
      const values = extractEntityValues(view.sections, lookup);
      const filled = Object.keys(values);
      if (!filled.length) {
        setLookupNote(`${result.title}の表に引ける値がありませんでした。手入力してください。`);
        return;
      }
      setResult(null);
      setTrialResult(null);
      setRawInputs((current) => ({ ...current, ...values }));
      setLookupNote(`${result.title}から${filled.length}項目を入れました。値は編集できます。`);
    } catch {
      setLookupNote("取得できませんでした。手入力してください。");
    }
  }

  if (state.kind === "loading") return <main className={styles.container}><p>計算定義を読み込んでいます。</p></main>;
  if (state.kind === "unavailable") {
    return (
      <main className={styles.container}>
        <h1>シミュレータ</h1>
        <p>このリリースには計算定義が含まれていないため、シミュレータは使えません。</p>
        <p><Link href="/talewiki/">TaleWikiへ戻る</Link></p>
      </main>
    );
  }
  if (state.kind === "error") {
    return (
      <main className={styles.container}>
        <h1>シミュレータ</h1>
        <p>計算定義を読み込めませんでした。版や整合性を確認できない定義では計算しません。</p>
        <p><Link href="/talewiki/">TaleWikiへ戻る</Link></p>
      </main>
    );
  }

  const { catalog } = state;
  const unsupported = rule ? unsupportedInputs(rule) : [];
  const blocked = rule?.status !== "ready";

  return (
    <main className={styles.container}>
      <header className={styles.header}>
        <div>
          <h1>シミュレータ</h1>
          <p>
            装備一式・予算・期間・在庫を含めた計画は
            <a href="../planner/">TalesNote 装備条件・強化計画</a>
            で確認できます。
          </p>
          <p className={styles.meta}>
            ログイン不要。計算定義の版 {catalog.version}（SHA-256 {catalog.sha256.slice(0, 12)}…）
          </p>
        </div>
        <div className={styles.headerActions}>
          <button type="button" className={styles.toggle} aria-expanded={sidebarOpen} onClick={() => setSidebarOpen((open) => !open)}>
            一覧
          </button>
          <Link href="/talewiki/">TaleWikiへ戻る</Link>
        </div>
      </header>

      <div className={styles.layout}>
        <nav aria-label="計算機・シミュレータ一覧" className={`${styles.sidebar} ${sidebarOpen ? styles.sidebarOpen : ""}`}>
          {(Object.keys(KIND_LABELS) as SimulatorRule["kind"][]).map((kind) => {
            const group = catalog.rules.filter((candidate) => candidate.kind === kind);
            if (!group.length) return null;
            return (
              <section key={kind}>
                <h2>{KIND_LABELS[kind]}</h2>
                <ul>
                  {group.map((candidate) => (
                    <li key={candidate.id}>
                      <button
                        type="button"
                        className={candidate.id === selectedId ? styles.active : undefined}
                        aria-current={candidate.id === selectedId ? "page" : undefined}
                        onClick={() => select(candidate)}
                      >
                        {candidate.displayName}
                        {candidate.status !== "ready" ? <span className={styles.badge}>未対応</span> : null}
                      </button>
                    </li>
                  ))}
                </ul>
              </section>
            );
          })}
        </nav>

        <section className={styles.panel} aria-live="polite">
          {!rule ? (
            <p>利用できる計算定義がありません。</p>
          ) : (
            <>
              <h2>{rule.displayName}</h2>
              {rule.nameUnconfirmed ? <p className={styles.meta}>日本版正式名称は未確定のため、作業用名称で表示しています。</p> : null}
              {rule.scope ? <p>{rule.scope}</p> : null}
              {rule.assumption ? <p className={styles.notice}>この方式は公式式ではなく、仮定に基づくものです。</p> : null}

              {blocked ? (
                <div className={styles.notice} role="status">
                  <p>この計算はまだ利用できません。</p>
                  <ul>
                    {rule.blockedReasons.map((reason) => <li key={reason}>{reason}</li>)}
                  </ul>
                </div>
              ) : unsupported.length ? (
                <div className={styles.notice} role="status">
                  <p>次の入力形式は現在の計算エンジン契約では扱えないため、画面から計算できません。</p>
                  <ul>
                    {unsupported.map((port) => <li key={port.name}>{portLabel(port)}</li>)}
                  </ul>
                </div>
              ) : (
                <form
                  onSubmit={(event) => {
                    event.preventDefault();
                    run();
                  }}
                >
                  {rule.presets.length ? (
                    <div className={styles.field}>
                      <span>データから入れる</span>
                      {rule.presets.length > 20 ? (
                        <div className={styles.choiceRow}>
                          <input
                            value={presetQuery}
                            list="talewiki-presets"
                            onChange={(event) => {
                              setPresetQuery(event.target.value);
                              const preset = rule.presets.find(
                                (candidate) => candidate.label === event.target.value,
                              );
                              if (preset) {
                                setResult(null);
                                setTrialResult(null);
                                setRawInputs((current) => ({ ...current, ...preset.values }));
                              }
                            }}
                            placeholder="名前で検索して選ぶ"
                          />
                          <datalist id="talewiki-presets">
                            {rule.presets.map((preset) => (
                              <option key={preset.label} value={preset.label} />
                            ))}
                          </datalist>
                        </div>
                      ) : (
                        <div className={styles.choiceRow}>
                          {rule.presets.map((preset) => (
                            <button
                              key={preset.label}
                              type="button"
                              className={styles.toggle}
                              onClick={() => {
                                setResult(null);
                                setTrialResult(null);
                                setRawInputs((current) => ({ ...current, ...preset.values }));
                              }}
                            >
                              {preset.label}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  ) : null}

                  {ENTITY_LOOKUPS[rule.id] ? (
                    <div className={styles.field}>
                      <span>{ENTITY_LOOKUPS[rule.id].entityLabel}名から引く（任意）</span>
                      <div className={styles.choiceRow}>
                        <input
                          value={lookupQuery}
                          onChange={(event) => setLookupQuery(event.target.value)}
                          placeholder={`${ENTITY_LOOKUPS[rule.id].entityLabel}名`}
                        />
                        <button type="button" className={styles.toggle} onClick={runLookup}>検索</button>
                      </div>
                      {lookupResults.length ? (
                        <div className={styles.choiceRow}>
                          {lookupResults.map((result) => (
                            <button
                              key={`${result.type}/${result.slug}`}
                              type="button"
                              className={styles.toggle}
                              onClick={() => applyLookup(result)}
                            >
                              {result.title}
                            </button>
                          ))}
                        </div>
                      ) : null}
                      {lookupNote ? <span className={styles.meta}>{lookupNote}</span> : null}
                    </div>
                  ) : null}

                  {applicableInputs(rule, rawInputs).map((port) => (
                    <div key={port.name} className={styles.field}>
                      <label>
                        <span>
                          {portLabel(port)}
                          {unitLabel(port.unit) ? `（${unitLabel(port.unit)}）` : ""}
                          {port.required || port.requiredWhen ? " ※必須" : ""}
                          {port.range?.min != null || port.range?.max != null
                            ? ` ${port.range.min ?? "−∞"}〜${port.range.max ?? "∞"}`
                            : ""}
                        </span>
                        {port.choiceKind === "select" && port.choices?.length ? (
                          <select
                            required={port.required || port.requiredWhen !== undefined}
                            value={rawInputs[port.name] ?? ""}
                            onChange={(event) => setInput(port.name, event.target.value)}
                            aria-invalid={Boolean(fieldErrors[port.name])}
                          >
                            <option value="">選択してください</option>
                            {port.choices.map((choice) => (
                              <option key={choice.value} value={choice.value}>{choice.label}</option>
                            ))}
                          </select>
                        ) : (
                          <>
                            <input
                              inputMode={port.type === "string" ? "text" : "decimal"}
                              step={port.type === "integer" ? 1 : "any"}
                              min={port.range?.min ?? undefined}
                              max={port.range?.max ?? undefined}
                              list={port.choiceKind === "datalist" ? `choices-${port.name}` : undefined}
                              required={(port.required || port.requiredWhen !== undefined) && !(port.type === "string" && port.repeated)}
                              value={rawInputs[port.name] ?? ""}
                              onChange={(event) => setInput(port.name, event.target.value)}
                              aria-invalid={Boolean(fieldErrors[port.name])}
                            />
                            {port.choiceKind === "datalist" && port.choices?.length ? (
                              <datalist id={`choices-${port.name}`}>
                                {port.choices.map((choice) => (
                                  <option key={choice.value} value={choice.value}>
                                    {choice.detail ? `${choice.label}（${choice.detail}）` : choice.label}
                                  </option>
                                ))}
                              </datalist>
                            ) : null}
                          </>
                        )}
                      </label>
                      {port.choiceKind === "multi" && port.choices?.length ? (
                        <fieldset className={styles.choices}>
                          <legend>一覧から選ぶ（手入力もできます）</legend>
                          {[...new Set(port.choices.map((choice) => choice.group ?? ""))].map((group) => (
                            <div key={group || "all"}>
                              {group ? <p className={styles.meta}>{group}</p> : null}
                              <div className={styles.choiceRow}>
                                {port.choices!.filter((choice) => (choice.group ?? "") === group).map((choice) => {
                                  const selected = (rawInputs[port.name] ?? "")
                                    .split(/[、,\n]/).map((v) => v.trim()).includes(choice.value);
                                  return (
                                    <label key={choice.value} className={styles.choice}>
                                      <input
                                        type="checkbox"
                                        checked={selected}
                                        onChange={(event) => toggleChoice(port, choice.value, event.target.checked)}
                                      />
                                      {choice.label}{choice.detail ? `（${choice.detail}）` : ""}
                                    </label>
                                  );
                                })}
                              </div>
                            </div>
                          ))}
                        </fieldset>
                      ) : null}
                      {fieldErrors[port.name] ? <span className={styles.error}>{fieldErrors[port.name]}</span> : null}
                    </div>
                  ))}

                  {rule.requiresEquipment || needsEquipmentContext(result) ? (
                    <>
                      <label className={styles.field}>
                        <span>対象装備の部位 ※必須</span>
                        <select value={equipmentSlot} onChange={(event) => { setResult(null); setTrialResult(null); setEquipmentSlot(event.target.value); }} required>
                          <option value="">選択してください</option>
                          {catalog.equipmentSlots.map((slot) => (
                            <option key={slot} value={slot}>{slot}</option>
                          ))}
                        </select>
                      </label>
                      <label className={styles.field}>
                        <span>対象装備のレベル ※必須</span>
                        {catalog.equipmentLevels.length ? (
                          <select value={equipmentLevel} onChange={(event) => { setResult(null); setTrialResult(null); setEquipmentLevel(event.target.value); }} required>
                            <option value="">選択してください</option>
                            {catalog.equipmentLevels.map((level) => (
                              <option key={level} value={level}>{level}</option>
                            ))}
                          </select>
                        ) : (
                          <input inputMode="numeric" step={1} min={1} value={equipmentLevel} onChange={(event) => { setResult(null); setTrialResult(null); setEquipmentLevel(event.target.value); }} required />
                        )}
                      </label>
                    </>
                  ) : null}

                  <button type="submit" className={styles.submit}>計算する</button>
                </form>
              )}

              {result ? (
                result.status === "ok" ? (
                  <div className={styles.result}>
                    <h3>結果</h3>
                    <dl>
                      {rule.outputs.map((port) => (
                        <div key={port.name}>
                          <dt>{portLabel(port)}{unitLabel(port.unit) ? `（${unitLabel(port.unit)}）` : ""}</dt>
                          <dd>{formatOutputValue(result.outputs[port.name])}</dd>
                        </div>
                      ))}
                    </dl>
                    <p className={styles.meta}>計算定義の版 {result.version}</p>
                  </div>
                ) : (
                  <div className={styles.notice} role="status">
                    <ul>
                      {resultReasonLines(rule, result).map((reason) => <li key={reason}>{reason}</li>)}
                    </ul>
                  </div>
                )
              ) : null}

              {!blocked && !unsupported.length && rule.randomTrialsSupported ? (
                <section className={styles.result} aria-label="乱数試行">
                  <h3>乱数試行</h3>
                  <p>
                    確認済みの値のみで試行します。
                  </p>
                  <p className={styles.meta}>
                    試行結果は確率そのものではありません。成功回数は試行ごとにばらつくため、理論値と並べて確認してください。
                    同じ入力・同じ種では同じ結果を再現できます。段階遷移の規則では失敗時に段階を維持し、
                    目標到達で終了するため、実行回数が指定より少なくなる場合があります。
                    1回あたりの上限は{SIMULATOR_RANDOM_TRIAL_LIMIT.toLocaleString()}回です（調整可能な初期値）。
                    {rule.inputs.some((port) => port.name === "trial_count")
                      ? "上の「試行回数」が空欄の場合は、乱数試行の回数を理論値の試行回数にも使います。"
                      : ""}
                  </p>
                  <form
                    onSubmit={(event) => {
                      event.preventDefault();
                      runTrials();
                    }}
                  >
                    <label className={styles.field}>
                      <span>試行回数（1〜{SIMULATOR_RANDOM_TRIAL_LIMIT.toLocaleString()}回） ※必須</span>
                      <input
                        inputMode="numeric"
                        step={1}
                        min={1}
                        max={SIMULATOR_RANDOM_TRIAL_LIMIT}
                        required
                        value={trialCount}
                        onChange={(event) => { setTrialResult(null); setTrialCount(event.target.value); }}
                      />
                    </label>
                    <label className={styles.field}>
                      <span>種（0以上の整数。同じ種で再現可能） ※必須</span>
                      <input
                        inputMode="numeric"
                        required
                        value={trialSeed}
                        onChange={(event) => { setTrialResult(null); setTrialSeed(event.target.value); }}
                      />
                    </label>
                    {trialError ? <p className={styles.error}>{trialError}</p> : null}
                    <button type="submit" className={styles.submit}>乱数試行する</button>
                  </form>
                  {trialResult ? (
                    trialResult.status === "ok" ? (
                      <div>
                        <h4>試行結果（要約）</h4>
                        <dl>
                          <div>
                            <dt>{trialResult.kind === "level_transition" ? "進んだ段階数" : "成功回数"}</dt>
                            <dd>{trialResult.successes.toLocaleString()}回</dd>
                          </div>
                          <div>
                            <dt>試行回数（実行／指定）</dt>
                            <dd>{trialResult.trials.toLocaleString()}回／{trialResult.requested_trials.toLocaleString()}回</dd>
                          </div>
                          {trialResult.kind === "level_transition" ? (
                            <div>
                              <dt>目標到達</dt>
                              <dd>{trialResult.completed ? "到達" : "未到達"}</dd>
                            </div>
                          ) : null}
                          <div>
                            <dt>種</dt>
                            <dd>{trialResult.seed}</dd>
                          </div>
                        </dl>
                        <h4>理論値</h4>
                        <dl>
                          {trialResult.theoretical.probability ? (
                            <div><dt>1回あたりの成功確率</dt><dd>{trialResult.theoretical.probability}</dd></div>
                          ) : null}
                          {trialResult.theoretical.expected_successes ? (
                            <div><dt>期待成功回数</dt><dd>{trialResult.theoretical.expected_successes}回</dd></div>
                          ) : null}
                          {trialResult.theoretical.cumulative_probability ? (
                            <div><dt>指定回数で1回以上成功する確率</dt><dd>{trialResult.theoretical.cumulative_probability}</dd></div>
                          ) : null}
                          {trialResult.theoretical.stage_probabilities?.length ? (
                            <div>
                              <dt>各段階の成功確率</dt>
                              <dd>{trialResult.theoretical.stage_probabilities.join("、")}</dd>
                            </div>
                          ) : null}
                          {trialResult.theoretical.expected_trials ? (
                            <div>
                              <dt>{trialResult.kind === "level_transition" ? "目標までの期待試行回数" : "初成功までの期待試行回数"}</dt>
                              <dd>{formatOutputValue(trialResult.theoretical.expected_trials)}回</dd>
                            </div>
                          ) : null}
                        </dl>
                        <p className={styles.meta}>
                          上の成功回数はこの種での試行結果であり、確率そのものではありません。
                          確認済みの値のみ。計算定義の版 {trialResult.version}
                        </p>
                      </div>
                    ) : (
                      <div className={styles.notice} role="status">
                        <ul>
                          {randomTrialReasonLines(rule, trialResult).map((reason) => <li key={reason}>{reason}</li>)}
                        </ul>
                      </div>
                    )
                  ) : null}
                </section>
              ) : null}

              {rule.sources.length ? (
                <footer className={styles.sources}>
                  <h3>出典</h3>
                  <ul>
                    {rule.sources.map((source) => (
                      <li key={`${source.type}:${source.ref}`}>
                        {source.ref.startsWith("https://") || source.ref.startsWith("http://") ? (
                          <a href={source.ref} rel="noreferrer">{source.ref}</a>
                        ) : (
                          source.ref
                        )}
                        {source.type === "external" ? "（外部参考。日本版の既定値には使いません）" : ""}
                      </li>
                    ))}
                  </ul>
                </footer>
              ) : null}
            </>
          )}
        </section>
      </div>
    </main>
  );
}
