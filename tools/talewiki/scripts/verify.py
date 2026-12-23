#!/usr/bin/env python3
"""生成検証（設計書7章）。9検査のうち生成時に測れるものを実行する。

件数、内部リンク、空セクション、取り込み件数、期限、出典をここで測る。
決定性、snapshot、評価は pipeline.py が生成物に対して測る。
"""
import collections
import html as html_mod
import json
import os
import re
import urllib.parse
from pathlib import Path

TYPES = ["quest", "recipe", "item", "content", "system", "monster", "npc",
         "place", "character", "skill"]
REFERENCE_DATE = os.environ.get("TALWIKI_REFERENCE_DATE", "2026-12-22")


def verify(knowledge_dir, ingestion_counts, data_dir=None, root_dir=None):
    views = Path(knowledge_dir) / "views"
    counts = {}
    broken = []
    empty = []
    link_total = 0
    for t in TYPES:
        files = sorted((views / t).glob("*.html"))
        files = [f for f in files if f.name != "index.html"]
        counts[t] = len(files)
        for hf in files:
            text = hf.read_text(encoding="utf-8", errors="ignore")
            for m in re.finditer(r"<h2>([^<]+)</h2>\s*(<h2>|</div>|</body>)", text):
                empty.append(f"{t}/{hf.name}: {m.group(1)}")
            for href in re.findall(r'href="([^"]+)"', text):
                if href.startswith(("http://", "https://", "#", "mailto:")):
                    continue
                link_total += 1
                target = (hf.parent / urllib.parse.unquote(
                    html_mod.unescape(href).split("#")[0])).resolve()
                if not target.exists():
                    broken.append(f"{t}/{hf.name} -> {href}")

    expired = 0
    facts_without_source = 0
    facts_total = 0
    for p in views.rglob("*.json"):
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        for fact in doc.get("facts") or []:
            facts_total += 1
            if fact.get("expires_at") and fact["expires_at"] < REFERENCE_DATE:
                expired += 1
            if not fact.get("source") or not fact.get("confidence"):
                facts_without_source += 1

    zero_ingestion = [k for k, v in ingestion_counts.items()
                      if k.endswith("_matched") and v == 0]
    result = {
        "counts_by_type": counts,
        "total_views": sum(counts.values()),
        "internal_links_checked": link_total,
        "broken_links": len(broken),
        "broken_link_examples": broken[:10],
        "empty_sections": len(empty),
        "empty_section_examples": empty[:10],
        "ingestion_counts": ingestion_counts,
        "zero_ingestion_categories": zero_ingestion,
        "expired_facts_remaining": expired,
        "facts_total": facts_total,
        "facts_without_source_or_confidence": facts_without_source,
    }
    from calc_registry import TOOL, verify_registry
    try:
        result["calc_registry"] = verify_registry(data_dir or TOOL / "data", knowledge_dir)
    except (ValueError, OSError, KeyError) as exc:
        result["calc_registry"] = {"ok": False, "error": str(exc)}
    from calc_parameters import verify_parameters
    try:
        result["calc_parameters"] = verify_parameters(
            data_dir or TOOL / "data", knowledge_dir,
            root_dir or Path(knowledge_dir).parent)
    except (ValueError, OSError, KeyError, IndexError) as exc:
        result["calc_parameters"] = {"ok": False, "error": str(exc)}
    from calc_rules import verify_rules
    try:
        result["calc_rules"] = verify_rules(data_dir or TOOL / "data", root_dir or Path(knowledge_dir).parent)
    except (ValueError, OSError, KeyError, IndexError, TypeError) as exc:
        result["calc_rules"] = {"ok": False, "error": str(exc)}
    from calc_vectors import verify_vectors
    try:
        result["calc_vectors"] = verify_vectors(data_dir or TOOL / "data", root_dir or Path(knowledge_dir).parent)
    except (ValueError, OSError, KeyError, IndexError, TypeError) as exc:
        result["calc_vectors"] = {"ok": False, "error": str(exc)}
    result["ok"] = (result["calc_registry"]["ok"] and result["calc_parameters"]["ok"]
                    and result["calc_rules"]["ok"]
                    and result["calc_vectors"]["ok"]
                    and not broken and not empty
                    and not zero_ingestion and expired == 0
                    and facts_without_source == 0)
    return result


def verify_calculation_distribution(packed_dir, snapshot_dir, data_dir=None):
    """Post-generation gate: both consumers must receive the identical document."""
    from calc_definitions import FILE, validate_document
    from talewiki_snapshot import load_snapshot
    packed = json.loads((Path(packed_dir) / FILE).read_text(encoding='utf-8'))
    validate_document(packed)
    manifest, records = load_snapshot(snapshot_dir)
    rows = records['calc_definitions.jsonl']
    if len(rows) != 1 or rows[0]['document'] != packed \
            or manifest.get('calculations') != {k: packed[k] for k in ('version', 'sha256')}:
        raise ValueError('packed/snapshot calculation definitions differ or have zero rows')
    if data_dir is not None:
        from calc_registry import read_registry, forbidden_occurrences
        occurrences = forbidden_occurrences(read_registry(data_dir),
            [Path(packed_dir) / FILE, Path(snapshot_dir) / 'calc_definitions.jsonl'])
        if occurrences:
            raise ValueError('forbidden wording in calculation artifacts')
    return {'ok': True, 'packed_files': 1, 'snapshot_rows': 1,
            'version': packed['version'], 'sha256': packed['sha256']}


if __name__ == "__main__":
    import sys
    knowledge = sys.argv[1] if len(sys.argv) > 1 else "build/knowledge"
    print(json.dumps(verify(knowledge, {}), ensure_ascii=False, indent=1))
