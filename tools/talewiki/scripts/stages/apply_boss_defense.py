#!/usr/bin/env python3
"""PixelWatch提供ボス防御データを知識ビューへ取り込む（冪等）。

出典: PixelWatch提供（2026-12-18）。データ本体は
../supplements/boss-defense.json（本番データ生成 supplements.py と共通）。
表示原則: 現行情報のみ。対応が確定できない列は断定せず表のまま提示する。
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
DATA = os.path.join(_DATA_DIR, "supplements", "boss-defense.json")
MARK_START = "<!-- boss-defense:start -->"
MARK_END = "<!-- boss-defense:end -->"
SECTION = "ボス防御データ（ダメージ概算用）"

# (種別, ビュー名) -> 対象行名リスト（None=全行＋対応表＋代入例）
TARGETS = {
    ("system", "ステータス"): None,
    ("system", "計算式まとめ"): None,
    ("content", "アビス"): ["アビスヘル", "アビスコアマスター"],
    ("content", "コアマスターダンジョン"): ["アビスコアマスター"],
    ("content", "エクリプスダンジョン"): ["エクリプス1", "エクリプス2", "アフェティリア(N)", "セリニアコス(H)", "ゴイティア(H)", "キシニク(H)", "セリニアコス(EX)", "ゴイティア(EX)", "キシニク(EX)", "エクリプス討伐戦"],
    # シオカンボスはLv245〜260帯の元のシオカンヘイム要塞ボスではなく、
    # エタの意志育成向け拡張コンテンツ（ボス討伐戦）側のボス
    # （PixelWatch確認 2026-12-21）。元の要塞ビューには載せない。
    ("content", "シオカンヘイムボス討伐戦"): ["シオカンボス"],
    ("monster", "チェリア"): ["エクリプス1"],
    ("monster", "ティロロス"): ["エクリプス2", "最後の決戦2"],
    ("content", "兄弟の鍛冶場"): ["兄弟の鍛冶場"],
    ("content", "アークロン地下要塞"): ["アークロン地下要塞"],
    ("content", "異界の峡谷防衛戦"): ["異界の峡谷 兵士", "異界の峡谷 部隊長"],
    ("content", "最後の決戦"): ["最後の決戦1", "最後の決戦2", "最後の決戦3"],
    ("content", "古代レリックの聖域"): [f"レリックの聖域{i}" for i in range(10, 21)],
    ("content", "ゆがんだ村ボス戦"): ["レイティアN", "設計者N", "レイティアH", "設計者H"],
    # ルビコナ(Dungeon)のボスはクラモール（憧れの楽しみ）。レイティア／設計者は
    # ゆがんだ村ボス戦（追従する喜び／見つめる悲しみ）のボスで、ルビコナ地域・
    # ルビコナテシスコア対象のためルビコナ側にも載せる（PixelWatch指摘 2026-12-18）。
    ("content", "ルビコナ(Dungeon)"): ["クラモール", "レイティアN", "設計者N", "レイティアH", "設計者H"],
    ("monster", "セリニアコス"): ["セリニアコス(H)", "セリニアコス(EX)"],
    ("monster", "ゴイティア"): ["ゴイティア(H)", "ゴイティア(EX)"],
    # 欠損復帰（2026-12-20）で実体化したボスへの貼り付け先。
    # 集約行（エクリプス1/2・最後の決戦1〜3）は備考欄の対応ボスへも載せる
    # （チェリア／ティロロスへの既存貼り付けと同方式）。
    ("monster", "キシニク"): ["キシニク(H)", "キシニク(EX)"],
    ("monster", "クラモール"): ["クラモール"],
    ("monster", "レイティア"): ["レイティアN", "レイティアH"],
    ("monster", "設計者"): ["設計者N", "設計者H"],
    ("monster", "オーディン"): ["オーディン", "オーディン(ランク)"],
    ("monster", "キマイラ"): ["キマイラ"],
    ("monster", "トゥタトゥール"): ["トゥタトゥール"],
    ("monster", "ロカゴス"): ["エクリプス1", "最後の決戦1"],
    ("monster", "エートス"): ["エクリプス1"],
    ("monster", "ライコス"): ["エクリプス2"],
    ("monster", "マティア"): ["エクリプス2"],
    ("monster", "召喚の石像"): ["最後の決戦3"],
    ("content", "アフェティリア"): ["アフェティリア(N)", "キシニク(H)", "キシニク(EX)"],
    ("content", "エクリプスボス討伐戦"): ["エクリプス討伐戦"],
    ("place", "喪失の森"): ["喪失の森"],
    # 先鋒隊部隊長は「異界の峡谷 部隊長」行との対応が未確定のため貼らない。
}


def fmt_row(r):
    return [r["name"], f"{r['statusDefense']:,}", f"{r['fixedDefense']:,}",
            f"{r['fixedReduction']:,}", f"{r['cutRate']*100:.2f}%",
            str(r["elementValue"]), f"{r['hpSolo']:,}",
            f"{r['defense']:,}", f"{r['damageRate']:.3f}", r["note"]]


def table_html(columns, rows):
    head = "".join(f"<th>{html.escape(c)}</th>" for c in columns)
    body = "".join(
        "<tr>" + "".join(f"<td>{html.escape(str(c))}</td>" for c in row) + "</tr>"
        for row in rows)
    return f"<table><tr>{head}</tr>{body}</table>"


def render_section(data, row_names):
    rows = data["rows"] if row_names is None else [
        r for r in data["rows"] if r["name"] in row_names]
    parts = [MARK_START, f"<h2>{SECTION}</h2>", '<div class="card">',
             f"<p>出典：{html.escape(data['source'])}。</p>",
             table_html(data["columns"], [fmt_row(r) for r in rows])]
    if row_names is None:
        parts.append("<h3>列と与ダメージ式の対応</h3>")
        parts.append(table_html(
            ["列", "式での対応", "根拠"],
            [[c["column"], c["formula"], c["basis"]] for c in data["correspondence"]]))
        parts.append("<h3>概算の手順と代入例（討伐戦）</h3>")
        parts.append(
            "<p>攻撃力Aとスキル倍率Dが分かれば、1段あたりの簡易概算は "
            "max(A＋B−C, 0) × D × 属性倍率 × ダメージ率 で出せる"
            "（Bは攻撃力乱数部分、他のダメージカテゴリ倍率は1とした場合）。"
            "エクリプス討伐戦は C＝62,700、ダメージ率0.315、属性差80以上なら属性倍率I＝1.50なので、"
            "係数は1.50×0.315＝0.4725。"
            "A＝100,000、B＝0、D＝1.0（100%・1段）なら "
            "(100,000−62,700)×0.4725＝17,624。"
            "A＝80,000なら8,174、A＝120,000なら27,074。"
            "スキル倍率・段数・クリティカル倍率・各ダメージカテゴリ合計が分かれば、"
            "この値にそれらを掛けて段数分を合計する。"
            "固定減少4,550は適用位置が確定できないため上の概算には含めておらず、"
            "差し引く場合は17,624−4,550＝13,074となる。</p>")
    else:
        parts.append(
            "<p>防御力は与ダメージ式のC（攻撃対象の防御力）、"
            "ダメージ率はボス側カットの乗算倍率（1−カット率）として概算に使える。"
            "全対象の表と代入例はステータス／計算式まとめのビューにある。</p>")
    parts.append("</div>")
    parts.append(MARK_END)
    return "".join(parts)


def find_view(kind, name):
    d = os.path.join(BASE, "views", kind)
    for fn in sorted(os.listdir(d)):
        if fn.endswith(".json"):
            try:
                with open(os.path.join(d, fn), encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                continue
            if data.get("entity", {}).get("name") == name:
                return os.path.join(d, fn[:-5] + "-view.html"), os.path.join(d, fn), data
    return None, None, None


def main():
    with open(DATA, encoding="utf-8") as f:
        data = json.load(f)
    # 関係の検算
    for r in data["rows"]:
        assert r["statusDefense"] + r["fixedDefense"] == r["defense"], r["name"]
        assert abs((1 - r["cutRate"]) - r["damageRate"]) < 1e-9, r["name"]
    # 貼り付け先から外れたビューに残ったセクション・JSONを除去する
    # （付け替え前の置き先への残留防止）
    for kind in ("content", "system", "monster", "npc", "place"):
        d = os.path.join(BASE, "views", kind)
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if not fn.endswith(".json"):
                continue
            json_path = os.path.join(d, fn)
            try:
                with open(json_path, encoding="utf-8") as f:
                    view = json.load(f)
            except Exception:
                continue
            name = view.get("entity", {}).get("name")
            if (kind, name) in TARGETS or "bossDefense" not in view:
                continue
            del view["bossDefense"]
            with open(json_path, "w", encoding="utf-8") as f:
                json.dump(view, f, ensure_ascii=False, indent=1)
            html_path = json_path[:-5] + "-view.html"
            if os.path.exists(html_path):
                with open(html_path, encoding="utf-8") as f:
                    text = f.read()
                text = re.sub(re.escape(MARK_START) + r".*?" + re.escape(MARK_END),
                              "", text, flags=re.S)
                with open(html_path, "w", encoding="utf-8") as f:
                    f.write(text)
            print("REMOVED stale boss-defense from", kind, name)
    done = []
    for (kind, name), row_names in TARGETS.items():
        html_path, json_path, view = find_view(kind, name)
        if not html_path or not os.path.exists(html_path):
            print("NOT FOUND", kind, name)
            continue
        section = render_section(data, row_names)
        with open(html_path, encoding="utf-8") as f:
            text = f.read()
        if MARK_START in text:
            text = re.sub(re.escape(MARK_START) + r".*?" + re.escape(MARK_END),
                          lambda m: section, text, flags=re.S)
        else:
            # 出典・鮮度セクションの直前へ
            anchor = "<h2>出典・鮮度</h2>"
            if anchor in text:
                text = text.replace(anchor, section + anchor, 1)
            else:
                text = text.replace("</div></body></html>", section + "</div></body></html>", 1)
        with open(html_path, "w", encoding="utf-8") as f:
            f.write(text)
        # JSON側にも事実として保持
        rows = data["rows"] if row_names is None else [
            r for r in data["rows"] if r["name"] in row_names]
        view["bossDefense"] = {"source": data["source"], "rows": rows,
                               "correspondence": data["correspondence"]}
        src = {"name": data["source"], "type": "user-provided"}
        sources = view["entity"].setdefault("sources", [])
        if src not in sources:
            sources.append(src)
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(view, f, ensure_ascii=False, indent=1)
        done.append(f"{kind}/{name}")
    print("applied:", done)


if __name__ == "__main__":
    main()
