import type { Metadata } from "next";
import { Suspense } from "react";
import ViewRouter from "../bff/ViewRouter";
import styles from "../talewiki.module.css";

export const metadata: Metadata = {
  title: "TaleWiki 記事",
  description: "TaleWikiクロールデータの記事表示",
  robots: { index: false, follow: false },
};

export default function TaleWikiViewPage() {
  return (
    <Suspense
      fallback={
        <main className={styles.container}>
          <p className={styles.empty}>読み込み中…</p>
        </main>
      }
    >
      <ViewRouter />
    </Suspense>
  );
}
