"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import RagSearch from "./RagSearch";
import styles from "../talewiki.module.css";
import {
  TALEWIKI_CATEGORIES,
  articleHref,
  comparePages,
  fetchIndex,
  type TaleWikiIndex,
  type TaleWikiPageMeta,
} from "../../../lib/talewiki/types";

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
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [expandedCategory, setExpandedCategory] = useState<string | null>(null);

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
        (!subcategory || p.subcategory === subcategory),
    );
    if (terms.length === 0) return filtered.sort(comparePages);
    const joined = terms.join(" ");
    const rank = (p: TaleWikiPageMeta) => {
      const title = p.title.toLowerCase();
      if (title === joined) return 0;
      if (title.startsWith(joined)) return 1;
      return 2;
    };
    return filtered.sort((a, b) => rank(a) - rank(b) || comparePages(a, b));
  }, [pages, query, category, subcategory]);

  const closeSidebarOnMobile = () => {
    if (window.matchMedia("(max-width: 860px)").matches) {
      setSidebarOpen(false);
    }
  };

  const selectCategory = (c: string | null, sub: string | null = null) => {
    setCategory(c);
    setSubcategory(sub);
    if (c) setExpandedCategory(c);
    closeSidebarOnMobile();
  };

  const clearSelection = () => {
    setQuery("");
    setCategory(null);
    setSubcategory(null);
  };

  const hasSelection = Boolean(query || category);

  return (
    <div>
      <RagSearch pages={pages} />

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
          placeholder="モンスター名、アイテム名、場所名などを入力"
          className={styles.searchInputLarge}
        />
      </form>

      <div className={styles.explorerToolbar}>
        <button
          type="button"
          className={styles.categoryToggle}
          aria-expanded={sidebarOpen}
          aria-controls="talewiki-category-sidebar"
          onClick={() => setSidebarOpen((open) => !open)}
        >
          {sidebarOpen ? "カテゴリを閉じる" : "カテゴリから探す"}
        </button>
        {category ? (
          <span className={styles.currentCategory}>
            {category}
            {subcategory ? ` / ${subcategory}` : ""}
          </span>
        ) : null}
        {hasSelection ? (
          <button type="button" className={styles.clearButton} onClick={clearSelection}>
            検索・カテゴリを解除
          </button>
        ) : null}
      </div>

      <div className={sidebarOpen ? styles.explorerLayoutOpen : styles.explorerLayout}>
        {sidebarOpen ? (
          <>
            <button
              type="button"
              className={styles.sidebarBackdrop}
              aria-label="カテゴリを閉じる"
              onClick={() => setSidebarOpen(false)}
            />
            <nav
              id="talewiki-category-sidebar"
              className={styles.sidebar}
              aria-label="カテゴリ"
            >
              <div className={styles.sidebarHeader}>
                <h2 className={styles.treeTitle}>カテゴリ</h2>
                <button
                  type="button"
                  className={styles.sidebarClose}
                  onClick={() => setSidebarOpen(false)}
                >
                  閉じる
                </button>
              </div>
              <ul className={styles.treeList}>
                <li>
                  <button
                    type="button"
                    className={
                      category === null ? styles.treeButtonActive : styles.treeButton
                    }
                    onClick={() => selectCategory(null)}
                  >
                    <span>すべて</span>
                    {index ? <span className={styles.treeCount}>{pages.length}</span> : null}
                  </button>
                </li>
                {tree.map((node) => {
                  const expanded = expandedCategory === node.category;
                  return (
                    <li key={node.category} className={styles.treeNode}>
                      <div className={styles.treeCategoryRow}>
                        <button
                          type="button"
                          className={
                            category === node.category && subcategory === null
                              ? styles.treeButtonActive
                              : styles.treeButton
                          }
                          onClick={() => selectCategory(node.category)}
                        >
                          <span>{node.category}</span>
                          <span className={styles.treeCount}>{node.count}</span>
                        </button>
                        {node.subcategories.length > 0 ? (
                          <button
                            type="button"
                            className={styles.treeExpandButton}
                            aria-expanded={expanded}
                            aria-label={`${node.category}の分類を${expanded ? "閉じる" : "開く"}`}
                            onClick={() =>
                              setExpandedCategory(expanded ? null : node.category)
                            }
                          >
                            {expanded ? "−" : "+"}
                          </button>
                        ) : null}
                      </div>
                      {expanded && node.subcategories.length > 0 ? (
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
                                <span>{sub.name}</span>
                                <span className={styles.treeCount}>{sub.count}</span>
                              </button>
                            </li>
                          ))}
                        </ul>
                      ) : null}
                    </li>
                  );
                })}
              </ul>
            </nav>
          </>
        ) : null}

        <section className={styles.results} aria-label="検索結果">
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
                        </span>
                        {p.description ? (
                          <span className={styles.cardExcerpt}>
                            {p.description}
                          </span>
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
    </div>
  );
}
