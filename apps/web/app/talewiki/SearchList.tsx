"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import styles from "./talewiki.module.css";

export type SamplePageSummary = {
  slug: string[];
  name: string;
  title: string;
  excerpt: string;
  category: string;
};

export default function SearchList({ pages }: { pages: SamplePageSummary[] }) {
  const [query, setQuery] = useState("");

  const groups = useMemo(() => {
    const q = query.trim().toLowerCase();
    const filtered = q
      ? pages.filter(
          (p) =>
            p.name.toLowerCase().includes(q) ||
            p.title.toLowerCase().includes(q) ||
            p.excerpt.toLowerCase().includes(q),
        )
      : pages;
    const byCategory = new Map<string, SamplePageSummary[]>();
    for (const p of filtered) {
      const list = byCategory.get(p.category) ?? [];
      list.push(p);
      byCategory.set(p.category, list);
    }
    return [...byCategory.entries()];
  }, [pages, query]);

  return (
    <div>
      <label className={styles.searchLabel}>
        ページを検索
        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="ページ名・タイトル・本文で検索"
          className={styles.searchInput}
        />
      </label>
      {groups.length === 0 ? (
        <p className={styles.empty}>一致するページがありません。</p>
      ) : (
        groups.map(([category, list]) => (
          <section key={category} className={styles.group}>
            <h2 className={styles.groupTitle}>{category}</h2>
            <ul className={styles.cardList}>
              {list.map((p) => (
                <li key={p.name} className={styles.card}>
                  <Link
                    href={`/talewiki/${p.slug.map(encodeURIComponent).join("/")}/`}
                    className={styles.cardLink}
                  >
                    <span className={styles.cardName}>{p.name}</span>
                    <span className={styles.cardExcerpt}>{p.excerpt}</span>
                  </Link>
                </li>
              ))}
            </ul>
          </section>
        ))
      )}
    </div>
  );
}
