"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import styles from "../talewiki.module.css";
import {
  articleHref,
  fetchIndex,
  fetchShard,
  type TaleWikiPageBody,
  type TaleWikiPageMeta,
} from "../types";

const ID_PATTERN = /^[0-9a-f]{24}$/;

type State =
  | { status: "loading" }
  | { status: "invalid"; message: string }
  | { status: "error"; message: string }
  | { status: "ready"; meta: TaleWikiPageMeta; body: TaleWikiPageBody; snapshot: string };

export default function ArticleView() {
  const searchParams = useSearchParams();
  const id = searchParams.get("p");
  const [state, setState] = useState<State>({ status: "loading" });

  useEffect(() => {
    let cancelled = false;
    if (!id || !ID_PATTERN.test(id)) {
      setState({
        status: "invalid",
        message: "ページの指定が正しくありません。トップから探し直してください。",
      });
      return;
    }
    (async () => {
      try {
        const index = await fetchIndex();
        const meta = index.pages.find((p) => p.id === id);
        if (!meta) {
          if (!cancelled)
            setState({
              status: "invalid",
              message: "指定されたページは見つかりませんでした。",
            });
          return;
        }
        const shard = await fetchShard(meta.shard);
        const body = shard.pages[meta.id];
        if (!body) {
          if (!cancelled)
            setState({
              status: "error",
              message: "このページの本文データが見つかりませんでした。",
            });
          return;
        }
        if (!cancelled)
          setState({ status: "ready", meta, body, snapshot: index.snapshot });
      } catch (e) {
        if (!cancelled)
          setState({
            status: "error",
            message:
              e instanceof Error ? e.message : "データの読み込みに失敗しました。",
          });
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [id]);

  if (state.status === "loading") {
    return (
      <main className={styles.container}>
        <p className={styles.empty}>読み込み中…</p>
      </main>
    );
  }

  if (state.status !== "ready") {
    return (
      <main className={styles.container}>
        <h1 className={styles.pageTitle}>ページを表示できません</h1>
        <p className={styles.empty}>{state.message}</p>
        <p className={styles.back}>
          <Link href="/talewiki/">← TaleWikiトップへ戻る</Link>
        </p>
      </main>
    );
  }

  const { meta, body, snapshot } = state;

  return (
    <main className={styles.container}>
      <nav className={styles.breadcrumb} aria-label="パンくず">
        <Link href="/talewiki/">TaleWikiトップ</Link>
        {meta.category ? (
          <>
            <span aria-hidden="true"> &gt; </span>
            <span>{meta.category}</span>
          </>
        ) : null}
        {meta.subcategory ? (
          <>
            <span aria-hidden="true"> &gt; </span>
            <span>{meta.subcategory}</span>
          </>
        ) : null}
        <span aria-hidden="true"> &gt; </span>
        <span>{meta.name}</span>
      </nav>

      <h1 className={styles.pageTitle}>{meta.title}</h1>

      <p className={styles.badges}>
        <span className={styles.badgeFresh}>{meta.freshness}</span>
        {meta.reach ? <span className={styles.badgeReach}>{meta.reach}</span> : null}
        {meta.region ? <span className={styles.badgeMeta}>{meta.region}</span> : null}
        {meta.lvBand ? (
          <span className={styles.badgeMeta}>Lv帯: {meta.lvBand}</span>
        ) : null}
      </p>

      <p className={styles.snapshotNote}>
        このページの情報は{snapshot}時点のものです。
      </p>

      {body.sectionNote ? (
        <p className={styles.notice}>{body.sectionNote}</p>
      ) : null}
      {body.mergeNote ? <p className={styles.notice}>{body.mergeNote}</p> : null}

      {body.sourceUrl ? (
        <p className={styles.source}>
          <a href={body.sourceUrl} target="_blank" rel="noreferrer">
            元のページ（TaleWiki）を開く
          </a>
        </p>
      ) : null}

      <div
        className={styles.body}
        dangerouslySetInnerHTML={{ __html: body.bodyHtml }}
      />

      {body.related && body.related.length > 0 ? (
        <section className={styles.related} aria-label="関連ページ">
          <h2 className={styles.relatedTitle}>関連ページ</h2>
          <ul className={styles.relatedList}>
            {body.related.map((rel) => (
              <li key={rel.id}>
                <Link href={articleHref(rel.id)}>{rel.name}</Link>
                {rel.relation ? (
                  <span className={styles.relatedRelation}>（{rel.relation}）</span>
                ) : null}
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <p className={styles.back}>
        <Link href="/talewiki/">← TaleWikiトップへ戻る</Link>
      </p>
    </main>
  );
}
