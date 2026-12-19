import { Suspense } from "react";
import ViewRouter from "./bff/ViewRouter";
import styles from "./talewiki.module.css";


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
