import type { Metadata } from "next";
import SearchList, { type SamplePageSummary } from "./SearchList";
import rawPages from "./data/sample-pages.json";
import styles from "./talewiki.module.css";

export const metadata: Metadata = {
  title: "TaleWiki サンプル",
  description: "TaleWikiクロールデータを見やすく再構成したサンプル",
  robots: { index: false, follow: false },
};

type SamplePage = SamplePageSummary & { bodyHtml: string; sourceUrl: string };

const pages = rawPages as SamplePage[];

export default function TaleWikiIndexPage() {
  const summaries: SamplePageSummary[] = pages.map((p) => ({
    slug: p.slug,
    name: p.name,
    title: p.title,
    excerpt: p.excerpt,
    category: p.name.includes("/") ? p.name.split("/")[0] : p.name,
  }));

  return (
    <main className={styles.container}>
      <header>
        <h1>TaleWiki サンプル</h1>
        <p className={styles.note}>
          これは、2026年11月4日に取得したTaleWikiクロールのスナップショットから
          {pages.length}
          ページを抜き出し、本文だけを読みやすく再構成したサンプルです。
          サンプルに含まれないページへのリンクは、元のTaleWikiへ移動します。
        </p>
      </header>
      <SearchList pages={summaries} />
    </main>
  );
}
