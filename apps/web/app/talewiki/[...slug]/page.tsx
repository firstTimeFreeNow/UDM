import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import rawPages from "../data/sample-pages.json";
import styles from "../talewiki.module.css";

type SamplePage = {
  slug: string[];
  name: string;
  title: string;
  sourceUrl: string;
  excerpt: string;
  bodyHtml: string;
};

const pages = rawPages as SamplePage[];

export const dynamicParams = false;

export function generateStaticParams() {
  return pages.map((p) => ({ slug: p.slug }));
}

function findPage(slug: string[]): SamplePage | undefined {
  return pages.find(
    (p) => p.slug.length === slug.length && p.slug.every((seg, i) => seg === slug[i]),
  );
}

type Props = { params: Promise<{ slug: string[] }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { slug } = await params;
  const page = findPage(slug);
  if (!page) return {};
  return {
    title: page.title,
    description: page.excerpt,
    robots: { index: false, follow: false },
  };
}

export default async function TaleWikiPage({ params }: Props) {
  const { slug } = await params;
  const page = findPage(slug);
  if (!page) notFound();

  return (
    <main className={styles.container}>
      <nav className={styles.breadcrumb} aria-label="パンくず">
        <Link href="/talewiki/">TaleWiki サンプル</Link>
        <span aria-hidden="true"> / </span>
        <span>{page.name}</span>
      </nav>
      <h1 className={styles.pageTitle}>{page.title}</h1>
      <p className={styles.source}>
        <a href={page.sourceUrl} target="_blank" rel="noreferrer">
          元のページ（TaleWiki）を開く
        </a>
      </p>
      <div
        className={styles.body}
        dangerouslySetInnerHTML={{ __html: page.bodyHtml }}
      />
      <p className={styles.back}>
        <Link href="/talewiki/">← サンプル一覧へ戻る</Link>
      </p>
    </main>
  );
}
