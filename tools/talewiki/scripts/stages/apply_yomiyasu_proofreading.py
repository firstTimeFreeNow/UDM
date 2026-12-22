#!/usr/bin/env python3
"""yomiyasu 3.6.0 による知識ビュー校正の最終適用パス。冪等。

読み手はテイルズウィーバーのユーザー。2026-12-22 に全知識ビューの
表示テキスト（HTML）と対応 JSON 文字列を抽出して lint し、候補を
文脈ごとに判定したうえで、生成のたびに再現する定型文・構造由来の
読みにくさだけをここへ固定する。

守るもの:
- 正式名、数値、条件、否定、言い切りの強さ、入手経路、出典は変えない。
- 固有名詞に含まれる「深淵」「真理」「羅針盤」等は比喩ではないため残す。
- lint 候補を機械的に全置換しない。ここにある変換は、候補の文脈を
  確認した定型・生成構造に限る。

build_single_file_viewer.py から polish_views.py の直前に呼ぶ。
polish は HTML の構造整形だけを行い、本文の意味は変えない。
"""
import collections
import html as html_mod
import json
import re
from pathlib import Path

import os
_KNOWLEDGE_DIR = Path(os.environ.get("TALWIKI_KNOWLEDGE_DIR")
                      or Path(__file__).resolve().parents[2] / "build" / "knowledge")
BASE = _KNOWLEDGE_DIR
VIEWS = BASE / "views"

PROOFREAD = {
    "at": "2026-12-22",
    "reader": "テイルズウィーバーのユーザー",
    "basis": (
        "yomiyasu 3.6.0で全知識ビューの表示テキストと対応JSON文字列を"
        "抽出してlintし、候補を文脈ごとに判定。定型文と生成構造由来の"
        "読みにくさはapply_yomiyasu_proofreading.pyへ固定し、正式名・"
        "数値・条件・否定・言い切りの強さは変えていない"
    ),
    "status": "reviewed",
}

STATS = collections.Counter()

# 文脈を確認した定型文の言い換え（完全一致の部分文字列）。
EXACT = [
    # 主述がねじれた定型
    ("入手元は合成回数は", "合成回数は"),
    ("入手元は「デモニック装備強化の石」でのみ強化可能です。",
     "「デモニック装備強化の石」でのみ強化できます。"),
    ("入手元はゲーム開始時のキャラとタイプによって、各はじめてシリーズ武器を所持です。取得場所は初期装備です。",
     "入手元は初期装備です。ゲーム開始時のキャラクターとタイプによって、所持する「はじめて」シリーズ武器が決まります。"),
    ("入手元はゲーム開始時のキャラとタイプによって、各はじめてシリーズ武器を所持です。",
     "入手元は初期装備です。ゲーム開始時のキャラクターとタイプによって、所持する「はじめて」シリーズ武器が決まります。"),
    # メタな言い回し・内部用語
    ("ドロップや性能は本文にあります。", ""),
    ("性能・入手方法の詳細は各個別実体の知識ビューにあります。",
     "性能・入手方法は各アイテムのページにあります。"),
    ("部位ごとの性能・材料の詳細は各個別実体にあります。",
     "部位ごとの性能・材料は各アイテムのページにあります。"),
    ("個別実体の入手方法として多いものは、", "入手方法として多いものは、"),
    ("実際のゲームでは、", ""),
    # 出典の区別は残し、否定の対比だけをほどく
    ("以下はTaleWiki原データではなく、外部情報源の観測（主観的観測・価格観測・外部事実）です。",
     "以下は外部情報源の観測（主観的観測・価格観測・外部事実）で、TaleWiki原データとは別に示しています。"),
    ("以下はTaleWiki原データではなく、外部情報源から要約・再構成した補完情報です。",
     "以下は外部情報源から要約・再構成した補完情報で、TaleWiki原データとは別に示しています。"),
    # 比喩の中身を書く（イェフネン量産金策の因果説明）
    ("土台にあったのは、Lv310到達自体がチュートリアル扱いであることです。",
     "Lv310到達自体がチュートリアル扱いでした。"),
    ("育成の重さで前提が崩れることはありませんでした。",
     "育成の重さが量産を止めることはありませんでした。"),
    ("Lv310までがチュートリアル扱いで量産の前提が崩れず、",
     "Lv310までがチュートリアル扱いで量産を続けられ、"),
    ("キャラ量産によるSEED稼ぎの前提が崩れる変更。",
     "キャラ量産によるSEED稼ぎが成り立たなくなる変更。"),
    ("エタ進行の時間ゲート（ジェマ類）と合わせて、主流層のエタ20〜40止まりの構造を形作る。",
     "エタ進行の時間ゲート（ジェマ類）と合わせて、主流層がエタ20〜40で止まる要因になっています。"),
    ("ELSOは取引不可で週間上限のある時間ゲート通貨です。",
     "ELSOは取引できず、週間上限があります。"),
    ("エタ素材の時間ゲート", "エタ素材の週制限"),
    ("週制限の時間ゲート", "週制限"),
    # 短い主題の直後の読点（キャラクタービュー共通の定型）
    ("エクリプスボス討伐戦の入場条件は、", "エクリプスボス討伐戦の入場条件は"),
    ("攻撃スキルの数値表は、", "攻撃スキルの数値表は"),
    # 体言止め・不自然な述語
    ("効果は回復効果なしです。", "回復効果はありません。"),
    ("で使用です。", "で使用します。"),
    ("を使用して作成（取得場所：アップグレード）です。", "を使用して作成します。"),
]

STAT = r"(?:Stab|Hack|Int|MR|Mr|Def|Dex|Agi)"


def _bump(key, before, after):
    if before != after:
        STATS[key] += 1
    return after


def remove_empty_labels(text):
    """値の無いラベル（MR:、MR券:、末尾の備考：等）を表示から外す。

    値が続くラベル（一般／ハード： 270,000 等）は触らない。
    """
    before = text
    # MR 系の空ラベル（、や / で区切られた要素）
    text = re.sub(r"(?:^|[、/]\s*)(?:MR|MR券|MR強化)[:：](?=\s*(?:[、/]|$))",
                  "", text)
    if "費用/備考" in text or "費用／備考" in text:
        text = re.sub(r"\s*(?:MR|MR券|MR強化)[:：](?=\s*(?:[、/]|$))",
                      "", text)
    if text != before:
        # 空ラベルを外したときだけ、残った区切り記号を整える。
        # 見出し末尾の「 /」など、元の表記は触らない（冪等性のため）。
        text = re.sub(r"^[、/]\s*", "", text)
        text = re.sub(r"\s*[、/]\s*$", "", text)
    # 空ラベルだけが残った費用・備考欄
    if re.fullmatch(r".{0,40}(?:費用/備考|費用／備考)[:：]\s*", text):
        text = ""
    # 末尾の空の備考・注記
    text = re.sub(r"[、/]\s*(?:備考|注記)[:：]\s*$", "", text)
    if text in ("備考：", "備考:", "注記：", "注記:"):
        text = ""
    # スタンドアロンの効果無し
    if text == "効果無し":
        text = "効果はありません"
    elif text == "効果：効果無し":
        text = "効果：ありません"
    return _bump("empty-label", before, text)


def proofread_text(text):
    if not isinstance(text, str) or not text:
        return text
    before = text
    for old, new in EXACT:
        if old in text:
            text = text.replace(old, new)
    # 出典行の内部用語（知識ビュー（日付）。）を外す。出典自体は残る。
    text = re.sub(r"知識ビュー（\d{4}-\d{2}-\d{2}）。", "", text)
    # 要約冒頭の体言止め（Xは武器。→ Xは武器です。）
    text = re.sub(r"^(.{1,80}?は)(武器|防具|アクセサリー)。",
                  r"\1\2です。", text)
    # 装備条件の連結（Lv310Hack185 → Lv310、Hack185 / Int101Mr67 → Int101、Mr67）
    if "装備条件は" in text:
        text = re.sub(rf"((?:Lv|LV)\d+)({STAT}\d)", r"\1、\2", text)
        text = re.sub(rf"(\d)({STAT}\d)", r"\1、\2", text)
    # 出現場所の連結（水の神殿（一般）水の神殿（ハード）に出現 → 、で区切る）
    if "に出現" in text:
        text = re.sub(r"(?<=[）)])(?=[ぁ-んァ-ヶ一-龯])", "、", text)
        text = text.replace("、に出現", "に出現")
    # レアドロップ：Xです → ドロップ元はXです
    text = re.sub(r"レアドロップ：([^。]{1,120})です。",
                  r"ドロップ元は\1です。", text)
    text = remove_empty_labels(text)
    # 空文の残骸を整える
    text = re.sub(r"。{2,}", "。", text)
    text = re.sub(r"^\s*。", "", text)
    return _bump("text", before, text)


# JSON で変換しないキー（識別子・正式名・出典名・URL 等）
SKIP_KEYS = {
    "id", "name", "sourceName", "aliases", "url", "sourceUrl", "slug",
    "type", "freshness", "reach", "subcategory", "snapshot", "kind",
    "title", "file", "from", "to", "target", "targetType", "relation",
    "status", "indexVersion", "checkedAt", "priority", "datasetVersion",
}


def proofread_json_value(value, key=None):
    if isinstance(value, str):
        if key in SKIP_KEYS:
            return value
        return proofread_text(value)
    if isinstance(value, list):
        out = []
        for item in value:
            new = proofread_json_value(item)
            # 空になったリスト要素（空ラベルだけの行）は落とす
            if isinstance(new, str) and not new.strip() and isinstance(item, str) and item.strip():
                STATS["json-list-empty-removed"] += 1
                continue
            out.append(new)
        return out
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            out[k] = proofread_json_value(v, k)
        return out
    return value


def prune_json_sections(doc):
    """空になった表の行・テキストブロック・セクションを落とす。"""
    sections = doc.get("sections")
    if not isinstance(sections, dict):
        return doc
    for sec in list(sections):
        blocks = sections[sec]
        if not isinstance(blocks, list):
            continue
        kept = []
        for block in blocks:
            if isinstance(block, dict) and isinstance(block.get("table"), list):
                rows = []
                for row in block["table"]:
                    if (isinstance(row, list) and len(row) >= 2
                            and isinstance(row[1], str) and not row[1].strip()
                            and row[0] not in ("項目",)):
                        STATS["json-table-row-removed"] += 1
                        continue
                    rows.append(row)
                block = dict(block)
                block["table"] = rows
                if len(rows) <= 1:
                    continue
            if isinstance(block, dict) and isinstance(block.get("text"), str) \
                    and not block["text"].strip():
                STATS["json-text-block-removed"] += 1
                continue
            if isinstance(block, dict) and isinstance(block.get("list"), list) \
                    and not [x for x in block["list"] if str(x).strip()]:
                STATS["json-list-block-removed"] += 1
                continue
            kept.append(block)
        if kept:
            sections[sec] = kept
        else:
            del sections[sec]
            STATS["json-section-removed"] += 1
    return doc


def proofread_html(text):
    """HTML のテキストノードだけを校正する（属性・style・script は不変）。"""
    parts = re.split(r"(<[^>]+>)", text)
    in_style = in_script = in_title = False
    out = []
    for part in parts:
        if part.startswith("<"):
            low = part.lower()
            if low.startswith("<style"):
                in_style = True
            elif low.startswith("</style"):
                in_style = False
            elif low.startswith("<script"):
                in_script = True
            elif low.startswith("</script"):
                in_script = False
            elif low.startswith("<title"):
                in_title = True
            elif low.startswith("</title"):
                in_title = False
            out.append(part)
            continue
        if in_style or in_script or in_title or not part.strip():
            out.append(part)
            continue
        unescaped = html_mod.unescape(part)
        fixed = proofread_text(unescaped)
        out.append(html_mod.escape(fixed, quote=False)
                   if fixed != unescaped else part)
    text = "".join(out)
    # 空になった表の行・リスト項目を落とす（見出し行は残す）
    text, n = re.subn(r"<tr><td>(?!項目</td>)[^<]*</td><td>\s*</td></tr>",
                      "", text)
    STATS["html-table-row-removed"] += n
    text, n = re.subn(r"<li>\s*</li>", "", text)
    STATS["html-li-removed"] += n
    text, n = re.subn(r"<p[^>]*>\s*</p>", "", text)
    STATS["html-p-removed"] += n
    return text


def main():
    changed_json = changed_html = 0
    for path in sorted(VIEWS.rglob("*.json")):
        if path.name in ("cross-links.json",):
            continue
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        before = json.dumps(doc, ensure_ascii=False, sort_keys=True)
        doc = proofread_json_value(doc)
        if isinstance(doc, dict):
            doc = prune_json_sections(doc)
            entity = doc.get("entity")
            if isinstance(entity, dict) and entity.get("proofread") is not None:
                entity["proofread"] = dict(PROOFREAD)
            for recipe in doc.get("recipes") or []:
                if isinstance(recipe, dict) and recipe.get("proofread") is not None:
                    recipe["proofread"] = dict(PROOFREAD)
        after = json.dumps(doc, ensure_ascii=False, sort_keys=True)
        if after != before:
            path.write_text(json.dumps(doc, ensure_ascii=False, indent=1),
                            encoding="utf-8")
            changed_json += 1
    html_files = [p for p in sorted(VIEWS.rglob("*.html"))
                  if p.name != "index.html"]
    html_files += sorted(BASE.glob("*-skill-view.html"))
    for path in html_files:
        text = path.read_text(encoding="utf-8", errors="ignore")
        fixed = proofread_html(text)
        if fixed != text:
            path.write_text(fixed, encoding="utf-8")
            changed_html += 1
    print(json.dumps({
        "yomiyasuProofreading": "3.6.0",
        "changedJson": changed_json,
        "changedHtml": changed_html,
        "stats": dict(sorted(STATS.items())),
    }, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
