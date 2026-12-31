"""Direct JSON conversion covers aggregates, license skills and public URLs."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/talewiki/scripts/stages"))
sys.path.insert(0, str(ROOT / "tools/talewiki"))
import snapshot_from_entities as direct
from talewiki_snapshot import load_snapshot, snapshot_fingerprint


class EntitySnapshotTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.views = self.root / "knowledge/views"
        self.views.mkdir(parents=True)

    def write(self, relative, data):
        path = self.views / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def view(self, relative, title):
        path = self.views / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"<title>{title}</title><body><h1>{title}</h1></body>", encoding="utf-8")

    def build(self, name="snapshot"):
        output = self.root / name
        report = direct.build_snapshot(self.views, output, "fixture-v1")
        self.assertTrue(report["valid"], report)
        manifest, records = load_snapshot(output)
        return manifest, records

    def test_recipes_and_quests_keep_materials_procedures_rewards_and_sources(self):
        self.write("item/herb.json", {"entity": {"id": "item:herb", "type": "item",
                   "name": "レッドハーブ", "summary": "薬の材料"}})
        self.view("item/herb.html", "レッドハーブ")
        self.write("recipe/recipes.json", {"recipes": [{"id": "recipe:potion", "name": "ヒールP(小)",
                   "file": "調合-ヒールP(小).html", "method": "調合", "skillLevel": 1,
                   "materials": [{"name": "レッドハーブ", "quantity": 3}],
                   "effect": "HP基本回復量200(+1.0×DEF)", "costPP": 0,
                   "sourcePage": "調合の出典", "sourceUrl": "https://example.test/recipe",
                   "removedOldNotes": ["旧仕様の内容"]}]})
        self.view("recipe/調合-ヒールP(小).html", "ヒールP(小)")
        self.write("quest/quests.json", {"quests": [{"id": "quest:learn", "name": "習得クエスト",
                   "file": "習得.html", "condition": "Lv40以上", "steps": ["NPCへ話しかける", "魚を渡す"],
                   "requiredItems": [{"name": "レッドハーブ", "quantity": "5"}],
                   "rewardText": "経験値5,000", "pageFreshness": "資料（精度：高）",
                   "sourceUrl": "https://example.test/quest", "sourcePage": "習得の出典"}]})
        self.view("quest/習得.html", "習得クエスト")
        _, records = self.build()
        self.assertEqual(len(records["entities.jsonl"]), 3)
        recipe = next(v for v in records["views.jsonl"] if v["entity_key"] == "recipe:ヒールp-小")
        body = json.dumps(recipe, ensure_ascii=False)
        self.assertIn("HP基本回復量200(+1.0×DEF)", body)
        self.assertIn('"レッドハーブ", "3"', body)
        self.assertIn("消費P.P：0", body)
        self.assertNotIn("旧仕様の内容", body)
        quest = next(v for v in records["views.jsonl"] if v["entity_key"] == "quest:習得クエスト")
        body = json.dumps(quest, ensure_ascii=False)
        for value in ("Lv40以上", "NPCへ話しかける", "魚を渡す", "経験値5,000"):
            self.assertIn(value, body)
        urls = {s["url"] for s in records["sources.jsonl"]}
        self.assertIn("https://example.test/recipe", urls)
        self.assertIn("https://example.test/quest", urls)
        self.assertTrue(any(r["kind"] == "requires" and r["quantity"] == 3
                            for r in records["relations.jsonl"]))
        self.assertFalse(any(f["predicate"] == "removedOldNotes" for f in records["facts.jsonl"]))

    def test_materialized_aggregates_keep_images_and_content_once(self):
        from entity_input_adapters import aggregate_document
        for kind, field in (("quest", "quests"), ("recipe", "recipes")):
            item = {"id": kind + ":one", "name": kind, "file": "one.html",
                    "steps": ["NPCへ話しかける"], "effect": "HP回復",
                    "materials": [{"name": "素材", "quantity": 3}]}
            self.write(f"{kind}/{field}.json", {field: [item]})
            document = aggregate_document(item, kind)
            document["entity"]["attributes"] = {"image": f"images/{kind}.png"}
            self.write(f"{kind}/one.json", document)
            self.view(f"{kind}/one.html", kind)
        first, records = self.build("first")
        self.assertEqual(len(records["entities.jsonl"]), 2)
        for entity in records["entities.jsonl"]:
            kind = entity["type"]
            self.assertEqual(entity["attributes"]["image"], f"images/{kind}.png")
            self.assertEqual(entity["stable_key"], f"{kind}:{kind}")
        body = json.dumps(records["views.jsonl"], ensure_ascii=False)
        for value in ("NPCへ話しかける", "HP回復", "素材"):
            self.assertIn(value, body)
        second, _ = self.build("second")
        self.assertEqual(snapshot_fingerprint(first), snapshot_fingerprint(second))

    def test_materialized_aggregate_identity_mismatch_is_rejected(self):
        for kind, field in (("quest", "quests"), ("recipe", "recipes")):
            with self.subTest(kind=kind):
                self.write(f"{kind}/{field}.json", {field: [
                    {"id": kind + ":one", "name": kind, "file": "one.html"}]})
                self.write(f"{kind}/one.json", {"entity": {
                    "id": kind + ":other", "name": kind, "type": kind}})
                with self.assertRaisesRegex(ValueError, "materialized.*identity"):
                    direct.load_input(self.views)
                (self.views / kind / f"{field}.json").unlink()
                (self.views / kind / "one.json").unlink()

    def test_duplicate_aggregate_records_are_rejected(self):
        item = {"id": "quest:one", "name": "quest", "file": "one.html"}
        self.write("quest/quests.json", {"quests": [item, item]})
        self.write("quest/one.json", {"entity": {
            "id": "quest:one", "name": "quest", "type": "quest"}})
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.build()

    def test_relation_conditions_keep_text_and_structured_values(self):
        for index, (conditions, expected) in enumerate((
                ("累積2回まで、テイルズID帰属",
                 {"note": "累積2回まで、テイルズID帰属", "role": "exchange"}),
                ({"limit": 2, "note": "条件の注記"},
                 {"limit": 2, "note": "条件の注記", "role": "exchange"}))):
            with self.subTest(conditions=conditions):
                self.write("item/target.json", {"entity": {
                    "id": "item:target", "type": "item", "name": "交換先"}})
                relation = {"to": "item:target", "kind": "exchanges", "quantity": 204,
                            "conditions": conditions, "role": "exchange", "note": "補足"}
                self.write("item/source.json", {"entity": {
                    "id": "item:source", "type": "item", "name": "交換元"},
                    "relations": [relation]})
                _, records = self.build(f"conditions-{index}")
                actual = next(r for r in records["relations.jsonl"] if r["kind"] == "exchanges")
                self.assertEqual(actual["conditions"], expected)
                self.assertEqual(actual["quantity"], 204)

    def test_parent_license_json_keeps_learning_steps_and_tables(self):
        self.write("../chogo-skill.json", {"entity": {"id": "skill:chogo", "type": "skill",
                   "name": "調合スキル", "summary": "最大Lv6", "sources": [{"name": "調合の出典"}]},
                   "currentUses": [{"html": "<b>薬</b>を製造する", "source": "調合の出典"}],
                   "roadmap": [{"step": "Lv1", "quest": "月兒の試薬", "conditions": "Lv70以上",
                                "procedure": ["月兒に話しかける", "夜光草x10を渡す"]}],
                   "totalMaterialsToMax": {"items": ["生命草x20"], "prerequisites": ["採集スキルLv6"]},
                   "mechanics": ["P.Pを消費する"],
                   "byLevel": {"title": "調合レベル", "head": ["Lv", "製作物"], "rows": [["1", "ヒールP"]]}})
        self.view("../chogo-skill-view.html", "調合スキル")
        _, records = self.build()
        body = json.dumps(records["views.jsonl"], ensure_ascii=False)
        for value in ("月兒の試薬", "夜光草x10を渡す", "生命草x20", "採集スキルLv6", "ヒールP"):
            self.assertIn(value, body)
        self.assertNotIn("<b>", body)
        self.assertTrue(any(c["category_path"] == "skill/license" for c in records["categories.jsonl"]))

    def test_nameless_item_url_uses_existing_view_id_and_is_reproducible(self):
        self.write("item/unknown.json", {"entity": {"id": "item:source-id", "type": "item", "name": "???"}})
        self.view("item/unknown.html", "???")
        first, records = self.build("first")
        expected = "kv" + hashlib.sha1(b"item/unknown.html").hexdigest()[:16]
        self.assertEqual(records["entities.jsonl"][0]["stable_key"], "item:" + expected)
        self.assertEqual(records["entities.jsonl"][0]["attributes"]["legacy_id"], expected)
        second, _ = self.build("second")
        self.assertEqual(snapshot_fingerprint(first), snapshot_fingerprint(second))

    def test_index_entities_are_not_loaded_twice(self):
        entity = {"id": "item:one", "type": "item", "name": "素材"}
        self.write("item/one.json", {"entity": entity})
        self.write("item/index.json", {"entities": [entity]})
        _, records = self.build()
        self.assertEqual(len(records["entities.jsonl"]), 1)

    def test_duplicate_titles_keep_legacy_view_id_collision_order(self):
        for filename in ("first", "second"):
            self.write(f"item/{filename}.json", {"entity": {"id": filename, "type": "item", "name": "同名"}})
            self.view(f"item/{filename}.html", "同名")
        _, records = self.build()
        actual = {e["attributes"]["legacy_id"]: e["slug"] for e in records["entities.jsonl"]}
        ordered = sorted("kv" + hashlib.sha1(f"item/{f}.html".encode()).hexdigest()[:16]
                         for f in ("first", "second"))
        self.assertEqual(actual, {ordered[0]: "同名", ordered[1]: "同名-2"})

    def test_side_notes_are_searchable_with_provenance_and_expiry(self):
        self.write("system/cap.json", {"entity": {"id": "system:cap", "type": "system",
                   "name": "週間上限", "summary": "上限の説明",
                   "researchNotes": [{"title": "上限", "body": "週間最大66億SEED",
                                      "sourceUrls": ["https://example.test/notice"]}],
                   "contextNotes": [{"title": "期限切れ", "body": "期限切れの観測",
                                     "expires": "2000-01-01"}]}})
        _, records = self.build()
        notice = next(s["source_key"] for s in records["sources.jsonl"]
                      if s["url"] == "https://example.test/notice")
        self.assertTrue(any("週間最大66億SEED" in c["body"] and c["source_key"] == notice
                            for c in records["chunks.jsonl"]))
        self.assertNotIn("期限切れの観測", json.dumps(records["views.jsonl"], ensure_ascii=False))

    def test_existing_view_links_keep_related_edges(self):
        for name in ("first", "second"):
            self.write(f"item/{name}.json", {"entity": {"id": name, "type": "item", "name": name}})
            self.view(f"item/{name}.html", name)
        path = self.views / "item/first.html"
        path.write_text(path.read_text() + '<a href="second.html">second</a>')
        _, records = self.build()
        self.assertTrue(any(r["from_key"] == "item:first" and r["to_key"] == "item:second"
                            and r["kind"] == "related" for r in records["relations.jsonl"]))

    def test_wiki_path_tail_does_not_add_numeric_alias_to_existing_view(self):
        self.write("quest/chapter.json", {"entity": {"id": "chapter", "type": "quest",
                   "name": "EP1 Chapter 6", "sourceName": "Episode/EP1/6"}})
        self.view("quest/chapter.html", "EP1 Chapter 6")
        _, records = self.build()
        self.assertNotIn("6", [a["alias"] for a in records["aliases.jsonl"]])
