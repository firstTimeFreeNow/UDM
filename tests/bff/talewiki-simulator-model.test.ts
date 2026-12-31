import test from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import {
  coerceInputs,
  formatOutputValue,
  parseSimulatorCatalog,
  resultReasonLines,
  unsupportedInputs,
} from "../../apps/web/lib/talewiki/calc/simulator-model.ts";

const document = JSON.parse(execFileSync("python3", ["tests/talewiki/calculation_fixture.py"], { encoding: "utf8" }));
const catalog = parseSimulatorCatalog(document);

test("catalog excludes avatar fitting and the all-user aggregate", () => {
  assert.ok(catalog.rules.length > 0);
  assert.ok(!catalog.rules.some((rule) => rule.id === "simulator:avatar"));
  assert.ok(!catalog.rules.some((rule) => rule.id === "simulator:simstats"));
  assert.equal(catalog.version, document.version);
  assert.equal(catalog.sha256, document.sha256);
});

test("provisional display labels stay distinct from confirmed Japanese names", () => {
  for (const rule of catalog.rules) {
    assert.notEqual(rule.displayName, rule.id);
    assert.ok(rule.displayName.trim());
    const entry = JSON.parse(document.payload).registry.find((item: any) => item.stable_key === rule.id);
    assert.equal(rule.nameUnconfirmed, !entry?.jp_name);
    if (entry?.jp_name) assert.equal(rule.displayName, entry.jp_name);
  }
});

test("string lists preserve an explicitly empty option list and separate buff names", () => {
  const options = catalog.rules.find((rule) => rule.id === "simulator:sienaaura");
  const experience = catalog.rules.find((rule) => rule.id === "calculator:exp");
  assert.ok(options);
  assert.ok(experience);
  assert.deepEqual(coerceInputs(options, { target_option: "STAB", existing_options: "", trial_count: "10" }), {
    ok: true, values: { target_option: "STAB", existing_options: [], trial_count: 10 },
  });
  assert.deepEqual(coerceInputs(experience, { buffs: "バフA、 バフB\nバフC" }), {
    ok: true, values: { buffs: ["バフA", "バフB", "バフC"] },
  });
});

test("blocked rules are not listed; their reasons stay in the definitions", () => {
  // User-facing catalog lists ready rules only, so a blocked rule (the
  // deferred kit) never becomes a screen. Its reasons are not lost: they
  // remain declared in the document and the engine returns them (covered
  // by the blocked-simulator:kit calculation vector).
  assert.ok(catalog.rules.length > 0);
  assert.ok(catalog.rules.every((rule) => rule.status === "ready"));
  const declared = JSON.parse(document.payload).rules.filter((rule: any) => rule.status === "blocked");
  assert.ok(declared.length > 0);
  for (const rule of declared) {
    assert.ok(rule.blocked_reasons.length > 0, rule.id);
    assert.ok(!catalog.rules.some((listed) => listed.id === rule.id), rule.id);
  }
});

test("input coercion follows declared type, range, and required flags", () => {
  const eta = catalog.rules.find((rule) => rule.id === "calculator:eta");
  assert.ok(eta);
  assert.deepEqual(coerceInputs(eta, { current_level: "1", target_level: "100" }), {
    ok: true,
    values: { current_level: 1, target_level: 100 },
  });
  assert.equal(coerceInputs(eta, { current_level: "0", target_level: "100" }).ok, false);
  assert.equal(coerceInputs(eta, { current_level: "1.5", target_level: "100" }).ok, false);
  assert.equal(coerceInputs(eta, { target_level: "100" }).ok, false);
});

test("string and repeated inputs are supported; other types are reported unsupported", () => {
  const equipment = catalog.rules.find((rule) => rule.id === "calculator:equipment");
  assert.ok(equipment);
  // recipe_name is a string with datalist choices and owned_materials a
  // repeated string, both handled by coerceInputs; nothing is approximated.
  assert.deepEqual(unsupportedInputs(equipment), []);
  const withRecord = { ...equipment, inputs: [...equipment.inputs, { name: "extra", type: "record", unit: "items" }] };
  assert.deepEqual(unsupportedInputs(withRecord).map((port) => port.name), ["extra"]);
});

test("output formatting covers records and infinity without hiding empties", () => {
  assert.equal(formatOutputValue({ kind: "infinity" }), "無限大");
  assert.equal(formatOutputValue({}), "なし");
  assert.equal(formatOutputValue({ 素材: "3" }), "素材: 3");
  assert.equal(formatOutputValue("0.500000"), "0.500000");
});

test("equipment context reasons are explained in Japanese", () => {
  const enhance = catalog.rules.find((rule) => rule.id === "simulator:enhance");
  assert.ok(enhance);
  const lines = resultReasonLines(enhance, {
    status: "blocked",
    rule_id: enhance.id,
    version: catalog.version,
    sha256: catalog.sha256,
    outputs: {},
    reasons: ["equipment_required"],
  });
  assert.deepEqual(lines, ["対象装備の部位とレベルが必要です。"]);
});

test("inputs carry choices derived from the calculation definitions", () => {
  const equipment = catalog.rules.find((rule) => rule.id === "calculator:equipment");
  const recipe = equipment?.inputs.find((port) => port.name === "recipe_name");
  assert.equal(recipe?.choiceKind, "datalist");
  assert.ok((recipe?.choices?.length ?? 0) > 0);
  const experience = catalog.rules.find((rule) => rule.id === "calculator:exp");
  const buffs = experience?.inputs.find((port) => port.name === "buffs");
  assert.equal(buffs?.choiceKind, "multi");
  assert.ok(buffs?.choices?.every((choice) => choice.value && choice.label));
  const encrypt = catalog.rules.find((rule) => rule.id === "simulator:encrypt");
  const mode = encrypt?.inputs.find((port) => port.name === "mode");
  // All six declared modes, including the four legacy methods, come from
  // the definition label.
  assert.deepEqual(mode?.choices?.map((choice) => choice.value), ["0", "1", "2", "3", "4", "5"]);
  assert.deepEqual(mode?.choices?.map((choice) => choice.label), ["ビアヌ", "エタ", "ロード", "加護", "祝福", "王室"]);
  assert.deepEqual(catalog.equipmentSlots, ["武器", "鎧"]);
});
