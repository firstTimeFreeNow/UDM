#!/usr/bin/env python3
"""知識内容の深さ横断監査（2026-12-22、PixelWatch指示）の修正（冪等）。

方針: 裏が取れるものだけ直し、取れないものは gaps と質問一覧へ。
記録は knowledge-depth-audit-2026-12-22.md / questions-for-pixelwatch-2026-12-22.md。
プッシュはしない。
"""
import html as html_mod, json
from pathlib import Path
import apply_accuracy_audit as acc

import os
_KNOWLEDGE_DIR = Path(os.environ.get("TALWIKI_KNOWLEDGE_DIR")
                      or Path(__file__).resolve().parents[2] / "build" / "knowledge")
HERE = _KNOWLEDGE_DIR
VIEWS = HERE / "views"
OFF = acc.OFFICIAL
SRC = {
 "2025-12-23": OFF["2025-12-23"],
 "siena": {"name": "公式 開発者ノート「シエナのオーラ」", "type": "official",
           "url": "http://talesweaver.nexon.co.jp/notice/notice.aspx?no=154810&p=5"},
 "vesperia": {"name": "公式 コラボ宝箱「凛々の明星」販売開始（2024-10-23）",
              "type": "official",
              "url": "http://talesweaver.nexon.co.jp/notice/notice.aspx?no=153570&p=3"},
 "yorokobi": {"name": "公式 2026-04-01アップデート（喜びの残像）", "type": "official",
              "url": "http://talesweaver.nexon.co.jp/notice/notice.aspx?no=154957&p=3"},
 "rubicona": {"name": "公式 2024-08-28アップデート（ルビコナ前半）", "type": "official",
              "url": "http://talesweaver.nexon.co.jp/notice/notice.aspx?no=153511&p=2"},
 "relic": {"name": "公式 開発者ノート 古代レリックの聖域（2025-08-13）",
           "type": "official",
           "url": "https://talesweaver.nexon.co.jp:443/notice/newest.aspx?no=154814&p=2"},
 "talewiki": {"name": "Tale Wiki（クロール 2026-11-04）", "type": "talewiki",
              "snapshot": "2026-11-04"},
}

def write_entity(typ, slug, entity, sections, gaps):
    jf = VIEWS / typ / f"{slug}.json"
    hf = VIEWS / typ / f"{slug}.html"
    d = {"entity": entity, "sections": sections, "relations": [], "gaps": gaps}
    jf.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    body = ""
    for h, blocks in sections.items():
        body += f"<h2>{html_mod.escape(h)}</h2>"
        for b in blocks:
            if b.get("text"):
                body += f"<p>{html_mod.escape(b['text'])}</p>"
            if b.get("table"):
                rows = "".join("<tr>" + "".join(
                    f"<td>{html_mod.escape(str(c))}</td>" for c in r) + "</tr>"
                    for r in b["table"])
                body += f"<table>{rows}</table>"
    hf.write_text(
        '<!DOCTYPE html>\n<html lang="ja"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{html_mod.escape(entity['name'])}</title></head><body>"
        f"<div class=\"wrap\"><h1>{html_mod.escape(entity['name'])}</h1>"
        f"<p>{html_mod.escape(entity['summary'])}</p>{body}</div></body></html>\n",
        encoding="utf-8")
    return jf, hf, d

def sec(*texts):
    return [{"sub": "", "text": t} for t in texts]

def main():
    ents = acc.load()
    by = {}
    for item in ents:
        e = item[2]["entity"]
        by.setdefault((e.get("type"), e["name"]), []).append(item)
    changed = 0

    def get(typ, name):
        hits = by.get((typ, name)) or []
        return hits[0] if hits else None

    def save(item):
        nonlocal changed
        item[0].write_text(json.dumps(item[2], ensure_ascii=False, indent=1),
                           encoding="utf-8")
        changed += 1

    def ensure(typ, slug, entity, sections, gaps):
        nonlocal changed
        if get(typ, entity["name"]):
            return
        item = list(write_entity(typ, slug, entity, sections, gaps))
        ents.append(item)
        by.setdefault((typ, entity["name"]), []).append(item)
        changed += 1

    # --- 1. コラボ装備の集約実体（個別582件はあるが集約が無かった） ---
    ensure("system", "system-collab-equipment", {
        "id": "system:collab-equipment", "type": "system", "name": "コラボ装備",
        "aliases": ["タイアップ装備", "コラボ武器", "コラボ防具"],
        "summary": "他作品とのコラボ／タイアップで実装された装備の総称。個別装備は"
                   "知識ビューに582件あり、性能・入手元（コラボ宝箱等）を持つ。"
                   "現行帯で主能力が高いのはダンジョン飯とテイルズ オブ ヴェスペリア"
                   "（武器の主能力上限380、鎧の物防上限380）。コラボ装備には"
                   "シエナのオーラを発現できる。",
        "freshness": "現行", "reach": "主流層",
        "sources": [SRC["talewiki"], SRC["siena"], SRC["vesperia"]],
        "accuracyAudit": "2026-12-22 知識内容の深さ監査で集約実体化",
    }, {
        "概要": sec(
            "コラボ装備は、他作品とのコラボレーション／タイアップを記念して実装された"
            "武器・防具・アクセサリーです。入手は主に期間限定のコラボ宝箱（ランダム型"
            "宝箱）で、販売期間を過ぎたものは取引で入手する形になります。個別装備の"
            "性能と入手元は各装備の知識ビューにあります。",
            "シエナのオーラは、イベントで獲得した装備には発現できませんが、コラボ装備"
            "には発現できます（装備レベル310以上、対象部位のみ）。このため、基礎性能が"
            "現行帯に届くコラボ装備は、オーラ増幅込みで実用候補になります。"),
        "シリーズ別の規模と主能力の上限": [
            {"sub": "", "table": [
                ["コラボ先", "個別装備数", "主能力の上限（武器・鎧）", "代表例"],
                ["テイルズ オブ ヴェスペリア", "44", "380", "＜凛々の明星＞のトーテム（魔攻340-380）、＜凛々の明星＞のハンドランチャー（突き360-380）"],
                ["ダンジョン飯", "28", "380", "ライオスの鎧（物防350-380）、アンブロシア(スタッフ)（魔攻355-375）"],
                ["スレイヤーズ", "42", "360", "ガウリイの鎧（物防330-360）、ゼロスの杖(魔杖)（魔攻340-360）"],
                ["ログ・ホライズン", "25", "360", "新皇の武者鎧（物防330-360）、滅びたる翼の白杖（魔攻330-360）"],
                ["ぼのぼの", "36", "262", "ぼのぼのの森のお土産(ハンドランチャー)（突き252-262）"],
                ["小林さんちのメイドラゴン", "16", "255", "エルマの三叉槍（突き245-255）"],
                ["痛いのは嫌なので防御力に極振りしたいと思います。", "40", "237", "黒薔薇ノ鎧"],
                ["けものフレンズ", "27", "214", "フェネックのせーたー（物防202-214）"],
            ]},
            {"sub": "", "text":
             "上表は知識ビュー内の個別装備（コラボ／タイアップ言及582件）から集計した"
             "もので、主能力は突き・斬り・魔攻・物防・魔防の上限値です。部位や職で"
             "比較軸が変わるため、「最も強いコラボ装備」は部位ごとに見る必要があります。"
             "武器の与ダメージ+3%、鎧の被ダメージ-3%といった装備時効果は、現行帯の"
             "シリーズで共通して見られます。"},
        ],
        "入手方法": sec(
            "主にコラボ期間中のランダム型宝箱から獲得します。例として『テイルズ オブ "
            "ヴェスペリア』コラボ宝箱「凛々の明星」は2024年10月23日から11月20日まで"
            "販売され、装備アイテムは交換取引可・ルーン倉庫可・TOM取引不可でした。"
            "販売終了後は取引での入手が中心になります。"),
    }, [
        "シリーズごとの販売時期・宝箱名・取引属性は、ヴェスペリア以外は公式告知で"
        "未確認（2026-12-22監査）。個別装備の入手元表記はTale Wiki由来。",
        "公式告知に「ＳＡ」付きの装備名（例：明星弐号(細剣)ＳＡ）が並ぶが、知識ビューに"
        "ＳＡ版の実体は無く、無印との違い（シエナのオーラ可否等）は未確認。",
        "部位・職別の最強判定は、基礎性能だけでなくオーラ・付加オプション込みの"
        "実測が必要で未判定。",
    ])

    # --- 2. 欠損していたコンテンツ実体 ---
    ensure("content", "content-yorokobi-no-zanzou", {
        "id": "content:yorokobi-no-zanzou", "type": "content", "name": "喜びの残像",
        "aliases": [],
        "summary": "ゆがんだ村から入場するソロのボスコンテンツ。参加条件はエタの意志51以上、"
                   "ルビコナテシスコア合計60以上、装備能力値3,500以上（MR3,850以上、"
                   "複合5,500以上）。最上位層。",
        "freshness": "現行", "reach": "最上位層",
        "sources": [SRC["yorokobi"], SRC["talewiki"]],
        "accuracyAudit": "2026-12-22 知識内容の深さ監査で実体化（欠損）",
    }, {
        "入場条件": sec(
            "喜びの残像は2026年4月1日に実装された、ゆがんだ村から入場するソロ向けの"
            "ボスコンテンツです。参加条件はエタの意志51以上、ルビコナテシスコア合計60以上、"
            "装備能力値3,500以上（MRは3,850以上、複合は5,500以上）です。"),
        "報酬": sec(
            "「喜びのレイティア報酬ボックス」の開封ランダム枠にエオニス・ラピス1個が"
            "含まれ、取引可・ルーン倉庫可と公式に明記されています。"),
    }, ["週間／日次回数、制限時間、報酬の全容は未確認（2026-12-22監査）。"])

    for slug, name, cond, quest in [
        ("content-wazurawashii-ikari", "煩わしい怒り",
         "Lv310以上、3次覚醒・1次極限、装備能力値1,000以上（MR1,180以上、複合1,750以上）。"
         "エタの意志の要求はありません", "[外伝6] 怒りのアレクト"),
        ("content-akogare-no-tanoshimi", "憧れの楽しみ",
         "Lv310以上、ルーンLv30以上、4次覚醒・2次極限、装備能力値1,250以上"
         "（MR1,450以上、複合2,000以上）。エタの意志の要求はありません",
         "[外伝6] 楽しみのクラモール"),
    ]:
        ensure("content", slug, {
            "id": f"content:{slug}", "type": "content", "name": name, "aliases": [],
            "summary": f"ルビコナ(Dungeon)のソロコンテンツ。参加条件は{cond}。主流層で、"
                       "最上位層ではありません。",
            "freshness": "現行", "reach": "主流層",
            "sources": [SRC["rubicona"], SRC["talewiki"]],
            "accuracyAudit": "2026-12-22 知識内容の深さ監査で実体化（欠損）",
        }, {
            "入場条件": sec(
                f"{name}は八色鳥の丘から挑戦するルビコナ(Dungeon)のソロコンテンツです。"
                f"クエスト「{quest}」をクリアするとポータルが表示されます。"
                f"参加条件は{cond}です。進行はミッションマップとボスマップの繰り返しで、"
                "八色鳥の丘エネルギーを消費します（煩わしい怒り／憧れの楽しみ共通）。"),
        }, ["報酬の現行全容は未確認（2026-12-22監査）。"])

    for slug, name, boss, n_cond, h_cond, reward in [
        ("content-tsuijuu-suru-yorokobi", "追従する喜び", "レイティア",
         "エタの意志41以上、装備能力値3,100以上（MR3,500以上、複合4,900以上）",
         "エタの意志61以上、ルビコナテシスコア120以上、装備能力値3,900以上"
         "（MR4,000以上、複合5,900以上）",
         "セイクリッド装備の製作材料（ノーマル）、改・セイクリッドへのアップグレード"
         "材料（ハード専用アイテム）"),
        ("content-mitsumeru-kanashimi", "見つめる悲しみ", "設計者",
         "エタの意志41以上、ルビコナテシスコア60以上、装備能力値3,100以上"
         "（MR3,500以上、複合4,900以上）",
         "エタの意志61以上、ルビコナテシスコア210以上、装備能力値3,900以上"
         "（MR4,000以上、複合5,900以上）",
         "セイクリッド装備の製作材料（ノーマル）、改・セイクリッドへのアップグレード"
         "材料（ハード専用アイテム）、テネブリス完成品（ハード）"),
    ]:
        ensure("content", slug, {
            "id": f"content:{slug}", "type": "content", "name": name, "aliases": [],
            "summary": f"ゆがんだ村のボス戦（{boss}）。1〜4人、1 NEXON IDにつき1日1回"
                       f"（ノーマル／ハード共通）。ノーマルは{n_cond}、ハードは{h_cond}。"
                       "最上位層。",
            "freshness": "現行", "reach": "最上位層",
            "sources": [SRC["2025-12-23"], SRC["talewiki"]],
            "accuracyAudit": "2026-12-22 知識内容の深さ監査で実体化（欠損）",
        }, {
            "入場条件": sec(
                f"{name}は、クエスト「[外伝6] 旧友の遺品」完了後にゆがんだ村から挑戦する"
                f"ボス戦で、ボスは{boss}です。参加人数は1〜4人、入場は1 NEXON IDにつき"
                "1日1回で、ノーマルとハードで回数を共有します（追加TP2回）。"
                f"ノーマルの参加条件は{n_cond}、ハードは{h_cond}です。"
                "条件の数値はTale Wikiの参加条件表によるもので、公式告知本文には"
                "数値条件の提示がありません。"),
            "報酬": sec(f"主な報酬は{reward}です。"),
        }, ["報酬ボックスにエオニス・ラピスが含まれるかは公式告知で未確認"
            "（2026-12-22監査）。確認済みなのは喜びの残像の報酬ボックス。"])

    # --- 3. summaryが転記・断片のままの代表実体を直す ---
    summaries = {
        ("content", "ルビコナ(Dungeon)"):
            "八色鳥の丘から挑戦するソロコンテンツ「煩わしい怒り」「憧れの楽しみ」の総称。"
            "エタの意志の要求は無く、装備能力値1,000〜1,250以上が目安。主流層で、"
            "最上位層ではありません。",
        ("content", "古代レリックの聖域"):
            "Lv310・ソロで難易度1〜20を自由に選べるコンテンツ。難易度11〜13は"
            "アフェティリア（ハード）相当、14〜16は最後の決戦相当、17〜20は"
            "アフェティリア（EX）相当で、最上位相当なのは17〜20のみです。",
        ("system", "シエナのオーラ"):
            "装備レベル310以上の武器・鎧・盾・兜・頭・体・手・脚に発現できる装備強化"
            "システム。イベント装備には発現できないがコラボ装備には発現できる。"
            "増幅は最大10段階で、3・7・10段階で追加オプションが付く。",
        ("content", "ゆがんだ村ボス戦"):
            "ゆがんだ村のボス戦「追従する喜び」（レイティア）と「見つめる悲しみ」（設計者）"
            "の総称。ノーマルはエタの意志41以上、ハードは61以上。最上位層。",
        ("content", "最後の決戦"):
            "Lv310、5次覚醒・2次極限、ルーン40、エタの意志21以上、エクリプステシスコア"
            "300以上、装備能力値2,500以上（MR2,700以上）で挑戦するボスコンテンツ。"
            "最上位層。",
        ("content", "異界の峡谷防衛戦"):
            "喪失の島から入場する防衛コンテンツ。条件は最後の決戦と同水準で、"
            "エタの意志21以上、エクリプステシスコア300以上、装備能力値2,500以上"
            "（MR2,700以上）。最上位層。",
    }
    for (typ, name), summary in summaries.items():
        item = get(typ, name)
        if item and item[2]["entity"].get("summary") != summary:
            item[2]["entity"]["summary"] = summary
            save(item)
    item = get("content", "古代レリックの聖域")
    if item:
        e = item[2]["entity"]
        before = json.dumps(item[2], ensure_ascii=False, sort_keys=True)
        acc.add_source(e, SRC["relic"])
        acc.add_gap(item[2], "実用度タグは最上位層だが、最上位相当は難易度17〜20のみ。"
                             "タグを難易度帯で分けるかは未判定（2026-12-22監査）")
        if json.dumps(item[2], ensure_ascii=False, sort_keys=True) != before:
            save(item)

    # --- 4. エオニス・ラピスの断定を経路別に弱める ---
    item = get("item", "エオニス・ラピス")
    if item:
        d = item[2]; e = d["entity"]
        before_eonis = json.dumps(d, ensure_ascii=False, sort_keys=True)
        acq = [
            "アフェティリアの報酬抽選対象としてごく低確率で入手できる"
            "（ノーマルの各ボスの持ち物袋、ハード報酬ボックス）。確率は未確認。",
            "シオカンヘイム報酬袋のランダム獲得一覧に含まれる（公式2024-03-27）。",
            "喜びの残像の「喜びのレイティア報酬ボックス」の開封ランダム枠に1個含まれ、"
            "取引可・ルーン倉庫可と公式に明記されている（公式2026-04-01）。",
            "エオニス・ラピスの破片10,000個との交換で1個入手できる。交換で獲得する分は"
            "テイルズID帰属で、帰属解除はできない。",
            "ランダム型宝箱（課金箱）のレア枠に入ることがある。取引可否は箱ごとに異なり、"
            "2024年頃の箱では取引可、2026-12-02のゼリーキングボックスでは取引不可・"
            "帰属解除不可だった。確率は日本版では開示されていない。",
            "取引可能な分はオープンマーケット（NP建て）やSEED取引で購入できる。"
            "相場は約12万NP／約4,500億SEED（2026-12-10観測、変動あり）。",
        ]
        d["acquisition"] = [{"method": m, "freshness": "現行"} for m in acq]
        texts = [
            "実際のゲームでは、エオニス・ラピスはエタ20から21への突破に1個必要で、"
            "ここが最も大きな金銭的関門になっています。入手経路は、アフェティリア等の"
            "コンテンツでのごく低確率の入手、課金箱、破片10,000個との交換などです。",
            "取引可否はアイテム名ではなく入手経路と帰属状態で決まります。喜びの残像の"
            "報酬ボックス産は取引可と公式に明記され、相場が存在します。一方、破片交換産と"
            "一部の課金箱産は帰属・取引不可です。",
            "相場は約12万NP／約4,500億SEED（2026-12-10観測）です。物差しは1NP＝1円、"
            "10,000NP＝500億SEEDで、換算では約6,000億SEED相当になりますが、観測値とは"
            "分けて扱います。週間SEED上限（基礎60億）で貯めるには現実的でない額です。",
            "2026年12月2日から、テイルズIDに帰属したエオニス・ラピスには"
            "「テイルズID帰属解除呪文書」を使用できません。帰属していないものの取引まで"
            "無くなったわけではありません。",
        ]
        acc.set_section(d, "入手方法と相場", texts)
        acc.set_section(d, "入手方法", acq)
        acc.add_gap(d, "追従する喜び／見つめる悲しみの報酬ボックスにエオニス・ラピスが"
                       "含まれるかは公式告知で未確認（2026-12-22監査）")
        acc.add_gap(d, "エタ21・41到達時の要求個数（1個／3個）は個人記事とPixelWatch提供"
                       "によるもので、公式表で確認済みなのは80到達3個・90/100到達各5個")
        if json.dumps(d, ensure_ascii=False, sort_keys=True) != before_eonis:
            save(item)
            acc.patch_html(item[1], "入手方法と相場", texts, [OFF["2026-12-02"]["url"]])

    print(f"knowledge depth audit applied: changed={changed} entities={len(ents)}")

if __name__ == "__main__":
    main()
