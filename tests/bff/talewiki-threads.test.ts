import assert from "node:assert/strict";
import test from "node:test";
import { parseThreads, serializeThreads, updateThread, recoverTurns, type ChatTurn } from "../../apps/web/lib/talewiki/threads.ts";
import { trimHistory } from "../../apps/web/lib/talewiki/bff/client.ts";

const answer: ChatTurn = {
  question: "アビス装備について教えて", answerText: "回答 [1]", sources: [{
    id: "item:abyss", type: "item", slug: "abyss", title: "アビス装備", categories: ["item/armor"],
  }], missingInputs: [{ id: "level", label: "レベル", type: "number", required: true }],
  datasetVersion: "fixture", degraded: false, error: null, done: true,
};

test("threads retain answers, sources and follow-up inputs after a storage round trip", () => {
  const threads = updateThread([], "first", [answer], 100);
  assert.deepEqual(parseThreads(serializeThreads(threads)), threads);
  assert.equal(threads[0].title, answer.question);
});

test("continuing a thread preserves creation time, updates recency and isolates conversations", () => {
  let threads = updateThread([], "first", [answer], 100);
  threads = updateThread(threads, "second", [{ ...answer, question: "討伐戦" }], 200);
  threads = updateThread(threads, "first", [answer, { ...answer, question: "次は？" }], 300);
  assert.deepEqual(threads.map((thread) => thread.id), ["first", "second"]);
  assert.equal(threads[0].createdAt, 100);
  assert.equal(threads[0].updatedAt, 300);
  assert.equal(threads[0].title, answer.question);
  assert.equal(threads[1].turns.length, 1);
  assert.deepEqual(updateThread(threads, "empty", [], 400), threads);
  assert.deepEqual(parseThreads(serializeThreads(threads.filter((thread) => thread.id !== "first"))).map((thread) => thread.id), ["second"]);
});

test("interrupted streaming replies restore partial content and are marked finished", () => {
  const threads = updateThread([], "partial", [{ ...answer, done: false }], 100);
  const restored = parseThreads(serializeThreads(threads));
  assert.equal(restored[0].turns[0].done, true);
  assert.equal(restored[0].turns[0].answerText, answer.answerText);
  assert.match(restored[0].turns[0].error!, /途中で終了/);
});

test("malformed entries and duplicate IDs cannot break a valid saved conversation", () => {
  const valid = updateThread([], "valid", [answer], 100)[0];
  const invalidSources = { ...valid, id: "bad-source", turns: [{ ...answer, sources: [{ ...answer.sources[0], categories: null }] }] };
  const invalidInputs = { ...valid, id: "bad-input", turns: [{ ...answer, missingInputs: [{ id: "level" }] }] };
  assert.deepEqual(parseThreads(JSON.stringify({ version: 1, threads: [null, {}, invalidSources, invalidInputs, valid, valid] })), [valid]);
  assert.deepEqual(parseThreads(null), []);
  assert.throws(() => parseThreads("{broken"));
  assert.throws(() => parseThreads('{"version":2,"threads":[]}'));
});

test("full local history is retained while the existing API receives only the last three exchanges", () => {
  const turns = Array.from({ length: 10 }, (_, i) => ({ ...answer, question: `質問${i}`, answerText: `回答${i}` }));
  const saved = parseThreads(serializeThreads(updateThread([], "long", turns, 100)));
  assert.equal(saved[0].turns.length, 10);
  const history = trimHistory(saved[0].turns);
  assert.equal(history.length, 6);
  assert.deepEqual(history[0], { role: "user", text: "質問7" });
  assert.deepEqual(history[5], { role: "assistant", text: "回答9" });
});

test("switching back to an interrupted thread also restores it without reloading the page", () => {
  const finished = [answer];
  assert.equal(recoverTurns(finished), finished);
  const partial = [{ ...answer, done: false, error: "質問を中止しました。" }];
  const recovered = recoverTurns(partial);
  assert.equal(recovered[0].done, true);
  assert.equal(recovered[0].error, "質問を中止しました。");
  assert.equal(recovered[0].answerText, answer.answerText);
  assert.equal(partial[0].done, false);
});
