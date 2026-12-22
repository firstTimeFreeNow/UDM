#!/usr/bin/env python3
"""難易度reach/タグ付け直し案/相互リンクの検証。
全ビューHTMLの旧情報注記混入・内部リンク切れ・空セクションと、
補足JSONの妥当性・リンク先実在・難易度JSONとcontent JSONの一致を確認する。"""
import json, re, collections, urllib.parse
from pathlib import Path

import os
_KNOWLEDGE_DIR = Path(os.environ.get("TALWIKI_KNOWLEDGE_DIR")
                      or Path(__file__).resolve().parents[2] / "build" / "knowledge")
VIEWS = _KNOWLEDGE_DIR / "views"
FORBIDDEN = ["旧仕様", "削除されました", "廃止", "現行経路ではない", "元データに記載がない",
             "元データにない", "記載がない", "未提示", "旧値", "旧交換", "撤去済み",
             "変更履歴", "要検証", "未確認", "不足情報", "旧情報", "削除され"]
errors = []
forbidden_hits = collections.Counter()
broken = []
empty_sections = []
html_files = sorted(VIEWS.glob("*/*.html")) + [VIEWS / "index.html"]
link_total = 0
for hf in html_files:
    text = hf.read_text()
    for pat in FORBIDDEN:
        if pat in text:
            forbidden_hits[(hf.parent.name, pat)] += 1
    if re.search(r"<h2>[^<]+</h2>\s*(<h2>|</div>|</body>)", text):
        empty_sections.append(str(hf.relative_to(VIEWS)))
    for href in re.findall(r'href="([^"]+)"', text):
        if href.startswith(("http", "#", "mailto:")):
            continue
        link_total += 1
        target = (hf.parent / urllib.parse.unquote(href.split("#")[0])).resolve()
        if not target.exists():
            broken.append(f"{hf.relative_to(VIEWS)} -> {href}")

supp = {}
for name in ("difficulty-reach.json", "index-tag-realignment.json", "cross-links.json", "manifest.json"):
    try:
        supp[name] = json.loads((VIEWS / name).read_text())
    except Exception as ex:
        errors.append(f"JSON不正 {name}: {ex}")

# 相互リンク先の実在
cl = supp.get("cross-links.json", {})
missing_endpoints = [x for x in cl.get("links", [])
                     if not (VIEWS / x["from"]["file"]).exists() or not (VIEWS / x["to"]["file"]).exists()]
if missing_endpoints:
    errors.append(f"cross-links端点欠落 {len(missing_endpoints)}件: {missing_endpoints[:3]}")
if cl.get("total") != len(cl.get("links", [])):
    errors.append("cross-links total不一致")

# 難易度JSONとcontent JSON/HTMLの一致
diff = supp.get("difficulty-reach.json", {})
for c in diff.get("contents", []):
    doc = json.loads((VIEWS / c["file"].replace("-view.html", ".json")).read_text())
    if doc["entity"].get("difficulties") != c["difficulties"]:
        errors.append(f"難易度不一致 {c['name']}")
    if "難易度別の実用度" not in (VIEWS / c["file"]).read_text():
        errors.append(f"難易度セクション欠落 {c['name']}")

# タグ付け直し案のviewFile実在・件数一致
tag = supp.get("index-tag-realignment.json", {})
if tag.get("total") != len(tag.get("proposals", [])):
    errors.append("tag total不一致")
for p in tag.get("proposals", []):
    if not (VIEWS / p["viewFile"]).exists():
        errors.append(f"tag viewFile欠落 {p['viewFile']}")

print(json.dumps({
    "htmlFiles": len(html_files),
    "htmlByType": dict(collections.Counter(f.parent.name for f in html_files)),
    "forbiddenHits": {f"{k[0]}/{k[1]}": v for k, v in sorted(forbidden_hits.items())},
    "internalLinksChecked": link_total,
    "brokenLinks": broken[:20], "brokenLinkCount": len(broken),
    "emptySections": empty_sections[:20], "emptySectionCount": len(empty_sections),
    "difficultyContents": len(diff.get("contents", [])),
    "layerSplit": [c["name"] for c in diff.get("contents", []) if c["layerSplit"]],
    "tagProposals": tag.get("total"), "tagSummary": tag.get("summary"),
    "crossLinks": cl.get("total"), "crossLinkRegistry": cl.get("registryCounts"),
    "errors": errors[:20], "errorCount": len(errors),
}, ensure_ascii=False, indent=1))
