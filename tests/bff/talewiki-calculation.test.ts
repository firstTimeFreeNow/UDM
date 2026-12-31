import test from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { createCalculationEngine } from "../../apps/web/lib/talewiki/calc/engine.ts";
import { loadCalculationDocument, verifyCalculationDocument, sameCalculationVersion } from "../../apps/web/lib/talewiki/calc/loader.ts";

const document = JSON.parse(execFileSync("python3", ["tests/talewiki/calculation_fixture.py"], { encoding: "utf8" }));
const vectors = JSON.parse(readFileSync("tools/talewiki/data/calc/vectors/engine.json", "utf8"));
const randomVectors = JSON.parse(readFileSync("tools/talewiki/data/calc/vectors/random-trials.json", "utf8"));
for (const c of randomVectors.cases) test("random vector with distributed definitions: " + c.id, () => {
  const calculate = createCalculationEngine(document);
  let ruleId = "term:cumulative-probability";
  let inputs: Record<string, unknown> = { probability: Number(c.probability), trial_count: c.trials };
  if (c.id.includes("encrypt-eta")) {
    ruleId = "simulator:encrypt"; inputs = { mode: 1, current_successes: 5, trial_count: c.trials };
  } else if (c.id.includes("siena-option")) {
    ruleId = "simulator:sienaaura"; inputs = { target_option: "攻撃力増加", existing_options: [], trial_count: c.trials };
  } else if (c.id.startsWith("transition-siena-")) {
    ruleId = "simulator:siena"; inputs = { current_stage: 0, target_stage: 3 };
  } else if (c.id.startsWith("transition-enhance-")) {
    ruleId = "simulator:enhance"; inputs = { current_stage: 12, target_stage: 15 };
  } else if (c.id.startsWith("transition-core-")) {
    ruleId = "simulator:core"; inputs = { current_stage: 0, target_stage: 5, dungeon_category: 0, core_class: 0 };
  }
  for (const surface of ["chat", "simulator"] as const) {
    const result = calculate.runRandomTrials(ruleId, inputs, { surface, trials: c.trials, seed: c.seed, equipment: { slot: "武器", level: 310 } });
    assert.equal(result.status, "ok");
    assert.equal(result.successes, c.successes);
    assert.equal(result.trials, c.executed_trials);
    assert.equal(result.completed, c.completed);
    assert.deepEqual(result.theoretical, c.theoretical);
  }
});
assert.ok(vectors.cases.length > 0, "shared vectors must not be empty");
for (const c of vectors.cases) test("calculation vector: " + c.id, async () => {
  const verified = await verifyCalculationDocument(document);
  const calculate = createCalculationEngine(verified);
  const original = JSON.stringify(c.inputs);
  const result = calculate(c.rule_id, c.inputs, {slot:"武器",level:310});
  assert.equal(result.status,c.status);
  assert.deepEqual(result.outputs,c.outputs);
  if (c.status !== "ok") assert.ok(result.reasons.length > 0);
  if (c.status === "blocked") {
    // A blocked rule reports its declared reasons; a ready rule blocked by
    // an unsupported input combination (e.g. enhance +11->+13, an unknown
    // recipe) has no declared reasons and reports the generic code, as in
    // the Go engine.
    const rule=JSON.parse(document.payload).rules.find((r:any)=>r.id===c.rule_id);
    assert.deepEqual(result.reasons,rule.status==="blocked" ? rule.blocked_reasons : ["unsupported_or_unverified_definition"]);
  }
  assert.equal(result.version,document.version);
  assert.equal(result.sha256,document.sha256);
  assert.equal(JSON.stringify(c.inputs),original);
  assert.deepEqual(calculate(c.rule_id,c.inputs,{slot:"武器",level:310}),result);
});
test("cumulative probability is bounded and monotone in trials and probability", () => {
  const calculate=createCalculationEngine(document);
  const counts=[0,1,2,7,100,10000,1e9,Number.MAX_SAFE_INTEGER];
  const probabilities=[0,5e-324,1e-20,1e-12,1e-8,0.01,0.25,0.5,0.99,1];
  const previousByCount=counts.map(()=>0);
  for (const p of probabilities) {
    let previous=0;
    for (const [index,n] of counts.entries()) {
      const result=calculate("term:cumulative-probability",{probability:p,trial_count:n});
      assert.equal(result.status,"ok");
      const value=Number(result.outputs.cumulative_probability);
      assert.ok(value >= previous && value >= previousByCount[index] && value <= 1);
      previous=value; previousByCount[index]=value;
    }
  }
});
test("exact binary fractions round correctly at every supported precision, including ties", () => {
  for (let digits=0;digits<=12;digits++) {
    const payload=JSON.parse(document.payload);
    payload.rules.find((r:any)=>r.id==="term:cumulative-probability").outputs[0].rounding.digits=digits;
    const calculate=createCalculationEngine({...document,payload:JSON.stringify(payload)});
    for (const n of [digits+1,digits+2,20]) {
      const result=calculate("term:cumulative-probability",{probability:0.5,trial_count:n});
      assert.equal(result.status,"ok");
      // These operands and results are exactly representable in binary64.
      assert.equal(result.outputs.cumulative_probability,(1-2**-n).toFixed(digits));
    }
  }
});
test("eta totals are additive across material boundaries without losing material keys", () => {
  const calculate=createCalculationEngine(document);
  const cuts=[1,20,21,40,41,60,61,80,81,90,91,100];
  const totals={experience:BigInt(0),seed_cost:BigInt(0),shortage_seed:BigInt(0)}, materials:Record<string,bigint>={}, shortageMaterials:Record<string,bigint>={};
  for (let i=1;i<cuts.length;i++) {
    const result=calculate("calculator:eta",{current_level:cuts[i-1],target_level:cuts[i]});
    assert.equal(result.status,"ok");
    for (const key of ["experience","seed_cost","shortage_seed"] as const) totals[key]+=BigInt(String(result.outputs[key]));
    for (const [key,value] of Object.entries(result.outputs.materials as Record<string,string>)) materials[key]=(materials[key]||BigInt(0))+BigInt(value);
    for (const [key,value] of Object.entries(result.outputs.shortage_materials as Record<string,string>)) shortageMaterials[key]=(shortageMaterials[key]||BigInt(0))+BigInt(value);
  }
  const entire=calculate("calculator:eta",{current_level:1,target_level:100});
  // shortage_* are declared outputs; with nothing owned they equal the totals.
  assert.deepEqual(entire.outputs,{experience:String(totals.experience),seed_cost:String(totals.seed_cost),materials:Object.fromEntries(Object.entries(materials).map(([k,v])=>[k,String(v)])),shortage_seed:String(totals.shortage_seed),shortage_materials:Object.fromEntries(Object.entries(shortageMaterials).map(([k,v])=>[k,String(v)]))});
  assert.equal(entire.outputs.shortage_seed,entire.outputs.seed_cost);
  assert.deepEqual(entire.outputs.shortage_materials,entire.outputs.materials);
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
    const result=createCalculationEngine({...document,payload:JSON.stringify(payload)})(rule.id,{current_stage:12,target_stage:13},{slot:"武器",level:310});
    assert.equal(result.status,"blocked"); assert.deepEqual(result.outputs,{});
  }
});

test("enhancement requires a resolved weapon or armor and the table's equipment level", () => {
  const calculate=createCalculationEngine(document), inputs={current_stage:12,target_stage:13};
  for (const [target,reason] of [
    [undefined,"equipment_required"],
    [{slot:"兜",level:310},"equipment_not_supported"],
    [{slot:"盾",level:310},"equipment_not_supported"],
    [{slot:"防具",level:310},"equipment_not_supported"],
    [{slot:"",level:310},"equipment_required"],
    [{slot:"武器",level:0},"equipment_required"],
    [{slot:"鎧",level:300},"equipment_level_unavailable"],
    [{slot:"武器",level:NaN},"equipment_required"],
  ] as const) {
    const result=calculate("simulator:enhance",inputs,target);
    assert.equal(result.status,"blocked"); assert.deepEqual(result.outputs,{});assert.deepEqual(result.reasons,[reason]);
  }
  for (const slot of ["武器","鎧"]) {
    const result=calculate("simulator:enhance",inputs,{slot,level:310});
    assert.equal(result.status,"ok"); assert.equal(result.outputs.expected_seed_cost,"93000000000.00");
  }
});

test("distribution outputs and repeated random trials", () => {
  const calculate=createCalculationEngine(document);
  const result=calculate("term:cumulative-probability",{probability:0.5,trial_count:100,cost_per_trial:100});
  assert.equal(result.outputs.trials_variance,"2.00");
  assert.equal(result.outputs.cost_for_50,"100");
  assert.equal(result.outputs.cost_for_90,"400");
  assert.equal(result.outputs.cost_for_99,"700");
  const repeated=calculate.runRandomTrialsRepeated("term:cumulative-probability",{probability:0.5,trial_count:100},{surface:"simulator",trials:10000,seed:"1"});
  assert.equal(repeated.status,"ok");
  assert.equal(repeated.sample_count,5164);
  assert.equal(repeated.histogram.reduce((sum,b)=>sum+b.count,0),5164);
  assert.equal(repeated.low_sample,false);
  assert.equal(repeated.theoretical.trials_variance,"2.00");
  const overLimit=calculate.runRandomTrialsRepeated("term:cumulative-probability",{probability:0.5,trial_count:100},{surface:"chat",trials:10001,seed:"1"});
  assert.equal(overLimit.status,"invalid_input");
});
