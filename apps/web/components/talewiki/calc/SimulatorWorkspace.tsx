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
import EntityIcon from "../EntityIcon";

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

function formatBinValue(value: number): string {
  return Number.isInteger(value) ? value.toLocaleString() : value.toFixed(2);
}

/** Repeated-sample summary: sample statistics beside the analytic values,
 * plus the sample histogram as a table with CSS bars. */
function RepetitionsResult({ result, expectedDamage }: { result: RandomTrialResult; expectedDamage?: unknown }) {
  const weapon = result.kind === "weapon";
  const unit = weapon ? "ダメージ" : "回";
  const theoretical = result.theoretical;
  const rows: { label: string; sample: string; analytic: string }[] = [
    {
      label: weapon ? "平均ダメージ" : "平均試行回数",
      sample: result.sample_mean != null ? `${result.sample_mean}${unit}` : "—",
      analytic: weapon
        ? expectedDamage != null ? `${formatOutputValue(expectedDamage)}${unit}` : "—"
        : theoretical.expected_trials ? `${formatOutputValue(theoretical.expected_trials)}${unit}` : "—",
    },
    {
      label: "標準偏差",
      sample: result.sample_stddev != null ? `${result.sample_stddev}${unit}` : "—",
      analytic: (weapon ? theoretical.damage_stddev : theoretical.trials_stddev)
        ? `${formatOutputValue(weapon ? theoretical.damage_stddev : theoretical.trials_stddev)}${unit}`
        : "—",
    },
    ...([50, 90, 99] as const).map((percent) => {
      const sample = result[`sample_for_${percent}` as const];
      const analytic = weapon
        ? theoretical[`damage_for_${percent}` as const]
        : theoretical[`trials_for_${percent}` as const];
      return {
        label: `${percent}%点`,
        sample: sample != null ? `${sample.toLocaleString()}${unit}` : "—",
        analytic: analytic ? `${formatOutputValue(analytic)}${unit}` : "—",
      };
    }),
  ];
  const histogram = result.histogram ?? [];
  const maxCount = Math.max(1, ...histogram.map((bin) => bin.count));
  return (
    <div>
      <h4>繰り返し実行の結果</h4>
      <dl>
        <div>
          <dt>標本数</dt>
          <dd>{(result.sample_count ?? 0).toLocaleString()}件</dd>
        </div>
        <div>
          <dt>総抽選回数（指定）</dt>
          <dd>{result.requested_trials.toLocaleString()}回</dd>
        </div>
        <div>
          <dt>種</dt>
          <dd>{result.seed}</dd>
        </div>
      </dl>
      {result.low_sample ? (
        <p className={styles.notice} role="status">
          標本数が100件未満のため、標本の平均・標準偏差・分位点は目安です。総抽選回数を増やすと安定します。
        </p>
      ) : null}
      <table className={styles.statsTable}>
        <thead>
          <tr>
            <th scope="col">指標</th>
            <th scope="col">標本</th>
            <th scope="col">解析値</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.label}>
              <th scope="row">{row.label}</th>
              <td>{row.sample}</td>
              <td>{row.analytic}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {theoretical.probability ? (
        <p className={styles.meta}>1回あたりの成功確率（解析値）：{theoretical.probability}</p>
      ) : null}
      {theoretical.stage_probabilities?.length ? (
        <p className={styles.meta}>各段階の成功確率（解析値）：{theoretical.stage_probabilities.join("、")}</p>
      ) : null}
      {histogram.length ? (
        <>
          <h4>標本の分布</h4>
          <table className={styles.statsTable}>
            <thead>
              <tr>
                <th scope="col">範囲（{unit}）</th>
                <th scope="col">件数</th>
                <th scope="col" aria-label="割合" />
              </tr>
            </thead>
            <tbody>
              {histogram.map((bin, index) => (
                <tr key={index}>
                  <th scope="row">
                    {formatBinValue(bin.from)}〜{formatBinValue(bin.to)}
                  </th>
                  <td>{bin.count.toLocaleString()}</td>
                  <td className={styles.histogramCell}>
                    <span
                      className={styles.histogramBar}
                      style={{ width: `${(bin.count / maxCount) * 100}%` }}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      ) : (
        <p className={styles.meta}>総抽選回数の範囲では標本が完了しませんでした。</p>
      )}
    </div>
  );
}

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
  const [trialMode, setTrialMode] = useState<"single" | "repetitions">("single");
  const [trialSeed, setTrialSeed] = useState("1");
  const [trialResult, setTrialResult] = useState<RandomTrialResult | null>(null);
  const [trialError, setTrialError] = useState("");
  const [presetQuery, setPresetQuery] = useState("");
  const [lookupQuery, setLookupQuery] = useState("");
  const [lookupResults, setLookupResults] = useState<{ type: string; slug: string; title: string; image?: string }[]>([]);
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
      setTrialError("種は0〜18446744073709551615の整数で入力してください。");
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
    const options = { surface: "simulator" as const, trials, seed, equipment };
    setTrialResult(
      trialMode === "repetitions"
        ? state.calculate.runRandomTrialsRepeated(rule.id, coerced.values, options)
        : state.calculate.runRandomTrials(rule.id, coerced.values, options),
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
      setLookupResults(response.results.map((r) => ({ type: r.type, slug: r.slug, title: r.title, image: r.image })));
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

  if (state.kind === "loading") return <main className={styles.container}><p>読み込んでいます。</p></main>;
  if (state.kind === "unavailable") {
    return (
      <main className={styles.container}>
        <h1>シミュレータ</h1>
        <p>シミュレータは現在使えません。</p>
        <p><Link href="/talewiki/">TaleWikiへ戻る</Link></p>
      </main>
    );
  }
  if (state.kind === "error") {
    return (
      <main className={styles.container}>
        <h1>シミュレータ</h1>
        <p>シミュレータを読み込めませんでした。</p>
        <p><Link href="/talewiki/">TaleWikiへ戻る</Link></p>
      </main>
    );
  }

  const { catalog } = state;
  const unsupported = rule ? unsupportedInputs(rule) : [];

  return (
    <main className={styles.container}>
      <header className={styles.header}>
        <div>
          <h1>シミュレータ</h1>
          <p>
            <a href="../planner/">TalesNote 装備条件・強化計画</a>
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
            <p>使える計算がありません。</p>
          ) : (
            <>
              <h2>{rule.displayName}</h2>
              {rule.description ? <p>{rule.description}</p> : null}
              {rule.assumption ? <p className={styles.notice}>この方式は公式式ではなく、仮定に基づくものです。</p> : null}

              {unsupported.length ? (
                <div className={styles.notice} role="status">
                  <p>この計算は画面からは使えません。</p>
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
                          <EntityIcon image={rule.presets.find((preset) => preset.label === presetQuery)?.image} />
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
                              <EntityIcon image={preset.image} />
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
                              <EntityIcon image={result.image} />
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
                  </div>
                ) : (
                  <div className={styles.notice} role="status">
                    <ul>
                      {resultReasonLines(rule, result).map((reason) => <li key={reason}>{reason}</li>)}
                    </ul>
                  </div>
                )
              ) : null}

              {!unsupported.length && rule.randomTrialsSupported ? (
                <section className={styles.result} aria-label="乱数試行">
                  <h3>乱数試行</h3>
                  <p className={styles.meta}>
                    試行結果はばらつきます。理論値と並べて確認してください。
                  </p>
                  <form
                    onSubmit={(event) => {
                      event.preventDefault();
                      runTrials();
                    }}
                  >
                    <label className={styles.field}>
                      <span>実行方式</span>
                      <select
                        value={trialMode}
                        onChange={(event) => { setTrialResult(null); setTrialMode(event.target.value as "single" | "repetitions"); }}
                      >
                        <option value="single">1回実行</option>
                        <option value="repetitions">繰り返し実行（標本統計）</option>
                      </select>
                    </label>
                    {trialMode === "repetitions" ? (
                      <p className={styles.meta}>
                        総抽選回数の範囲で、成功・目標到達までの試行を繰り返し、標本の平均・標準偏差・分位点と分布を解析値と並べて表示します。
                      </p>
                    ) : null}
                    <label className={styles.field}>
                      <span>{trialMode === "repetitions" ? "総抽選回数" : "試行回数"}（1〜{SIMULATOR_RANDOM_TRIAL_LIMIT.toLocaleString()}回） ※必須</span>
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
                      <span>種</span>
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
                      trialResult.sample_count !== undefined ? (
                        <RepetitionsResult result={trialResult} expectedDamage={result?.outputs.expected_damage} />
                      ) : (
                      <div>
                        <h4>試行結果（要約）</h4>
                        <dl>
                          <div>
                            <dt>{trialResult.kind === "level_transition" || trialResult.kind === "markov" ? "進んだ段階数" : trialResult.kind === "weapon" ? "抽選回数" : "成功回数"}</dt>
                            <dd>{trialResult.successes.toLocaleString()}回</dd>
                          </div>
                          <div>
                            <dt>試行回数（実行／指定）</dt>
                            <dd>{trialResult.trials.toLocaleString()}回／{trialResult.requested_trials.toLocaleString()}回</dd>
                          </div>
                          {trialResult.kind === "level_transition" || trialResult.kind === "markov" ? (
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
                              <dt>{trialResult.kind === "level_transition" || trialResult.kind === "markov" ? "目標までの期待試行回数" : "初成功までの期待試行回数"}</dt>
                              <dd>{formatOutputValue(trialResult.theoretical.expected_trials)}回</dd>
                            </div>
                          ) : null}
                        </dl>
                      </div>
                      )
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
