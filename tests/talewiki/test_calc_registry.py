"""Registry references, stage boundaries, and forbidden-label generation guard."""
import copy
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/talewiki/scripts"))
import calc_registry as registry
import pipeline
from verify import verify

DATA = ROOT / "tools/talewiki/data"


class CalcRegistryTest(unittest.TestCase):
    def setUp(self):
        vectors = mock.patch("calc_vectors.verify_vectors", return_value={"ok": True})
        vectors.start()
        self.addCleanup(vectors.stop)
        rules = mock.patch("calc_rules.verify_rules", return_value={"ok": True})
        rules.start()
        self.addCleanup(rules.stop)
        parameters = mock.patch("calc_parameters.verify_parameters", return_value={"ok": True})
        parameters.start()
        self.addCleanup(parameters.stop)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.data = self.root / "data"
        for name in ("calc", "vocabulary", "supplements/formulas"):
            shutil.copytree(DATA / name, self.data / name)
        # Existing source references are real input files, not downloaded pages.
        (self.data / "context").mkdir()
        shutil.copyfile(DATA / "context/talesdb-context-data.json",
                        self.data / "context/talesdb-context-data.json")
        self.knowledge = self.root / "knowledge"
        self.views = self.knowledge / "views"
        self.path = self.data / "calc/registry/entries.json"
        self.original = json.loads(self.path.read_text())
        refs = {r["entity_ref"] for r in self.original["entries"] if r["entity_ref"]}
        for key in refs:
            kind, name = key.split(":", 1)
            path = self.views / kind / f"{name}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"entity": {
                "type": kind, "name": name, "stable_key": key}}))

    def write(self, value):
        self.path.write_text(json.dumps(value, ensure_ascii=False))

    def test_initial_catalog_and_boundaries(self):
        entries = registry.read_registry(self.data)
        counts = registry.validate_registry(self.data, self.knowledge)
        self.assertEqual(counts["by_kind"], {"calculator": 10, "simulator": 11, "term": 18})
        by_key = {r["stable_key"]: r for r in entries}
        self.assertEqual(by_key["simulator:avatar"]["status"], "deferred")
        self.assertEqual(by_key["simulator:simstats"]["status"], "excluded")
        self.assertEqual(by_key["term:cumulative-probability"]["status"], "pending")
        # All 39 names are confirmed now; none remain unconfirmed.
        self.assertEqual(by_key["term:inherit-item"]["jp_name"], "継承書アイテム名")
        self.assertEqual(counts["unconfirmed_names"], 0)
        self.assertEqual(by_key["simulator:sienaaura"]["kr_name"], "시에나 기운")
        self.assertIn("継承書", by_key["term:inherit"]["vocabulary_refs"])
        self.assertEqual(sum(bool(r["calc_rule_ids"]) for r in entries), 20)
        self.assertGreater(counts["entity_refs_matched"], 0)
        self.assertGreater(counts["vocabulary_refs_matched"], 0)

    def test_schema_invalid_inputs_fail_closed(self):
        mutations = [lambda d: d.update(entries=[]),
                     lambda d: d["entries"].append(copy.deepcopy(d["entries"][0])),
                     lambda d: d["entries"][0].pop("source"),
                     lambda d: d["entries"][0].update(extra="unsupported"),
                     lambda d: d["entries"][0].update(confidence="unknown"),
                     lambda d: d["entries"][0].update(jp_name="unverified", confidence=None),
                     lambda d: d["entries"][0].update(calc_rule_ids=["engine"]),
                     lambda d: d["entries"][0].update(source=[]),
                     lambda d: d["entries"][0].update(simulator_id="missing"),
                     lambda d: d.update(entries=[r for r in d["entries"] if r["kind"] != "term"])]
        for mutate in mutations:
            value = copy.deepcopy(self.original)
            mutate(value)
            self.write(value)
            with self.subTest(value=value["entries"][:1]), self.assertRaises(ValueError):
                registry.read_registry(self.data)

    def test_missing_references_fail(self):
        for field, value in (("entity_ref", "system:missing"),
                             ("vocabulary_refs", ["missing"]),
                             ("formula_refs", ["missing"])):
            data = copy.deepcopy(self.original)
            data["entries"][0][field] = value
            self.write(data)
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "unresolved"):
                registry.validate_registry(self.data, self.knowledge)

    def test_entity_keys_follow_snapshot_route_rules(self):
        # A renamed file route overrides the pinned key exactly as in snapshots.
        original = self.views / "system/装備強化.json"
        changed = original.with_name("renamed.json")
        original.rename(changed)
        changed.with_suffix(".html").write_text("<p>装備強化</p>")
        with self.assertRaisesRegex(ValueError, "unresolved entity_ref"):
            registry.validate_registry(self.data, self.knowledge)

    def test_verifier_rejects_forbidden_output(self):
        self.assertTrue(verify(self.knowledge, {}, self.data)["ok"])
        path = self.views / "system/wording.html"
        path.write_text("<p>シエナ気運</p>")
        result = verify(self.knowledge, {}, self.data)
        self.assertFalse(result["ok"])
        self.assertEqual(result["calc_registry"]["forbidden_occurrences"][0]["name"], "シエナ気運")

    def test_escaped_json_html_and_product_text_are_checked(self):
        json_path = self.views / "escaped.json"
        json_path.write_text(json.dumps({"text": "シエナ気運"}, ensure_ascii=True))
        html_path = self.views / "escaped.html"
        html_path.write_text("".join(f"&#{ord(c)};" for c in "シエナ気運"))
        for rel in registry.PRODUCT_PATHS:
            path = self.root / rel / "wording.ts"
            path.parent.mkdir(parents=True)
            path.write_text('const label = "シエナ気運";')
        result = registry.verify_registry(self.data, self.knowledge, self.root)
        self.assertFalse(result["ok"])
        self.assertEqual(len(result["forbidden_occurrences"]), 2 + len(registry.PRODUCT_PATHS))

    def test_zero_ingestion_and_pipeline_wiring(self):
        self.assertEqual(pipeline.APPLY_ORDER[0], "validate_calc_registry")
        data = copy.deepcopy(self.original)
        data["entries"] = []
        self.write(data)
        with mock.patch.object(pipeline, "DATA", self.data):
            with self.assertRaisesRegex(ValueError, "nonempty"):
                pipeline.ingestion_counts_from_data()
        result = verify(self.knowledge, {}, self.data)
        self.assertFalse(result["ok"])
        self.assertIn("error", result["calc_registry"])


if __name__ == "__main__":
    unittest.main()
