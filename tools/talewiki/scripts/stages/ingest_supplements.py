#!/usr/bin/env python3
"""ボス攻略補完と実情観測を実体ドキュメントへ直接取り込む（段階3）。

旧生成経由の間接継承を置き換える。取り込み先の実体JSONへ、出典・確度・
観測日・期限を持つ事実（facts）を加える。本文へ既に描画されているもの
（「ボス攻略補完」「現行の実情」セクション）は二重描画しない。期限切れの
観測は取り込まず、件数を返す。冪等: 同じ事実は重複して加えない。
"""
import json
import os
import re
from pathlib import Path

KNOWLEDGE = Path(os.environ.get("TALWIKI_KNOWLEDGE_DIR")
                 or Path(__file__).resolve().parents[2] / "build" / "knowledge")
DATA = Path(os.environ.get("TALWIKI_DATA_DIR")
            or Path(__file__).resolve().parents[2] / "data")
REFERENCE_DATE = os.environ.get("TALWIKI_REFERENCE_DATE", "2026-12-22")


def load_entities():
    by_name = {}
    for p in sorted((KNOWLEDGE / "views").rglob("*.json")):
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        ent = doc.get("entity") or {}
        if ent.get("name"):
            by_name.setdefault(ent["name"], []).append((p, doc))
    return by_name


def add_fact(doc, fact):
    facts = doc.setdefault("facts", [])
    key = (fact.get("predicate"), fact.get("value_text"))
    if any((f.get("predicate"), f.get("value_text")) == key for f in facts):
        return False
    facts.append(fact)
    return True


def main():
    by_name = load_entities()
    counts = {"boss_supplements": 0, "boss_matched": 0,
              "reality_observations": 0, "reality_matched": 0,
              "reality_expired_excluded": 0, "facts_added": 0}
    dirty = {}

    boss_dir = DATA / "supplements" / "boss"
    for p in sorted(boss_dir.glob("*.json")):
        data = json.loads(p.read_text(encoding="utf-8"))
        counts["boss_supplements"] += 1
        name = data.get("boss") or data.get("name") or data.get("entity")
        targets = by_name.get(name) or []
        if not targets:
            # ファイル内の対象名表記ゆれは推測で寄せない
            continue
        counts["boss_matched"] += 1
        for path, doc in targets:
            fact = {
                "predicate": "boss_supplement",
                "value_text": json.dumps(data, ensure_ascii=False)[:2000],
                "source": "supplements/boss/" + p.name,
                "confidence": data.get("confidence") or "medium",
            }
            if add_fact(doc, fact):
                counts["facts_added"] += 1
                dirty[path] = doc

    obs_path = DATA / "supplements" / "reality" / "observations.json"
    obs = json.loads(obs_path.read_text(encoding="utf-8"))
    for o in obs.get("observations", []):
        counts["reality_observations"] += 1
        expires = o.get("expires_date") or o.get("expires")
        if expires and expires < REFERENCE_DATE:
            counts["reality_expired_excluded"] += 1
            continue
        targets = by_name.get(o.get("entity")) or []
        if not targets:
            continue
        counts["reality_matched"] += 1
        for path, doc in targets:
            fact = {
                "predicate": "reality_observation",
                "value_text": o.get("summary") or "",
                "source": o.get("source_url") or o.get("source_type") or "",
                "confidence": o.get("confidence") or "medium",
                "observed_at": o.get("observed_date"),
                "expires_at": expires,
                "kind": o.get("kind"),
            }
            if add_fact(doc, fact):
                counts["facts_added"] += 1
                dirty[path] = doc

    for path, doc in dirty.items():
        path.write_text(json.dumps(doc, ensure_ascii=False, indent=1),
                        encoding="utf-8")
    print(json.dumps(counts, ensure_ascii=False))
    return counts


if __name__ == "__main__":
    main()
