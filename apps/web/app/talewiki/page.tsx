import type { Metadata } from "next";
import BffExplorer from "./bff/BffExplorer";
import { isBffEnabled } from "./bff/client";
import SearchExplorer from "./SearchExplorer";
import styles from "./talewiki.module.css";

export const metadata: Metadata = {
  title: "TaleWiki",
  description: "TaleWikiクロールデータを見やすく再構成した個人用ビューア",
  robots: { index: false, follow: false },
};

export default function TaleWikiIndexPage() {
  // 機能フラグOFFでは従来どおり Git同梱データ＋BYOK の表示にする。
  if (!isBffEnabled()) {
    return <LegacyTaleWikiIndexPage />;
  }
  return (
    <main className={styles.container}>
      <header className={styles.hero}>
        <h1>TaleWiki</h1>
        <p className={styles.note}>
          テイルズウィーバーの知識を、検索と質問で探せる個人用ビューアです。
          掲載するのは現在の仕様に沿った最新情報だけです。
        </p>
      </header>

      <BffExplorer />

      <section className={styles.legend} aria-label="鮮度と実用度の説明">
        <h2 className={styles.legendTitle}>鮮度・実用度の見方</h2>
        <dl className={styles.legendList}>
          <div>
            <dt>現行</dt>
            <dd>現在の仕様に沿ってそのまま使える情報です。</dd>
          </div>
          <div>
            <dt>準現行</dt>
            <dd>大きな仕様変更の影響は受けていないと考えられる情報です。一部古い可能性があります。</dd>
          </div>
          <div>
            <dt>時期不明</dt>
            <dd>情報の時期が特定できないものです。</dd>
          </div>
          <div>
            <dt>実用度（主流層／最上位層／汎用）</dt>
            <dd>その情報が主にどの層に向けたものかを示します。主流層＝多くのプレイヤーの到達範囲、最上位層＝エンドコンテンツ層、汎用＝層を問わない情報です。</dd>
          </div>
        </dl>
      </section>
    </main>
  );
}

function LegacyTaleWikiIndexPage() {
  return (
    <main className={styles.container}>
      <header className={styles.hero}>
        <h1>TaleWiki</h1>
        <p className={styles.note}>
          TaleWikiのクロールデータを、検索とカテゴリで探しやすく再構成した個人用ビューアです。
        </p>
        <p className={styles.snapshotNote}>
          掲載情報は<strong>2026-11-04時点</strong>のスナップショットです。現在のゲーム内仕様とは異なる場合があります。
        </p>
      </header>

      <SearchExplorer />

      <section className={styles.legend} aria-label="鮮度と実用度の説明">
        <h2 className={styles.legendTitle}>鮮度・実用度の見方</h2>
        <dl className={styles.legendList}>
          <div>
            <dt>現行</dt>
            <dd>2022年以降（エタの意思システム導入以降）の情報で、現在の仕様に沿って使えます。</dd>
          </div>
          <div>
            <dt>準現行</dt>
            <dd>大きな仕様変更の影響は受けていないと考えられる情報です。一部古い可能性があります。</dd>
          </div>
          <div>
            <dt>時期不明</dt>
            <dd>情報の時期が特定できないもの。中立として扱い、現行と同じ並びで表示します（モンスター等の静的データが典型）。</dd>
          </div>
          <div>
            <dt>資料（精度：高／中／低）</dt>
            <dd>旧仕様の情報ですが、資料として残す価値があるもの。精度は内容の確からしさの目安です。</dd>
          </div>
          <div>
            <dt>旧情報／旧情報（資料）</dt>
            <dd>現在の仕様ではそのまま使えない可能性が高い情報です。検索結果では下位に表示します。</dd>
          </div>
          <div>
            <dt>実用度（主流層／最上位層／汎用）</dt>
            <dd>その情報が主にどの層に向けたものかを示します。主流層＝多くのプレイヤーの到達範囲、最上位層＝エンドコンテンツ層、汎用＝層を問わない情報です。</dd>
          </div>
        </dl>
      </section>

      <footer>
        <p className={styles.snapshotNote}>情報は2026-11-04時点のものです。</p>
      </footer>
    </main>
  );
}
