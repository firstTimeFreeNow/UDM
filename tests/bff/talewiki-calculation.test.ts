import test from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { createCalculationEngine } from "../../apps/web/lib/talewiki/calc/engine.ts";
import { loadCalculationDocument, verifyCalculationDocument, sameCalculationVersion } from "../../apps/web/lib/talewiki/calc/loader.ts";

const document = JSON.parse(execFileSync("python3", ["tests/talewiki/calculation_fixture.py"], { encoding: "utf8" }));
const vectors = JSON.parse(readFileSync("tools/talewiki/data/calc/vectors/engine.json", "utf8"));
assert.ok(vectors.cases.length > 0, "shared vectors must not be empty");
for (const c of vectors.cases) test("calculation vector: " + c.id, async () => {
  const verified = await verifyCalculationDocument(document);
  const calculate = createCalculationEngine(verified);
  const original = JSON.stringify(c.inputs);
  const result = calculate(c.rule_id, c.inputs);
  assert.equal(result.status,c.status);
  assert.deepEqual(result.outputs,c.outputs);
  assert.equal(result.version,document.version);
  assert.equal(result.sha256,document.sha256);
  assert.equal(JSON.stringify(c.inputs),original);
  assert.deepEqual(calculate(c.rule_id,c.inputs),result);
});
test("definition hash, region and version checks reject invalid data", async () => {
  await assert.rejects(verifyCalculationDocument({...document,payload:document.payload+" "}));
  await assert.rejects(verifyCalculationDocument(document,{version:"other",sha256:document.sha256}));
  assert.equal(sameCalculationVersion(document,{...document,sha256:"0".repeat(64)}),false);
  const payload=JSON.parse(document.payload); payload.parameter_sets[0].region="kr_reference";
  assert.throws(()=>createCalculationEngine({...document,payload:JSON.stringify(payload)}));
});
test("a six-file deployment is unavailable; other download failures surface", async () => {
  assert.equal(await loadCalculationDocument(undefined,async()=>new Response(null,{status:404})),null);
  await assert.rejects(loadCalculationDocument(undefined,async()=>new Response(null,{status:500})));
  assert.deepEqual(await loadCalculationDocument(undefined,async()=>Response.json(document)),document);
});
test("nonfinite numbers and unsupported or unverified definitions cannot compute", () => {
  const calculate=createCalculationEngine(document);
  for (const p of [NaN,Infinity,-Infinity]) assert.equal(calculate("term:cumulative-probability",{probability:p,trial_count:1}).status,"invalid_input");
  for (const change of [(r:any)=>r.methods[0].type="eval",(r:any)=>r.assumption=true,(r:any)=>r.methods[0].bindings.consume_on_failure=false]) {
    const payload=JSON.parse(document.payload); const rule=payload.rules.find((r:any)=>r.id==="simulator:enhance");change(rule);
    const result=createCalculationEngine({...document,payload:JSON.stringify(payload)})(rule.id,{current_stage:12,target_stage:13});
    assert.equal(result.status,"blocked"); assert.deepEqual(result.outputs,{});
  }
});
