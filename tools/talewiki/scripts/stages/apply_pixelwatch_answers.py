#!/usr/bin/env python3
"""PixelWatch回答16件（2026-12-22）の反映（冪等）。

質問一覧 questions-for-pixelwatch-2026-12-22.md への回答を知識ビューへ反映する。
調査記録: answers-1-7-10-research-2026-12-22.md /
answers-8-9-11-12-research-2026-12-22.md / answers-13-16-research-2026-12-22.md。
プッシュはしない。packed再生成もしない。
"""
import collections
import glob
import hashlib
import html as html_mod
import json
import re
from pathlib import Path

import apply_accuracy_audit as acc

import os
_KNOWLEDGE_DIR = Path(os.environ.get("TALWIKI_KNOWLEDGE_DIR")
                      or Path(__file__).resolve().parents[2] / "build" / "knowledge")
HERE = _KNOWLEDGE_DIR
VIEWS = HERE / "views"
PIXEL = {"name": "PixelWatch提供（2026-12-22）", "type": "user-provided",
         "observed": "2026-12-22"}
PIXEL_PRICE = {"name": "PixelWatch提供の相場観測（2026-12-22）",
               "type": "observation", "observed": "2026-12-22"}
TALEWIKI_YUGANDA = {
    "name": "Tale Wiki ミニゲーム/ゆがんだ村ボス戦", "type": "talewiki",
    "url": "https://talewiki.com/?%A5%DF%A5%CB%A5%B2%A1%BC%A5%E0/"
           "%A4%E6%A4%AC%A4%F3%A4%C0%C2%BC%A5%DC%A5%B9%C0%EF"}
ETA_OFFICIAL = {
    "name": "公式 新成長システム「エタの意志」実装（2022-08-24、2025-02-19追記）",
    "type": "official",
    "url": "https://talesweaver.nexon.co.jp/notice/notice.aspx?no=151785"}
ELSO_TALEWIKI = {"name": "Tale Wiki Elso（2026-12-22確認）", "type": "talewiki",
                 "url": "https://talewiki.com/?Elso"}
KANJO_NOTE = {"name": "公式 開発者ノート「感情隔離室について」（2026-12-09）",
              "type": "official",
              "url": "http://talesweaver.nexon.co.jp/notice/notice.aspx?no=155152&p=1"}


def sec(*texts):
    return [{"sub": "", "text": t} for t in texts]


def render_html(entity, sections):
    body = ""
    for heading, blocks in sections.items():
        body += f'<div class="card"><h2>{html_mod.escape(heading)}</h2>'
        for b in blocks:
            if b.get("text"):
                body += f"<p>{html_mod.escape(b['text'])}</p>"
            if b.get("table"):
                rows = ""
                for i, r in enumerate(b["table"]):
                    tag = "th" if i == 0 else "td"
                    rows += "<tr>" + "".join(
                        f"<{tag}>{html_mod.escape(str(c))}</{tag}>" for c in r) + "</tr>"
                body += f"<table>{rows}</table>"
        body += "</div>"
    return ('<!DOCTYPE html>\n<html lang="ja"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>{html_mod.escape(entity['name'])}</title></head><body>"
            f"<div class=\"wrap\"><h1>{html_mod.escape(entity['name'])}</h1>"
            f"<p>{html_mod.escape(entity.get('summary') or '')}</p>{body}"
            "</div></body></html>\n")


def patch_card(hp, heading, texts):
    """HTMLへ回答反映カードを冪等に差し込む（既存カードは置換）。"""
    if not hp.exists():
        return
    text = hp.read_text(encoding="utf-8", errors="ignore")
    text = re.sub(r"<!-- pixelwatch-answers:start:" + re.escape(heading) +
                  r" -->.*?<!-- pixelwatch-answers:end:" + re.escape(heading) + r" -->",
                  "", text, flags=re.S)
    body = "".join(f"<p>{html_mod.escape(t)}</p>" for t in texts)
    card = (f"<!-- pixelwatch-answers:start:{heading} -->"
            f'<div class="card"><h2>{html_mod.escape(heading)}</h2>{body}</div>'
            f"<!-- pixelwatch-answers:end:{heading} -->")
    anchor = "<!-- cross-links:start -->"
    if anchor in text:
        text = text.replace(anchor, card + anchor, 1)
    elif "</div></body>" in text:
        text = text.replace("</div></body>", card + "</div></body>", 1)
    else:
        text += card
    hp.write_text(text, encoding="utf-8")


def remove_gaps(d, *needles):
    gaps = d.get("gaps") or []
    d["gaps"] = [g for g in gaps if not any(n in g for n in needles)]


def main():
    ents = acc.load()
    by = {}
    for item in ents:
        e = item[2]["entity"]
        by.setdefault((e.get("type"), e["name"]), []).append(item)
    changed = 0
    stats = collections.Counter()

    def get(typ, name):
        hits = by.get((typ, name)) or []
        return hits[0] if hits else None

    def save(item):
        nonlocal changed
        item[0].write_text(json.dumps(item[2], ensure_ascii=False, indent=1),
                           encoding="utf-8")
        changed += 1

    def update(item, fn):
        before = json.dumps(item[2], ensure_ascii=False, sort_keys=True)
        fn(item[2])
        if json.dumps(item[2], ensure_ascii=False, sort_keys=True) != before:
            save(item)
            return True
        return False

    def ensure_entity(typ, slug, entity, sections, gaps):
        """集約・欠損実体を作成または内容更新する（冪等）。"""
        item = get(typ, entity["name"])
        if item is None:
            jf = VIEWS / typ / f"{slug}.json"
            hf = VIEWS / typ / f"{slug}.html"
            d = {"entity": entity, "sections": sections, "relations": [],
                 "gaps": gaps}
            jf.write_text(json.dumps(d, ensure_ascii=False, indent=1),
                          encoding="utf-8")
            hf.write_text(render_html(entity, sections), encoding="utf-8")
            item = [jf, hf, d]
            ents.append(item)
            by.setdefault((typ, entity["name"]), []).append(item)
            stats["created"] += 1
            return item
        def fn(d):
            d["entity"].update(entity)
            d["sections"] = sections
            # 既存gapsのうち今回解消分以外は保持し、新規gapsを足す
            for g in gaps:
                acc.add_gap(d, g)
        if update(item, fn):
            item[1].write_text(render_html(item[2]["entity"], sections),
                               encoding="utf-8")
            stats["updated"] += 1
        return item

    # ============ 回答1〜3: コラボ装備 ============
    item = get("system", "コラボ装備")
    if item:
        texts = [
            "公式告知の装備名末尾の「ＳＡ」はShowArmsの略で、見た目だけその武器に"
            "なるアバターを指します。性能を持つ装備本体とは別物です。",
            "一番強いコラボ装備の判定は基礎性能で行います。主能力の上限が最も高いのは"
            "テイルズ オブ ヴェスペリアとダンジョン飯（380）で並びます。"
            "シエナのオーラとその追加オプションは装備に依存しないため、"
            "最強判定の比較軸には入れず別枠で扱います。",
            "取引相場の目安（未強化相当、2026-12-22観測）：人気の低いキャラの装備で"
            "100億SEED程度、人気の高いキャラの装備で300億SEED程度です。"
            "シリーズ・部位・キャラ人気で変わり、強化済みのものはこの目安に含まれません。",
        ]
        def fn(d):
            e = d["entity"]
            acc.add_source(e, PIXEL)
            acc.add_source(e, PIXEL_PRICE)
            aliases = e.setdefault("aliases", [])
            for a in ("ShowArms", "ＳＡ"):
                if a not in aliases:
                    aliases.append(a)
            acc.set_section(d, "ＳＡ（ShowArms）と最強判定・相場", texts)
            remove_gaps(d, "ＳＡ」付き", "最強判定は、基礎性能だけでなく")
            acc.add_gap(d, "ＳＡアバターの装備部位・有効期間・取引可否は"
                           "PixelWatch回答に無く未確認（2026-12-22）")
            acc.add_gap(d, "コラボ相場はシリーズ・部位ごとの内訳と強化済みの相場が"
                           "未確認。観測日付きの目安として保持する")
        update(item, fn)
        patch_card(item[1], "ＳＡ（ShowArms）と最強判定・相場", texts)
        stats["answer1-3"] += 1

    # ============ 回答4: 古代レリックの聖域（既存判断の承認） ============
    item = get("content", "古代レリックの聖域")
    if item:
        def fn(d):
            acc.add_source(d["entity"], PIXEL)
            # reach最上位層のまま、summaryの帯明示を維持する既存判断を確定
            remove_gaps(d, "タグを難易度帯で分けるかは未判定")
        update(item, fn)
        stats["answer4"] += 1

    # ============ 回答5: 報酬ボックスにエオニス・ラピス ============
    for name, box in (("追従する喜び", "レイティア報酬ボックス"),
                      ("見つめる悲しみ", "設計者報酬ボックス")):
        item = get("content", name)
        if not item:
            continue
        text = (f"{box}（ノーマル／ハード）の開封内容にエオニス・ラピスが"
                "含まれます。個数・確率は数値の提示がありません。")
        def fn(d, text=text):
            acc.add_source(d["entity"], PIXEL)
            acc.add_source(d["entity"], TALEWIKI_YUGANDA)
            secs = d.setdefault("sections", {})
            blocks = secs.setdefault("報酬", [])
            if not any(text == b.get("text") for b in blocks if isinstance(b, dict)):
                blocks.append({"sub": "", "text": text})
            remove_gaps(d, "報酬ボックスにエオニス・ラピスが含まれるかは公式告知で未確認")
            acc.add_gap(d, "報酬ボックス内のエオニス・ラピスの個数・確率・取引可否は"
                           "Tale Wikiに数値提示が無く未確認（2026-12-22）")
        update(item, fn)
        patch_card(item[1], "報酬（エオニス・ラピス）", [text])
        stats["answer5"] += 1

    # ============ 回答6: 空虚の領域 ============
    item = get("content", "空虚の領域")
    if item:
        def fn(d):
            e = d["entity"]
            acc.add_source(e, PIXEL)
            if e.get("summary") and not e["summary"].rstrip().endswith("最上位層。"):
                e["summary"] = e["summary"].rstrip() + "最上位層。"
        update(item, fn)
        stats["answer6"] += 1

    # ============ 回答7: アビスボス戦EX入場条件 ============
    abyss_ex_texts = [
        "アビスボス戦EXの入場条件は、5次覚醒、ルーンレベル40、"
        "共通スキル（改・アイアンハートを除く一式）、アビステシスコア能力値120以上、"
        "装備能力値はいずれか1項目で HACK・INT・STAB 1,500以上／MR 1,700以上／"
        "複合（HACK+INTまたはHACK+STAB）2,100以上です。"
        "エタの意志の要求はこの条件一覧に含まれていません。",
    ]
    ensure_entity("content", "content-abyss-boss-ex", {
        "id": "content:abyss-boss-ex", "type": "content", "name": "アビスボス戦EX",
        "aliases": ["アビスEX"],
        "summary": "アビスのボス戦のEX難易度。入場条件は5次覚醒、ルーンレベル40、"
                   "改・アイアンハート以外の共通スキル、アビステシスコア能力値120以上、"
                   "装備能力値 HACK・INT・STAB 1,500以上／MR 1,700以上／"
                   "複合2,100以上のいずれか1項目。主流層の上位帯。",
        "freshness": "現行", "reach": "主流層",
        "sources": [PIXEL,
                    {"name": "Tale Wiki（クロール 2026-11-04）",
                     "type": "talewiki", "snapshot": "2026-11-04"}],
        "accuracyAudit": "2026-12-22 PixelWatch回答で実体化（欠損）",
    }, {"入場条件": sec(*abyss_ex_texts)}, [
        "共通スキル各レベルの数値は既存の入場条件表からの対応付けで、"
        "アビスボス戦EX固有の裏付けは無い（2026-12-22）",
        "極限の有無と、エタ要求が無いことの明言はPixelWatch回答に無い",
        "公式告知・Tale Wikiでの条件表の裏付けは未確認。条件はPixelWatch提供",
    ])
    stats["answer7"] += 1
    item = get("content", "アビス")
    if item:
        def fn(d):
            acc.add_source(d["entity"], PIXEL)
            acc.set_section(d, "アビスボス戦EXの入場条件", abyss_ex_texts)
        update(item, fn)
        patch_card(item[1], "アビスボス戦EXの入場条件", abyss_ex_texts)

    # ============ 回答8・9: エオニス・ラピス ============
    item = get("item", "エオニス・ラピス")
    if item:
        texts = [
            "追従する喜びのレイティア報酬ボックス、見つめる悲しみの設計者報酬ボックス"
            "（いずれもノーマル／ハード）の開封内容に含まれます。"
            "個数・確率・取引可否は数値の提示がありません。",
            "エタの意志の突破素材として、エタ20→21で1個、40→41・60→61・80→81で各3個、"
            "90→91で5個（設計者の指輪1個も必要）を使います。要求個数は日本版公式告知の"
            "必要素材表とTale Wiki「エタの意志」の必要数早見表で確認できます。",
            "相場は約12万NP／約4,500億SEED（2026-12-10観測、変動あり）です。"
            "相場は定期更新の対象で、次回観測時にこの値を差し替えます。"
            "観測日が古い場合は参考値として扱います。",
        ]
        def fn(d):
            e = d["entity"]
            acc.add_source(e, PIXEL)
            acc.add_source(e, TALEWIKI_YUGANDA)
            acc.add_source(e, ETA_OFFICIAL)
            acq = d.setdefault("acquisition", [])
            method = ("追従する喜びのレイティア報酬ボックス、見つめる悲しみの"
                      "設計者報酬ボックス（ノーマル／ハード）の開封内容に含まれる。"
                      "個数・確率・取引可否は数値の提示なし")
            if not any(a.get("method") == method for a in acq if isinstance(a, dict)):
                acq.append({"method": method, "freshness": "現行"})
            acc.set_section(d, "報酬ボックスと要求個数・相場の更新", texts)
            remove_gaps(d, "報酬ボックスにエオニス・ラピスが含まれるかは公式告知で未確認",
                        "エタ21・41到達時の要求個数",
                        "相場は変動するため観測日付きの参考値として保持する")
            acc.add_gap(d, "相場はPixelWatch提供の観測値（2026-12-10）。定期更新で"
                           "差し替える前提のため、更新が入るまでは観測日付きの"
                           "参考値として保持する。更新周期は未決定")
            acc.add_gap(d, "エタ90→91で5個はTale Wiki早見表のみで、公式表"
                           "（レベル80まで）には無い。90以降の公式表は未特定")
        update(item, fn)
        patch_card(item[1], "報酬ボックスと要求個数・相場の更新", texts)
        stats["answer5-8-9"] += 1

    # ============ 回答10: エターナルフロア入場条件 ============
    item = get("content", "エターナルフロア")
    if item:
        texts = [
            "入場条件は実装時（2023-08-23）から変わっていません。"
            "4次覚醒・2次極限、オーバースキルLv4、シャープネスビジョンLv5、"
            "ルーンレベル30、基本共通スキル（ハイパーリミット、スーパーリミットLv1、"
            "ストロングウェポン、プロテクトアーマー、パワーウェポン、コートアーマー、"
            "エレメンタルブレイクLv5）習得が必要です。"
            "装備能力値は HACK・INT・STABの最高値1,100以上、またはMR1,300以上、"
            "または複合（HACK+INT／HACK+STAB）1,850以上です。",
        ]
        def fn(d):
            acc.add_source(d["entity"], PIXEL)
            acc.set_section(d, "入場条件", texts)
            remove_gaps(d, "入場条件の現行値は2026-09-02公式告知に未掲載")
        update(item, fn)
        patch_card(item[1], "入場条件", texts)
        stats["answer10"] += 1

    # ============ 回答11: ELSO額・価格 ============
    # トードー商店追加10品はTale Wiki現行ページで価格確認済み。
    todo_rows = [
        ["アイテム", "価格（ELSO）", "購入数制限"],
        ["黄金団子ボックス", "1,500", ""],
        ["共通スキル(アイアンハート)", "100", "キャラクターごとに10個（ルーン倉庫不可）"],
        ["共通スキル(シャープネスビジョン)", "1,000", "キャラクターごとに5個"],
        ["共通スキル(レインフォース)", "5", "キャラクターごとに5個"],
        ["共通スキル(ハイパースキル)", "5,000", "キャラクターごとに4個"],
        ["共通スキル(オーバースキル)", "55,000", "キャラクターごとに4個"],
        ["共通スキル(エレメンタルブレイク)", "500", "キャラクターごとに1個"],
        ["共通スキル(エクストリームアタック)", "750", "キャラクターごとに1個"],
        ["共通スキル(プロテクトアーマー)", "750", "キャラクターごとに1個"],
        ["共通スキル(ストロングウェポン)", "750", "キャラクターごとに1個"],
    ]
    item = get("system", "Elso")
    if item:
        def fn(d):
            acc.add_source(d["entity"], ELSO_TALEWIKI)
            secs = d.setdefault("sections", {})
            secs["トードー商店追加品（2026-11-18追加）"] = [
                {"sub": "", "text":
                 "2026年11月18日にNPC「トードー」商店へ黄金団子ボックスと"
                 "共通スキル9種が追加されました。価格・購入数制限は次のとおりです。"},
                {"sub": "", "table": todo_rows},
            ]
            acc.add_gap(d, "トードー商店追加品の価格はTale Wiki「Elso」ページ"
                           "（2026-12-22確認）単独出典で、公式告知に価格の提示は無い")
        update(item, fn)
        patch_card(item[1], "トードー商店追加品（2026-11-18追加）",
                   ["2026年11月18日にNPC「トードー」商店へ黄金団子ボックスと"
                    "共通スキル9種が追加されました。価格は黄金団子ボックス1,500、"
                    "共通スキル(アイアンハート)100、(シャープネスビジョン)1,000、"
                    "(レインフォース)5、(ハイパースキル)5,000、(オーバースキル)55,000、"
                    "(エレメンタルブレイク)500、(エクストリームアタック)750、"
                    "(プロテクトアーマー)750、(ストロングウェポン)750 ELSOです。"])
        stats["answer11-todo"] += 1

    # 数値が公式・TaleWikiとも未提示の4項目は、表示せずgapsへ経緯を残す。
    gap_notes = [
        (("item", "白獅子の勲章"),
         "白獅子の勲章交換は2026-09-02に必要数が調整され（500個の交換が50個に）、"
         "2026-11-18に必要数の再調整と報酬SEEDのELSO化が行われた。"
         "2026-11-18以降の必要数・ELSO額は公式告知・Tale Wikiとも未提示のため"
         "表示していない。Tale Wiki「Quest/勲章交換」の表は2023-01-26時点の旧表記。"
         "ゲーム内実測が必要（2026-12-22調査）"),
        (("quest", "覚醒クエスト"),
         "2次極限クエストの費用は2026-11-18にSEEDからELSOへ変更されたが、"
         "ELSO額は公式告知・Tale Wikiとも未提示のため表示していない。"
         "旧SEED額も確認できていない。ゲーム内実測が必要（2026-12-22調査）"),
    ]
    for (typ, name), note in gap_notes:
        item = get(typ, name)
        if item:
            def fn(d, note=note):
                remove_gaps(d, "交換の現行数値は公式告知に未提示")
                acc.add_gap(d, note)
            update(item, fn)
            stats["answer11-gaps"] += 1
    # プシーキー／プラバ／白獅子交換のquest実体は views/quest/quests.json 側に
    # あるため、ELSO額未提示の記録はそちらのgapsへ明示する（本文には数値を
    # 推測表示しない）。2026-12-22再確認: 公式2026-11-18告知は変更の事実のみで
    # 個別額の提示なし。Tale Wiki該当ページも旧SEED表記のまま未更新。
    elso_quest_gaps = {
        "プシーキーの再試練":
            "2026-11-18に報酬のSEED分がELSOへ変更されたが、ELSO額は公式告知・"
            "Tale Wiki「Quest/リンゴの島」とも未提示のため表示していない"
            "（Tale Wikiは旧報酬Seed:300,000のまま）。換算による推測では埋めず、"
            "ゲーム内実測が必要（2026-12-22再確認）",
        "プラバ前哨基地":
            "2026-11-18に毎日／週間クエストのSEED報酬がELSOへ変更されたが、"
            "ELSO額は公式告知・Tale Wiki「Quest/プラバ前哨基地」とも未提示のため"
            "表示していない（Tale Wikiは旧SEED額のまま）。換算による推測では"
            "埋めず、ゲーム内実測が必要（2026-12-22再確認）",
        "白獅子の勲章交換":
            "2026-11-18に必要数の再調整と報酬SEEDのELSO化が行われたが、"
            "2026-11-18以降の必要数・ELSO額は公式告知・Tale Wiki「Quest/勲章交換」"
            "とも未提示のため表示していない（Tale Wikiの表は2023-01-26時点の"
            "旧表記）。ゲーム内実測が必要（2026-12-22再確認）",
    }
    qpath = VIEWS / "quest" / "quests.json"
    qdata = json.loads(qpath.read_text(encoding="utf-8"))
    qbefore = json.dumps(qdata, ensure_ascii=False, sort_keys=True)
    for q in qdata.get("quests") or []:
        note = None
        if q.get("name", "").startswith("プシーキーの再試練"):
            note = elso_quest_gaps["プシーキーの再試練"]
        elif q.get("name") == "白獅子の勲章交換":
            note = elso_quest_gaps["白獅子の勲章交換"]
        elif q.get("region") == "プラバ前哨基地" and "AF" not in q.get("name", ""):
            note = elso_quest_gaps["プラバ前哨基地"]
        if note:
            q["gaps"] = [g for g in (q.get("gaps") or [])
                         if "ELSO" not in g]
            q["gaps"].append(note)
            stats["answer11-quest-gaps"] += 1
    if json.dumps(qdata, ensure_ascii=False, sort_keys=True) != qbefore:
        qpath.write_text(json.dumps(qdata, ensure_ascii=False, indent=1),
                         encoding="utf-8")
        changed += 1
    stats["answer11-unconfirmed"] += 4

    # ============ 回答12: 感情隔離室（推測で埋めない） ============
    # 2026-12-22 02:45 JST再確認: 公式最新は2026-12-21掲載の定期メンテナンス
    # 日程変更（2026-12-22 08:30〜14:00実施、アップデート告知はメンテナンス後
    # 掲載）で、確認時点では日本版実装告知は未掲載。開発者ノートのみ。
    kanjo_gap = ("入場条件（レベル・エタ要求・前提クエスト）、制限時間、"
                 "週間完走上限、報酬数量・交換レートは日本版未公表のため"
                 "表示していない（2026-12-22 02:45 JST確認。日本版公式は開発者"
                 "ノート2026-12-09のみで、実装アップデート告知は2026-12-22"
                 "08:30〜14:00のメンテナンス後に掲載予定のため確認時点では"
                 "未掲載）。韓国版先行実装の参考値は日本版仕様として採用して"
                 "いない。日本版実装告知が出たら入場条件・制限時間・週間回数・"
                 "交換レート・報酬を突き合わせて更新する")
    item = get("content", "感情隔離室")
    if item:
        def fn(d):
            acc.add_source(d["entity"], KANJO_NOTE)
            # kanjo_wave側の旧gap（韓国版参考値の列挙を含む）も含め、
            # 確認日付きの本gap1件へ正規化する（韓国版値は本文・gapとも
            # 日本版仕様として残さない）。
            remove_gaps(d, "週間完走上限、報酬数量・交換レートは日本版未公表")
            acc.add_gap(d, kanjo_gap)
        update(item, fn)
        stats["answer12"] += 1
    for name in ("感情のコアの欠片", "感情のコアの結晶"):
        item = get("item", name)
        if item:
            def fn(d):
                remove_gaps(d, "日本版公式に未提示", "日本版未公表")
                acc.add_gap(d, "報酬数量・交換レート（結晶に必要な欠片数の内訳を"
                               "含む）は日本版未公表のため表示していない"
                               "（2026-12-22 02:45 JST確認。実装アップデート告知は"
                               "同日メンテナンス後掲載予定で確認時点では未掲載）。"
                               "韓国版先行実装の参考値は日本版仕様として採用して"
                               "いない。日本版実装告知が出たら突き合わせて更新する")
            update(item, fn)
            stats["answer12-items"] += 1

    # ============ 追加指摘: バフ重複可否を組み合わせ単位で明記 ============
    # 公式が明記するのは複合バフ対列挙アイテムの重複不可のみで、
    # 列挙内同士が互いに重複しないとは公式は言っていない。
    # 調査記録: buff-stacking-research-2026-12-22.md
    MINE_BOX = {"name": "公式 ミネの財宝ボックス販売（2026-09-16開始）",
                "type": "official",
                "url": "http://talesweaver.nexon.co.jp/notice/newest.aspx?no=155092&p=2"}
    RENOVATION = {"name": "公式 第8次キャラクターリノベーション記念イベント（2021-11-25）",
                  "type": "official",
                  "url": "http://talesweaver.nexon.co.jp/notice/event.aspx?no=151485&p=8"}
    buff_texts = {
        "ユキダルマン族の特製ポーション": (
            "1時間版は、エオスの雫、バフ濃縮液、月光のポーション、充填の秘薬、"
            "迅速の秘薬、リノベーション成長支援ポーション、"
            "イルミネーション祭りのドリンクなどの効果と重複しません。",
            "30分版にも同じ重複制限があるかは公式告知で未確認（2026-12-22調査）"),
        "リノベーション成長支援ポーション": (
            "バフ濃縮液、エオスの雫、バフスクロール、退魔師の恵み、"
            "月光のポーション、祝福のポーション、充填の秘薬、迅速の秘薬、"
            "幸運の秘薬、イルミネーション祭りのドリンクとは同時に使用できません。"
            "ユキダルマン族の特製ポーションとも効果が重複しません。",
            None),
        "イルミネーション祭りのドリンク": (
            "ユキダルマン族の特製ポーション、リノベーション成長支援ポーションとは"
            "効果が重複しません（同時使用できません）。",
            "エオスの雫、バフ濃縮液、月光のポーション、充填の秘薬、迅速の秘薬との"
            "重複可否は公式告知で未確認のため、重複する・しないのどちらも"
            "表示していない（2026-12-22再確認）"),
    }
    single_buff = ("ユキダルマン族の特製ポーションとは効果が重複せず、"
                   "リノベーション成長支援ポーションとは同時に使用できません。")
    # 単体同士・イルミ×単体は公式告知に明記がなく未確認（2026-12-22再確認。
    # 公式が明記するのは複合バフ対列挙アイテムの重複不可のみ）。Tale Wikiの
    # 枠分類では重複可能と読める組み合わせがあるが、公式確認ではないため
    # 本文には入れず、未確認の相手を組み合わせ単位でgapへ列挙する。
    singles = ("エオスの雫", "バフ濃縮液", "月光のポーション",
               "充填の秘薬", "迅速の秘薬")
    for name in singles:
        others = "、".join(n for n in singles if n != name)
        buff_texts[name] = (
            single_buff,
            f"イルミネーション祭りのドリンク、{others}との重複可否は"
            "公式告知で未確認のため、重複する・しないのどちらも表示していない"
            "（2026-12-22再確認）")
    old_phrases = [
        "ユキダルマン族の特製ポーション等のバフとは重複しない。",
        "エオスの雫、バフ濃縮液、月光のポーション、充填の秘薬、迅速の秘薬、"
        "リノベーション成長支援ポーション、イルミネーション祭りのドリンクなどの"
        "効果と重複しない。",
        "バフ濃縮液、エオスの雫、バフスクロール、退魔師の恵み、月光のポーション、"
        "祝福のポーション、充填の秘薬、迅速の秘薬、幸運の秘薬、"
        "イルミネーション祭りのドリンクとは同時使用できない。",
    ]
    for name, (text, gap) in buff_texts.items():
        item = get("item", name)
        if not item:
            continue
        def fn(d, text=text, gap=gap):
            e = d["entity"]
            acc.add_source(e, MINE_BOX)
            acc.add_source(e, RENOVATION)
            summary = e.get("summary") or ""
            for old in old_phrases:
                summary = summary.replace(old, "")
            summary = summary.rstrip()
            idx = summary.find(text)
            if idx > 0 and summary[idx - 1] != "。":
                summary = summary[:idx] + "。" + summary[idx:]
            if text not in summary:
                if summary and not summary.endswith("。"):
                    summary += "。"
                summary = (summary + text) if summary else text
            e["summary"] = summary
            for blocks in (d.get("sections") or {}).values():
                for b in blocks or []:
                    if isinstance(b, dict) and isinstance(b.get("text"), str):
                        for old in old_phrases:
                            b["text"] = b["text"].replace(old, "")
            acc.set_section(d, "重複可否", [text])
            if gap:
                remove_gaps(d, "他のバフアイテム（イルミネーション祭りのドリンク、"
                               "単体バフ同士）との重複可否は公式告知で未確認",
                            "との重複可否は公式告知で未確認のため",
                            "迅速の秘薬との重複可否は公式告知で未確認"
                            "（2026-12-22調査）")
                acc.add_gap(d, gap)
        update(item, fn)
        patch_card(item[1], "重複可否", [text])
        stats["buff-stacking"] += 1
    # 同型: 公式に組で不可とされるものが落ちている箇所
    pair_notes = [
        ("バフスクロール", "リノベーション成長支援ポーションとは同時に使用できません。"),
        ("退魔師の恵み", "リノベーション成長支援ポーションとは同時に使用できません。"),
        ("祝福のポーション", "リノベーション成長支援ポーションとは同時に使用できません。"),
        ("改・信頼の薬", "信頼の薬と重複利用できません。"),
        ("改・覚醒の秘薬", "覚醒の秘薬と重複使用できません。"),
    ]
    for name, text in pair_notes:
        item = get("item", name)
        if not item:
            continue
        def fn(d, text=text):
            acc.add_source(d["entity"], RENOVATION)
            acc.set_section(d, "重複可否", [text])
        update(item, fn)
        patch_card(item[1], "重複可否", [text])
        stats["buff-pair"] += 1

    # ============ 回答16: 入手経路なしitemをわかる範囲で埋める ============
    # A: summary/本文の「ドロップ ○○」型をacquisitionへ移送する。
    # C: 本文中の入手文脈の文を経路として追加する。鮮度は変えない。
    drop_re = re.compile(r"ドロップ\s*[:：]?\s*([^。\n]{2,120})")
    acq_keywords = ("入手", "獲得", "報酬", "ドロップ", "交換", "宝箱", "購入")
    for item in list(ents):
        d = item[2]; e = d["entity"]
        if e.get("type") != "item":
            continue
        if d.get("acquisition"):
            continue
        texts = [e.get("summary") or ""]
        for blocks in (d.get("sections") or {}).values():
            for b in blocks or []:
                if isinstance(b, dict) and isinstance(b.get("text"), str):
                    texts.append(b["text"])
        joined = "。".join(texts)
        if "入手" in joined:
            continue
        methods = []
        m = drop_re.search(joined)
        if m:
            src = m.group(1).strip(" 、,")
            # 定型summaryの残骸（掲載ページ等）は経路にしない
            if src and "掲載" not in src and len(src) <= 100:
                methods.append(f"ドロップ：{src}")
        if not methods:
            for sent in re.split(r"。", joined):
                sent = sent.strip()
                if (20 <= len(sent) <= 140
                        and any(k in sent for k in acq_keywords)
                        and "掲載" not in sent
                        and ("宝箱" in sent or "報酬" in sent or "交換" in sent
                             or "購入" in sent or "獲得" in sent)):
                    methods.append(sent + "。")
                    break
        if methods:
            def fn(d, methods=methods):
                d["acquisition"] = [{"method": m, "freshness": "時期不明"}
                                    for m in methods]
            if update(item, fn):
                stats["answer16-filled"] += 1
        else:
            def fn(d):
                acc.add_gap(d, "入手経路は本文・関係から導出できず未確認"
                               "（2026-12-22切り分け。公式告知索引との照合で再判定）")
            if update(item, fn):
                stats["answer16-gap"] += 1

    # ============ 回答15: 集約実体の横展開 ============
    items = [it[2] for it in ents if it[2]["entity"].get("type") == "item"]

    def item_methods(d):
        out = []
        for a in d.get("acquisition") or []:
            if isinstance(a, dict) and a.get("method"):
                out.append(a["method"])
        return out

    def aggregate(name, members, kind_label, freshness="時期不明",
                  reach="汎用", note=""):
        if len(members) < 10:
            return
        if get("system", name) and name not in ("コラボ装備",):
            # 既存集約は上書きしない（コラボ装備は回答1〜3で処理済み）
            stats["aggregate-existing"] += 1
            return
        names = [m["entity"]["name"] for m in members]
        method_counter = collections.Counter()
        for m in members:
            for meth in item_methods(m):
                key = re.sub(r"^(入手元|取得場所)[:：]\s*", "", meth)[:40]
                method_counter[key] += 1
        top_methods = [f"{k}（{v}件）" for k, v in method_counter.most_common(5)]
        examples = "、".join(names[:6])
        slug = "system-agg-" + hashlib.sha1(name.encode()).hexdigest()[:10]
        summary = (f"{name}は{kind_label}の集約で、個別実体が{len(members)}件あります。"
                   f"代表例は{examples}などです。")
        if note:
            summary += note
        sections = {
            "概要": sec(
                f"{name}に属する個別実体は{len(members)}件です。"
                "性能・入手方法の詳細は各個別実体の知識ビューにあります。"
                + (note or "")),
            "代表例": sec(examples + "など。"),
        }
        if top_methods:
            sections["入手方法の内訳"] = sec(
                "個別実体の入手方法として多いものは、"
                + "、".join(top_methods) + "です。")
        ensure_entity("system", slug, {
            "id": f"system:agg:{slug}", "type": "system", "name": name,
            "aliases": [], "summary": summary,
            "freshness": freshness, "reach": reach,
            "sources": [{"name": "Tale Wiki（クロール 2026-11-04）",
                         "type": "talewiki", "snapshot": "2026-11-04"}],
            "accuracyAudit": "2026-12-22 PixelWatch回答15で集約実体化",
        }, sections, [
            "集約の鮮度・実用度は個別実体の裏付けが時期不明中心のため断定していない。"
            "公式告知索引との照合で再判定する（2026-12-22）",
        ])
        stats["aggregate-created"] += 1

    # 名称シリーズ
    name_series = [
        "セイクリッド", "フェアリーピタ", "ブリニクル", "エクリプス", "シエナ",
        "ベイラス", "アニマ", "アルカ", "レーテ", "アビス", "デモニック",
        "プンシオン", "セイラ", "蒼穹", "メトゥラ", "インファーナル",
        "アクィルス", "アカド", "新入生", "プシーキー", "ネニャフルレリック",
        "エンキリア", "ヘリア", "テネブリス", "追憶の", "エンジェリック",
        "夢幻ノ", "村正", "正宗", "金色銀河", "銀河ノ", "名誉の証",
        "赤眼の魔王の血玉", "オブリビオ", "はじめて",
    ]
    for series in name_series:
        members = [d for d in items
                   if series in d["entity"]["name"].lstrip("†‡")]
        aggregate(f"{series}シリーズ", members, "装備・アイテムのシリーズ")
    # 入手元の仕組み
    acq_clusters = [
        ("装備ボックス", "装備ボックス"),
        ("メモリアルボックス", "メモリアルボックス"),
        ("待機室装備", "待機室"),
        ("封印されたフェアリーピタ装備", "封印されたフェアリーピタ"),
        ("デモニック装備", "デモニック装備強化の石"),
        ("イセルダ報酬", "イセルダ報酬"),
        ("ネオテシス報酬", "ネオテシス"),
        ("試験の塔報酬", "試験の塔"),
        ("鬼哭の城報酬", "鬼哭の城"),
        ("神殿曜日ボス報酬", "神殿曜日ボス"),
        ("初期装備", "初期装備"),
        ("バーニングラッシュ配布装備", "バーニングラッシュ"),
        ("エンジェリック選択ボックス", "エンジェリックの武器選択ボックス"),
        ("反復クエスト報酬装備", "反復"),
    ]
    for agg_name, keyword in acq_clusters:
        members = [d for d in items
                   if any(keyword in m for m in item_methods(d))]
        aggregate(agg_name, members, "入手の仕組み")
    # 分類
    for sub in ("装備ボックス（交換）", "ランダムボックス", "消耗品（ボックス）",
                "交換素材（勲章・コイン類）", "アクセサリー用装備"):
        members = [d for d in items if d["entity"].get("subcategory") == sub]
        if sub == "アクセサリー用装備":
            continue  # system「アーティファクト」が既存集約
        aggregate(sub, members, "アイテム分類")
    # recipe method別
    try:
        recipes = json.loads((VIEWS / "recipe" / "recipes.json")
                             .read_text(encoding="utf-8"))["recipes"]
    except Exception:
        recipes = []
    for method, count in collections.Counter(
            r.get("method") for r in recipes).items():
        if not method or count < 10:
            continue
        name = f"{method}レシピ"
        if get("system", name):
            continue
        examples = "、".join(r["name"] for r in recipes
                             if r.get("method") == method)[:200]
        slug = "system-agg-" + hashlib.sha1(name.encode()).hexdigest()[:10]
        ensure_entity("system", slug, {
            "id": f"system:agg:{slug}", "type": "system", "name": name,
            "aliases": [],
            "summary": f"{method}で作るレシピの集約で、{count}件あります。"
                       "材料・費用・条件は各レシピの知識ビューにあります。",
            "freshness": "時期不明", "reach": "汎用",
            "sources": [{"name": "Tale Wiki（クロール 2026-11-04）",
                         "type": "talewiki", "snapshot": "2026-11-04"}],
            "accuracyAudit": "2026-12-22 PixelWatch回答15で集約実体化",
        }, {"概要": sec(f"{method}のレシピは{count}件です。代表例は{examples}などです。")},
            ["レシピの鮮度は個別に時期不明が中心で、公式告知索引との照合で再判定する"])
        stats["aggregate-recipe"] += 1

    # ============ 回答14: 手校正（薄い・定型summary） ============
    # yomiyasuは現環境に無い（調査記録§5）。読み手をテイルズウィーバーの
    # ユーザーとし、既存本文・入手方法・属性にある事実だけでsummaryを書き直す。
    # 事実の追加はしない。短くて正しいものは無理に伸ばさない。
    template_re = re.compile(
        r"に掲載される|掲載ページ|NPC。役割は|のNPC。|Lv\d+／|取得EXP|"
        r"出現場所|の攻略まとめ。$|クエストの|コンテンツの|システムの")
    for item in list(ents):
        d = item[2]; e = d["entity"]
        summary = e.get("summary") or ""
        if len(summary) >= 30 and not template_re.search(summary):
            continue
        name = e["name"]; typ = e.get("type")
        new = None
        methods = item_methods(d) if typ == "item" else []
        first_method = ""
        if methods:
            first_method = re.sub(r"^(入手元|取得場所)[:：]\s*", "", methods[0])
            first_method = first_method.split("。")[0][:70]
        if typ == "item":
            sub = e.get("subcategory") or (e.get("attributes") or {}).get("kind") or "アイテム"
            m = re.match(r".+?に掲載される(.+?)。入手元は(.+?)。?$", summary)
            if m:
                new = f"{name}は{m.group(1)}です。入手元は{m.group(2)}です。"
            elif re.match(r".+?に掲載される(.+?)。?$", summary):
                kind = re.match(r".+?に掲載される(.+?)。?$", summary).group(1)
                new = f"{name}は{kind}です。"
            elif first_method:
                new = f"{name}は{sub}です。入手は{first_method}です。"
            elif summary and "掲載" not in summary:
                # 「取得場所 X／効果 Y」型を文へ直す
                new = summary.replace("取得場所 ", "取得場所は").replace("／効果 ", "で、効果は")
                new = new if new.endswith("。") else new + "。"
        elif typ == "monster":
            m = re.search(r"Lv(\d+).*?出現場所\s*([^／]+)", summary)
            if m:
                new = (f"{name}は{m.group(2).strip()}に出現するLv{m.group(1)}の"
                       "モンスターです。ドロップや性能は本文にあります。")
        elif typ == "npc":
            m = re.search(r"(.+?)のNPC。役割は(.+?)。", summary)
            if m:
                new = f"{name}は{m.group(1)}のNPCで、役割は{m.group(2)}です。"
            else:
                m = re.search(r"(.+?)のNPC。", summary)
                if m:
                    new = f"{name}は{m.group(1)}のNPCです。場所と役割は本文にあります。"
        elif typ in ("place", "content", "system", "skill", "quest"):
            # 本文の最初の実質文をsummaryへ（転記型の置換）
            for blocks in (d.get("sections") or {}).values():
                for b in blocks or []:
                    raw = b.get("text") if isinstance(b, dict) else ""
                    t = raw.strip() if isinstance(raw, str) else ""
                    if len(t) >= 30 and not template_re.search(t):
                        new = t.split("。")[0][:110] + "。"
                        break
                if new:
                    break
        if new and new != summary and (len(new) > len(summary)
                                       or template_re.search(summary)):
            old = summary
            def fn(d, new=new):
                d["entity"]["summary"] = new
                d["entity"]["proofread"] = {
                    "at": "2026-12-22", "reader": "テイルズウィーバーのユーザー",
                    "basis": "既存本文・入手方法・属性の範囲で校正（事実の追加なし）",
                    "status": "reviewed"}
            if update(item, fn):
                stats["answer14-proofread"] += 1
                hp = item[1]
                if hp.exists() and old:
                    ht = hp.read_text(encoding="utf-8", errors="ignore")
                    if html_mod.escape(old) in ht:
                        hp.write_text(ht.replace(html_mod.escape(old),
                                                 html_mod.escape(new), 1),
                                      encoding="utf-8")

    # ============ 回答13: 公式裏付け状態を全件へ明記 ============
    # 公式告知の全件索引は未構築のため、既存公式出典の有無で状態を分け、
    # 無いものは「Tale Wiki基準」と明記する。索引構築後に再照合する。
    for item in list(ents):
        d = item[2]; e = d["entity"]
        sources = e.get("sources") or []
        has_official = any(
            isinstance(s, dict) and (s.get("type") == "official"
                                     or "nexon.co.jp" in (s.get("url") or ""))
            for s in sources)
        check = {
            "status": "confirmed" if has_official else "talewiki-basis",
            "indexVersion": "既存公式出典のみ（公式告知の全件索引は未構築）",
            "checkedAt": "2026-12-22",
            "note": ("公式出典あり" if has_official else
                     "公式告知索引で未照合のため、Tale Wiki"
                     "（2026-11-04クロール）を基準とする"),
        }
        def fn(d, check=check):
            d["entity"]["officialCheck"] = check
        if update(item, fn):
            stats["answer13-official" if has_official
                  else "answer13-talewiki"] += 1

    print(json.dumps({"changed": changed, "stats": dict(stats)},
                     ensure_ascii=False))
    return ents, by, get, update, ensure_entity, stats


if __name__ == "__main__":
    main()
