#!/usr/bin/env python3
"""感情隔離室の波及：継承の結晶体・ギャラクシーストーン・セイクリッドコインの
入手経路へ、感情のコアの結晶／欠片との交換を追加する（冪等）。

2026-12-21 PixelWatch決定で開発者ノートの範囲で追加。交換レート等の数値は
日本版未公表のため書かない。韓国版参考値は採用しない。
出典: 公式開発者ノート「感情隔離室について」
http://talesweaver.nexon.co.jp/notice/newest.aspx?no=155152&p=1
"""
import html
import json
from pathlib import Path

import os
_KNOWLEDGE_DIR = Path(os.environ.get("TALWIKI_KNOWLEDGE_DIR")
                      or Path(__file__).resolve().parents[2] / "build" / "knowledge")
VIEWS = _KNOWLEDGE_DIR / "views"
MARK = "感情隔離室経由の交換"
TARGETS = {
    "継承の結晶体(武器、盾)": "感情隔離室で得た5種の「感情のコアの欠片」で作る「感情のコアの結晶」とも交換できる（ゆがんだ村のユキダルマン族の長）。交換で得たアイテムはテイルズID帰属。",
    "継承の結晶体(防具)": "感情隔離室で得た5種の「感情のコアの欠片」で作る「感情のコアの結晶」とも交換できる（ゆがんだ村のユキダルマン族の長）。交換で得たアイテムはテイルズID帰属。",
    "ギャラクシーストーン": "感情隔離室で得た5種の「感情のコアの欠片」で作る「感情のコアの結晶」とも交換できる（ゆがんだ村のユキダルマン族の長）。交換で得たアイテムはテイルズID帰属。",
    "セイクリッドコイン": "感情隔離室の隔離室クリアで得る「感情のコアの欠片」は、ゆがんだ村のユキダルマン族の長でセイクリッドコイン袋と交換できる。",
}


def main():
    changed = 0
    for name, text in TARGETS.items():
        hp = VIEWS / "item" / f"{name}.html"
        jp = VIEWS / "item" / f"{name}.json"
        if not hp.exists():
            continue
        h = hp.read_text(encoding="utf-8")
        if MARK not in h:
            block = (f"<h2>{MARK}</h2><div class=\"card\"><p>{html.escape(text)}</p></div>")
            for anchor in ("<h2>出典", "<p class=\"src\">", "</div></body>"):
                if anchor in h:
                    h = h.replace(anchor, block + anchor, 1)
                    break
            else:
                h = h.replace("</body>", block + "</body>", 1)
            hp.write_text(h, encoding="utf-8")
            changed += 1
        if jp.exists():
            d = json.loads(jp.read_text(encoding="utf-8"))
            acq = d.setdefault("acquisition", [])
            if not any(MARK in (a.get("method") or "") for a in acq):
                acq.append({"method": f"{MARK}：{text}", "freshness": "現行",
                            "source": "公式開発者ノート「感情隔離室について」"})
                jp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"kanjo wave: {changed} html updated")


if __name__ == "__main__":
    main()
