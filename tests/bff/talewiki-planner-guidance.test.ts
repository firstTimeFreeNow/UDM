import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  hasPlannerGuidance,
  PLANNER_HREF,
  plannerHref,
} from "../../apps/web/lib/talewiki/bff/types.ts";

test("planner guidance follows encrypt, enhance, equipment, and core rules", () => {
  for (const ruleId of [
    "calculator:equipment",
    "calculator:encrypt",
    "simulator:encrypt",
    "simulator:enhance",
    "simulator:core",
  ]) {
    assert.equal(hasPlannerGuidance([{ ruleId }]), true, ruleId);
  }
  assert.equal(PLANNER_HREF, "/talewiki/planner/");
});

test("planner guidance is not guessed for unrelated or missing guidance", () => {
  assert.equal(hasPlannerGuidance([{ ruleId: "calculator:damage" }]), false);
  assert.equal(hasPlannerGuidance([{ ruleId: "simulator:hammer" }]), false);
  assert.equal(hasPlannerGuidance([]), false);
  assert.equal(hasPlannerGuidance(undefined), false);
  assert.equal(hasPlannerGuidance(null), false);
});

test("knowledge view, search, workspace, and chat link to the planner", () => {
  // コンパイル後は .build/tests/bff/ から実行されるため、リポジトリ
  // ルート（.tsx は .build へコピーされない）は3階層上になる。
  const read = (path: string) =>
    readFileSync(new URL(`../../../${path}`, import.meta.url), "utf8");
  assert.match(
    read("apps/web/components/talewiki/bff/BffView.tsx"),
    /hasPlannerGuidance\(simulatorGuidance\)/,
  );
  assert.match(
    read("apps/web/components/talewiki/bff/BffExplorer.tsx"),
    /hasPlannerGuidance\(result\.simulatorGuidance\)/,
  );
  assert.match(
    read("apps/web/components/talewiki/bff/BffWorkspace.tsx"),
    /href="\/talewiki\/planner\/"/,
  );
  // チャット案内は /talewiki/planner/ を本文で返すため、リンク化する。
  assert.match(
    read("apps/web/components/talewiki/bff/BffAsk.tsx"),
    /simulator\|planner/,
  );
});

test("planner href carries only handoff inputs from guidance", () => {
  assert.equal(
    plannerHref([
      {
        ruleId: "calculator:encrypt",
        inputs: {
          slot: "weapon",
          stat: "STAB",
          current_successes: 5,
          mix_count: 3,
          current_value: 358,
          target_value: 400,
          scroll_price: 100,
        },
      },
    ]),
    "/talewiki/planner/?slot=weapon&stat=STAB&current_successes=5&mix_count=3&current_value=358&target_value=400",
  );
  assert.equal(plannerHref([{ ruleId: "calculator:encrypt" }]), PLANNER_HREF);
  assert.equal(
    plannerHref([{ ruleId: "calculator:damage", inputs: { slot: "weapon" } }]),
    PLANNER_HREF,
  );
});
