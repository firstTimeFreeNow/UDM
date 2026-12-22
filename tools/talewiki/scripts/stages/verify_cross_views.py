#!/usr/bin/env python3
"""横断展開ビューの検証: 件数・JSON妥当性・旧情報注記混入・空セクション・内部リンク整合。"""
import json, re, collections
from pathlib import Path

import os
_KNOWLEDGE_DIR = Path(os.environ.get("TALWIKI_KNOWLEDGE_DIR")
                      or Path(__file__).resolve().parents[2] / "build" / "knowledge")
VIEWS = _KNOWLEDGE_DIR / "views"
FORBIDDEN = ["旧仕様", "削除されました", "廃止", "現行経路ではない", "元データに記載がない",
             "元データにない", "記載がない", "未提示", "旧値", "旧交換", "撤去済み",
             "変更履歴", "要検証", "未確認", "不足情報", "旧情報", "削除され"]
manifest = json.loads((VIEWS / "manifest.json").read_text())
views = manifest["views"]
errors, warnings = [], []
counts = collections.Counter(v["type"] for v in views)
fresh = collections.Counter((v["type"], v["freshness"]) for v in views)
reach = collections.Counter((v["type"], v["reach"]) for v in views)
files = [v["file"] for v in views]
if len(files) != len(set(files)):
    errors.append("ファイル名重複あり")
html_files = sorted(f for t in ("content","system","monster","npc","place") for f in (VIEWS/t).glob("*-view.html"))
json_files = sorted(f for t in ("content","system","monster","npc","place") for f in (VIEWS/t).glob("*.json"))
if len(html_files) != len(views):
    errors.append(f"HTML件数 {len(html_files)} != manifest {len(views)}")
for jf in json_files:
    try:
        json.loads(jf.read_text())
    except Exception as ex:
        errors.append(f"JSON不正 {jf}: {ex}")
link_total = link_bad = 0
section_counts = collections.Counter()
for hf in html_files:
    text = hf.read_text()
    for pat in FORBIDDEN:
        if pat in text:
            errors.append(f"旧情報パターン「{pat}」混入: {hf.relative_to(VIEWS)}")
    heads = re.findall(r"<h2>([^<]+)</h2>", text)
    for h in heads:
        section_counts[(hf.parent.name, h)] += 1
    # 空セクション: h2 の直後が h2 または閉じタグのみ
    if re.search(r"<h2>[^<]+</h2>\s*(<h2>|</div>)", text):
        errors.append(f"空セクション: {hf.relative_to(VIEWS)}")
    if "<h1>" not in text or "出典・鮮度" not in text:
        errors.append(f"h1/出典欠落: {hf.relative_to(VIEWS)}")
    for href in re.findall(r'href="([^"]+)"', text):
        if href.startswith("http"):
            continue
        link_total += 1
        target = (hf.parent / href).resolve()
        if not target.exists():
            link_bad += 1
            errors.append(f"リンク切れ {hf.relative_to(VIEWS)} -> {href}")
archive = json.loads((VIEWS / "archive-shelf.json").read_text())
print(json.dumps({
    "total_views": len(views), "counts": dict(counts),
    "freshness": {f"{k[0]}/{k[1]}": v for k, v in sorted(fresh.items())},
    "reach": {f"{k[0]}/{k[1]}": v for k, v in sorted(reach.items())},
    "html_files": len(html_files), "json_files": len(json_files),
    "internal_links": link_total, "broken_links": link_bad,
    "archive": {k: (len(v) if isinstance(v, list) else v) for k, v in archive.items()},
    "errors": errors[:50], "error_count": len(errors),
}, ensure_ascii=False, indent=1))
