// BFFクライアントの純粋ロジックのテスト。
// 実行: node --test tests/bff/talewiki-client.test.ts
import assert from "node:assert/strict";
import test from "node:test";
import {
  BffError,
  searchTalewiki,
  askTalewiki,
  postTalewikiFeedback,
  bffBaseUrl,
  errorCodeFromBody,
  errorMessageForCode,
  normalizeMissingInputs,
  normalizeSearchResponse,
  normalizeUsage,
  normalizeViewResponse,
  splitSseEvents,
  toAskEvent,
  trimHistory,
  unwrapEnvelope,
} from "../../apps/web/lib/talewiki/bff/client.ts";
import { categoryLabel, displayTitle, freshnessLabel, reachLabel } from "../../apps/web/lib/talewiki/bff/types.ts";

test("bffBaseUrl accepts https origin and dev loopback only", () => {
  assert.equal(bffBaseUrl("https://example.run.app", false), "https://example.run.app");
  assert.equal(bffBaseUrl("https://example.run.app/path", false), null);
  assert.equal(bffBaseUrl("http://127.0.0.1:8080", false), null);
  assert.equal(bffBaseUrl("http://127.0.0.1:8080", true), "http://127.0.0.1:8080");
  assert.equal(bffBaseUrl("", true), null);
  assert.equal(bffBaseUrl("not a url", true), null);
});

test("bffBaseUrl defaults to the configured environment and handles missing configuration", (t) => {
  const previous = process.env.NEXT_PUBLIC_UDM_API_URL;
  t.after(() => {
    if (previous === undefined) delete process.env.NEXT_PUBLIC_UDM_API_URL;
    else process.env.NEXT_PUBLIC_UDM_API_URL = previous;
  });

  delete process.env.NEXT_PUBLIC_UDM_API_URL;
  assert.equal(bffBaseUrl(undefined, true), null);

  process.env.NEXT_PUBLIC_UDM_API_URL = "https://bff.fixture.example";
  assert.equal(bffBaseUrl(undefined, false), "https://bff.fixture.example");
  assert.equal(bffBaseUrl(), "https://bff.fixture.example");
  assert.equal(bffBaseUrl("", false), null);
  assert.equal(bffBaseUrl("https://override.fixture.example", false), "https://override.fixture.example");
});

test("unwrapEnvelope returns data and throws mapped code on ok:false", () => {
  assert.deepEqual(
    unwrapEnvelope({ version: 1, requestId: "r", ok: true, data: { a: 1 } }, 200),
    { a: 1 },
  );
  assert.throws(
    () =>
      unwrapEnvelope(
        { version: 1, requestId: "r", ok: false, error: { code: "DAILY_LIMIT_EXCEEDED" } },
        429,
      ),
    /今日の質問回数/,
  );
  // エンベロープなしの応答もそのまま受ける
  assert.deepEqual(unwrapEnvelope({ results: [] }, 200), { results: [] });
});

test("error codes map to plain Japanese messages", () => {
  assert.match(errorMessageForCode("AUTH_REQUIRED"), /Googleログイン/);
  assert.match(errorMessageForCode("RATE_LIMITED"), /少し待って/);
  assert.match(errorMessageForCode("QUESTION_DISABLED"), /停止中/);
  assert.equal(errorCodeFromBody({ error: { code: "NOT_FOUND" } }, 404), "NOT_FOUND");
  assert.equal(errorCodeFromBody(null, 503), "UPSTREAM_UNAVAILABLE");
  assert.equal(errorCodeFromBody(null, 401), "AUTH_REQUIRED");
});

test("search response normalization drops matchedBy and keeps summary", () => {
  const response = normalizeSearchResponse(
    {
      datasetVersion: "2026-12-18.1",
      query: "調合スキル",
      results: [
        {
          id: "skill:chogo",
          type: "skill",
          slug: "chogo",
          title: "調合スキル",
          summary: "取得方法からMAXレベルまでの上げ方",
          freshness: "current",
          reach: "general",
          categories: ["skill/license"],
          matchedBy: ["exact_name"],
        },
      ],
      categories: [{ path: "skill/license", count: 6 }],
    },
    "調合スキル",
  );
  assert.equal(response.results[0].title, "調合スキル");
  assert.equal(response.categories[0].count, 6);
  assert.equal(freshnessLabel(response.results[0].freshness), "現行");
  assert.equal(reachLabel(response.results[0].reach), "汎用");
  assert.equal(categoryLabel("skill/license"), "スキル / ライセンススキル");
});

test("view normalization resolves entity_ref and sourceIds, drops empty sections", () => {
  const view = normalizeViewResponse({
    datasetVersion: "v1",
    entity: {
      id: "skill:chogo",
      type: "skill",
      slug: "chogo",
      title: "調合スキル",
      summary: "要約",
      freshness: "current",
      reach: "general",
      categories: ["skill/license"],
    },
    document: {
      schemaVersion: 1,
      sections: [
        {
          heading: "取得方法",
          blocks: [
            { type: "paragraph", text: "クエストで取得します。", sourceIds: ["s1"] },
            { type: "list", items: ["材料を集める", "NPCに話す"] },
            { type: "table", rows: [["必要Lv", "10"], ["費用", "1000SEED"]] },
            { type: "entity_ref", entityId: "item:herb" },
            { type: "note", text: "注意書き" },
          ],
        },
        { heading: "空", blocks: [] },
      ],
    },
    related: [
      {
        id: "item:herb",
        type: "item",
        slug: "herb",
        title: "薬草",
        summary: "材料",
        freshness: "current",
        reach: "general",
        categories: [],
      },
    ],
    sources: [
      { id: "s1", sourceType: "official", title: "公式告知", url: "https://example.com/" },
    ],
  });
  assert.equal(view.sections.length, 1);
  const blocks = view.sections[0].blocks;
  assert.equal(blocks[0].kind, "paragraph");
  if (blocks[0].kind === "paragraph") {
    assert.equal(blocks[0].inlines[1].kind, "source");
  }
  assert.equal(blocks[2].kind, "table");
  assert.equal(blocks[3].kind, "entity");
  if (blocks[3].kind === "entity") assert.equal(blocks[3].entity.title, "薬草");
  assert.equal(view.sources[0].kindLabel, "公式");
});

test("view guidance preserves simulator and failure facts without adding document blocks", () => {
  const body = {
    entity: { id: "system:siena", type: "system", slug: "siena", title: "シエナのオーラ" },
    document: { sections: [] }, related: [], sources: [],
  };
  assert.deepEqual(normalizeViewResponse(body).simulatorGuidance, []);
  const guidance = { ruleId: "simulator:siena", ruleName: "シエナのオーラ増幅", inputs: { current_level: 3 }, simulatorId: "siena", failureBehavior: "retain_level", failureBasis: "user_confirmed", failureStatement: "失敗しても段階は維持されます。" };
  const result = normalizeViewResponse({ ...body, simulatorGuidance: [null, {}, guidance] });
  assert.deepEqual(result.simulatorGuidance, [{ ...guidance, href: "/talewiki/simulator/?rule=simulator%3Asiena&current_level=3" }]);
  assert.deepEqual(result.sections, []);
});

test("SSE splitting handles chunk boundaries and payload type", () => {
  const first = splitSseEvents(
    'data: {"type":"status","status":"searching"}\n\ndata: {"type":"answer_delta","text":"こん',
  );
  assert.equal(first.events.length, 1);
  const second = splitSseEvents(`${first.rest}にちは"}\n\n`);
  assert.equal(second.events.length, 1);
  assert.deepEqual(toAskEvent(second.events[0].event, second.events[0].data), {
    type: "answer_delta",
    text: "こんにちは",
  });
  assert.deepEqual(
    toAskEvent("message", { type: "done", datasetVersion: "v1", remainingToday: 19 }),
    {
      type: "done",
      datasetVersion: "v1",
      model: undefined,
      remaining: 19,
      degraded: false,
    },
  );
  assert.deepEqual(
    toAskEvent("error", { type: "error", errorCode: "UPSTREAM_UNAVAILABLE" }),
    { type: "error", code: "UPSTREAM_UNAVAILABLE", message: undefined },
  );
});

test("missing inputs use inputType and keep unit/options", () => {
  const inputs = normalizeMissingInputs([
    { id: "stab", label: "STAB", inputType: "number", unit: null },
    {
      id: "character",
      label: "キャラクター",
      inputType: "select",
      options: ["ルシアン", "ボリス"],
      required: false,
    },
  ]);
  assert.equal(inputs[0].type, "number");
  // 契約に required は無く、不足入力は明示的に false でない限り必須。
  assert.equal(inputs[0].required, true);
  assert.equal(inputs[1].required, false);
  assert.deepEqual(inputs[1].options, ["ルシアン", "ボリス"]);
});

test("usage normalization reads remainingToday", () => {
  assert.deepEqual(
    normalizeUsage({
      role: "user",
      usageDate: "2026-12-18",
      askCount: 3,
      dailyLimit: 20,
      remainingToday: 17,
    }),
    { role: "user", usedToday: 3, dailyLimit: 20, remaining: 17 },
  );
});

test("history is trimmed to the last 3 rounds", () => {
  const turns = [1, 2, 3, 4, 5].map((n) => ({
    question: `q${n}`,
    answerText: `a${n}`,
  }));
  const history = trimHistory(turns);
  assert.equal(history.length, 6);
  assert.equal(history[0].text, "q3");
  assert.equal(history[5].text, "a5");
});

test("displayTitle strips ascii prefixes only", () => {
  assert.equal(displayTitle("Dungeon/アガドラト"), "アガドラト");
  assert.equal(displayTitle("アビス/エクリプス"), "アビス/エクリプス");
});


test("database, BFF and transport failures preserve safe correlation and JS stack", async (t) => {
  const previous = process.env.NEXT_PUBLIC_UDM_API_URL;
  process.env.NEXT_PUBLIC_UDM_API_URL = "https://bff.fixture.example";
  t.after(() => {
    if (previous === undefined) delete process.env.NEXT_PUBLIC_UDM_API_URL;
    else process.env.NEXT_PUBLIC_UDM_API_URL = previous;
  });
  const entries: unknown[][] = [];
  t.mock.method(console, "error", (...args: unknown[]) => entries.push(args));
  for (const [code, source] of [["DATABASE_ERROR", "database"], ["UPSTREAM_UNAVAILABLE", "bff"]]) {
    await assert.rejects(searchTalewiki("private query", { fetchImpl: async (_url, init) => {
      assert.match(String((init?.headers as Record<string, string>)["X-Request-Id"]), /^[a-f0-9-]{36}$/);
      return new Response(JSON.stringify({ok: false, requestId: "server-trace-123", error: {code}}), {status: 503});
    }}), (error: unknown) => {
      assert.ok(error instanceof BffError);
      assert.equal(error.source, source);
      assert.equal(error.requestId, "server-trace-123");
      assert.equal(error.status, 503);
      assert.match(error.stack ?? "", /requestJson/);
      return true;
    });
  }
  let outgoing = "";
  await assert.rejects(searchTalewiki("private query", {fetchImpl: async (_url, init) => {
    outgoing = (init?.headers as Record<string, string>)["X-Request-Id"];
    throw new Error("credential-secret");
  }}), (error: unknown) => {
    assert.ok(error instanceof BffError);
    assert.equal(error.source, "network");
    assert.equal(error.requestId, outgoing);
    return true;
  });
  await assert.rejects(searchTalewiki("private query", {fetchImpl: async () => new Response("private upstream body", {status: 503})}), (error: unknown) => {
    assert.ok(error instanceof BffError);
    assert.equal(error.source, "bff");
    assert.ok(error.requestId);
    return true;
  });
  const diagnosticText = JSON.stringify(entries);
  assert.match(diagnosticText, /server-trace-123/);
  assert.doesNotMatch(diagnosticText, /private query|private upstream body|credential-secret/);
});

test("SSE errors and interrupted streams retain the outgoing request ID", async (t) => {
  const previous = process.env.NEXT_PUBLIC_UDM_API_URL;
  process.env.NEXT_PUBLIC_UDM_API_URL = "https://bff.fixture.example";
  t.after(() => {
    if (previous === undefined) delete process.env.NEXT_PUBLIC_UDM_API_URL;
    else process.env.NEXT_PUBLIC_UDM_API_URL = previous;
  });
  const entries: unknown[][] = [];
  t.mock.method(console, "error", (...args: unknown[]) => entries.push(args));
  let requestId = "";
  const events: unknown[] = [];
  await askTalewiki({question: "private question", history: []}, async () => "secret-token", event => events.push(event), {
    fetchImpl: async (_url, init) => {
      requestId = (init?.headers as Record<string, string>)["X-Request-Id"];
      return new Response('event: error\ndata: {"type":"error","errorCode":"UPSTREAM_UNAVAILABLE"}\n\n');
    },
  });
  assert.equal(events.length, 1);
  assert.match(JSON.stringify(entries), new RegExp(requestId));
  assert.doesNotMatch(JSON.stringify(entries), /private question|secret-token/);
  await assert.rejects(askTalewiki({question: "q", history: []}, async () => "secret-token", () => {}, {
    fetchImpl: async () => new Response(new ReadableStream({start(controller) { controller.error(new Error("private stream body")); }})),
  }), (error: unknown) => {
    assert.ok(error instanceof BffError);
    assert.equal(error.source, "network");
    assert.ok(error.requestId);
    return true;
  });
});

test("feedback errors preserve DATABASE_ERROR and the server request ID", async (t) => {
  const previous = process.env.NEXT_PUBLIC_UDM_API_URL;
  process.env.NEXT_PUBLIC_UDM_API_URL = "https://bff.fixture.example";
  t.after(() => {
    if (previous === undefined) delete process.env.NEXT_PUBLIC_UDM_API_URL;
    else process.env.NEXT_PUBLIC_UDM_API_URL = previous;
  });
  t.mock.method(console, "error", () => {});
  await assert.rejects(postTalewikiFeedback({rating: "good", candidateEntityIds: []}, async () => "token", {
    fetchImpl: async () => new Response(JSON.stringify({ok: false, requestId: "feedback-trace-123", error: {code: "DATABASE_ERROR"}}), {status: 503}),
  }), (error: unknown) => {
    assert.ok(error instanceof BffError);
    assert.equal(error.source, "database");
    assert.equal(error.requestId, "feedback-trace-123");
    return true;
  });
});
