"use client";

// BFFモードのトップ。検索が主軸で中央に検索フォームを置き、
// カテゴリ・種別のサイドバーは普段隠して補助に回す。
// サイドバーに出すのは検索結果として返ってきたカテゴリ・種別だけ。

import Link from "next/link";
import { useCallback, useMemo, useRef, useState, type FormEvent } from "react";
import styles from "../talewiki.module.css";
import { BffError, searchTalewiki } from "../../../lib/talewiki/bff/client";
import BffAsk from "./BffAsk";
import { EntityBadges } from "./DocumentRenderer";
import type { BffCategoryCount, BffSearchResult } from "../../../lib/talewiki/bff/types";
import { categoryLabel, categoryType, typeLabel, viewHref } from "../../../lib/talewiki/bff/types";

const EXAMPLE_QUERIES = ["調合スキル", "アビス装備", "討伐戦"];

export default function BffExplorer() {
  const [query, setQuery] = useState("");
  const [submittedQuery, setSubmittedQuery] = useState("");
  const [typeFilter, setTypeFilter] = useState<string | null>(null);
  const [categoryFilter, setCategoryFilter] = useState<string | null>(null);
  const [results, setResults] = useState<BffSearchResult[] | null>(null);
  const [categories, setCategories] = useState<BffCategoryCount[]>([]);
  const [knownTypes, setKnownTypes] = useState<string[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const abortRef = useRef<AbortController | null>(null);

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
      setResults(response.results);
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
      if (
        searchError instanceof DOMException &&
        searchError.name === "AbortError"
      ) {
        return;
      }
      setResults(null);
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
    void runSearch(query, typeFilter);
  };

  const closeSidebarOnMobile = () => {
    if (window.matchMedia("(max-width: 860px)").matches) {
      setSidebarOpen(false);
    }
  };

  const selectType = (type: string | null) => {
    setTypeFilter(type);
    setCategoryFilter(null);
    closeSidebarOnMobile();
    if (submittedQuery) void runSearch(submittedQuery, type);
  };

  const selectCategory = (path: string | null) => {
    setCategoryFilter(path);
    closeSidebarOnMobile();
    if (!path || !submittedQuery) return;
    const type = categoryType(path);
    if (type && type !== typeFilter) {
      setTypeFilter(type);
      void runSearch(submittedQuery, type);
    }
  };

  const clearSelection = () => {
    setQuery("");
    setSubmittedQuery("");
    setTypeFilter(null);
    setCategoryFilter(null);
    setResults(null);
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

  const hasSelection = Boolean(submittedQuery || typeFilter || categoryFilter);
  const currentLabel = categoryFilter
    ? categoryLabel(categoryFilter)
    : typeFilter
      ? typeLabel(typeFilter)
      : undefined;

  return (
    <div>
      <form className={styles.searchForm} onSubmit={onSearch} role="search">
        <label className={styles.searchLabel} htmlFor="talewiki-bff-search">
          ページを検索
        </label>
        <div className={styles.ragInputRow}>
          <input
            id="talewiki-bff-search"
            type="search"
            value={query}
            maxLength={200}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="モンスター名、アイテム名、場所名などを入力"
            className={styles.ragInput}
          />
          <button
            type="submit"
            className={styles.ragAskButton}
            disabled={loading || !query.trim()}
          >
            {loading ? "検索中…" : "検索"}
          </button>
        </div>
        {results === null && !error ? (
          <p className={styles.ragNote}>
            例：
            {EXAMPLE_QUERIES.map((example) => (
              <button
                key={example}
                type="button"
                className={styles.ragSettingsToggle}
                onClick={() => {
                  setQuery(example);
                  setCategoryFilter(null);
                  void runSearch(example, typeFilter);
                }}
              >
                {example}
              </button>
            ))}
          </p>
        ) : null}
      </form>

      {hasSelection ? (
        <div className={styles.explorerToolbar}>
          <button
            type="button"
            className={styles.categoryToggle}
            aria-expanded={sidebarOpen}
            aria-controls="talewiki-bff-sidebar"
            onClick={() => setSidebarOpen((open) => !open)}
          >
            {sidebarOpen ? "分類を閉じる" : "分類から探す"}
          </button>
          {currentLabel ? (
            <span className={styles.currentCategory}>{currentLabel}</span>
          ) : null}
          <button type="button" className={styles.clearButton} onClick={clearSelection}>
            検索・分類を解除
          </button>
        </div>
      ) : null}

      <div className={sidebarOpen ? styles.explorerLayoutOpen : styles.explorerLayout}>
        {sidebarOpen ? (
          <>
            <button
              type="button"
              className={styles.sidebarBackdrop}
              aria-label="分類を閉じる"
              onClick={() => setSidebarOpen(false)}
            />
            <nav
              id="talewiki-bff-sidebar"
              className={styles.sidebar}
              aria-label="分類"
            >
              <div className={styles.sidebarHeader}>
                <h2 className={styles.treeTitle}>分類</h2>
                <button
                  type="button"
                  className={styles.sidebarClose}
                  onClick={() => setSidebarOpen(false)}
                >
                  閉じる
                </button>
              </div>
              {knownTypes.length > 0 ? (
                <>
                  <h3 className={styles.sidebarGroupTitle}>種別</h3>
                  <ul className={styles.treeList}>
                    <li>
                      <button
                        type="button"
                        className={
                          typeFilter === null && categoryFilter === null
                            ? styles.treeButtonActive
                            : styles.treeButton
                        }
                        onClick={() => selectType(null)}
                      >
                        <span>すべて</span>
                      </button>
                    </li>
                    {knownTypes.map((type) => (
                      <li key={type}>
                        <button
                          type="button"
                          className={
                            typeFilter === type && categoryFilter === null
                              ? styles.treeButtonActive
                              : styles.treeButton
                          }
                          onClick={() => selectType(type)}
                        >
                          <span>{typeLabel(type)}</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                </>
              ) : null}
              {categories.length > 0 ? (
                <>
                  <h3 className={styles.sidebarGroupTitle}>カテゴリ</h3>
                  <ul className={styles.treeList}>
                    {categories.map((category) => {
                      const label = categoryLabel(category.path);
                      if (!label) return null;
                      return (
                        <li key={category.path}>
                          <button
                            type="button"
                            className={
                              categoryFilter === category.path
                                ? styles.treeButtonActive
                                : styles.treeButton
                            }
                            onClick={() => selectCategory(category.path)}
                          >
                            <span>{label}</span>
                            <span className={styles.treeCount}>{category.count}</span>
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                </>
              ) : null}
              {knownTypes.length === 0 && categories.length === 0 ? (
                <p className={styles.empty}>
                  検索すると、結果に含まれる分類がここに出ます。
                </p>
              ) : null}
            </nav>
          </>
        ) : null}

        <section className={styles.results} aria-label="検索結果">
          {error ? (
            <>
              <p className={styles.ragError} role="alert">
                {error}
              </p>
              {submittedQuery ? (
                <p>
                  <button
                    type="button"
                    className={styles.clearButton}
                    onClick={() => void runSearch(submittedQuery, typeFilter)}
                  >
                    もう一度検索する
                  </button>
                </p>
              ) : null}
            </>
          ) : loading && visibleResults === null ? (
            <p className={styles.empty}>検索しています…</p>
          ) : visibleResults !== null ? (
            <>
              <p className={styles.resultCount}>
                「{submittedQuery}」の検索結果 {visibleResults.length}件
                {categoryFilter && results && visibleResults.length !== results.length
                  ? `（分類で絞り込み中。全${results.length}件）`
                  : ""}
                {loading ? "（更新中…）" : ""}
              </p>
              {visibleResults.length === 0 ? (
                <p className={styles.empty}>
                  一致するページがありません。言葉を変えて探すか、下の質問で聞いてみてください。
                </p>
              ) : (
                <ul className={styles.cardList}>
                  {visibleResults.map((result) => {
                    const categoryLabels = result.categories
                      .map(categoryLabel)
                      .filter((label): label is string => Boolean(label));
                    const card = (
                      <>
                        <span className={styles.cardName}>{result.title}</span>
                        <span className={styles.cardMeta}>
                          <EntityBadges entity={result} />
                          {categoryLabels.length > 0 ? (
                            <span>{categoryLabels.join("、")}</span>
                          ) : null}
                        </span>
                        {result.summary ? (
                          <span className={styles.cardExcerpt}>{result.summary}</span>
                        ) : null}
                      </>
                    );
                    return (
                      <li key={result.id} className={styles.card}>
                        {result.type && result.slug ? (
                          <Link
                            href={viewHref(result.type, result.slug)}
                            className={styles.cardLink}
                          >
                            {card}
                          </Link>
                        ) : (
                          <span className={styles.cardLink}>{card}</span>
                        )}
                      </li>
                    );
                  })}
                </ul>
              )}
            </>
          ) : null}
        </section>
      </div>

      <BffAsk />
    </div>
  );
}
