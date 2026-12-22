#!/usr/bin/env python3
"""知識ビュー全HTMLの検証（2026-12-18追加）。

- 内部リンク切れ / 空セクション / 旧情報注記パターン混入
  （現行仕様としての「床置きすると削除される」等の削除表現は除外）
- 全JSONの妥当性 / slug・ファイル名の一意性 / cross-links端点の実在
- 関連ビュー（種別間）セクションの種別別ファイル数・リンク数
- views/index.html の件数表記と実ファイル数の一致
"""
import collections
import html
import json
import re
import urllib.parse
from pathlib import Path

import os
_KNOWLEDGE_DIR = Path(os.environ.get("TALWIKI_KNOWLEDGE_DIR")
                      or Path(__file__).resolve().parents[2] / "build" / "knowledge")
VIEWS = _KNOWLEDGE_DIR / "views"
TYPES = ["quest", "recipe", "item", "content", "system", "monster", "npc", "place",
         "character", "skill"]

# 旧情報・不足情報の注記パターン。単独の「削除」は現行仕様の説明
# （床置きすると削除される等）があり得るため対象にしない。
FORBIDDEN = ["旧仕様", "削除されました", "廃止", "現行経路ではない",
             "不足情報", "未確認", "旧情報", "撤去済み", "現在作成不可能",
             "元データに記載がない", "記載がない", "要検証", "旧交換",
             "名誉あるアークロン勲章"]


def main():
    html_files = []
    for t in TYPES:
        html_files += sorted((VIEWS / t).glob("*.html"))
    html_files.append(VIEWS / "index.html")

    broken, empty, forbidden = [], [], collections.Counter()
    title_suffix = []
    link_total = 0
    cross_files = collections.Counter()
    cross_links = collections.Counter()
    for hf in html_files:
        text = hf.read_text(encoding="utf-8")
        rel = str(hf.relative_to(VIEWS))
        for pat in FORBIDDEN:
            if pat in text:
                forbidden[(hf.parent.name, pat)] += text.count(pat)
        title_m = re.search(r"<title>([^<]*)</title>", text)
        if rel != "index.html" and title_m and ("知識ビュー" in title_m.group(1) or "｜" in title_m.group(1)):
            title_suffix.append(f"{rel}: {title_m.group(1)}")
        for m in re.finditer(r"<h2>([^<]+)</h2>\s*(<h2>|</div>|</body>)", text):
            empty.append(f"{rel}: {m.group(1)}")
        for href in re.findall(r'href="([^"]+)"', text):
            if href.startswith(("http://", "https://", "#", "mailto:")):
                continue
            link_total += 1
            target = (hf.parent / urllib.parse.unquote(html.unescape(href).split("#")[0])).resolve()
            if not target.exists():
                broken.append(f"{rel} -> {href}")
        m = re.search(r"<!-- cross-links:start -->(.*?)<!-- cross-links:end -->",
                      text, re.S)
        if m:
            cross_files[hf.parent.name] += 1
            cross_links[hf.parent.name] += m.group(1).count("<li>")

    json_files = sorted(VIEWS.rglob("*.json"))
    json_bad = []
    for jf in json_files:
        try:
            json.loads(jf.read_text(encoding="utf-8"))
        except Exception as ex:
            json_bad.append(f"{jf.relative_to(VIEWS)}: {ex}")

    # slug一意性: quest/recipeはJSONのslug、他種別はファイル名
    slug_report = {}
    for t, fname, key in (("quest", "quest/quests.json", "quests"),
                          ("recipe", "recipe/recipes.json", "recipes")):
        data = json.loads((VIEWS / fname).read_text(encoding="utf-8"))
        slugs = [x["slug"] for x in data[key]]
        slug_report[t] = {"count": len(slugs), "unique": len(set(slugs))}
    for t in TYPES:
        names = [p.name for p in (VIEWS / t).glob("*.html")]
        slug_report[t + "Files"] = {"count": len(names),
                                    "unique": len(set(names))}

    cl = json.loads((VIEWS / "cross-links.json").read_text(encoding="utf-8"))
    missing_endpoints = [x for x in cl["links"]
                         if not (VIEWS / x["from"]["file"]).exists()
                         or not (VIEWS / x["to"]["file"]).exists()]

    # index.html の件数表記 vs 実数（ビュー数 = HTML数 - 種別一覧1件。
    # skillは views/skill の共通スキル分に、knowledge直下の
    # ライセンススキル6件を加える）
    actual = {}
    for t in TYPES:
        n = len(list((VIEWS / t).glob("*.html"))) if (VIEWS / t).exists() else 0
        actual[t] = n - 1 if (VIEWS / t / "index.html").exists() else n
    actual["skill"] += len(list(VIEWS.parent.glob("*-skill-view.html")))
    index_text = (VIEWS / "index.html").read_text(encoding="utf-8")
    stated_total = re.search(r"全([\d,]+)件", index_text)
    stated_cross = re.search(r"種別間相互リンク</a>：(\d+)件", index_text)
    # 一覧の再発防止チェック: build_single_file_viewer.py 生成の単体ファイル
    # 形式であること。iframe/srcdoc・相対リンクのみ・1MB超は
    # sandboxプレビューで空表示/遷移不可になるため不合格とする。
    index_bytes = len(index_text.encode("utf-8"))
    index_viewer_ok = (
        "DATA_B85" in index_text
        and "<iframe" not in index_text
        and index_bytes < 1_000_000)

    print(json.dumps({
        "htmlFiles": len(html_files),
        "htmlByType": dict(collections.Counter(f.parent.name for f in html_files)),
        "viewCountsActual": actual,
        "viewTotalActual": sum(actual.values()),
        "indexBytes": index_bytes,
        "indexViewerOk": index_viewer_ok,
        "indexStatedTotal": stated_total.group(1) if stated_total else None,
        "indexStatedCrossLinks": int(stated_cross.group(1)) if stated_cross else None,
        "crossLinksJsonTotal": cl["total"],
        "crossSectionFilesByType": dict(cross_files),
        "crossSectionLinksByType": dict(cross_links),
        "internalLinksChecked": link_total,
        "brokenLinkCount": len(broken), "brokenLinks": broken[:20],
        "emptySectionCount": len(empty), "emptySections": empty[:20],
        "forbiddenHits": {f"{k[0]}/{k[1]}": v for k, v in sorted(forbidden.items())},
        "titleSuffixCount": len(title_suffix), "titleSuffix": title_suffix[:20],
        "jsonFiles": len(json_files), "jsonBad": json_bad,
        "slugUniqueness": slug_report,
        "crossLinkMissingEndpoints": len(missing_endpoints),
    }, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
