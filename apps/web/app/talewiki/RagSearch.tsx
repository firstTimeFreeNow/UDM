"use client";

import Link from "next/link";
import { useEffect, useState, type ReactNode } from "react";
import styles from "./talewiki.module.css";
import { articleHref, type TaleWikiPageMeta } from "./types";
import {
  DEFAULT_MODEL,
  MODEL_OPTIONS,
  RagError,
  askRag,
  clearApiKey,
  loadSettings,
  saveSettings,
  type RagAnswer,
} from "./rag";

/** 回答文中の [n] 出典番号を記事リンクへ変換し、**太字** を描画する */
function renderAnswer(text: string, answer: RagAnswer): ReactNode {
  const lines = text.split("\n");
  return lines.map((line, li) => {
    const trimmed = line.trim();
    if (!trimmed) return null;
    const isBullet = /^[-・*]\s+/.test(trimmed);
    const content = isBullet ? trimmed.replace(/^[-・*]\s+/, "") : trimmed;
    const parts = content.split(/(\[\d+\]|\*\*[^*]+\*\*)/g).filter(Boolean);
    const nodes = parts.map((part, pi) => {
      const cite = part.match(/^\[(\d+)\]$/);
      if (cite) {
        const source = answer.sources[Number(cite[1]) - 1];
        if (source) {
          return (
            <Link
              key={pi}
              href={articleHref(source.page.id)}
              className={styles.ragCite}
              title={source.page.title}
            >
              [{cite[1]}]
            </Link>
          );
        }
        return <span key={pi}>{part}</span>;
      }
      if (part.startsWith("**") && part.endsWith("**")) {
        return <strong key={pi}>{part.slice(2, -2)}</strong>;
      }
      return <span key={pi}>{part}</span>;
    });
    return isBullet ? (
      <li key={li} className={styles.ragAnswerItem}>
        {nodes}
      </li>
    ) : (
      <p key={li} className={styles.ragAnswerPara}>
        {nodes}
      </p>
    );
  });
}

export default function RagSearch({ pages }: { pages: TaleWikiPageMeta[] }) {
  const [question, setQuestion] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [model, setModel] = useState(DEFAULT_MODEL);
  const [keySaved, setKeySaved] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [keyInput, setKeyInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [answer, setAnswer] = useState<RagAnswer | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [askedQuestion, setAskedQuestion] = useState("");

  useEffect(() => {
    const settings = loadSettings();
    setApiKey(settings.apiKey);
    setModel(settings.model);
    setKeySaved(Boolean(settings.apiKey));
  }, []);

  const onSaveKey = () => {
    const key = keyInput.trim();
    if (!key) return;
    saveSettings({ apiKey: key, model });
    setApiKey(key);
    setKeySaved(true);
    setKeyInput("");
    setError(null);
  };

  const onDeleteKey = () => {
    clearApiKey();
    setApiKey("");
    setKeySaved(false);
    setKeyInput("");
  };

  const onChangeModel = (next: string) => {
    setModel(next);
    saveSettings({ apiKey, model: next });
  };

  const onAsk = async (e: React.FormEvent) => {
    e.preventDefault();
    const q = question.trim();
    if (!q || busy) return;
    if (!apiKey) {
      setSettingsOpen(true);
      setError(
        "AI回答にはGemini APIキーが必要です。下の設定でキーを保存してください（キーはこのブラウザにのみ保存されます）。キーなしでも下のキーワード検索は使えます。",
      );
      return;
    }
    setBusy(true);
    setError(null);
    setAnswer(null);
    setAskedQuestion(q);
    try {
      const result = await askRag(pages, q, { apiKey, model });
      setAnswer(result);
    } catch (err) {
      setError(
        err instanceof RagError
          ? err.message
          : "回答の生成に失敗しました。再試行してください。",
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className={styles.rag} aria-label="AI検索（RAG）">
      <form className={styles.ragForm} onSubmit={onAsk}>
        <label className={styles.searchLabel} htmlFor="talewiki-rag-question">
          質問する（AI回答）
        </label>
        <div className={styles.ragInputRow}>
          <input
            id="talewiki-rag-question"
            type="text"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="例：アビス装備を揃えるには何から始める？"
            className={styles.ragInput}
          />
          <button
            type="submit"
            className={styles.ragAskButton}
            disabled={busy || !question.trim()}
          >
            {busy ? "回答生成中…" : "質問する"}
          </button>
        </div>
        <p className={styles.ragNote}>
          {keySaved
            ? "関連ページを根拠にGeminiが文章で回答し、出典を表示します。"
            : "Gemini APIキーを設定すると、関連ページを根拠に文章で回答します。キーなしでも下のキーワード検索は使えます。"}
          <button
            type="button"
            className={styles.ragSettingsToggle}
            aria-expanded={settingsOpen}
            onClick={() => setSettingsOpen((open) => !open)}
          >
            {settingsOpen ? "APIキー設定を閉じる" : "APIキー設定"}
          </button>
        </p>
      </form>

      {settingsOpen ? (
        <div className={styles.ragSettings}>
          <p className={styles.ragSettingsNote}>
            Gemini APIキーはこのブラウザのlocalStorageにのみ保存され、Gemini
            APIへの送信以外には使われません。キーはGoogle AI Studioで取得できます。
          </p>
          <label className={styles.ragSettingsLabel} htmlFor="talewiki-gemini-key">
            Gemini APIキー{keySaved ? "（保存済み。再入力で上書き）" : ""}
          </label>
          <div className={styles.ragInputRow}>
            <input
              id="talewiki-gemini-key"
              type="password"
              value={keyInput}
              onChange={(e) => setKeyInput(e.target.value)}
              placeholder="APIキーを貼り付け"
              autoComplete="off"
              className={styles.ragInput}
            />
            <button
              type="button"
              className={styles.ragAskButton}
              onClick={onSaveKey}
              disabled={!keyInput.trim()}
            >
              保存
            </button>
            {keySaved ? (
              <button
                type="button"
                className={styles.clearButton}
                onClick={onDeleteKey}
              >
                キーを削除
              </button>
            ) : null}
          </div>
          <label className={styles.ragSettingsLabel} htmlFor="talewiki-gemini-model">
            モデル
          </label>
          <select
            id="talewiki-gemini-model"
            value={model}
            onChange={(e) => onChangeModel(e.target.value)}
            className={styles.ragModelSelect}
          >
            {MODEL_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
            {!(MODEL_OPTIONS as readonly { value: string }[]).some(
              (o) => o.value === model,
            ) ? (
              <option value={model}>{model}</option>
            ) : null}
          </select>
        </div>
      ) : null}

      {error ? (
        <p className={styles.ragError} role="alert">
          {error}
        </p>
      ) : null}

      {busy ? <p className={styles.empty}>関連ページを探して回答を生成しています…</p> : null}

      {answer ? (
        <div className={styles.ragAnswer}>
          <p className={styles.ragAnswerQuestion}>Q. {askedQuestion}</p>
          <div>{renderAnswer(answer.text, answer)}</div>
          <h3 className={styles.ragSourcesTitle}>出典</h3>
          <ol className={styles.ragSourceList}>
            {answer.sources.map((source, i) => (
              <li key={source.page.id} className={styles.ragSourceItem}>
                <span className={styles.ragSourceNo}>[{i + 1}]</span>
                <Link href={articleHref(source.page.id)} className={styles.ragSourceLink}>
                  {source.page.title}
                </Link>
                <span className={styles.badgeFresh}>{source.page.freshness}</span>
                {source.page.reach ? (
                  <span className={styles.badgeReach}>{source.page.reach}</span>
                ) : null}
                {source.page.category ? (
                  <span className={styles.ragSourceCategory}>
                    {source.page.category}
                    {source.page.subcategory ? ` / ${source.page.subcategory}` : ""}
                  </span>
                ) : null}
              </li>
            ))}
          </ol>
        </div>
      ) : null}
    </section>
  );
}
