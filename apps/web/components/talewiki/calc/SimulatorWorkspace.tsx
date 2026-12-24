"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { createCalculationEngine, type CalculationResult } from "../../../lib/talewiki/calc/engine.ts";
import { loadCalculationDocument } from "../../../lib/talewiki/calc/loader.ts";
import {
  coerceInputs,
  formatOutputValue,
  needsEquipmentContext,
  parseSimulatorCatalog,
  portLabel,
  resultReasonLines,
  unitLabel,
  unsupportedInputs,
  type SimulatorCatalog,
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
    setEquipmentSlot("");
    setEquipmentLevel("");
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
                  <p>日本版の値が未確認のため計算できません。</p>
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
                  {rule.inputs.map((port) => (
                    <label key={port.name} className={styles.field}>
                      <span>
                        {portLabel(port)}
                        {unitLabel(port.unit) ? `（${unitLabel(port.unit)}）` : ""}
                        {port.required ? " ※必須" : ""}
                        {port.range?.min != null || port.range?.max != null
                          ? ` ${port.range.min ?? "−∞"}〜${port.range.max ?? "∞"}`
                          : ""}
                      </span>
                      <input
                        inputMode={port.type === "string" ? "text" : "decimal"}
                        step={port.type === "integer" ? 1 : "any"}
                        min={port.range?.min ?? undefined}
                        max={port.range?.max ?? undefined}
                        required={port.required && !(port.type === "string" && port.repeated)}
                        value={rawInputs[port.name] ?? ""}
                        onChange={(event) => { setResult(null); setRawInputs((current) => ({ ...current, [port.name]: event.target.value })); }}
                        aria-invalid={Boolean(fieldErrors[port.name])}
                      />
                      {fieldErrors[port.name] ? <span className={styles.error}>{fieldErrors[port.name]}</span> : null}
                    </label>
                  ))}

                  {rule.requiresEquipment || needsEquipmentContext(result) ? (
                    <>
                      <label className={styles.field}>
                        <span>対象装備の部位 ※必須</span>
                        <input value={equipmentSlot} onChange={(event) => { setResult(null); setEquipmentSlot(event.target.value); }} required />
                      </label>
                      <label className={styles.field}>
                        <span>対象装備のレベル ※必須</span>
                        <input inputMode="numeric" step={1} min={1} value={equipmentLevel} onChange={(event) => { setResult(null); setEquipmentLevel(event.target.value); }} required />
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
