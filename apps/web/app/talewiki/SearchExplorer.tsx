"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import styles from "./talewiki.module.css";
import {
  TALEWIKI_CATEGORIES,
  articleHref,
  comparePages,
  fetchIndex,
  freshnessScore,
  type TaleWikiIndex,
  type TaleWikiPageMeta,
} from "./types";

const RESULT_LIMIT = 100;

type CategoryNode = {
  category: string;
  count: number;
  subcategories: { name: string; count: number }[];
};

function buildTree(pages: TaleWikiPageMeta[]): CategoryNode[] {
  const byCategory = new Map<string, Map<string, number>>();
  const counts = new Map<string, number>();
  for (const p of pages) {
    if (!p.category) continue;
    counts.set(p.category, (counts.get(p.category) ?? 0) + 1);
    if (p.subcategory) {
      const subs = byCategory.get(p.category) ?? new Map<string, number>();
      subs.set(p.subcategory, (subs.get(p.subcategory) ?? 0) + 1);
      byCategory.set(p.category, subs);
    }
  }
  const known = TALEWIKI_CATEGORIES.filter((c) => counts.has(c));
  const extra = [...counts.keys()].filter(
    (c) => !(TALEWIKI_CATEGORIES as readonly string[]).includes(c),
  );
  return [...known, ...extra].map((category) => ({
    category,
    count: counts.get(category) ?? 0,
    subcategories: [...(byCategory.get(category)?.entries() ?? [])]
      .map(([name, count]) => ({ name, count }))
      .sort((a, b) => b.count - a.count || a.name.localeCompare(b.name, "ja")),
  }));
}

function uniqueValues(
  pages: TaleWikiPageMeta[],
  pick: (p: TaleWikiPageMeta) => string | null,
  sort?: (a: string, b: string) => number,
): string[] {
  const set = new Set<string>();
  for (const p of pages) {
    const v = pick(p);
    if (v) set.add(v);
  }
  const values = [...set];
  return sort ? values.sort(sort) : values.sort((a, b) => a.localeCompare(b, "ja"));
}

function matchesQuery(page: TaleWikiPageMeta, terms: string[]): boolean {
  if (terms.length === 0) return true;
  const haystack = [page.name, page.title, page.region ?? "", page.excerpt, ...page.headings]
    .join("\n")
    .toLowerCase();
  return terms.every((t) => haystack.includes(t));
}

export default function SearchExplorer() {
  const [index, setIndex] = useState<TaleWikiIndex | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState<string | null>(null);
  const [subcategory, setSubcategory] = useState<string | null>(null);
  const [region, setRegion] = useState("");
  const [lvBand, setLvBand] = useState("");
  const [freshness, setFreshness] = useState("");
  const [reach, setReach] = useState("");

  useEffect(() => {
    let cancelled = false;
    fetchIndex()
      .then((data) => {
        if (!cancelled) setIndex(data);
      })
      .catch((e: unknown) => {
        if (!cancelled)
          setLoadError(e instanceof Error ? e.message : "データの読み込みに失敗しました");
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const pages = useMemo(() => index?.pages ?? [], [index]);
  const tree = useMemo(() => buildTree(pages), [pages]);
  const regions = useMemo(() => uniqueValues(pages, (p) => p.region), [pages]);
  const lvBands = useMemo(() => uniqueValues(pages, (p) => p.lvBand), [pages]);
  const freshnessValues = useMemo(
    () =>
      uniqueValues(pages, (p) => p.freshness, (a, b) => freshnessScore(a) - freshnessScore(b)),
    [pages],
  );
  const reachValues = useMemo(() => uniqueValues(pages, (p) => p.reach), [pages]);

  const results = useMemo(() => {
    const terms = query
      .toLowerCase()
      .split(/[\s　]+/)
      .map((t) => t.trim())
      .filter(Boolean);
    const filtered = pages.filter(
      (p) =>
        matchesQuery(p, terms) &&
        (!category || p.category === category) &&
        (!subcategory || p.subcategory === subcategory) &&
        (!region || p.region === region) &&
        (!lvBand || p.lvBand === lvBand) &&
        (!freshness || p.freshness === freshness) &&
        (!reach || p.reach === reach),
    );
    if (terms.length === 0) return filtered.sort(comparePages);
    // 検索時はタイトル完全一致・前方一致を上位に出す（アイテム実体の発見性のため）
    const joined = terms.join(" ");
    const rank = (p: TaleWikiPageMeta) => {
      const title = p.title.toLowerCase();
      if (title === joined) return 0;
      if (title.startsWith(joined)) return 1;
      return 2;
    };
    return filtered.sort((a, b) => rank(a) - rank(b) || comparePages(a, b));
  }, [pages, query, category, subcategory, region, lvBand, freshness, reach]);

  const selectCategory = (c: string | null, sub: string | null = null) => {
    setCategory(c);
    setSubcategory(sub);
  };

  const clearFilters = () => {
    setQuery("");
    selectCategory(null);
    setRegion("");
    setLvBand("");
    setFreshness("");
    setReach("");
  };

  const hasFilters =
    query || category || region || lvBand || freshness || reach;

  return (
    <div>
      <form
        className={styles.searchForm}
        onSubmit={(e) => e.preventDefault()}
        role="search"
      >
        <label className={styles.searchLabel} htmlFor="talewiki-search">
          ページを検索
        </label>
        <input
          id="talewiki-search"
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="キーワードを入力（空白区切りでAND検索）"
          className={styles.searchInputLarge}
        />
      </form>

      <div className={styles.filters} aria-label="タグで絞り込み">
        <label className={styles.filterItem}>
          地域
          <select value={region} onChange={(e) => setRegion(e.target.value)}>
            <option value="">すべて</option>
            {regions.map((v) => (
              <option key={v} value={v}>
                {v}
              </option>
            ))}
          </select>
        </label>
        <label className={styles.filterItem}>
          Lv帯
          <select value={lvBand} onChange={(e) => setLvBand(e.target.value)}>
            <option value="">すべて</option>
            {lvBands.map((v) => (
              <option key={v} value={v}>
                {v}
              </option>
            ))}
          </select>
        </label>
        <label className={styles.filterItem}>
          鮮度
          <select value={freshness} onChange={(e) => setFreshness(e.target.value)}>
            <option value="">すべて</option>
            {freshnessValues.map((v) => (
              <option key={v} value={v}>
                {v}
              </option>
            ))}
          </select>
        </label>
        <label className={styles.filterItem}>
          実用度
          <select value={reach} onChange={(e) => setReach(e.target.value)}>
            <option value="">すべて</option>
            {reachValues.map((v) => (
              <option key={v} value={v}>
                {v}
              </option>
            ))}
          </select>
        </label>
        {hasFilters ? (
          <button type="button" className={styles.clearButton} onClick={clearFilters}>
            絞り込みを解除
          </button>
        ) : null}
      </div>

      <nav className={styles.tree} aria-label="カテゴリツリー">
        <h2 className={styles.treeTitle}>カテゴリから探す</h2>
        <p className={styles.treeNote}>
          アイテム実体・個体（集約）は関係情報から自動生成されたページです。
        </p>
        <ul className={styles.treeList}>
          <li>
            <button
              type="button"
              className={
                category === null ? styles.treeButtonActive : styles.treeButton
              }
              onClick={() => selectCategory(null)}
            >
              すべて
              {index ? <span className={styles.treeCount}>{pages.length}</span> : null}
            </button>
          </li>
          {tree.map((node) => (
            <li key={node.category}>
              <button
                type="button"
                className={
                  category === node.category && subcategory === null
                    ? styles.treeButtonActive
                    : styles.treeButton
                }
                onClick={() => selectCategory(node.category)}
              >
                {node.category}
                <span className={styles.treeCount}>{node.count}</span>
              </button>
              {node.subcategories.length > 0 ? (
                <ul className={styles.treeSubList}>
                  {node.subcategories.map((sub) => (
                    <li key={sub.name}>
                      <button
                        type="button"
                        className={
                          category === node.category && subcategory === sub.name
                            ? styles.treeSubButtonActive
                            : styles.treeSubButton
                        }
                        onClick={() => selectCategory(node.category, sub.name)}
                      >
                        {sub.name}
                        <span className={styles.treeCount}>{sub.count}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              ) : null}
            </li>
          ))}
        </ul>
      </nav>

      <section aria-label="検索結果">
        {loadError ? (
          <p className={styles.empty}>
            データを読み込めませんでした。{loadError}
          </p>
        ) : !index ? (
          <p className={styles.empty}>読み込み中…</p>
        ) : (
          <>
            <p className={styles.resultCount}>
              {results.length}件
              {results.length > RESULT_LIMIT
                ? `（鮮度順に上位${RESULT_LIMIT}件を表示しています）`
                : ""}
              {category
                ? ` — ${category}${subcategory ? ` / ${subcategory}` : ""}`
                : ""}
            </p>
            {results.length === 0 ? (
              <p className={styles.empty}>一致するページがありません。</p>
            ) : (
              <ul className={styles.cardList}>
                {results.slice(0, RESULT_LIMIT).map((p) => (
                  <li key={p.id} className={styles.card}>
                    <Link href={articleHref(p.id)} className={styles.cardLink}>
                      <span className={styles.cardName}>{p.title}</span>
                      <span className={styles.cardMeta}>
                        {p.category ? (
                          <span>
                            {p.category}
                            {p.subcategory ? ` / ${p.subcategory}` : ""}
                          </span>
                        ) : null}
                        <span className={styles.badgeFresh}>{p.freshness}</span>
                        {p.reach ? (
                          <span className={styles.badgeReach}>{p.reach}</span>
                        ) : null}
                        {p.region ? <span>{p.region}</span> : null}
                        {p.lvBand ? <span>Lv帯: {p.lvBand}</span> : null}
                      </span>
                      {p.excerpt ? (
                        <span className={styles.cardExcerpt}>{p.excerpt}</span>
                      ) : null}
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
      </section>
    </div>
  );
}
