#!/usr/bin/env python3
"""計算式補完（32式）を知識ビューへ取り込む（冪等）。

対象: system「ステータス」「計算式まとめ」「属性システム」。
各式を「式＋変数定義」の形でセクション「計算式（代入できる形）」へ入れ、
ステータスには代入例（装備MR2000）と概算に必要な入力一覧を付ける。
表示原則: 現行情報のみ。旧情報・不足情報の注記はビューに出さず、
未確定事項は JSON の gaps にのみ残す。
再実行しても同じ結果になる（マーカー区間を置き換える）。
"""
import html
import json
import os
import re

_KNOWLEDGE_DIR = (os.environ.get("TALWIKI_KNOWLEDGE_DIR")
                  or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "..", "..", "build", "knowledge"))
_DATA_DIR = (os.environ.get("TALWIKI_DATA_DIR")
             or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "data"))
BASE = _KNOWLEDGE_DIR
VIEWS = os.path.join(BASE, "views", "system")
FORMULAS = os.path.join(_DATA_DIR, "supplements", "formulas", "formulas.json")
SECTION = "計算式（代入できる形）"
MARK_START = "<!-- formulas:start -->"
MARK_END = "<!-- formulas:end -->"

TARGETS = {
    "ステータス": ["ステータス", "属性システム／ステータス"],
    "計算式まとめ": ["計算式まとめ", "狩り場情報一覧"],
    "属性システム": ["属性システム／ステータス"],
}

EXAMPLE_ITEMS = [
    {"sub": "依存ステータスはキャラごとに異なる",
     "text": "主要スキルの依存はキャラごとに異なり、STAB／HACK／INT／MR／複合（STAB+HACK、INT+HACK、"
             "STAB+INT、HACK+MR）がある。依存ごとにステータス攻撃力の式が違うため、"
             "まずキャラ名から依存とスキル倍率・Cri倍を確認する（キャラ別ビュー参照）。"
             "エクリプスボス討伐戦の入場条件は装備のSTAB・HACK・INTのうち最も高い値1700以上、"
             "またはMR1900以上、複合キャラクターはSTAB+HACKまたはHACK+INTの合計2900以上"
             "（公式2025-04-23アップデートのお知らせ）。"},
    {"sub": "代入例：依存ステータス別（能力値の寄与分）",
     "text": "STAB依存（例：ルシアン剣系）は STAB×2.1＋HACK×1.08 で、STAB1700分は3,570、STAB+100で+210。"
             "HACK依存（例：イェフネン、リーチェ）は STAB×1.08＋HACK×2.1 で、HACK1700分は3,570、HACK+100で+210。"
             "INT依存（例：クロエ、アナイス）は INT×2.4＋MR×0.6 で、INT1700分は4,080、INT+100で+240。"
             "MR依存（例：ティチエル白魔法、イソレット神聖チャント系、ベンヤホーリーハンマー系）は "
             "INT×0.45＋MR×2.55 で、MR2000分は5,100、MR+100で+255。"
             "複合STAB+HACK（例：ルシアン縦斬り系、ミラ）は (STAB+HACK)×1.8 で、合計2900分は5,220。"
             "複合INT+HACK（例：ボリス氷結系、マキシミン風牙刀）は (HACK+INT)×1.8 で、合計2900分は5,220。"
             "これに装備攻撃力（依存別の装備係数で計算）が加わり、"
             "攻撃力A＝floor(ステータス攻撃力＋装備攻撃力)＋25×floor(装備攻撃力×装備補正強化係数÷25) となる。"},
    {"sub": "代入例：スキル倍率・Cri倍まで",
     "text": "ルシアン「極・ヴォーテックス」（STAB依存）は攻撃力504%×11段、Cri倍3.0倍で総攻撃力16,632%。"
             "ティチエル「極・ホーリーボルト」（MR依存）は508%×10段、Cri倍2.5倍で総攻撃力12,700%。"
             "クロエ「極・ファイヤーアロー」（INT依存）は415%×10段、Cri倍2.7倍で総攻撃力11,205%。"
             "イェフネン「極・スレイ」（HACK依存）は700%×12段、Cri倍3倍で総攻撃力25,200%。"
             "総攻撃力は攻撃力Aに対する倍率で、実際の与ダメージは対象の防御力・カット率・"
             "各ダメージカテゴリ合計などでさらに変わる。"},
    {"sub": "ダメージ概算に必要な入力",
     "text": "与ダメージは攻撃力Aだけでなく、対象の防御力C、スキル倍率D、クリティカル倍率F・G、"
             "属性差ボーナスI、カット率J・V1・V2、最終ダメージK・L、攻撃ダメージII（Old）、"
             "物理/魔法ダメージ増加O、被ダメージ減少S、ダメージ増幅T・耐性U・緩和New2、"
             "攻撃ダメージX、スキル段数と追加ダメージで決まる。"
             "キャラ名が分かれば依存・スキル倍率・段数・Cri倍はキャラ別ビューから取れる。"
             "概算には加えて、依存ステータスの値と装備補正、対象ボスの防御力と属性、"
             "各ダメージカテゴリの合計値が必要である。"},
]


def formula_items(formulas):
    items = []
    for f in formulas:
        items.append({"sub": f["name"], "text": f["simplified"]})
        if f.get("variables"):
            # 表示原則: 未確定・要検証の注記はビューに出さない
            clean = lambda t: re.sub(r"（[^）]*(要検証|未確定|未確認)[^）]*）", "", t).strip()
            rows = [["記号", "意味"]] + [[v["symbol"], clean(v["meaning"])] for v in f["variables"]]
            items.append({"sub": f["name"], "table": rows})
    return items


def render_section_html(items):
    parts = [MARK_START, f"<h2>{html.escape(SECTION)}</h2>", '<div class="card">']
    last_sub = None
    for item in items:
        sub = item.get("sub", "")
        if sub and sub != last_sub:
            parts.append(f"<h3>{html.escape(sub)}</h3>")
            last_sub = sub
        if "table" in item:
            trs = []
            for ri, row in enumerate(item["table"]):
                tag = "th" if ri == 0 and len(item["table"]) > 1 else "td"
                trs.append("<tr>" + "".join(f"<{tag}>{html.escape(str(c))}</{tag}>" for c in row) + "</tr>")
            parts.append("<table>" + "".join(trs) + "</table>")
        elif item.get("text"):
            body = html.escape(item["text"]).replace("\n", "<br>")
            parts.append(f"<p>{body}</p>")
    parts += ["</div>", MARK_END]
    return "\n".join(parts)


def main():
    data = json.load(open(FORMULAS))
    by_source = {}
    for f in data["formulas"]:
        by_source.setdefault(f["source_page"], []).append(f)

    done = []
    for fname in sorted(os.listdir(VIEWS)):
        if not fname.endswith(".json"):
            continue
        path = os.path.join(VIEWS, fname)
        doc = json.load(open(path))
        name = doc.get("entity", {}).get("name")
        if name not in TARGETS:
            continue
        formulas = [f for src in TARGETS[name] for f in by_source.get(src, [])]
        items = formula_items(formulas)
        if name == "ステータス":
            items = EXAMPLE_ITEMS + items
        # 未確定事項は gaps へ（ビューには出さない）
        gaps = doc.get("gaps") or []
        for f in formulas:
            for note in f.get("notes", []):
                entry = f"計算式「{f['name']}」: {note}"
                if entry not in gaps:
                    gaps.append(entry)
        doc["gaps"] = gaps
        sections = doc.setdefault("sections", {})
        sections[SECTION] = items
        with open(path, "w") as fh:
            json.dump(doc, fh, ensure_ascii=False, indent=1)

        html_path = path[:-5] + "-view.html"
        text = open(html_path).read()
        section_html = render_section_html(items)
        if MARK_START in text:
            text = re.sub(re.escape(MARK_START) + r".*?" + re.escape(MARK_END),
                          lambda _: section_html, text, flags=re.S)
        else:
            anchor = "<h2>出典・鮮度</h2>"
            assert anchor in text, html_path
            text = text.replace(anchor, section_html + "\n" + anchor, 1)
        with open(html_path, "w") as fh:
            fh.write(text)
        done.append((name, len(formulas), len(items)))
    for name, nf, ni in done:
        print(name, "formulas", nf, "items", ni)
    assert len(done) == len(TARGETS), done


if __name__ == "__main__":
    main()
