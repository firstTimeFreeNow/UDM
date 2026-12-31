"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import styles from "../talewiki.module.css";
import { BffError, searchTalewiki } from "../../../lib/talewiki/bff/client";
import { createPortal } from "react-dom";
import { EntityBadges } from "./DocumentRenderer";
import EntityIcon from "../EntityIcon";
import type { BffSearchResult, BffSimulatorGuidance } from "../../../lib/talewiki/bff/types";
import { categoryLabel, hasPlannerGuidance, plannerHref, viewHref } from "../../../lib/talewiki/bff/types";

export default function BffExplorer({ sidebarTarget, onSearchStart }: { sidebarTarget: HTMLDivElement | null; onSearchStart: () => void }) {
  const [query, setQuery] = useState("");
  const [submittedQuery, setSubmittedQuery] = useState("");
  const [results, setResults] = useState<BffSearchResult[] | null>(null);
  const [searchGuidance, setSearchGuidance] = useState<BffSimulatorGuidance[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => () => abortRef.current?.abort(), []);

  const runSearch = useCallback(async (q: string) => {
    const trimmed = q.trim();
    if (!trimmed) return;
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setLoading(true);
    setError(null);
    setSubmittedQuery(trimmed);
    try {
      const response = await searchTalewiki(trimmed, {
        limit: 50,
        signal: controller.signal,
      });
      if (abortRef.current !== controller) return;
      setResults(response.results);
      setSearchGuidance(response.simulatorGuidance ?? []);
    } catch (searchError) {
      if (abortRef.current !== controller) return;
      if (
        searchError instanceof DOMException &&
        searchError.name === "AbortError"
      ) {
        return;
      }
      setResults(null);
      setSearchGuidance([]);
      setError(
        searchError instanceof BffError
          ? searchError.message
          : "検索できませんでした。時間をおいてもう一度お試しください。",
      );
    } finally {
      if (abortRef.current === controller) setLoading(false);
    }
  }, []);

  const onSearch = (event: FormEvent) => {
    event.preventDefault();
    onSearchStart();
    void runSearch(query);
  };

  const clearSelection = () => {
    abortRef.current?.abort();
    abortRef.current = null;
    setLoading(false);
    setQuery("");
    setSubmittedQuery("");
    setResults(null);
    setSearchGuidance([]);
    setError(null);
  };

  return (
    <>
      {sidebarTarget ? createPortal(
        <div className={styles.workspaceSearch}>
          <form onSubmit={onSearch} role="search">
            <label className={styles.searchLabel} htmlFor="talewiki-bff-search">記事を検索</label>
            <div className={styles.ragInputRow}>
              <input id="talewiki-bff-search" type="search" value={query} maxLength={200}
                onChange={(event) => setQuery(event.target.value)} placeholder="アイテム・モンスター名など"
                className={styles.ragInput} />
              <button type="submit" className={styles.ragAskButton} disabled={loading || !query.trim()}>検索</button>
            </div>
          </form>
          {submittedQuery ? <button type="button" className={styles.clearButton} onClick={clearSelection}>検索を解除</button> : null}
        </div>, sidebarTarget) : null}
      <section className={styles.searchContent} aria-label="検索結果" aria-busy={loading}>
        <h1>記事を探す</h1>
        {error ? <div role="alert"><p className={styles.ragError}>{error}</p><button type="button" className={styles.clearButton}
          onClick={() => void runSearch(submittedQuery)}>もう一度検索する</button></div> :
          loading ? <p className={styles.empty} role="status">検索しています…</p> : results !== null ? <>
            <p className={styles.resultCount}>「{submittedQuery}」の検索結果 {results.length}件</p>
            {hasPlannerGuidance(searchGuidance) ? (
              <p className={styles.empty}>
                <Link href={plannerHref(searchGuidance)} className={styles.ragSourceLink}>装備条件・強化計画</Link>
              </p>
            ) : null}
            {results.length === 0 ? <p className={styles.empty}>一致する記事がありません。言葉を変えて探してください。</p> :
              <ul className={styles.cardList}>{results.map((result) => <li key={result.id} className={styles.card}>
                <Link href={viewHref(result.type, result.slug)} className={styles.cardLink}>
                  <span className={styles.cardName}><EntityIcon image={result.image} />{result.title}</span>
                  <span className={styles.cardMeta}><EntityBadges entity={result} />
                    {result.categories.map(categoryLabel).filter(Boolean).join("、")}</span>
                  {result.summary ? <span className={styles.cardExcerpt}>{result.summary}</span> : null}
                </Link>
                {result.simulatorGuidance && result.simulatorGuidance.length > 0 ? (
                  <span className={styles.cardMeta}>
                    {result.simulatorGuidance.map((guidance) => (
                      <Link key={guidance.ruleId} href={guidance.href} className={styles.ragSourceLink}>
                        {guidance.ruleName ? `${guidance.ruleName}をシミュレータで確認する` : "シミュレータで確認する"}
                      </Link>
                    ))}
                    {hasPlannerGuidance(result.simulatorGuidance) ? (
                      <Link href={plannerHref(result.simulatorGuidance)} className={styles.ragSourceLink}>
                        装備一式の計画を確認する
                      </Link>
                    ) : null}
                  </span>
                ) : null}
              </li>)}</ul>}
          </> : <p className={styles.empty}>左の検索欄から記事を探せます。</p>}
      </section>
    </>
  );
}
