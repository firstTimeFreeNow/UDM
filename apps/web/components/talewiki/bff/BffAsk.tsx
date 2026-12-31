"use client";

// 質問（AI回答）セクション。Googleログイン必須、回答はSSEで逐次表示する。
// 会話はLocalStorageへ保存し、APIへは直近3往復を送り、
// サーバーへは質問時に送るだけ。APIキーの入力・保存は行わない。

import Link from "next/link";
import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import styles from "../talewiki.module.css";
import {
  BffError,
  askTalewiki,
  errorMessageForCode,
  fetchTalewikiUsage,
  postTalewikiFeedback,
  trimHistory,
} from "../../../lib/talewiki/bff/client";
import { EntityBadges } from "./DocumentRenderer";
import EntityIcon from "../EntityIcon";
import type {
  BffFeedbackCategory,
  BffUsage,
} from "../../../lib/talewiki/bff/types";
import { viewHref } from "../../../lib/talewiki/bff/types";
import { useTalewikiAuth } from "../../../lib/talewiki/bff/useTalewikiAuth";

import { recoverTurns, type ChatTurn as Turn } from "../../../lib/talewiki/threads";

const STATUS_LABELS: Record<string, string> = {
  searching: "関連するページを探しています…",
  search: "関連するページを探しています…",
  selecting: "回答に使う情報を選んでいます…",
  ranking: "回答に使う情報を選んでいます…",
  generating: "回答を作っています…",
  generation: "回答を作っています…",
};

const FEEDBACK_CATEGORIES: { value: BffFeedbackCategory; label: string }[] = [
  { value: "missing", label: "情報が足りない" },
  { value: "wrong", label: "内容が違う" },
  { value: "old", label: "情報が古い" },
  { value: "citation", label: "出典が合わない" },
  { value: "other", label: "その他" },
];

/** 回答文中の [n] / [Sn] 出典番号は表示せず、**太字** を描画する。知識ビューへのリンクは回答末尾に小さく添える。 */
function renderAnswer(text: string): ReactNode {
  return text.split("\n").map((line, lineIndex) => {
    const trimmed = line.trim();
    if (!trimmed) return null;
    const isBullet = /^[-・*]\s+/.test(trimmed);
    const content = isBullet ? trimmed.replace(/^[-・*]\s+/, "") : trimmed;
    const parts = content.split(/(\[S?\d+\]|\*\*[^*]+\*\*|\/talewiki\/(?:simulator|planner)\/(?:\?[^\s]*)?)/g).filter(Boolean);
    const nodes = parts.map((part, partIndex) => {
      if (/^\[S?\d+\]$/.test(part)) {
        return null;
      }
      if (part.startsWith("**") && part.endsWith("**")) {
        return <strong key={partIndex}>{part.slice(2, -2)}</strong>;
      }
      if (part.startsWith("/talewiki/simulator/") || part.startsWith("/talewiki/planner/")) {
        return (
          <Link key={partIndex} href={part} className={styles.ragSourceLink}>
            {part.startsWith("/talewiki/planner/") ? "装備条件・強化計画を開く" : "シミュレータ画面を開く"}
          </Link>
        );
      }
      return <span key={partIndex}>{part}</span>;
    });
    return isBullet ? (
      <li key={lineIndex} className={styles.ragAnswerItem}>
        {nodes}
      </li>
    ) : (
      <p key={lineIndex} className={styles.ragAnswerPara}>
        {nodes}
      </p>
    );
  });
}

type FeedbackState = {
  status: "idle" | "form" | "sending" | "sent" | "error";
  category: BffFeedbackCategory;
  comment: string;
  attach: boolean;
};

const initialFeedback: FeedbackState = {
  status: "idle",
  category: "missing",
  comment: "",
  attach: false,
};

export default function BffAsk({ initialTurns = [], onTurnsChange, visible = true }: {
  initialTurns?: Turn[];
  onTurnsChange?: (turns: Turn[]) => void;
  visible?: boolean;
}) {
  const auth = useTalewikiAuth();
  const [question, setQuestion] = useState("");
  const [turns, setTurns] = useState<Turn[]>(() => recoverTurns(initialTurns));
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  const [usage, setUsage] = useState<BffUsage | null>(null);
  const [formValues, setFormValues] = useState<Record<string, string>>({});
  const [feedback, setFeedback] = useState<Record<number, FeedbackState>>({});
  const abortRef = useRef<AbortController | null>(null);
  const pendingQuestionRef = useRef<string | null>(null);
  // Continuations stay in memory, scoped to this mounted chat and account.
  // They never enter saved turns, LocalStorage, feedback or transcript history.
  const continuationsRef = useRef(new Map<number,string>());
  useEffect(() => { continuationsRef.current.clear(); }, [auth.user?.uid]);

  const previousTurnsRef = useRef(initialTurns);
  const transcriptRef = useRef<HTMLDivElement>(null);
  const followRef = useRef(true);

  useEffect(() => () => { abortRef.current?.abort(); }, []);
  useEffect(() => {
    if (previousTurnsRef.current !== turns) {
      previousTurnsRef.current = turns;
      onTurnsChange?.(turns);
    }
    const transcript = transcriptRef.current;
    if (visible && transcript && followRef.current) transcript.scrollTop = transcript.scrollHeight;
  }, [turns, onTurnsChange, status, visible]);

  const refreshUsage = useCallback(async () => {
    try {
      setUsage(await fetchTalewikiUsage(auth.getIdToken));
    } catch {
      // 利用状況が取れなくても質問自体は妨げない
      setUsage(null);
    }
  }, [auth.getIdToken]);

  useEffect(() => {
    if (auth.user) void refreshUsage();
    else setUsage(null);
  }, [auth.user, refreshUsage]);

  const submit = useCallback(
    async (
      q: string,
      options: {
        inputs?: Record<string, string | number | string[]>;
        replaceIndex?: number;
        continuationToken?: string;
      } = {},
    ) => {
      if (!q || busy) return;
      const replaceIndex = options.replaceIndex;
      const priorTurns =
        replaceIndex === undefined ? turns : turns.slice(0, replaceIndex);
      const history = trimHistory(
        priorTurns.map((turn) => ({
          question: turn.question,
          answerText: turn.answerText,
        })),
      );
      const turnIndex = replaceIndex ?? turns.length;
      const freshTurn: Turn = {
        question: q,
        answerText: "",
        sources: [],
        missingInputs: [],
        degraded: false,
        error: null,
        done: false,
      };
      setTurns((prev) => {
        const next = [...prev];
        if (replaceIndex === undefined) next.push(freshTurn);
        else next[replaceIndex] = freshTurn;
        return next;
      });
      setFeedback((prev) => ({ ...prev, [turnIndex]: initialFeedback }));
      setFormValues({});
      followRef.current = true;
      setBusy(true);
      setStatus("関連するページを探しています…");
      const controller = new AbortController();
      abortRef.current = controller;
      const patchTurn = (patch: Partial<Turn> | ((turn: Turn) => Partial<Turn>)) => {
        setTurns((prev) =>
          prev.map((turn, index) =>
            index === turnIndex
              ? { ...turn, ...(typeof patch === "function" ? patch(turn) : patch) }
              : turn,
          ),
        );
      };
      try {
        await askTalewiki(
          { question: q, history, inputs: options.inputs, continuationToken:options.continuationToken },
          auth.getIdToken,
          (event) => {
            switch (event.type) {
              case "status":
                setStatus(
                  (event.stage && STATUS_LABELS[event.stage]) ||
                  "回答を準備しています…",
                );
                break;
              case "sources":
                patchTurn({ sources: event.sources });
                break;
              case "answer_delta":
                setStatus(null);
                patchTurn((turn) => ({
                  answerText: turn.answerText + event.text,
                }));
                break;
              case "missing_inputs":
                if (event.continuationToken) continuationsRef.current.set(turnIndex,event.continuationToken);
                patchTurn({ missingInputs: event.inputs });
                break;
              case "done":
                if (event.continuationToken) continuationsRef.current.set(turnIndex,event.continuationToken);
                else continuationsRef.current.delete(turnIndex);
                patchTurn({
                  datasetVersion: event.datasetVersion,
                  degraded: event.degraded,
                  done: true,
                });
                if (event.remaining !== undefined) {
                  setUsage((prev) =>
                    prev ? { ...prev, remaining: event.remaining } : prev,
                  );
                }
                break;
              case "error":
                patchTurn((turn) => ({
                  error: errorMessageForCode(event.code),
                  // 出典だけ返って回答が作れない場合は劣化表示にする
                  degraded: turn.sources.length > 0 && !turn.answerText,
                  done: true,
                }));
                break;
            }
          },
          { signal: controller.signal },
        );
        patchTurn((turn) => ({
          done: true,
          degraded:
            turn.degraded ||
            (turn.sources.length > 0 && !turn.answerText && !turn.error),
        }));
        void refreshUsage();
      } catch (error) {
        if (error instanceof DOMException && error.name === "AbortError") {
          patchTurn({ error: "質問を中止しました。", done: true });
        } else {
          patchTurn((turn) => ({
            error:
              error instanceof BffError
                ? error.message
                : "回答の生成に失敗しました。再試行してください。",
            degraded: turn.sources.length > 0 && !turn.answerText,
            done: true,
          }));
        }
      } finally {
        abortRef.current = null;
        setBusy(false);
        setStatus(null);
      }
    },
    [auth.getIdToken, busy, refreshUsage, turns],
  );

  // ログイン前に送ろうとした質問は、ログイン完了後にそのまま送る
  useEffect(() => {
    if (auth.user && pendingQuestionRef.current && !busy) {
      const pending = pendingQuestionRef.current;
      pendingQuestionRef.current = null;
      void submit(pending);
    }
  }, [auth.user, busy, submit]);

  const onAsk = async (event: FormEvent) => {
    event.preventDefault();
    const q = question.trim();
    if (!q || busy) return;
    if (!auth.user) {
      pendingQuestionRef.current = q;
      setQuestion("");
      await auth.login();
      return;
    }
    setQuestion("");
    const token=continuationsRef.current.get(turns.length-1);
    continuationsRef.current.clear();
    await submit(q,{continuationToken:token});
  };

  const latestIndex = turns.length - 1;
  const latestTurn = turns[latestIndex];
  const missingInputs =
    !busy && latestTurn?.done ? latestTurn.missingInputs : [];
  const requiredFilled = missingInputs
    .filter((field) => field.required && !field.repeated)
    .every((field) => (formValues[field.id] ?? "").trim().length > 0);
  const anyFilled = missingInputs.some(
    (field) => field.repeated || (formValues[field.id] ?? "").trim().length > 0,
  );

  const onSubmitMissingInputs = async (event: FormEvent) => {
    event.preventDefault();
    if (!latestTurn) return;
    const inputs: Record<string, string | number | string[]> = {};
    for (const field of missingInputs) {
      const value = (formValues[field.id] ?? "").trim();
      if (field.repeated) {
        inputs[field.id] = value
          ? value.split(/[、,\n]/).map((part) => part.trim()).filter(Boolean)
          : [];
        continue;
      }
      if (!value) continue;
      inputs[field.id] =
        field.type === "number" && Number.isFinite(Number(value))
          ? Number(value)
          : value;
    }
    if (Object.keys(inputs).length === 0) return;
    // 同じ質問へ入力値を付けて再送し、回答を差し替える
    const token=continuationsRef.current.get(latestIndex);
    continuationsRef.current.delete(latestIndex);
    await submit(latestTurn.question, { inputs, replaceIndex: latestIndex,continuationToken:token });
  };

  const sendFeedback = async (turnIndex: number, rating: "good" | "bad") => {
    const turn = turns[turnIndex];
    const state = feedback[turnIndex] ?? initialFeedback;
    setFeedback((prev) => ({
      ...prev,
      [turnIndex]: { ...state, status: "sending" },
    }));
    try {
      await postTalewikiFeedback(
        {
          rating,
          ...(rating === "bad"
            ? {
              category: state.category,
              ...(state.comment.trim()
                ? { comment: state.comment.trim() }
                : {}),
            }
            : {}),
          candidateEntityIds: turn.sources.map((source) => source.id),
          datasetVersion: turn.datasetVersion,
          ...(rating === "bad" && state.attach
            ? { question: turn.question, answer: turn.answerText }
            : {}),
        },
        auth.getIdToken,
      );
      setFeedback((prev) => ({
        ...prev,
        [turnIndex]: { ...state, status: "sent" },
      }));
    } catch {
      setFeedback((prev) => ({
        ...prev,
        [turnIndex]: { ...state, status: "error" },
      }));
    }
  };

  return (
    <section className={styles.chat} aria-label="チャット">
      <div className={styles.chatTranscript} ref={transcriptRef} onScroll={() => {
        const el = transcriptRef.current;
        if (el && el.clientHeight > 0) followRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
      }}>
        {turns.map((turn, turnIndex) => {
          const state = feedback[turnIndex] ?? initialFeedback;
          return (
            <div key={turnIndex} className={styles.chatTurn}>
              <div className={styles.chatUser}><span className={styles.chatRole}>あなた</span><p>{turn.question}</p></div>
              <div className={styles.chatAssistant}><span className={styles.chatRole}>TaleWiki</span>
                {turn.degraded && turn.sources.length > 0 ? (
                  <p className={styles.notice}>
                    回答を作れませんでした。関連ページを確認してください。
                  </p>
                ) : null}
                {turn.answerText ? <div>{renderAnswer(turn.answerText)}</div> : null}
                {turn.error ? (
                  <p className={styles.ragError} role="alert">
                    {turn.error}
                  </p>
                ) : null}
                {turn.sources.length > 0 ? (
                  <>
                    <h3 className={styles.ragSourcesTitle}>関連する知識ビュー</h3>
                    <ol className={styles.ragSourceList}>
                      {turn.sources.map((source) => (
                        <li key={source.id} className={styles.ragSourceItem}>
                          <EntityIcon image={source.image} />
                          {source.type && source.slug ? (
                            <Link
                              href={viewHref(source.type, source.slug)}
                              className={styles.ragSourceLink}
                            >
                              {source.title}
                            </Link>
                          ) : source.url ? (
                            <a
                              href={source.url}
                              className={styles.ragSourceLink}
                              target="_blank"
                              rel="noreferrer"
                            >
                              {source.title}
                            </a>
                          ) : (
                            <span className={styles.ragSourceLink}>{source.title}</span>
                          )}
                          <EntityBadges entity={source} />
                        </li>
                      ))}
                    </ol>
                  </>
                ) : null}

                {turn.done && (turn.answerText || turn.sources.length > 0) ? (
                  <div className={styles.feedbackRow}>
                    {state.status === "sent" ? (
                      <span>フィードバックありがとうございました。</span>
                    ) : state.status === "form" || state.status === "error" ? (
                      <form
                        className={styles.feedbackForm}
                        onSubmit={(event) => {
                          event.preventDefault();
                          void sendFeedback(turnIndex, "bad");
                        }}
                      >
                        <label className={styles.ragMissingLabel}>
                          問題の種類
                          <select
                            className={styles.ragMissingInput}
                            value={state.category}
                            onChange={(event) =>
                              setFeedback((prev) => ({
                                ...prev,
                                [turnIndex]: {
                                  ...state,
                                  category: event.target.value as BffFeedbackCategory,
                                },
                              }))
                            }
                          >
                            {FEEDBACK_CATEGORIES.map((category) => (
                              <option key={category.value} value={category.value}>
                                {category.label}
                              </option>
                            ))}
                          </select>
                        </label>
                        <label className={styles.ragMissingLabel}>
                          コメント（任意）
                          <input
                            type="text"
                            className={styles.ragMissingInput}
                            value={state.comment}
                            maxLength={500}
                            onChange={(event) =>
                              setFeedback((prev) => ({
                                ...prev,
                                [turnIndex]: { ...state, comment: event.target.value },
                              }))
                            }
                          />
                        </label>
                        <label className={styles.feedbackAttach}>
                          <input
                            type="checkbox"
                            checked={state.attach}
                            onChange={(event) =>
                              setFeedback((prev) => ({
                                ...prev,
                                [turnIndex]: { ...state, attach: event.target.checked },
                              }))
                            }
                          />
                          質問と回答の本文も添付する（改善のため）
                        </label>
                        {state.status === "error" ? (
                          <p className={styles.ragError} role="alert">
                            送信できませんでした。もう一度お試しください。
                          </p>
                        ) : null}
                        <button type="submit" className={styles.ragAskButton}>
                          送信
                        </button>
                      </form>
                    ) : (
                      <>
                        <span>この回答は役に立ちましたか？</span>
                        <button
                          type="button"
                          className={styles.clearButton}
                          disabled={state.status === "sending"}
                          onClick={() => void sendFeedback(turnIndex, "good")}
                        >
                          役に立った
                        </button>
                        <button
                          type="button"
                          className={styles.clearButton}
                          disabled={state.status === "sending"}
                          onClick={() =>
                            setFeedback((prev) => ({
                              ...prev,
                              [turnIndex]: { ...state, status: "form" },
                            }))
                          }
                        >
                          役に立たなかった
                        </button>
                      </>
                    )}
                  </div>
                ) : null}
              </div>
            </div>
          );
        })}

        {busy && status ? (
          <p className={styles.empty} role="status">
            {status}
          </p>
        ) : null}

        {missingInputs.length > 0 ? (
          <form className={styles.ragMissingForm} onSubmit={onSubmitMissingInputs}>
            <p className={styles.ragMissingTitle}>続きの計算・回答に必要な入力</p>
            {missingInputs.map((field) => (
              <label
                key={field.id}
                className={styles.ragMissingLabel}
                htmlFor={`talewiki-bff-missing-${field.id}`}
              >
                {field.label}
                {field.unit ? `（${field.unit}）` : ""}
                {field.required ? "（必須）" : ""}
                {field.type === "select" && field.options && field.repeated ? (
                  <span className={styles.ragMissingChoices}>
                    {field.options.map((option) => {
                      const selected = (formValues[field.id] ?? "")
                        .split(/[、,\n]/).map((part) => part.trim()).includes(option);
                      return (
                        <label key={option} className={styles.ragMissingChoice}>
                          <input
                            type="checkbox"
                            checked={selected}
                            onChange={(event) => {
                              const current = (formValues[field.id] ?? "")
                                .split(/[、,\n]/).map((part) => part.trim()).filter(Boolean);
                              const next = event.target.checked
                                ? [...new Set([...current, option])]
                                : current.filter((part) => part !== option);
                              setFormValues((prev) => ({ ...prev, [field.id]: next.join("、") }));
                            }}
                          />
                          {option}
                        </label>
                      );
                    })}
                  </span>
                ) : field.type === "select" && field.options ? (
                  <select
                    id={`talewiki-bff-missing-${field.id}`}
                    className={styles.ragMissingInput}
                    value={formValues[field.id] ?? ""}
                    onChange={(event) =>
                      setFormValues((prev) => ({
                        ...prev,
                        [field.id]: event.target.value,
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
                    id={`talewiki-bff-missing-${field.id}`}
                    type={field.type === "number" ? "number" : "text"}
                    inputMode={field.type === "number" ? "numeric" : undefined}
                    className={styles.ragMissingInput}
                    value={formValues[field.id] ?? ""}
                    placeholder={field.placeholder}
                    onChange={(event) =>
                      setFormValues((prev) => ({
                        ...prev,
                        [field.id]: event.target.value,
                      }))
                    }
                  />
                )}
              </label>
            ))}
            <button
              type="submit"
              className={styles.ragAskButton}
              disabled={busy || !requiredFilled || !anyFilled}
            >
              入力して続きを計算
            </button>
          </form>
        ) : null}
      </div>
      <div className={styles.chatComposer}>
        <form className={styles.ragForm} onSubmit={onAsk}>
          <label className={styles.searchLabel} htmlFor="talewiki-bff-question">
            {turns.length > 0 ? "続きを質問する" : "質問する"}
          </label>
          <div className={styles.ragInputRow}>
            <textarea
              id="talewiki-bff-question"
              rows={2}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                  event.preventDefault();
                  event.currentTarget.form?.requestSubmit();
                }
              }}
              value={question}
              maxLength={1000}
              onChange={(event) => setQuestion(event.target.value)}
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
              disabled={busy || auth.busy || !question.trim()}
            >
              {busy ? "回答中…" : "質問する"}
            </button>
            {busy ? (
              <button
                type="button"
                className={styles.clearButton}
                onClick={() => abortRef.current?.abort()}
              >
                中止
              </button>
            ) : null}
          </div>
          <p className={styles.ragNote}>
            Enterで送信 · Shift + Enterで改行。
          </p>
        </form>

        <div className={styles.askAuthRow}>
          {!auth.ready ? (
            <span>ログイン状態を確認しています…</span>
          ) : auth.user ? (
            <>
              <span>
                ログイン中
                {usage?.dailyLimit === 0
                  ? "（今日の質問は無制限）"
                  : usage?.remaining !== undefined
                    ? `（今日の質問はあと${usage.remaining}回${usage.dailyLimit !== undefined
                      ? `／上限${usage.dailyLimit}回`
                      : ""
                    }）`
                    : ""}
              </span>
              <button
                type="button"
                className={styles.ragSettingsToggle}
                onClick={() => void auth.logout()}
                disabled={auth.busy || busy}
              >
                ログアウト
              </button>
            </>
          ) : (
            <>
              <span>質問にはGoogleログインが必要です。</span>
              <button
                type="button"
                className={styles.categoryToggle}
                onClick={() => void auth.login()}
                disabled={auth.busy}
              >
                {auth.busy ? "ログイン中…" : "Googleでログイン"}
              </button>
            </>
          )}
        </div>
        {auth.error ? (
          <p className={styles.ragError} role="alert">
            {auth.error}
          </p>
        ) : null}

      </div>
    </section>
  );
}
