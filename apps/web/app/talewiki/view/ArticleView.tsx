"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import styles from "../talewiki.module.css";
import {
  articleHref,
  fetchIndex,
  fetchPageBody,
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
  const bodyRef = useRef<HTMLDivElement>(null);

  // 補完データの鮮度処理：期限切れ観測（観測日+365日）を除去し、
  // 価格観測に鮮度ラベル（30日超「やや古い」、90日超「古い観測」）を付ける
  useEffect(() => {
    if (state.status !== "ready" || !bodyRef.current) return;
    const root = bodyRef.current;
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    root.querySelectorAll<HTMLElement>("[data-expires]").forEach((el) => {
      const expires = new Date(`${el.dataset.expires}T00:00:00`);
      if (!Number.isNaN(expires.getTime()) && today > expires) el.remove();
    });
    root
      .querySelectorAll<HTMLElement>(".tw-supplement-reality")
      .forEach((section) => {
        if (!section.querySelector(".tw-observation")) section.remove();
      });
    root
      .querySelectorAll<HTMLElement>(".tw-observation-price[data-observed]")
      .forEach((el) => {
        const observed = new Date(`${el.dataset.observed}T00:00:00`);
        if (Number.isNaN(observed.getTime())) return;
        const days = Math.floor(
          (today.getTime() - observed.getTime()) / 86_400_000,
        );
        const label =
          days > 90 ? "古い観測" : days > 30 ? "やや古い" : "直近の観測";
        const span = el.querySelector(".tw-price-staleness");
        if (span) span.textContent = `（${label}）`;
      });
  }, [state]);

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
        const body = await fetchPageBody(meta);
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
        {meta.entity ? (
          <span className={styles.badgeEntity}>
            {meta.entity === "item" ? "アイテム実体（生成）" : "モンスター実体（生成）"}
          </span>
        ) : null}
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
        ref={bodyRef}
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
