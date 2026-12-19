"use client";

import Link from "next/link";
import { useEffect, useState, type ReactNode } from "react";
import styles from "../talewiki.module.css";
import { articleHref, type TaleWikiPageMeta } from "../../../lib/talewiki/types";
import {
  DEFAULT_MODEL,
  MODEL_OPTIONS,
  RagError,
  askRag,
  clearApiKey,
  loadSettings,
  saveSettings,
  type RagAnswer,
  type RagMissingInput,
  type RagTurn,
} from "../../../lib/talewiki/rag";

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
        if (source && source.page.source === "knowledge") {
          // 知識ビューは記事ページを持たないため、出典URLがあればそちらへ
          return source.page.sourceUrl ? (
            <a
              key={pi}
              href={source.page.sourceUrl}
              className={styles.ragCite}
              title={`${source.page.title}（知識ビュー）`}
              target="_blank"
              rel="noreferrer"
            >
              [{cite[1]}]
            </a>
          ) : (
            <span key={pi} className={styles.ragCite} title={`${source.page.title}（知識ビュー）`}>
              [{cite[1]}]
            </span>
          );
        }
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

type ChatTurn = {
  question: string;
  answer: RagAnswer;
  inputs?: Record<string, string>;
};

export default function RagSearch({ pages }: { pages: TaleWikiPageMeta[] }) {
  const [question, setQuestion] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [model, setModel] = useState(DEFAULT_MODEL);
  const [keySaved, setKeySaved] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [keyInput, setKeyInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [error, setError] = useState<string | null>(null);
  // 不足入力フォームの値（項目id → 入力値）。最新の回答に対してだけ使う
  const [formValues, setFormValues] = useState<Record<string, string>>({});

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

  const toRagTurns = (chatTurns: ChatTurn[]): RagTurn[] =>
    chatTurns.map((turn) => ({
      question: turn.question,
      answerText: turn.answer.text,
      inputs: turn.inputs,
    }));

  /** 質問を送信する。inputsがある場合は不足入力フォームからの続きとして扱う */
  const submitQuestion = async (
    q: string,
    inputs?: Record<string, string>,
  ) => {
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
    try {
      const result = await askRag(pages, q, { apiKey, model }, {
        turns: toRagTurns(turns),
        inputs,
      });
      setTurns((prev) => [...prev, { question: q, answer: result, inputs }]);
      setFormValues({});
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

  const onAsk = async (e: React.FormEvent) => {
    e.preventDefault();
    const q = question.trim();
    if (!q) return;
    setQuestion("");
    await submitQuestion(q);
  };

  /** 不足入力フォームの送信。入力値を文脈として続きを計算させる */
  const onSubmitMissingInputs = async (
    e: React.FormEvent,
    missingInputs: RagMissingInput[],
  ) => {
    e.preventDefault();
    const inputs: Record<string, string> = {};
    for (const field of missingInputs) {
      const value = (formValues[field.id] ?? "").trim();
      if (value) inputs[field.label] = value;
    }
    if (Object.keys(inputs).length === 0) return;
    const summary = Object.entries(inputs)
      .map(([label, value]) => `${label}=${value}`)
      .join("、");
    await submitQuestion(
      `不足項目を入力しました（${summary}）。この値を使って続きを計算・回答してください。`,
      inputs,
    );
  };

  const onResetChat = () => {
    setTurns([]);
    setFormValues({});
    setError(null);
    setQuestion("");
  };

  const latestTurn = turns[turns.length - 1];
  const missingInputs = latestTurn?.answer.missingInputs ?? [];
  const requiredFilled = missingInputs
    .filter((field) => field.required)
    .every((field) => (formValues[field.id] ?? "").trim().length > 0);

  return (
    <section className={styles.rag} aria-label="AI検索（RAG）">
      <form className={styles.ragForm} onSubmit={onAsk}>
        <label className={styles.searchLabel} htmlFor="talewiki-rag-question">
          {turns.length > 0 ? "続きを質問する（AI回答）" : "質問する（AI回答）"}
        </label>
        <div className={styles.ragInputRow}>
          <input
            id="talewiki-rag-question"
            type="text"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder={
              turns.length > 0
                ? "例：それで討伐戦だとどれくらい？"
                : "例：アビス装備を揃えるには何から始める？"
            }
            className={styles.ragInput}
          />
          <button
            type="submit"
            className={styles.ragAskButton}
            disabled={busy || !question.trim()}
          >
            {busy ? "回答生成中…" : turns.length > 0 ? "送信" : "質問する"}
          </button>
        </div>
        <p className={styles.ragNote}>
          {keySaved
            ? "関連ページを根拠にGeminiが文章で回答し、出典を表示します。不足する入力がある場合はフォームで聞きます。"
            : "Gemini APIキーを設定すると、関連ページを根拠に文章で回答します。キーなしでも下のキーワード検索は使えます。"}
          <button
            type="button"
            className={styles.ragSettingsToggle}
            aria-expanded={settingsOpen}
            onClick={() => setSettingsOpen((open) => !open)}
          >
            {settingsOpen ? "APIキー設定を閉じる" : "APIキー設定"}
          </button>
          {turns.length > 0 ? (
            <button
              type="button"
              className={styles.ragSettingsToggle}
              onClick={onResetChat}
              disabled={busy}
            >
              会話をリセット
            </button>
          ) : null}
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

      {turns.map((turn, turnIndex) => (
        <div key={turnIndex} className={styles.ragAnswer}>
          <p className={styles.ragAnswerQuestion}>Q. {turn.question}</p>
          <div>{renderAnswer(turn.answer.text, turn.answer)}</div>
          <h3 className={styles.ragSourcesTitle}>出典</h3>
          <ol className={styles.ragSourceList}>
            {turn.answer.sources.map((source, i) => (
              <li key={source.page.id} className={styles.ragSourceItem}>
                <span className={styles.ragSourceNo}>[{i + 1}]</span>
                {source.page.source === "knowledge" ? (
                  source.page.sourceUrl ? (
                    <a
                      href={source.page.sourceUrl}
                      className={styles.ragSourceLink}
                      target="_blank"
                      rel="noreferrer"
                    >
                      {source.page.title}
                    </a>
                  ) : (
                    <span className={styles.ragSourceLink}>{source.page.title}</span>
                  )
                ) : (
                  <Link href={articleHref(source.page.id)} className={styles.ragSourceLink}>
                    {source.page.title}
                  </Link>
                )}
                <span className={styles.badgeFresh}>
                  {source.page.source === "knowledge"
                    ? `知識ビュー${source.page.kind ? `（${source.page.kind}）` : ""}`
                    : "記事"}
                </span>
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
      ))}

      {busy ? <p className={styles.empty}>関連ページを探して回答を生成しています…</p> : null}

      {!busy && missingInputs.length > 0 ? (
        <form
          className={styles.ragMissingForm}
          onSubmit={(e) => onSubmitMissingInputs(e, missingInputs)}
        >
          <p className={styles.ragMissingTitle}>
            続きの計算・回答に必要な入力
          </p>
          {missingInputs.map((field) => (
            <label
              key={field.id}
              className={styles.ragMissingLabel}
              htmlFor={`talewiki-rag-missing-${field.id}`}
            >
              {field.label}
              {field.required ? "（必須）" : ""}
              {field.type === "select" && field.options ? (
                <select
                  id={`talewiki-rag-missing-${field.id}`}
                  className={styles.ragMissingInput}
                  value={formValues[field.id] ?? ""}
                  onChange={(e) =>
                    setFormValues((prev) => ({
                      ...prev,
                      [field.id]: e.target.value,
                    }))
                  }
                >
                  <option value="">選択してください</option>
                  {field.options.map((option) => (
                    <option key={option} value={option}>
                      {option}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  id={`talewiki-rag-missing-${field.id}`}
                  type={field.type === "number" ? "number" : "text"}
                  inputMode={field.type === "number" ? "numeric" : undefined}
                  className={styles.ragMissingInput}
                  value={formValues[field.id] ?? ""}
                  placeholder={field.placeholder}
                  onChange={(e) =>
                    setFormValues((prev) => ({
                      ...prev,
                      [field.id]: e.target.value,
                    }))
                  }
                />
              )}
            </label>
          ))}
          <button
            type="submit"
            className={styles.ragAskButton}
            disabled={busy || !requiredFilled}
          >
            入力して続きを計算
          </button>
        </form>
      ) : null}
    </section>
  );
}
