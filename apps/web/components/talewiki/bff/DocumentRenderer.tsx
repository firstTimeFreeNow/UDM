"use client";

// 構造化ドキュメント（セクション／段落／箇条書き／表／実体参照／出典参照）の描画。
// HTML文字列は使わず、サーバーが返した最新情報だけをそのまま出す。

import Link from "next/link";
import type { ReactNode } from "react";
import styles from "../talewiki.module.css";
import type {
  BffBlock,
  BffEntityRef,
  BffInline,
  BffSection,
  BffSource,
} from "../../../lib/talewiki/bff/types";
import { freshnessLabel, reachLabel, typeLabel, viewHref } from "../../../lib/talewiki/bff/types";

export function EntityBadges({ entity }: { entity: BffEntityRef }) {
  const type = typeLabel(entity.type);
  const freshness = freshnessLabel(entity.freshness);
  const reach = reachLabel(entity.reach);
  if (!type && !freshness && !reach) return null;
  return (
    <>
      {type ? <span className={styles.badgeMeta}>{type}</span> : null}
      {freshness ? <span className={styles.badgeFresh}>{freshness}</span> : null}
      {reach ? <span className={styles.badgeReach}>{reach}</span> : null}
    </>
  );
}

export function EntityLink({
  entity,
  label,
  className,
}: {
  entity: BffEntityRef;
  label?: string;
  className?: string;
}) {
  const text = label ?? entity.title;
  if (entity.type && entity.slug) {
    return (
      <Link href={viewHref(entity.type, entity.slug)} className={className}>
        {text}
      </Link>
    );
  }
  return <span className={className}>{text}</span>;
}

function SourceLink({ source, label }: { source: BffSource; label?: string }) {
  const text = label ?? source.title;
  if (source.url) {
    return (
      <a href={source.url} target="_blank" rel="noreferrer">
        {text}
      </a>
    );
  }
  return <span>{text}</span>;
}

function renderInlines(inlines: BffInline[]): ReactNode {
  return inlines.map((inline, index) => {
    switch (inline.kind) {
      case "entity":
        return (
          <EntityLink
            key={index}
            entity={inline.entity}
            label={inline.label}
            className={styles.docEntityRef}
          />
        );
      case "source":
        return (
          <span key={index} className={styles.docSourceRef}>
            （出典：<SourceLink source={inline.source} label={inline.label} />）
          </span>
        );
      default:
        return <span key={index}>{inline.text}</span>;
    }
  });
}

function Block({ block }: { block: BffBlock }) {
  switch (block.kind) {
    case "heading": {
      const level = Math.min(4, Math.max(3, block.level));
      return level === 3 ? (
        <h3 className={styles.docHeading}>{block.text}</h3>
      ) : (
        <h4 className={styles.docHeading}>{block.text}</h4>
      );
    }
    case "list": {
      const items = block.items.map((item, index) => (
        <li key={index}>{renderInlines(item)}</li>
      ));
      return block.ordered ? (
        <ol className={styles.docList}>{items}</ol>
      ) : (
        <ul className={styles.docList}>{items}</ul>
      );
    }
    case "table":
      return (
        <div className={styles.docTableWrap}>
          <table className={styles.docTable}>
            {block.headers.length > 0 ? (
              <thead>
                <tr>
                  {block.headers.map((cell, index) => (
                    <th key={index}>{renderInlines(cell)}</th>
                  ))}
                </tr>
              </thead>
            ) : null}
            <tbody>
              {block.rows.map((row, rowIndex) => (
                <tr key={rowIndex}>
                  {row.map((cell, cellIndex) =>
                    block.headers.length === 0 &&
                    row.length === 2 &&
                    cellIndex === 0 ? (
                      <th key={cellIndex}>{renderInlines(cell)}</th>
                    ) : (
                      <td key={cellIndex}>{renderInlines(cell)}</td>
                    ),
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
    case "entity":
      return (
        <p className={styles.docEntityCard}>
          <EntityLink
            entity={block.entity}
            label={block.label}
            className={styles.docEntityRef}
          />
          {block.relationLabel ? (
            <span className={styles.relatedRelation}>（{block.relationLabel}）</span>
          ) : null}{" "}
          <EntityBadges entity={block.entity} />
          {block.entity.summary ? (
            <span className={styles.docEntitySummary}>{block.entity.summary}</span>
          ) : null}
        </p>
      );
    case "source":
      return (
        <p className={styles.docSourceLine}>
          出典：<SourceLink source={block.source} label={block.label} />
          {block.source.kindLabel ? `（${block.source.kindLabel}）` : ""}
        </p>
      );
    case "note":
      return <p className={styles.notice}>{renderInlines(block.inlines)}</p>;
    default:
      return <p className={styles.docPara}>{renderInlines(block.inlines)}</p>;
  }
}

export default function DocumentRenderer({
  sections,
}: {
  sections: BffSection[];
}) {
  if (sections.length === 0) {
    return <p className={styles.empty}>このページの本文はまだ用意されていません。</p>;
  }
  return (
    <div className={styles.doc}>
      {sections.map((section) => (
        <section key={section.id} className={styles.docSection}>
          {section.title ? (
            <h2 className={styles.docSectionTitle}>{section.title}</h2>
          ) : null}
          {section.blocks.map((block, index) => (
            <Block key={index} block={block} />
          ))}
        </section>
      ))}
    </div>
  );
}
