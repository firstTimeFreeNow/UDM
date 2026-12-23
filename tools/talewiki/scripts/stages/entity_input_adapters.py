"""Read the existing aggregate JSON formats without changing stored inputs.

Rendered titles/path IDs are used only to preserve the existing public routes.
Knowledge, procedures, materials, facts and provenance come from the JSON.
"""
from __future__ import annotations

import hashlib
import html
from html.parser import HTMLParser
import os
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit


LICENSE_STEMS = ("chogo", "tsuri", "gyokaku", "ryori", "saishu", "af-seizo")


def text(value):
    return re.sub(r"\s+", " ", html.unescape(
        re.sub(r"<[^>]+>", " ", str(value)))).strip()


def view_routes(views):
    """Same title, ID and collision order as the deployed packed converter."""
    from convert_packed import SlugRegistry
    views = Path(views)
    pages = []
    for kind in ("character", "content", "system", "item", "recipe", "quest",
                 "monster", "npc", "place", "skill"):
        for path in sorted((views / kind).glob("*.html")):
            if path.name != "index.html":
                pages.append((kind, path, path.relative_to(views).as_posix()))
    for stem in LICENSE_STEMS:
        path = views.parent / f"{stem}-skill-view.html"
        if path.is_file():
            pages.append(("skill", path, "../" + path.name))
    rows = []
    for kind, path, rel in pages:
        title = re.search(r"<title>(.*?)</title>", path.read_text(encoding="utf-8"), re.S)
        title = text(title.group(1)) if title else path.name
        legacy_id = "kv" + hashlib.sha1(rel.encode()).hexdigest()[:16]
        rows.append((legacy_id, kind, title, path))
    registry = SlugRegistry()
    return {path.resolve(): {"name": title, "legacy_id": legacy_id,
                             "slug": registry.claim(kind, title, legacy_id)}
            for legacy_id, kind, title, path in sorted(rows)}


def material_block(items):
    rows = [["アイテム", "数量", "補足"]]
    refs = []
    for item in items or []:
        if isinstance(item, str):
            rows.append([item, "", ""])
            continue
        if not isinstance(item, dict) or not item.get("name"):
            continue
        rows.append([item["name"], str(item.get("quantity") or ""),
                     str(item.get("note") or item.get("role") or "")])
        refs.append({"type": "item", "name": item["name"]})
    return {"table": rows, "entityIds": refs} if len(rows) > 1 else None


def aggregate_document(item, kind):
    """Adapt only the explicit recipes[] / quests[] collections, not indices."""
    entity = {key: item[key] for key in
              ("id", "name", "summary", "aliases", "freshness", "reach", "region")
              if key in item}
    entity.update(type=kind, freshness=item.get("freshness") or "時期不明",
                  reach=item.get("reach") or "汎用")
    if item.get("sourceUrl") or item.get("sourcePage"):
        entity["sources"] = [{"url": item.get("sourceUrl"),
                              "name": item.get("sourcePage"), "type": "talewiki"}]
    if not entity.get("summary"):
        details = ([item.get("method"), item.get("effect"), item.get("condition")]
                   if kind == "recipe" else
                   [item.get("condition"), item.get("rewardText"),
                    (item.get("steps") or [item.get("stepsText")])[0]])
        entity["summary"] = "。".join([item["name"], *[
            text(value) for value in details if value]])[:200]
    sections = {"概要": [{"text": item["name"]}]}

    def paragraphs(heading, values):
        blocks = [{"text": text(value)} for value in values
                  if value not in (None, "", [], {})]
        if blocks:
            sections[heading] = blocks

    relations = []
    if kind == "recipe":
        paragraphs("出力", [item.get("questName"), item.get("effect"),
                            item.get("equipmentBonus"), item.get("recipePlace")])
        if item.get("outputs"):
            block = material_block(item["outputs"])
            if block:
                sections.setdefault("出力", []).append(block)
        materials = []
        for alternative in item.get("alternatives") or [item]:
            if alternative.get("before"):
                materials.append({"text": "進化元：" + alternative["before"]})
            block = material_block(alternative.get("materials"))
            if block:
                materials.append(block)
            if alternative.get("materialSource"):
                materials.append({"text": alternative["materialSource"]})
            for material in alternative.get("materials") or []:
                if isinstance(material, dict) and material.get("name"):
                    relations.append({"to": {"type": "item", "name": material["name"]},
                                      "kind": "requires", "quantity": material.get("quantity"),
                                      "conditions": {"before": alternative["before"]}
                                      if alternative.get("before") else {}})
        if materials:
            sections["材料"] = materials
        paragraphs("製作方法・条件", [item.get("method"), item.get("condition"),
                    f"必要スキルLv{item['skillLevel']}" if item.get("skillLevel") is not None else None,
                    f"費用：{item['costSeed']}SEED" if item.get("costSeed") is not None else None,
                    f"消費P.P：{item['costPP']}" if item.get("costPP") is not None else None,
                    item.get("recipeSource"), item.get("exchangeNpc"), item.get("note")])
    else:
        paragraphs("条件", [item.get("annotation"), item.get("condition")])
        steps = item.get("steps") or ([item["stepsText"]] if item.get("stepsText") else [])
        if steps:
            sections["手順"] = [{"list": steps}]
        block = material_block(item.get("requiredItems"))
        if block:
            sections["必要アイテム"] = [block]
        paragraphs("報酬", [item.get("rewardText")])
        paragraphs("補足", [item.get("supplement"), item.get("note"),
                             *(item.get("extraText") or [])])
        for predecessor in item.get("prerequisiteQuestIds") or []:
            relations.append({"to": predecessor, "kind": "requires"})
        for successor in item.get("successorQuestIds") or []:
            relations.append({"to": successor, "kind": "leads_to"})
    # Retain every source field for facts; the snapshot converter handles
    # bookkeeping/gaps according to its existing policies.
    return {**item, "entity": entity, "sections": sections,
            "relations": relations + (item.get("relations") or [])}


def license_document(data):
    """Keep skill learning procedures and tables instead of summary-only views."""
    sections = {"概要": [{"text": data["entity"].get("summary")
                            or data["entity"]["name"]}]}
    uses = [text(use.get("html") or use.get("text") or "")
            for use in data.get("currentUses") or []]
    if any(uses):
        sections["何に使うか（現行の用途）"] = [{"list": [v for v in uses if v]}]
    for step in data.get("roadmap") or []:
        heading = "取得からMAXまでのロードマップ / " + str(step.get("step") or step.get("quest") or "手順")
        blocks = []
        for key in ("quest", "npc", "conditions"):
            if step.get(key):
                blocks.append({"text": text(step[key])})
        for key in ("procedure", "requiredItems", "rewards"):
            if step.get(key):
                blocks.append({"list": [text(value) for value in step[key]]})
        table = step.get("table")
        if table:
            blocks.append({"table": [table.get("head", []), *table.get("rows", [])]})
        if step.get("note"):
            blocks.append({"text": text(step["note"])})
        if blocks:
            sections[heading] = blocks
    total = data.get("totalMaterialsToMax") or {}
    blocks = [{"list": total[key]} for key in ("items", "prerequisites") if total.get(key)]
    if total.get("note"):
        blocks.append({"text": total["note"]})
    if blocks:
        sections["MAXまでの合計"] = blocks
    if data.get("mechanics"):
        sections["仕組み"] = [{"list": [text(value) for value in data["mechanics"]]}]
    level = data.get("byLevel") or {}
    if level.get("rows"):
        sections[level.get("title") or "レベル別"] = [
            {"table": [level.get("head", []), *level["rows"]]},
            *([{"text": level["note"]}] if level.get("note") else [])]
    if data.get("related"):
        sections["関連"] = [{"text": f"{key}：{value}"}
                            for key, value in data["related"].items()]
    entity = {**data["entity"], "subcategory": "ライセンススキル"}
    return {**data, "entity": entity, "sections": sections}


def supplemental_sections(doc):
    """Side fields were visible in patched HTML; retain them in JSON views."""
    reference = os.environ.get("TALWIKI_REFERENCE_DATE", "2026-12-22")
    sections = []
    for field, heading in (("contextNotes", "実際のゲームでは"),
                           ("causalEvents", "現在の仕様につながる変更"),
                           ("researchNotes", "調査記録")):
        for note in doc.field(field) or []:
            if not isinstance(note, dict) or note.get("expires", "9999") < reference:
                continue
            value = note.get("body") or note.get("statement") or note.get("text")
            if not value:
                continue
            title = note.get("title")
            blocks = [{**note, "text": value}]
            # Keep the source's qualification/date, without exposing field names.
            evidence = [str(note[key]) for key in ("basis", "observed", "date") if note.get(key)]
            if evidence:
                blocks.append({"text": "根拠・観測：" + "／".join(evidence)})
            sections.append((heading + (" / " + title if title else ""), blocks))
    yardstick = doc.field("priceYardstick")
    if isinstance(yardstick, dict) and yardstick.get("expires", "9999") >= reference:
        blocks = [{"text": yardstick[key]} for key in
                  ("npYen", "npSeed", "weeklySeedCap", "judgment") if yardstick.get(key)]
        if blocks:
            sections.append(("相場の物差し", blocks))
    difficulties = doc.field("difficulties")
    if difficulties:
        rows = [["難易度", "対象層", "エタ条件", "根拠"]]
        rows += [[str(item.get(key) if item.get(key) is not None else "")
                  for key in ("name", "reach", "etaRequirement", "basis")]
                 for item in difficulties if isinstance(item, dict)]
        if len(rows) > 1:
            sections.append(("難易度別の対象層", [{"table": rows}]))
    defense = doc.field("bossDefense")
    if isinstance(defense, dict) and defense.get("rows"):
        fields = (("name", "対象"), ("statusDefense", "ステータス防御"),
                  ("fixedDefense", "固定防御"), ("fixedReduction", "固定減少"),
                  ("cutRate", "カット率"), ("elementValue", "属性値"),
                  ("hpSolo", "HP(ソロ)"), ("defense", "防御力"),
                  ("damageRate", "ダメージ率"), ("note", "備考"))
        rows = [[label for _, label in fields]]
        rows += [[str(row.get(key) if row.get(key) is not None else "")
                  for key, _ in fields] for row in defense["rows"]]
        blocks = [{"table": rows}]
        if defense.get("source"):
            blocks.append({"text": "出典：" + str(defense["source"])})
        for item in defense.get("correspondence") or []:
            blocks.append({"text": "／".join(str(item[key]) for key in
                           ("column", "formula", "basis") if item.get(key))})
        sections.append(("ボス防御データ（ダメージ概算用）", blocks))
    return sections


def view_link_paths(path):
    """Preserve existing view-to-view edges while moving away from packed."""
    class Links(HTMLParser):
        def __init__(self):
            super().__init__()
            self.targets = set()

        def handle_starttag(self, tag, attrs):
            if tag != "a":
                return
            href = dict(attrs).get("href") or ""
            url = urlsplit(href)
            if not href or url.scheme or url.netloc or href.startswith(("#", "/")):
                return
            if url.path:
                self.targets.add((path.parent / unquote(url.path)).resolve())

    parser = Links()
    parser.feed(path.read_text(encoding="utf-8"))
    return sorted(parser.targets)
