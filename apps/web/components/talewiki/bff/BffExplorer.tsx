"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import styles from "../talewiki.module.css";
import { BffError, searchTalewiki } from "../../../lib/talewiki/bff/client";
import { createPortal } from "react-dom";
import { EntityBadges } from "./DocumentRenderer";
import type { BffCategoryCount, BffSearchResult, BffSimulatorGuidance } from "../../../lib/talewiki/bff/types";
import { categoryLabel, categoryType, hasPlannerGuidance, PLANNER_HREF, typeLabel, viewHref } from "../../../lib/talewiki/bff/types";

export default function BffExplorer({ sidebarTarget, onSearchStart }: { sidebarTarget: HTMLDivElement | null; onSearchStart: () => void }) {
  const [query, setQuery] = useState("");
  const [submittedQuery, setSubmittedQuery] = useState("");
  const [typeFilter, setTypeFilter] = useState<string | null>(null);
  const [categoryFilter, setCategoryFilter] = useState<string | null>(null);
  const [results, setResults] = useState<BffSearchResult[] | null>(null);
  const [searchGuidance, setSearchGuidance] = useState<BffSimulatorGuidance[]>([]);
  const [categories, setCategories] = useState<BffCategoryCount[]>([]);
  const [knownTypes, setKnownTypes] = useState<string[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => () => abortRef.current?.abort(), []);

  const runSearch = useCallback(async (q: string, type: string | null) => {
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
        type: type ?? undefined,
        limit: 50,
        signal: controller.signal,
      });
      if (abortRef.current !== controller) return;
      setResults(response.results);
      setSearchGuidance(response.simulatorGuidance ?? []);
      // 絞り込みで消えないよう、返ってきたカテゴリ・種別は蓄積する
      setCategories((prev) => {
        const merged = new Map(prev.map((category) => [category.path, category]));
        for (const category of response.categories) {
          merged.set(category.path, category);
        }
        return [...merged.values()].sort(
          (a, b) => b.count - a.count || a.path.localeCompare(b.path),
        );
      });
      setKnownTypes((prev) => {
        const merged = new Set(prev);
        for (const result of response.results) {
          if (result.type && typeLabel(result.type)) merged.add(result.type);
        }
        return [...merged];
      });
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
    setCategoryFilter(null);
    onSearchStart();
    void runSearch(query, typeFilter);
  };

  const selectType = (type: string | null) => {
    setTypeFilter(type);
    setCategoryFilter(null);
    onSearchStart();
    if (submittedQuery) void runSearch(submittedQuery, type);
  };

  const selectCategory = (path: string | null) => {
    setCategoryFilter(path);
    onSearchStart();
    if (!path || !submittedQuery) return;
    const type = categoryType(path);
    if (type && type !== typeFilter) {
      setTypeFilter(type);
      void runSearch(submittedQuery, type);
    }
  };

  const clearSelection = () => {
    abortRef.current?.abort();
    abortRef.current = null;
    setLoading(false);
    setQuery("");
    setSubmittedQuery("");
    setTypeFilter(null);
    setCategoryFilter(null);
    setResults(null);
    setSearchGuidance([]);
    setError(null);
  };

  const visibleResults = useMemo(() => {
    if (!results) return null;
    if (!categoryFilter) return results;
    return results.filter((result) =>
      result.categories.some(
        (category) =>
          category === categoryFilter ||
          category.startsWith(`${categoryFilter}/`),
      ),
    );
  }, [results, categoryFilter]);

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
          {knownTypes.length > 0 ? <label className={styles.filterLabel}>種別
            <select value={typeFilter ?? ""} onChange={(event) => selectType(event.target.value || null)}>
              <option value="">すべて</option>
              {knownTypes.map((type) => <option key={type} value={type}>{typeLabel(type)}</option>)}
            </select>
          </label> : null}
          {categories.some((category) => categoryLabel(category.path)) ? <label className={styles.filterLabel}>カテゴリ
            <select value={categoryFilter ?? ""} onChange={(event) => selectCategory(event.target.value || null)}>
              <option value="">すべて</option>
              {categories.map((category) => categoryLabel(category.path) ?
                <option key={category.path} value={category.path}>{categoryLabel(category.path)}（{category.count}）</option> : null)}
            </select>
          </label> : null}
          {submittedQuery ? <button type="button" className={styles.clearButton} onClick={clearSelection}>検索・分類を解除</button> : null}
        </div>, sidebarTarget) : null}
      <section className={styles.searchContent} aria-label="検索結果" aria-busy={loading}>
        <h1>記事を探す</h1>
        {error ? <div role="alert"><p className={styles.ragError}>{error}</p><button type="button" className={styles.clearButton}
          onClick={() => void runSearch(submittedQuery, typeFilter)}>もう一度検索する</button></div> :
          loading ? <p className={styles.empty} role="status">検索しています…</p> : visibleResults !== null ? <>
            <p className={styles.resultCount}>「{submittedQuery}」の検索結果 {visibleResults.length}件</p>
            {hasPlannerGuidance(searchGuidance) ? (
              <p className={styles.empty}>
                装備一式・予算・期間・在庫を含めた計画は
                <Link href={PLANNER_HREF} className={styles.ragSourceLink}>TalesNote 装備条件・強化計画</Link>
                で確認できます。
              </p>
            ) : null}
            {visibleResults.length === 0 ? <p className={styles.empty}>一致する記事がありません。言葉や分類を変えて探してください。</p> :
              <ul className={styles.cardList}>{visibleResults.map((result) => <li key={result.id} className={styles.card}>
                <Link href={viewHref(result.type, result.slug)} className={styles.cardLink}>
                  <span className={styles.cardName}>{result.title}</span>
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
                      <Link href={PLANNER_HREF} className={styles.ragSourceLink}>
                        装備一式の計画を確認する
                      </Link>
                    ) : null}
                  </span>
                ) : null}
              </li>)}</ul>}
          </> : <p className={styles.empty}>左の検索欄から記事を探せます。</p>}
        <details className={styles.legend}>
          <summary>鮮度・実用度の見方</summary>
          <dl className={styles.legendList}>
            <div><dt>現行</dt><dd>現在の仕様に沿ってそのまま使える情報です。</dd></div>
            <div><dt>準現行</dt><dd>大きな仕様変更の影響は受けていないと考えられる情報です。一部古い可能性があります。</dd></div>
            <div><dt>時期不明</dt><dd>情報の時期が特定できないものです。</dd></div>
            <div><dt>実用度</dt><dd>主流層＝多くのプレイヤーの到達範囲、最上位層＝エンドコンテンツ層、汎用＝層を問わない情報です。</dd></div>
          </dl>
        </details>
      </section>
    </>
  );
}
