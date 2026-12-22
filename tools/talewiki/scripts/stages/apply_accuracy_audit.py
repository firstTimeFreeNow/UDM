#!/usr/bin/env python3
"""知識精度横断監査（2026-12-22）の修正を知識ビューへ反映する（冪等）。

根拠は accuracy-audit-2026-12-22.md。公式告知で裏が取れた改修
（2025-08-27 / 2025-12-23 / 2026-06-17 / 2026-09-02 / 2026-11-18 / 2026-12-02）
の未反映、タグ不整合、入手経路・相場の欠落を直す。
裏が取れないものは断定せず gaps（内部記録）へ落とす。
JSON と HTML の両方を更新する。プッシュはしない。
"""
import glob, html as html_mod, json, re
from pathlib import Path

import os
_KNOWLEDGE_DIR = Path(os.environ.get("TALWIKI_KNOWLEDGE_DIR")
                      or Path(__file__).resolve().parents[2] / "build" / "knowledge")
HERE = _KNOWLEDGE_DIR
VIEWS = HERE / "views"
OFFICIAL = {
    "2025-08-27": {"name": "公式 2025-08-27アップデート", "type": "official",
                   "url": "http://talesweaver.nexon.co.jp/notice/update.aspx?no=154820&p=4"},
    "2025-12-23": {"name": "公式 2025-12-23アップデート", "type": "official",
                   "url": "http://talesweaver.nexon.co.jp/notice/update.aspx?no=154901&p=3"},
    "2026-06-17": {"name": "公式 2026-06-17アップデート", "type": "official",
                   "url": "https://talesweaver.nexon.co.jp/notice/update.aspx?no=155031"},
    "2026-09-02": {"name": "公式 2026-09-02アップデート", "type": "official",
                   "url": "http://talesweaver.nexon.co.jp/notice/update.aspx?no=155082"},
    "2026-11-18": {"name": "公式 2026-11-18アップデート", "type": "official",
                   "url": "http://talesweaver.nexon.co.jp/notice/newest.aspx?no=155137"},
    "2026-12-02": {"name": "公式 2026-12-02アップデート", "type": "official",
                   "url": "http://talesweaver.nexon.co.jp/notice/newest.aspx?no=155147"},
}

def load():
    out = []
    for f in sorted(glob.glob(str(VIEWS / "*" / "*.json"))):
        p = Path(f)
        if p.name in ("index.json", "quests.json", "archive.json", "recipes.json"):
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        e = d.get("entity") if isinstance(d, dict) else None
        if isinstance(e, dict) and e.get("name"):
            hp = p.with_suffix(".html")
            if not hp.exists():
                cand = Path(str(p).replace(".json", "-view.html"))
                hp = cand if cand.exists() else hp
            out.append([p, hp, d])
    return out

def add_source(e, src):
    srcs = e.setdefault("sources", [])
    if not any(s.get("name") == src["name"] for s in srcs if isinstance(s, dict)):
        srcs.append(dict(src))

def add_gap(d, gap):
    gaps = d.setdefault("gaps", [])
    if gap not in gaps:
        gaps.append(gap)

def set_section(d, heading, texts):
    secs = d.setdefault("sections", {})
    secs[heading] = [{"sub": "", "text": t} for t in texts]

def html_card(heading, texts, urls):
    body = "".join(f"<p>{html_mod.escape(t)}</p>" for t in texts)
    src = "、".join(f'<a href="{u}">出典</a>' for u in urls)
    return (f'<!-- accuracy-audit:start:{heading} -->'
            f'<div class="card"><h2>{html_mod.escape(heading)}</h2>{body}'
            f'<p class="src">{src}</p></div>'
            f'<!-- accuracy-audit:end:{heading} -->')

def patch_html(hp, heading, texts, urls):
    if not hp.exists():
        return
    text = hp.read_text(encoding="utf-8", errors="ignore")
    text = re.sub(r"<!-- accuracy-audit:start:" + re.escape(heading) +
                  r" -->.*?<!-- accuracy-audit:end:" + re.escape(heading) + r" -->",
                  "", text, flags=re.S)
    card = html_card(heading, texts, urls)
    anchor = "<!-- cross-links:start -->"
    if anchor in text:
        text = text.replace(anchor, card + anchor, 1)
    elif "</div></body>" in text:
        text = text.replace("</div></body>", card + "</div></body>", 1)
    else:
        text += card
    hp.write_text(text, encoding="utf-8")

MOJIBAKE = [
    ("ジェネロ�ジェマ", "ジェネロ・ジェマ"),
    ("MOBは�て", "MOBは全て"),
    ("（��器）", "（武器）"),
    ("���ークロン", "アークロン"),
    ("深層Ⅰ〜Ⅲ�", "深層Ⅰ〜Ⅲに"),
]

def fix_mojibake(obj):
    if isinstance(obj, str):
        s = obj
        for a, b in MOJIBAKE:
            s = s.replace(a, b)
        return s
    if isinstance(obj, list):
        return [fix_mojibake(x) for x in obj]
    if isinstance(obj, dict):
        return {k: fix_mojibake(v) for k, v in obj.items()}
    return obj

def main():
    ents = load()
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
        p, hp, d = item
        p.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        changed += 1

    # --- 1. 装備系列の鮮度・実用度タグ不整合 ---
    # セイクリッド/改・セイクリッド/テネブリスは2025-12-23実装の現行最上位装備。
    # エクリプス/アビス/アクィルスは現行の進化系列（主流層）。
    series = [
        ("セイクリッド", "現行", "最上位層", "2025-12-23"),
        ("テネブリス", "現行", "最上位層", "2025-12-23"),
        ("エクリプス", "現行", None, None),
        ("アビス", "現行", None, None),
        ("アクィルス", "現行", None, None),
    ]
    for item in ents:
        e = item[2]["entity"]
        if e.get("type") != "item":
            continue
        name = e["name"].lstrip("†‡")
        for kw, fresh, reach, date in series:
            if name.startswith(kw) or name.startswith("改・" + kw):
                if e.get("freshness") != fresh or (reach and e.get("reach") != reach):
                    e["freshness"] = fresh
                    if reach:
                        e["reach"] = reach
                    e["accuracyAudit"] = "2026-12-22 精度横断監査でタグ修正"
                    if date:
                        add_source(e, OFFICIAL[date])
                    save(item)
                break

    # --- 2. エターナルフロア実体（欠損）を作成 ---
    if not get("content", "エターナルフロア"):
        d = {
            "entity": {
                "id": "content:eternal-floor", "type": "content",
                "name": "エターナルフロア", "sourceName": "ミニゲーム/エターナルフロア",
                "summary": "アークロン要塞のNPC「リラ」から入場する週単位のソロコンテンツ。"
                           "ボス討伐でアークロン勲章2,000個、特別モンスター討伐で"
                           "アークロン勲章1,000～10,000個を獲得できる。",
                "freshness": "現行", "reach": "主流層", "aliases": [],
                "sources": [OFFICIAL["2026-09-02"],
                            {"name": "公式 2023-08-23アップデート（実装時）",
                             "type": "official",
                             "url": "https://talesweaver.nexon.co.jp/notice/update.aspx?no=152160"}],
                "accuracyAudit": "2026-12-22 精度横断監査で実体化（欠損）",
            },
            "sections": {
                "概要": [{"sub": "", "text":
                    "エターナルフロアはアークロン要塞のNPC「リラ」のメニューから入場する"
                    "コンテンツです。2026年9月2日の改修で、繰り返しミッション中心の形から"
                    "週単位のソロコンテンツへ変更されました。入場は1 NEXON IDにつき週10回までです。"}],
                "報酬（2026-09-02改修後）": [{"sub": "", "text":
                    "ボス出現時に20%の確率で特別モンスターが出現します。"
                    "特別モンスター討伐でアークロン勲章1,000～10,000個、40%の確率で"
                    "アークロン激闘の証5個を獲得します。ボス討伐でアークロン勲章2,000個、"
                    "25%の確率でアークロン激闘の証2個を獲得します。"
                    "特別モンスターの報酬は週10回まで獲得できます。"}],
            },
            "relations": [], "gaps": [
                "入場条件の現行値は2026-09-02公式告知に未掲載。実装時（2023-08-23）は"
                "4次覚醒・2次極限・オーバースキルLv4・シャープネスビジョンLv5・ルーンLv30、"
                "装備能力値1,100以上（MR1,300以上、複合1,850以上）。現行値かは未確認。"],
        }
        jf = VIEWS / "content" / "content-eternal-floor.json"
        hf = VIEWS / "content" / "content-eternal-floor.html"
        jf.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        body = "".join(f"<h2>{html_mod.escape(h)}</h2>" +
                       "".join(f"<p>{html_mod.escape(b['text'])}</p>" for b in blocks)
                       for h, blocks in d["sections"].items())
        hf.write_text(
            '<!DOCTYPE html>\n<html lang="ja"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>エターナルフロア</title></head><body><div class=\"wrap\">"
            f"<h1>エターナルフロア</h1><p>{html_mod.escape(d['entity']['summary'])}</p>"
            f"{body}</div></body></html>\n", encoding="utf-8")
        ents.append([jf, hf, d])
        by.setdefault(("content", "エターナルフロア"), []).append([jf, hf, d])
        changed += 1

    # 旧仕様の数値を表示本文に残さない（否定文でもRAGが拾うため）
    for typ, name in [("content","エターナルフロア"),("content","エターナルケーブ"),
                      ("item","アークロン勲章")]:
        item = get(typ, name)
        if item:
            d = item[2]
            for heading, blocks in list((d.get("sections") or {}).items()):
                for b in blocks or []:
                    if isinstance(b, dict) and isinstance(b.get("text"), str):
                        if "1日最大" in b["text"]:
                            b["text"] = re.sub(r"改修前の[^。]*現行仕様ではありません。", "", b["text"])
                        # 旧仕様の削除注記はビューに出さない（現行情報のみ）
                        b["text"] = b["text"].replace(
                            "2026年9月2日の改修で週単位のソロコンテンツに変更され、"
                            "ミッションは削除されました。", "週単位のソロコンテンツです。")
                        b["text"] = b["text"].replace("ミッションは削除されました。", "")
            save(item)
            hp = item[1]
            if hp.exists():
                ht = hp.read_text(encoding="utf-8", errors="ignore")
                ht = re.sub(r"改修前の[^<]*現行仕様ではありません。", "", ht)
                ht = ht.replace(
                    "2026年9月2日の改修で週単位のソロコンテンツに変更され、"
                    "ミッションは削除されました。", "週単位のソロコンテンツです。")
                ht = ht.replace("ミッションは削除されました。", "")
                hp.write_text(ht, encoding="utf-8")

    # --- 3. 個別修正 ---
    patches = []

    # アークロン勲章: エターナルフロア改修後の入手量を明記
    item = get("item", "アークロン勲章")
    if item:
        p, hp, d = item; e = d["entity"]
        e["summary"] = ("アビスやエターナルフロア等で獲得する勲章。エターナルフロアでは"
                        "ボス討伐で2,000個、特別モンスター討伐で1,000～10,000個を獲得できる"
                        "（2026-09-02改修後）。アークロン激闘の証との交換に使う。")
        acq = d.setdefault("acquisition", [])
        methods = [a.get("method") for a in acq if isinstance(a, dict)]
        for m in ["エターナルフロアのボス討伐で2,000個、特別モンスター討伐で1,000～10,000個"
                  "（週10回まで、2026-09-02改修後）",
                  "アークロン地下要塞の突発クエスト、次元の隙間（地下要塞の亡霊）の固定報酬50個"]:
            if m not in methods:
                acq.append({"method": m, "freshness": "現行",
                            "source": "公式 2026-09-02アップデート"})
        add_source(e, OFFICIAL["2026-09-02"]); add_source(e, OFFICIAL["2025-08-27"])
        texts = [e["summary"],
                 "2025年8月27日の簡素化では、マーキュリアル洞窟のルミナス、アビスボス戦深層、"
                 "アビスコアマスターダンジョンからのアークロン勲章の支給量が2倍になりました。"]
        set_section(d, "入手方法（改修後）", texts)
        save(item); patch_html(hp, "入手方法（改修後）", texts, [OFFICIAL["2026-09-02"]["url"]])

    # エターナルケーブ: 旧・日次上限を現行の週10回へ
    item = get("content", "エターナルケーブ")
    if item:
        p, hp, d = item; e = d["entity"]
        e["reach"] = "主流層"
        e["summary"] = ("リンゴの島のNPC「祭司長」から入場する週単位のソロコンテンツ。"
                        "ボス討伐でプシーキーの痕跡とエターナルケーブ報酬ボックスを獲得できる。"
                        "入場は1 NEXON IDにつき週10回まで（2026-09-02改修後）。")
        texts = ["週単位のソロコンテンツです。"
                 "入場は1 NEXON IDにつき週10回までで、特別モンスターの報酬も週10回まで獲得できます。"
                 "プシーキーの痕跡1,000個でプシーキーの破片1種と交換できます。"]
        set_section(d, "報酬（2026-09-02改修後）", texts)
        # 旧報酬セクションの日次表記を除去
        secs = d.get("sections") or {}
        if "報酬" in secs:
            secs["報酬"] = [b for b in secs["報酬"]
                            if "1日最大" not in json.dumps(b, ensure_ascii=False)]
            if not secs["報酬"]:
                del secs["報酬"]
        add_source(e, OFFICIAL["2026-09-02"])
        save(item); patch_html(hp, "報酬（2026-09-02改修後）", texts, [OFFICIAL["2026-09-02"]["url"]])

    # エオニス・ラピス: 入手経路・相場・帰属
    item = get("item", "エオニス・ラピス")
    if item:
        p, hp, d = item; e = d["entity"]
        e["reach"] = "主流層"
        e["summary"] = ("エタの意志の突破に必要なレアアイテム（20→21で1個、40→41・60→61・"
                        "80→81で各3個、90→91で5個）。アフェティリア等のコンテンツでの"
                        "ごく低確率の入手、課金箱、エオニス・ラピスの破片10,000個との交換などの"
                        "経路がある。相場は約12万NP／約4,500億SEED（2026-12-10観測）。")
        acq = []
        for m in ["アフェティリアの報酬抽選対象としてごく低確率で入手できる（ノーマルの各ボスの持ち物袋、ハード報酬ボックス、EX宝箱）。",
                  "エクリプスボス討伐戦の報酬で、わずかな確率で手に入る可能性がある。",
                  "マティアの秘密空間の「祈願の箱」、最後の決戦の「偽・月の女王の軍の宝箱」、ルビコナ(Dungeon)・八色鳥の夢の報酬、ゆがんだ村ボス戦のレイティア／設計者報酬ボックス、喜びの残像の「喜びのレイティア報酬ボックス」など、現行コンテンツの報酬ボックスの抽選対象としてごく低確率で入手できる。",
                  "エオニス・ラピスの破片10,000個との交換で1個入手できる。交換で獲得する分はテイルズID帰属で、帰属解除はできない。",
                  "ランダム型宝箱（課金箱）のレア枠に入ることがある。課金箱由来の分は交換取引・TOM取引不可で帰属解除もできない。確率は日本版では開示されていない。",
                  "取引可能な分はオープンマーケット（NP建て）やSEED取引で購入できる。相場は約12万NP／約4,500億SEED（2026-12-10観測、変動あり）。"]:
            acq.append({"method": m, "freshness": "現行"})
        d["acquisition"] = acq
        texts = ["実際のゲームでは、エオニス・ラピスはエタ20から21への突破に1個必要で、"
                 "ここが最も大きな金銭的関門になっています。入手経路は、アフェティリア等の"
                 "コンテンツでのごく低確率の入手、課金箱、破片10,000個との交換などです。",
                 "相場は約12万NP／約4,500億SEED（2026-12-10観測）です。物差しは1NP＝1円、"
                 "10,000NP＝500億SEEDで、換算では約6,000億SEED相当になりますが、観測値とは"
                 "分けて扱います。週間SEED上限（基礎60億）で貯めるには現実的でない額です。",
                 "2026年12月2日から、テイルズIDに帰属したエオニス・ラピスには"
                 "「テイルズID帰属解除呪文書」を使用できません。帰属していないものの取引まで"
                 "無くなったわけではありません。"]
        set_section(d, "入手方法と相場", texts)
        set_section(d, "入手方法", [a["method"] for a in acq])
        add_source(e, OFFICIAL["2026-12-02"])
        add_source(e, {"name": "PixelWatch提供（相場観測 2026-12-10）", "type": "user-provided"})
        save(item); patch_html(hp, "入手方法と相場", texts, [OFFICIAL["2026-12-02"]["url"]])

    # 感情隔離室: 韓国版数値を表示本文から外す
    item = get("content", "感情隔離室")
    if item:
        p, hp, d = item; e = d["entity"]
        for note in e.get("contextNotes") or []:
            if isinstance(note, dict) and "エタ65以上" in (note.get("body") or ""):
                note["body"] = note["body"].replace(
                    "エタ65以上の追加の週課になるという評価があります。",
                    "要求が高い追加の週課になるという評価があります。")
        save(item)

    # 先行情報: 未実装・韓国先行を現行と断定しない
    item = get("system", "先行情報")
    if item:
        p, hp, d = item; e = d["entity"]
        e["freshness"] = "時期不明"
        e["summary"] = ("公式に実装が予告されている情報と、韓国サーバーでの告知・実装形態を"
                        "集めたもの。日本版の現行仕様ではなく、正式実装時に内容が変わる"
                        "可能性があります。")
        add_gap(d, "先行情報は未実装・韓国先行を含むため鮮度を時期不明とした（2026-12-22監査）")
        save(item)

    # 偉大なる守護者の証: 深層IV〜VI削除後の現行入手は未確認
    item = get("item", "偉大なる守護者の証")
    if item:
        p, hp, d = item; e = d["entity"]
        add_gap(d, "材料に深層Ⅲ,Ⅳ／深層Ⅴ,Ⅵの守護者の証が含まれるが、深層IV〜VIは"
                   "2025-08-27に削除済み。現行の入手・製作可否は未確認（2026-12-22監査）")
        texts = ["材料として深層の守護者の証が挙がっていますが、深層IV〜VIは2025年8月27日に"
                 "削除され深層I〜IIIへ簡素化されています。現在の入手・製作可否は確認できていません。"]
        set_section(d, "現行仕様との関係", texts)
        add_source(e, OFFICIAL["2025-08-27"])
        save(item); patch_html(hp, "現行仕様との関係", texts, [OFFICIAL["2025-08-27"]["url"]])

    # 異空間の旅行日誌: 削除済み[毎日]クエストへの言及
    item = get("content", "異空間の旅行日誌")
    if item:
        p, hp, d = item
        add_gap(d, "本文に[毎日]先鋒隊の軍営のボス討伐への言及があるが、同クエストは"
                   "2026-06-17に削除済み。イベントミッションの現行形態は未確認（2026-12-22監査）")
        save(item)

    # ティルカルラグ: 削除済みソウルリンク機能への言及
    item = get("content", "ティルカルラグ")
    if item:
        p, hp, d = item
        add_gap(d, "本文にガーディアンブレスへの言及があるが、ソウルリンク改編"
                   "（2026-06-17）で削除済み。現行の回避手段は未確認（2026-12-22監査）")
        save(item)

    # スルトの力の根源: 週課化済みの現行コンテンツ
    item = get("content", "スルトの力の根源")
    if item:
        p, hp, d = item; e = d["entity"]
        e["freshness"] = "現行"
        add_source(e, OFFICIAL["2026-06-17"])
        save(item)

    # インファーナル装備: 配布経路を補う
    for item in ents:
        e = item[2]["entity"]
        if e.get("type") == "item" and e["name"].lstrip("†").startswith("インファーナル"):
            d = item[2]
            acq = d.setdefault("acquisition", [])
            m = "バーニングラッシュ等の配布ボックス（真・インファーナル武器／防具ボックス）から入手"
            if m not in [a.get("method") for a in acq if isinstance(a, dict)]:
                acq.append({"method": m, "freshness": "現行",
                            "source": "公式 2026-09-02バーニングラッシュ"})
                add_source(e, {"name": "公式 バーニングラッシュ（2026-09-02）",
                               "type": "official",
                               "url": "http://talesweaver.nexon.co.jp/notice/event.aspx?no=155076"})
                save(item)

    # alias不足（地域名・通称で引けない）
    for typ, name, aliases in [("content","ルビコナ(Dungeon)",["ルビコナ"]),
                               ("content","ゆがんだ村ボス戦",["追従する喜び","見つめる悲しみ"])]:
        item = get(typ, name)
        if item:
            e = item[2]["entity"]
            cur = e.setdefault("aliases", [])
            for a in aliases:
                if a not in cur: cur.append(a)
            save(item)

    # 文字化け修正（JSON/HTML）
    for item in ents:
        p, hp, d = item
        fixed = fix_mojibake(d)
        if fixed != d:
            item[2] = fixed
            save(item)
        if hp.exists():
            t = hp.read_text(encoding="utf-8", errors="ignore")
            nt = t
            for a, b in MOJIBAKE:
                nt = nt.replace(a, b)
            if nt != t:
                hp.write_text(nt, encoding="utf-8")

    print(f"accuracy audit applied: changed={changed} entities={len(ents)}")

if __name__ == "__main__":
    main()
