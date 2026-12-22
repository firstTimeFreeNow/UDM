#!/usr/bin/env python3
"""ELSO額4項目・感情隔離室日本版条件・バフ重複可否の最終再確認反映（冪等）。

正データ: elso-kanjo-buff-final-data.json
記録: elso-kanjo-buff-final-2026-12-22.md
既存作法（apply_pixelwatch_answers.py）に沿い、数値・可否を推測で埋めず
gaps（内部記録）の未確認・実測待ち明示を最終確認日時で更新する。
build_single_file_viewer.py は編集・実行しない。プッシュしない。
"""
import collections
import json
from pathlib import Path

import apply_accuracy_audit as acc

import os
_KNOWLEDGE_DIR = Path(os.environ.get("TALWIKI_KNOWLEDGE_DIR")
                      or Path(__file__).resolve().parents[2] / "build" / "knowledge")
_DATA_DIR = Path(os.environ.get("TALWIKI_DATA_DIR")
                 or Path(__file__).resolve().parents[2] / "data")
HERE = _KNOWLEDGE_DIR
VIEWS = HERE / "views"
DATA = json.loads((_DATA_DIR / "context" / "elso-kanjo-buff-final-data.json").read_text(encoding="utf-8"))


def main():
    ents = acc.load()
    by = {}
    for item in ents:
        e = item[2]["entity"]
        by.setdefault((e.get("type"), e["name"]), []).append(item)
    changed = 0
    stats = collections.Counter()

    for entry in DATA["entries"]:
        hits = by.get((entry["type"], entry["name"])) or []
        if not hits:
            stats["missing"] += 1
            continue
        item = hits[0]
        before = json.dumps(item[2], ensure_ascii=False, sort_keys=True)
        d = item[2]
        d["gaps"] = [g for g in (d.get("gaps") or [])
                     if not any(n in g for n in entry["removeContains"])]
        acc.add_gap(d, entry["gap"])
        if json.dumps(d, ensure_ascii=False, sort_keys=True) != before:
            item[0].write_text(json.dumps(d, ensure_ascii=False, indent=1),
                               encoding="utf-8")
            changed += 1
        stats["entries"] += 1

    # quest実体は views/quest/quests.json 側（apply_pixelwatch_answers.py と同じ）
    qpath = VIEWS / "quest" / "quests.json"
    qdata = json.loads(qpath.read_text(encoding="utf-8"))
    qbefore = json.dumps(qdata, ensure_ascii=False, sort_keys=True)
    by_name = {e["value"]: e for e in DATA["questEntries"] if e["match"] == "name"}
    by_prefix = [e for e in DATA["questEntries"] if e["match"] == "namePrefix"]
    by_region = [e for e in DATA["questEntries"] if e["match"] == "regionExcludeAF"]
    for q in qdata.get("quests") or []:
        entry = by_name.get(q.get("name"))
        if entry is None:
            entry = next((e for e in by_prefix
                          if q.get("name", "").startswith(e["value"])), None)
        if entry is None:
            entry = next((e for e in by_region
                          if q.get("region") == e["value"]
                          and "AF" not in q.get("name", "")), None)
        if entry:
            q["gaps"] = [g for g in (q.get("gaps") or []) if "ELSO" not in g]
            q["gaps"].append(entry["gap"])
            stats["quest-entries"] += 1
    if json.dumps(qdata, ensure_ascii=False, sort_keys=True) != qbefore:
        qpath.write_text(json.dumps(qdata, ensure_ascii=False, indent=1),
                         encoding="utf-8")
        changed += 1

    print(json.dumps({"changed": changed, "stats": dict(stats),
                      "checkedAt": DATA["checkedAt"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
