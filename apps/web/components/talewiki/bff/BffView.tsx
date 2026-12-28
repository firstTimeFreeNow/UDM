"use client";

// BFFモードの知識ビュー。静的書き出しのため動的ルートは使わず、
// /talewiki/view/?type=...&slug=... のクエリで対象を受け取る。

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import styles from "../talewiki.module.css";
import { BffError, fetchTalewikiView } from "../../../lib/talewiki/bff/client";
import DocumentRenderer, { EntityBadges, EntityLink } from "./DocumentRenderer";
import type { BffViewResponse } from "../../../lib/talewiki/bff/types";
import { categoryLabel, hasPlannerGuidance, PLANNER_HREF, typeLabel } from "../../../lib/talewiki/bff/types";

type State =
  | { status: "loading" }
  | { status: "invalid"; message: string }
  | { status: "error"; message: string }
  | { status: "ready"; view: BffViewResponse };

export default function BffView() {
  const searchParams = useSearchParams();
  const type = searchParams.get("type");
  const slug = searchParams.get("slug");
  return <BffArticle key={`${type}/${slug}`} type={type} slug={slug} />;
}

export function BffArticle({ type, slug }: { type: string | null; slug: string | null }) {
  const [state, setState] = useState<State>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);

  const load = useCallback(async (isActive: () => boolean) => {
    if (!type || !slug) {
      setState({
        status: "invalid",
        message: "ページの指定が正しくありません。トップから探し直してください。",
      });
      return;
    }
    setState({ status: "loading" });
    try {
      const view = await fetchTalewikiView(type, slug);
      if (isActive()) setState({ status: "ready", view });
    } catch (error) {
      if (!isActive()) return;
      if (error instanceof BffError && error.code === "NOT_FOUND") {
        setState({ status: "invalid", message: error.message });
      } else {
        setState({
          status: "error",
          message:
            error instanceof BffError
              ? error.message
              : "ページを読み込めませんでした。時間をおいてもう一度お試しください。",
        });
      }
    }
  }, [type, slug]);

  useEffect(() => {
    let active = true;
    void load(() => active);
    return () => { active = false; };
  }, [load, attempt]);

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
        <p className={styles.empty} role="alert">
          {state.message}
        </p>
        {state.status === "error" ? (
          <p>
            <button
              type="button"
              className={styles.clearButton}
              onClick={() => setAttempt((value) => value + 1)}
            >
              もう一度読み込む
            </button>
          </p>
        ) : null}
        <p className={styles.back}>
          <Link href="/talewiki/">← TaleWikiトップへ戻る</Link>
        </p>
      </main>
    );
  }

  const { entity, sections, related, sources, simulatorGuidance } = state.view;
  const categoryLabels = entity.categories
    .map(categoryLabel)
    .filter((label): label is string => Boolean(label));

  return (
    <main className={styles.container}>
      <nav className={styles.breadcrumb} aria-label="パンくず">
        <Link href="/talewiki/">TaleWikiトップ</Link>
        {typeLabel(entity.type) ? (
          <>
            <span aria-hidden="true"> &gt; </span>
            <span>{typeLabel(entity.type)}</span>
          </>
        ) : null}
        <span aria-hidden="true"> &gt; </span>
        <span>{entity.title}</span>
      </nav>

      <h1 className={styles.pageTitle}>{entity.title}</h1>

      <p className={styles.badges}>
        <EntityBadges entity={entity} />
        {categoryLabels.map((label) => (
          <span key={label} className={styles.badgeMeta}>
            {label}
          </span>
        ))}
      </p>

      {entity.summary ? <p className={styles.docSummary}>{entity.summary}</p> : null}

      {simulatorGuidance.length > 0 ? (
        <section className={styles.related} aria-label="シミュレータ">
          <h2 className={styles.relatedTitle}>シミュレータ</h2>
          <ul className={styles.relatedList}>
            {simulatorGuidance.map((item) => (
              <li key={item.ruleId}>
                <Link href={item.href}>
                  {item.ruleName ? `${item.ruleName}を条件を変えて試す` : "条件を変えて試す"}
                </Link>
                {item.failureStatement ? <span>（{item.failureStatement}{item.failureBasis === "user_confirmed" ? "ユーザー確認済みの前提です。" : ""}）</span> : null}
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      {hasPlannerGuidance(simulatorGuidance) ? (
        <section className={styles.related} aria-label="装備条件・強化計画">
          <h2 className={styles.relatedTitle}>装備条件・強化計画</h2>
          <p>
            装備一式・予算・期間・在庫を含めた計画は
            <Link href={PLANNER_HREF}>TalesNote 装備条件・強化計画</Link>
            で確認できます。
          </p>
        </section>
      ) : null}

      <DocumentRenderer sections={sections} />

      {related.length > 0 ? (
        <section className={styles.related} aria-label="関連ページ">
          <h2 className={styles.relatedTitle}>関連ページ</h2>
          <ul className={styles.cardList}>
            {related.map((item) => (
              <li key={item.id} className={styles.card}>
                <span className={styles.cardLink}>
                  <EntityLink entity={item} className={styles.cardName} />
                  <span className={styles.cardMeta}>
                    {item.relationLabel ? <span>{item.relationLabel}</span> : null}
                    <EntityBadges entity={item} />
                  </span>
                  {item.summary ? (
                    <span className={styles.cardExcerpt}>{item.summary}</span>
                  ) : null}
                </span>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      {sources.length > 0 ? (
        <section className={styles.related} aria-label="出典">
          <h2 className={styles.relatedTitle}>出典</h2>
          <ul className={styles.relatedList}>
            {sources.map((source) => (
              <li key={source.id}>
                {source.url ? (
                  <a href={source.url} target="_blank" rel="noreferrer">
                    {source.title}
                  </a>
                ) : (
                  <span>{source.title}</span>
                )}
                {source.kindLabel ? (
                  <span className={styles.relatedRelation}>
                    （{source.kindLabel}）
                  </span>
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
