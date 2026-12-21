import type { BffAskSource, BffMissingInput } from "./bff/types";

export type ChatTurn = {
  question: string;
  answerText: string;
  sources: BffAskSource[];
  missingInputs: BffMissingInput[];
  datasetVersion?: string;
  degraded: boolean;
  error: string | null;
  done: boolean;
};

export type ChatThread = {
  id: string;
  title: string;
  createdAt: number;
  updatedAt: number;
  turns: ChatTurn[];
};

export const THREADS_STORAGE_KEY = "udm.talewiki.threads.v1";

function record(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
function strings(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((item) => typeof item === "string");
}
function optionalStrings(value: Record<string, unknown>, keys: string[]) {
  return keys.every((key) => value[key] === undefined || typeof value[key] === "string");
}
function source(value: unknown): value is BffAskSource {
  return record(value) && ["id", "title", "type", "slug"].every((key) => typeof value[key] === "string") &&
    strings(value.categories) && optionalStrings(value, ["url", "summary", "freshness", "reach"]);
}
function input(value: unknown): value is BffMissingInput {
  return record(value) && typeof value.id === "string" && typeof value.label === "string" &&
    ["text", "number", "select"].includes(String(value.type)) && typeof value.required === "boolean" &&
    optionalStrings(value, ["unit", "placeholder"]) && (value.options === undefined || strings(value.options));
}
function turn(value: unknown): value is ChatTurn {
  return record(value) && typeof value.question === "string" && typeof value.answerText === "string" &&
    Array.isArray(value.sources) && value.sources.every(source) &&
    Array.isArray(value.missingInputs) && value.missingInputs.every(input) &&
    optionalStrings(value, ["datasetVersion"]) && typeof value.degraded === "boolean" &&
    (value.error === null || typeof value.error === "string") && typeof value.done === "boolean";
}

export function recoverTurns(turns: ChatTurn[]): ChatTurn[] {
  if (turns.every((item) => item.done)) return turns;
  return turns.map((item) => item.done ? item : {
    ...item, done: true, error: item.error ?? "前回の回答は途中で終了しました。続けて質問できます。",
  });
}

/** Invalid entries are ignored independently; interrupted replies remain readable. */
export function parseThreads(raw: string | null): ChatThread[] {
  if (!raw) return [];
  const data: unknown = JSON.parse(raw);
  if (!record(data) || data.version !== 1 || !Array.isArray(data.threads)) {
    throw new Error("Unsupported thread storage");
  }
  const seen = new Set<string>();
  return data.threads.flatMap((value): ChatThread[] => {
    if (!record(value) || typeof value.id !== "string" || !value.id || seen.has(value.id) ||
      typeof value.title !== "string" || typeof value.createdAt !== "number" || !Number.isFinite(value.createdAt) ||
      typeof value.updatedAt !== "number" || !Number.isFinite(value.updatedAt) ||
      !Array.isArray(value.turns) || !value.turns.length || !value.turns.every(turn)) return [];
    seen.add(value.id);
    return [{
      id: value.id, title: value.title, createdAt: value.createdAt, updatedAt: value.updatedAt,
      turns: recoverTurns(value.turns),
    }];
  }).sort((a, b) => b.updatedAt - a.updatedAt);
}

export function serializeThreads(threads: ChatThread[]): string {
  return JSON.stringify({ version: 1, threads });
}

export function updateThread(threads: ChatThread[], id: string, turns: ChatTurn[], now: number): ChatThread[] {
  if (!turns.length) return threads;
  const existing = threads.find((thread) => thread.id === id);
  return [{ id, title: turns[0].question, createdAt: existing?.createdAt ?? now, updatedAt: now, turns },
  ...threads.filter((thread) => thread.id !== id)];
}
