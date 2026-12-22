#!/usr/bin/env python3
"""キャラ別ビュー（19人）を生成する（冪等）。

依存ステータスはキャラごとに異なる（STAB/HACK/INT/MR/複合）。
各キャラのスキル性能一覧表（2026/1/28アップデート後の数値、Tale Wiki
Skill/<キャラ> ページ）から、スキル倍率・段数・Cri倍・Cri値を抽出し、
依存別の攻撃力式・クリティカル標準値・代入例と合わせて
views/character/ へ JSON + HTML を出す。
表示原則: 現行情報のみ。旧情報・不足情報の注記はビューに出さず、
確定できない事項は JSON の gaps にのみ残す。
"""
import html
import json
import os
import re
from collections import Counter
from html.parser import HTMLParser

_KNOWLEDGE_DIR = (os.environ.get("TALWIKI_KNOWLEDGE_DIR")
                  or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "..", "..", "build", "knowledge"))
_DATA_DIR = (os.environ.get("TALWIKI_DATA_DIR")
             or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "data"))
_ROOT_DIR = (os.environ.get("TALWIKI_ROOT_DIR")
             or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "build"))
BASE = _KNOWLEDGE_DIR
OUT = os.path.join(BASE, "views", "character")
INDEX = os.path.join(_ROOT_DIR, "generated", "index.json")
SHARDS = os.path.join(_ROOT_DIR, "generated", "shards")

# 依存別 ステータス攻撃力式（出典: 計算式まとめ「攻撃力計算式（依存別係数表）」）
DEP_FORMULA = {
    "STAB": "STAB×2.1＋HACK×1.08",
    "HACK": "STAB×1.08＋HACK×2.1",
    "STAB+HACK": "(STAB＋HACK)×1.8",
    "INT+HACK": "(HACK＋INT)×1.8",
    "STAB+INT": "(STAB＋INT)×1.8",
    "INT": "INT×2.4＋MR×0.6",
    "MR": "INT×0.45＋MR×2.55",
    "HACK+MR": "HACK×1.8＋MR×1.5",
    "SEED": "180＋120×スキルレベル（銭投げ）",
}
# 装備能力値の入場条件（出典: 公式2025-04-23 エクリプスボス討伐戦）
ENTRY = ("エクリプスボス討伐戦の入場条件は、装備のSTAB・HACK・INTのうち最も高い値1700以上、"
         "またはMR1900以上。複合キャラクターはSTAB+HACKまたはHACK+INTの合計2900以上。"
         "前提はLv310以上、2次極限・5次覚醒済み、共通スキル7種取得済み、"
         "オーバースキル・アイアンハート・シャープネスビジョン・オーグメント・"
         "改・アイアンハート・改・プロテクトアーマーのスキルレベル最大、"
         "ルーンレベル40以上、エタの意志レベル10以上、エクリプステシスコア合計120以上"
         "（公式2025-04-23アップデートのお知らせ）。")
CRIT_TEXT = ("クリティカル倍率（Cri倍）はスキルごとに決まっており、下表の値がそのまま"
             "与ダメージ式のFに入る。クリティカルダメージ増加（G）は装備・アビリティ等で決まる入力値。"
             "クリティカル確率は下限0%・上限100%で、クリティカル率増加の上限は+100%。"
             "5次覚醒（2次極限済みが前提）でダメージ増加率+100%になる"
             "（公式「五次覚醒を実装！」）。")


class TableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables, self.cur, self.row, self.cell, self.attrs = [], None, None, None, None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.cur = []
        elif tag == "tr" and self.cur is not None:
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell, self.attrs = [], dict(attrs)
        elif tag == "br" and self.cell is not None:
            self.cell.append(" ")

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None:
            txt = re.sub(r"\s+", " ", "".join(self.cell)).strip()
            self.row.append((txt, int(self.attrs.get("rowspan", 1) or 1),
                             int(self.attrs.get("colspan", 1) or 1)))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            if self.row:
                self.cur.append(self.row)
            self.row = None
        elif tag == "table" and self.cur is not None:
            self.tables.append(self.cur)
            self.cur = None

    def handle_data(self, d):
        if self.cell is not None:
            self.cell.append(d)


def expand(rows):
    out, carry = [], {}
    for r in rows:
        line, ci, cells = [], 0, list(r)
        while cells or ci in carry:
            if ci in carry:
                txt, left = carry[ci]
                line.append(txt)
                if left > 1:
                    carry[ci] = (txt, left - 1)
                else:
                    del carry[ci]
                ci += 1
                continue
            if not cells:
                break
            txt, rs, cs = cells.pop(0)
            for _ in range(cs):
                line.append(txt)
                if rs > 1:
                    carry[ci] = (txt, rs - 1)
                ci += 1
        out.append(line)
    return out


def perf_rows(body_html):
    tp = TableParser()
    tp.feed(body_html)
    best = None
    for t in tp.tables:
        ex = expand(t)
        flat = " ".join(" ".join(r) for r in ex[:3])
        if "Cri倍" in flat and "総攻撃力" in flat and "依存" in flat:
            if best is None or len(ex) > len(best):
                best = ex
    return best


CSS = """body{font-family:-apple-system,"Hiragino Kaku Gothic ProN","Noto Sans JP",sans-serif;margin:0;background:#f6f7f9;color:#1c2430;line-height:1.65}
.wrap{max-width:880px;margin:0 auto;padding:24px 16px 64px}
.badge{display:inline-block;padding:1px 8px;border-radius:999px;font-size:12px;background:#e8ecf3;color:#445;margin-right:6px}
.badge.now{background:#dcefe2;color:#175c2e}
h1{font-size:28px;margin:8px 0 4px}h2{font-size:19px;margin:32px 0 10px;border-bottom:2px solid #d5dbe6;padding-bottom:4px}
h3{font-size:15px;margin:18px 0 6px}
.card{background:#fff;border:1px solid #dde3ec;border-radius:12px;padding:16px 18px;margin:12px 0;overflow-wrap:anywhere}
.card table{display:block;overflow-x:auto;-webkit-overflow-scrolling:touch;margin:10px 0;width:100%;border-collapse:collapse;background:#fff}
.card table tbody{display:table;width:100%;border-collapse:collapse}
th,td{border:1px solid #dde3ec;padding:8px 10px;text-align:left;vertical-align:top;font-size:14px;overflow-wrap:anywhere}
th{background:#eef1f6}
.card p{margin:8px 0}
.src{font-size:12px;color:#667}
code{background:#eef1f6;padding:1px 5px;border-radius:4px}"""


def render_html(doc):
    e = doc["entity"]
    parts = [f'<!DOCTYPE html>\n<html lang="ja"><head>\n<meta charset="utf-8">\n'
             f'<meta name="viewport" content="width=device-width, initial-scale=1">\n'
             f'<title>{html.escape(e["name"])}</title>\n<style>\n{CSS}\n</style>\n</head><body>'
             f'<div class="wrap"><div><span class="badge">キャラクター</span>'
             f'<span class="badge now">鮮度：現行</span>'
             f'<span class="badge">実用度：主流層</span></div>'
             f'<h1>{html.escape(e["name"])}</h1><p>{html.escape(e["summary"])}</p>']
    for sec, items in doc["sections"].items():
        parts.append(f"<h2>{html.escape(sec)}</h2>")
        parts.append('<div class="card">')
        last = None
        for item in items:
            sub = item.get("sub", "")
            if sub and sub != last:
                parts.append(f"<h3>{html.escape(sub)}</h3>")
                last = sub
            if "table" in item:
                trs = []
                for ri, row in enumerate(item["table"]):
                    tag = "th" if ri == 0 else "td"
                    trs.append("<tr>" + "".join(
                        f"<{tag}>{html.escape(str(c))}</{tag}>" for c in row) + "</tr>")
                parts.append("<table>" + "".join(trs) + "</table>")
            elif item.get("text"):
                parts.append(f"<p>{html.escape(item['text'])}</p>")
        parts.append("</div>")
    srcs = "／".join(s["name"] for s in e["sources"])
    parts.append(f'<h2>出典・鮮度</h2><div class="card"><p class="src">{html.escape(srcs)}</p></div>')
    parts.append("</div></body></html>")
    return "\n".join(parts)


def slug(name):
    import hashlib
    return "character-" + hashlib.md5(name.encode()).hexdigest()[:10]


def main():
    pages = json.load(open(INDEX))["pages"]
    chars = [p for p in pages if p["category"] == "スキル・育成"
             and p.get("subcategory") == "キャラ別"
             and p["name"].startswith("Skill/") and p["title"] != "極限"]
    assert len(chars) == 19, len(chars)
    os.makedirs(OUT, exist_ok=True)
    summary = {}
    for p in chars:
        shard = json.load(open(os.path.join(SHARDS, f"shard-{p['shard']:03d}.json")))["pages"]
        rows = perf_rows(shard[p["id"]]["bodyHtml"])
        assert rows, p["name"]
        data = [r for r in rows[1:] if len(r) >= 14 and r[0]]
        qa = [r for r in data if r[7] == "10"]
        deps = Counter(r[2].replace(" ", "") for r in qa)
        main_deps = [d for d, _ in deps.most_common() if d != "SEED"]
        dep_text = "、".join(f"{d}（{deps[d]}スキル）" for d in main_deps)
        all_deps = [d for d, _ in Counter(
            r[2].replace(" ", "") for r in data).most_common() if d != "SEED"]
        formula_rows = [["依存", "ステータス攻撃力の式"]] + [
            [d, DEP_FORMULA[d]] for d in all_deps if d in DEP_FORMULA]
        skill_table = [["スキル", "区分", "依存", "物/魔", "属性", "SLv",
                        "攻撃力（倍率×段数）", "Cri倍", "総攻撃力", "Cri値"]] + [
            [r[0], r[1], r[2].replace(" ", ""), r[3], r[4], r[7], r[8], r[9], r[10], r[13]]
            for r in data]
        cri_vals = [r[9] for r in qa]
        doc = {
            "entity": {
                "id": f"character:{slug(p['title'])}",
                "type": "character",
                "name": p["title"],
                "sourceName": p["name"],
                "summary": (f"{p['title']}の主要スキルは{dep_text}に依存する。"
                            f"スキル倍率・段数・Cri倍は性能一覧表（2026/1/28アップデート後の数値）のとおりで、"
                            f"キャラ名と依存ステータスの値が分かればダメージ概算の入口に立てる。"),
                "freshness": "現行",
                "reach": "主流層",
                "sources": [
                    {"name": f"Tale Wiki {p['name']}（スキル性能一覧、2026/1/28アップデート後の数値）",
                     "type": "talewiki", "snapshot": "2026-11-04"},
                    {"name": "Tale Wiki 計算式まとめ（攻撃力計算式・依存別係数表／クリティカル確率）",
                     "type": "talewiki", "snapshot": "2026-11-04"},
                    {"name": "公式 2025-04-23アップデートのお知らせ（エクリプスボス討伐戦の入場条件）",
                     "url": "http://talesweaver.nexon.co.jp/notice/newest.aspx?no=154725"},
                    {"name": "公式 五次覚醒を実装！",
                     "url": "https://talesweaver.nexon.co.jp/notice/notice.aspx?no=150073"},
                ],
            },
            "sections": {
                "依存ステータス": [
                    {"sub": "", "text": f"スキルレベル10の主要スキルの依存は{dep_text}。"
                                        f"依存ごとにステータス攻撃力の式が異なる。"},
                    {"sub": "依存別・ステータス攻撃力の式", "table": formula_rows},
                    {"sub": "討伐戦の前提", "text": ENTRY},
                ],
                "スキル倍率・クリティカル": [
                    {"sub": "", "text": CRIT_TEXT},
                    {"sub": "スキル性能一覧（倍率・段数・Cri倍）", "table": skill_table},
                ],
            },
            "relations": [],
            "gaps": [
                "クリティカルダメージ増加（G）の標準値・上限は元データ・公式に提示がなく、装備依存の入力として扱う",
                "性能一覧表は2026/1/28時点の数値で、以後のバランス調整は個別確認が必要",
            ],
        }
        base = os.path.join(OUT, slug(p["title"]))
        with open(base + ".json", "w") as fh:
            json.dump(doc, fh, ensure_ascii=False, indent=1)
        with open(base + "-view.html", "w") as fh:
            fh.write(render_html(doc))
        summary[p["title"]] = {"deps": dict(deps), "skills": len(data),
                               "qa10": len(qa), "cri": dict(Counter(cri_vals))}
        print(p["title"], dict(deps), "skills", len(data))
    with open(os.path.join(_DATA_DIR, "entities", "character-views-summary.json"), "w") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
