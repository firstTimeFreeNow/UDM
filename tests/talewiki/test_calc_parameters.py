"""Source normalization, JP/KR separation, incomplete data, and snapshot wiring."""
import copy
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/talewiki/scripts"))
import calc_parameters as parameters
from verify import verify

DATA = ROOT / "tools/talewiki/data"


class CalcParametersTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / "data"
        shutil.copytree(DATA / "calc", self.data / "calc")
        self.path = self.data / "calc/parameters/sets.json"
        self.original = json.loads(self.path.read_text())
        self.by_id = {s["id"]: s for s in self.original["parameter_sets"]}
        self.knowledge = self.root / "knowledge"
        for key in {k for s in self.original["parameter_sets"] for k in s["entity_refs"]}:
            kind, name = key.split(":", 1)
            path = self.knowledge / "views" / kind / f"{name}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"entity": {
                "stable_key": key, "type": kind, "name": name,
                "summary": "fixture", "freshness": "現行"}}))

    def write(self, value):
        self.path.write_text(json.dumps(value, ensure_ascii=False))

    def extracted(self, spec, *_):
        # Integrity tests compare edits to an independent, unmodified catalog.
        # Raw HTML parsing is tested separately below and in the full pipeline.
        return copy.deepcopy(self.by_id[spec["id"]]["values"])

    def test_reviewed_catalog_boundaries_and_japanese_values(self):
        sets = self.original["parameter_sets"]
        self.assertEqual(sum(s["region"] == "jp" for s in sets), 18)
        self.assertEqual(sum(s["region"] == "kr_reference" for s in sets), 3)
        self.assertEqual({s["values"]["type"] for s in sets if s["region"] == "jp"},
                         {*parameters.PRIORITY_TYPES, "equipment_stats", "skill_stats", "encrypt_probability",
                          "buff_composition", "equipment_materials", "combat_buffs",
                          "equipment_master", "skill_stats_table", "monster_agi"})
        options = self.by_id["jp:siena-options"]["values"]["rows"]
        self.assertEqual(len(options), 27)
        self.assertEqual(len({r["name"] for r in options}), 9)
        self.assertEqual(self.by_id["jp:equipment-enhancement"]["values"]["rows"][0]["seed_cost"], 9300000)
        self.assertEqual(self.by_id["kr_reference:equipment-enhancement"]["values"]["rows"][0]["seed_cost"], 7440000)
        eta = self.by_id["jp:eta-growth"]["values"]["rows"]
        self.assertEqual(len(eta), 99)
        self.assertEqual(eta[19]["materials"]["エオニス・ラピス"], 1)
        self.assertEqual(eta[89]["materials"]["設計者の指輪"], 1)
        self.assertEqual((eta[-1]["from"], eta[-1]["to"]), (99, 100))
        self.assertEqual(self.by_id["jp:lucian-vortex"]["values"]["power_percent"], "504")
        self.assertEqual(self.by_id["jp:lucian-vortex"]["values"]["hit_count"], 11)

    def test_default_policy_never_adopts_korean_or_unknown_failure_data(self):
        for spec in self.original["parameter_sets"]:
            with self.subTest(id=spec["id"]):
                if spec["region"] == "kr_reference" or spec["status"] == "blocked":
                    self.assertFalse(parameters.default_eligible(spec))
                else:
                    self.assertTrue(parameters.default_eligible(spec))
        spec = copy.deepcopy(self.by_id["jp:equipment-enhancement"])
        spec["field_confidence"]["seed_cost"] = None
        self.assertFalse(parameters.default_eligible(spec))

    def test_edited_source_values_and_region_mixing_are_rejected(self):
        def variant(set_id, mutate):
            data = copy.deepcopy(self.original)
            mutate(next(s for s in data["parameter_sets"] if s["id"] == set_id))
            return data
        variants = [
            # Korean seed cost copied into the JP table.
            variant("jp:equipment-enhancement",
                    lambda s: s["values"]["rows"][0].update(seed_cost=7440000)),
            variant("jp:siena-options",
                    lambda s: s["source"][0].pop("jp_equivalence")),
            variant("kr_reference:siena-amplification",
                    lambda s: s.update(region="jp")),
            # Unknown failure behaviour cannot be promoted to ready.
            variant("kr_reference:core-enhancement",
                    lambda s: s.update(status="ready", blocked_reasons=[])),
            variant("jp:equipment-enhancement",
                    lambda s: s["values"]["rows"][0].update(輝く強化の石=True)),
            # Buff percents feed exact rational arithmetic in both engines.
            variant("jp:experience-buffs",
                    lambda s: s["values"]["blocks"][0]["buffs"][0].update(add_percent=12.5)),
            variant("jp:rare-buffs",
                    lambda s: s["values"]["blocks"][0]["buffs"][0].update(add_percent=-100)),
            variant("jp:experience-buffs",
                    lambda s: s["values"]["blocks"][1]["buffs"][0].update(
                        name=s["values"]["blocks"][0]["buffs"][0]["name"])),
        ]
        for data in variants:
            self.write(data)
            with mock.patch.object(parameters, "extract_values", side_effect=self.extracted):
                with self.assertRaises(ValueError):
                    parameters.read_parameters(self.data, self.root)

    def test_zero_counts_and_missing_priority_targets_fail(self):
        for sets in ([], [s for s in self.original["parameter_sets"] if s["region"] == "jp"],
                     [s for s in self.original["parameter_sets"] if s["id"] != "jp:eta-growth"],
                     [s for s in self.original["parameter_sets"] if s["id"] != "jp:abyss-helm"]):
            self.write({"parameter_sets": sets})
            with mock.patch.object(parameters, "extract_values", side_effect=self.extracted):
                with self.assertRaises(ValueError):
                    parameters.read_parameters(self.data, self.root)

    def test_probability_and_range_semantics_fail_closed(self):
        for field, value in (("probability", "NaN"), ("probability", "1.1"),
                             ("probability", "0"), ("min", "100")):
            spec = copy.deepcopy(self.by_id["jp:siena-options"])
            spec["values"]["rows"][0][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                parameters.validate_values(spec)
        spec = copy.deepcopy(self.by_id["jp:siena-options"])
        spec["values"]["rows"][1]["min"] = "1"
        with self.assertRaisesRegex(ValueError, "nonmonotonic"):
            parameters.validate_values(spec)
        spec = copy.deepcopy(self.by_id["jp:eta-growth"])
        del spec["values"]["rows"][0]
        with self.assertRaisesRegex(ValueError, "eta must cover"):
            parameters.validate_values(spec)

    def test_normalizer_preserves_merged_cells_and_small_probabilities(self):
        source = '<table><tr><th>名称</th><th>範囲</th><th>確率</th></tr>' \
                 '<tr><td rowspan="2">攻撃力増加</td><td>1〜2%</td><td>0.9%</td></tr>' \
                 '<tr><td>3〜5%</td><td>0.42%</td></tr></table>'
        spec = {"source": [{"input": "crawl", "table_index": 0}],
                "values": {"type": "siena_options"}}
        with mock.patch.object(parameters, "source_text", return_value=source):
            rows = parameters.extract_values(spec, self.data, self.root)["rows"]
        self.assertEqual(rows, [
            {"name": "攻撃力増加", "min": "1", "max": "2", "unit": "percent", "probability": "0.009"},
            {"name": "攻撃力増加", "min": "3", "max": "5", "unit": "percent", "probability": "0.0042"}])
        self.assertEqual(parameters.number("0.008%"), "0.00008")
        self.assertEqual(parameters.number("50億 (5,000M)"), 5000000000)
        for missing in ("未確認", "-", ""):
            with self.assertRaises(ValueError):
                parameters.number(missing)
            with self.assertRaises(ValueError):
                parameters.parse_probability(missing)
        self.assertEqual(parameters.quantity("-"), 0)

    def test_normalizer_keeps_amplification_material_absence_distinct_from_unknown(self):
        text = '<table><tr><th>header</th></tr><tr><th>units</th></tr>' \
               '<tr><td>0→1</td><td>10</td><td>-</td><td>100,000,000</td>' \
               '<td>100%</td><td>発現</td></tr></table>'
        spec = copy.deepcopy(self.by_id["jp:siena-amplification"])
        spec["source"][0]["table_index"] = 0
        with mock.patch.object(parameters, "source_text", return_value=text):
            values = parameters.extract_values(spec, self.data, self.root)
        self.assertEqual(values["rows"], [{"from": 0, "to": 1, "ヒンデンの粉": 10,
                                          "職人の魂": 0, "seed_cost": 100000000,
                                          "probability": "1"}])
        # The user-confirmed failure behaviour recorded on the source is
        # carried through; without that confirmation it stays unknown and
        # is never inferred from the source table.
        self.assertEqual(values["failure_behavior"], "retain_level")
        unconfirmed = copy.deepcopy(spec)
        del unconfirmed["source"][0]["confirmations"]
        with mock.patch.object(parameters, "source_text", return_value=text):
            self.assertEqual(parameters.extract_values(
                unconfirmed, self.data, self.root)["failure_behavior"], "unknown")
        with mock.patch.object(parameters, "source_text", return_value=text.replace("100%", "-")):
            with self.assertRaisesRegex(ValueError, "explicit percent"):
                parameters.extract_values(spec, self.data, self.root)

    def test_eta_normalizer_cross_checks_aggregate_and_excludes_level_100_cost(self):
        def table(rows):
            return "<table>" + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row)
                                       + "</tr>" for row in rows) + "</table>"
        detail = table([["title"], ["header"], ["units"],
                        ["20", "50億", "3億", "経験の聖水 100個", "ルイナ・ラピス 60個", "エオニス・ラピス 1個"],
                        ["100 (MAX)", "-", "-", "-", "-", "-"]])
        summary = table([["レベル", "経験値", "SEED", "経験の聖水", "ルイナ・ラピス", "エオニス・ラピス"],
                         ["20→21", "50億", "3億", "100個", "60個", "1個"]])
        spec = copy.deepcopy(self.by_id["jp:eta-growth"])
        spec["source"][0].update(table_index=0, summary_table_index=1)
        with mock.patch.object(parameters, "source_text", return_value=detail + summary):
            rows = parameters.extract_values(spec, self.data, self.root)["rows"]
        self.assertEqual(rows, [{"from": 20, "to": 21, "experience": 5000000000,
                                 "seed_cost": 300000000, "materials": {
                                     "経験の聖水": 100, "ルイナ・ラピス": 60, "エオニス・ラピス": 1}}])
        with mock.patch.object(parameters, "source_text", return_value=detail.replace("50億", "60億") + summary):
            with self.assertRaisesRegex(ValueError, "aggregate mismatch"):
                parameters.extract_values(spec, self.data, self.root)

    def test_core_and_equipment_source_columns_keep_japanese_costs_and_probabilities(self):
        text = '<table><tr><th>header</th></tr><tr><th>units</th></tr><tr><th>initial</th></tr>' \
               '<tr><td>進化0</td><td>強化2</td><td>3</td><td>3</td><td>9</td>' \
               '<td>20</td><td>-</td><td>5,500,000</td><td>80%</td><td>70%</td></tr></table>'
        spec = copy.deepcopy(self.by_id["jp:core-enhancement"])
        spec["source"][0]["table_index"] = 0
        with mock.patch.object(parameters, "source_text", return_value=text):
            row = parameters.extract_values(spec, self.data, self.root)["rows"][0]
        self.assertEqual(row["probability_mercurial_abyss"], "0.8")
        self.assertEqual(row["probability_other"], "0.7")
        self.assertEqual((row["core_powder"], row["core_crystal"], row["seed_cost"]), (20, 0, 5500000))
        text = '<table><tr><th>header</th></tr><tr><td>+13</td><td>30000</td>' \
               '<td>9,300,000</td><td>1</td><td>0.010%</td></tr></table>'
        spec = copy.deepcopy(self.by_id["jp:equipment-enhancement"])
        spec["source"][0]["table_index"] = 0
        with mock.patch.object(parameters, "source_text", return_value=text):
            row = parameters.extract_values(spec, self.data, self.root)["rows"][0]
        self.assertEqual((row["seed_cost"], row["probability"]), (9300000, "0.0001"))

    def test_local_korean_reference_sources_normalize_into_structured_values(self):
        for key in ("kr_reference:equipment-enhancement", "kr_reference:core-enhancement",
                    "kr_reference:siena-amplification"):
            spec = self.by_id[key]
            # These small, already collected inputs are in Git. No network fixtures.
            values = parameters.extract_values(spec, DATA, self.root)
            self.assertEqual(values, spec["values"])
        groups = self.by_id["kr_reference:core-enhancement"]["values"]["groups"]
        self.assertEqual(groups[1]["transitions"][0]["probability"], "0.9")
        self.assertEqual(groups[1]["transitions"][0]["from"], {"evolution": 3, "enhancement": 0})
        self.assertNotIn("stage", groups[1])

    def test_committed_data_sources_match_pins_and_values(self):
        checked = 0
        for spec in self.original["parameter_sets"]:
            for source in spec["source"]:
                if source.get("input") != "data":
                    continue
                with self.subTest(id=spec["id"], path=source["path"]):
                    # Read actual Git inputs, not the mocked extractor used by
                    # catalog-shape tests. Metadata-only edits also change pins.
                    parameters.source_text(source, DATA, self.root)
                    checked += 1
            if spec["source"][0].get("input") == "data":
                with self.subTest(id=spec["id"], values=True):
                    self.assertEqual(parameters.extract_values(spec, DATA, self.root),
                                     spec["values"])
        self.assertGreater(checked, 0)

    def test_source_hash_mismatch_and_path_escape_fail(self):
        file = self.data / "source.json"
        file.write_text("{}")
        source = {"input": "data", "path": "source.json",
                  "sha256": hashlib.sha256(b"{}").hexdigest()}
        self.assertEqual(parameters.source_text(source, self.data, self.root), "{}")
        file.write_text("[]")
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            parameters.source_text(source, self.data, self.root)
        source["path"] = "../escape"
        with self.assertRaisesRegex(ValueError, "escapes"):
            parameters.source_text(source, self.data, self.root)

    def test_entity_attachments_are_idempotent_verified_and_reach_snapshot(self):
        with mock.patch.object(parameters, "extract_values", side_effect=self.extracted):
            result = parameters.apply_parameters(self.data, self.knowledge, self.root)
            self.assertEqual(result["entities_matched"], 9)
            before = {p: p.read_bytes() for p in self.knowledge.rglob("*.json")}
            parameters.apply_parameters(self.data, self.knowledge, self.root)
            self.assertEqual(before, {p: p.read_bytes() for p in before})
            result = parameters.verify_parameters(self.data, self.knowledge, self.root)
            self.assertTrue(result["ok"])
            self.assertEqual(result["bindings_by_type"], {"character": 1, "item": 1, "system": 7})
            from snapshot_from_entities import build_snapshot
            from talewiki_snapshot import load_snapshot
            snapshot = self.root / "snapshot"
            report = build_snapshot(self.knowledge / "views", snapshot, "fixture")
            self.assertTrue(report["valid"])
            _, records = load_snapshot(snapshot)
            attrs = [r["attributes"]["calc_parameters"] for r in records["entities.jsonl"]]
            self.assertEqual(sum(len(a) for a in attrs), 13)
            self.assertTrue(all(p["region"] == "jp" for a in attrs for p in a))
            path = self.knowledge / "views/system/装備強化.json"
            doc = json.loads(path.read_text())
            doc["entity"]["attributes"]["calc_parameters"].append(
                parameters.payload(self.by_id["kr_reference:equipment-enhancement"]))
            path.write_text(json.dumps(doc))
            with self.assertRaisesRegex(ValueError, "Korean entity values"):
                parameters.verify_parameters(self.data, self.knowledge, self.root)
            with mock.patch("calc_registry.verify_registry", return_value={"ok": True}):
                self.assertFalse(verify(self.knowledge, {}, self.data, self.root)["ok"])

    def test_buff_percent_validation_is_exact_integer_only(self):
        for set_id, value in (("jp:experience-buffs", 12.5), ("jp:experience-buffs", True),
                              ("jp:rare-buffs", -1), ("jp:rare-buffs", "100")):
            spec = copy.deepcopy(self.by_id[set_id])
            spec["values"]["blocks"][0]["buffs"][0]["add_percent"] = value
            with self.subTest(set_id=set_id, value=value), self.assertRaisesRegex(ValueError, "add_percent"):
                parameters.validate_values(spec)
        # Reviewed catalog: every add_percent is a non-negative integer, so
        # (100 + total) / 100 is exact in both engines.
        for set_id in ("jp:experience-buffs", "jp:rare-buffs"):
            for block in self.by_id[set_id]["values"]["blocks"]:
                for buff in block["buffs"]:
                    self.assertIs(type(buff["add_percent"]), int)
                    self.assertGreaterEqual(buff["add_percent"], 0)

    def test_user_confirmed_failure_reaches_body_and_guidance_basis(self):
        # Sections are the chunk/RAG source; attributes alone do not reach it.
        for name in ("シエナのオーラ", "テシスコア", "装備強化"):
            path = self.knowledge / "views/system" / f"{name}.json"
            doc = json.loads(path.read_text())
            doc["sections"] = {"概要": [{"sub": "", "text": "fixture body"}]}
            path.write_text(json.dumps(doc, ensure_ascii=False))
        with mock.patch.object(parameters, "extract_values", side_effect=self.extracted):
            parameters.apply_parameters(self.data, self.knowledge, self.root)
            self.assertTrue(parameters.verify_parameters(self.data, self.knowledge, self.root)["ok"])
            before = {p: p.read_bytes() for p in self.knowledge.rglob("*.json")}
            parameters.apply_parameters(self.data, self.knowledge, self.root)
            self.assertEqual(before, {p: p.read_bytes() for p in before})
        for name, statement in (
                ("シエナのオーラ", "シエナのオーラの増幅に失敗しても、増幅段階は維持されます。"),
                ("テシスコア", "テシスコアのコア強化に失敗しても、強化段階は維持されます。")):
            doc = json.loads((self.knowledge / "views/system" / f"{name}.json").read_text())
            blocks = doc["sections"][parameters.FAILURE_SECTION]
            self.assertEqual(len(blocks), 1)
            self.assertIn(statement, blocks[0]["text"])
            # User confirmation is labelled as such, not as a source-table fact.
            self.assertIn("ユーザー確認済み", blocks[0]["text"])
            guidance = [g for g in doc["entity"]["attributes"]["simulator_guidance"]
                        if g.get("failureBehavior") == "retain_level"]
            self.assertTrue(guidance)
            self.assertTrue(all(g["failureBasis"] == "user_confirmed" for g in guidance))
        # Source-observed retain_level gets no body claim and no upgraded basis.
        doc = json.loads((self.knowledge / "views/system/装備強化.json").read_text())
        self.assertNotIn(parameters.FAILURE_SECTION, doc["sections"])
        guidance = [g for g in doc["entity"]["attributes"]["simulator_guidance"]
                    if g.get("failureBehavior") == "retain_level"]
        self.assertTrue(guidance)
        self.assertTrue(all(g["failureBasis"] == "source_observed" for g in guidance))

    def test_ready_calculator_rules_guide_without_simulator_id(self):
        # Calculator rules (eta/hit/exp/rare) have no simulator_id; guidance
        # is keyed by ruleId. Blocked rules get no entity guidance.
        with mock.patch.object(parameters, "extract_values", side_effect=self.extracted):
            specs = parameters.read_parameters(self.data, self.root)
        guidance = parameters.simulator_guidance(self.data, specs)
        flat = [item for items in guidance.values() for item in items]
        rule_ids = {item["ruleId"] for item in flat}
        self.assertTrue({"calculator:eta", "calculator:hit",
                         "calculator:exp", "calculator:rare"} <= rule_ids)
        for item in flat:
            if item["ruleId"].startswith("calculator:"):
                self.assertNotIn("simulatorId", item)
        # Guidance carries the confirmed display name and handoff inputs so
        # search/view can tell several guidances on one entity apart.
        self.assertTrue(all(item.get("ruleName") and isinstance(item.get("inputs"), dict)
                            for item in flat))
        # Equipment/damage are ready now and guide like the others; the
        # only blocked rule (kit) has no entity guidance.
        self.assertIn("calculator:equipment", rule_ids)
        self.assertIn("calculator:damage", rule_ids)
        self.assertNotIn("simulator:kit", rule_ids)

    def test_stale_bindings_are_removed_and_missing_targets_fail_before_writes(self):
        with mock.patch.object(parameters, "extract_values", side_effect=self.extracted):
            parameters.apply_parameters(self.data, self.knowledge, self.root)
            path = self.knowledge / "views/system/stale.json"
            path.write_text(json.dumps({"entity": {
                "stable_key": "system:stale", "type": "system", "name": "stale",
                "attributes": {"calc_parameters": [{"id": "removed"}]}}}))
            parameters.apply_parameters(self.data, self.knowledge, self.root)
            self.assertNotIn("calc_parameters", json.loads(path.read_text())["entity"]["attributes"])
            data = copy.deepcopy(self.original)
            data["parameter_sets"][0]["entity_refs"] = ["system:missing"]
            self.write(data)
            before = {p: p.read_bytes() for p in self.knowledge.rglob("*.json")}
            with self.assertRaisesRegex(ValueError, "unresolved entity"):
                parameters.apply_parameters(self.data, self.knowledge, self.root)
            self.assertEqual(before, {p: p.read_bytes() for p in before})


if __name__ == "__main__":
    unittest.main()

