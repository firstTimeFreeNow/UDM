#!/usr/bin/env python3
"""新規アイテム実体（recipe/new-item-entities.json）の分類・入手先付け。

出力:
- views/item/new-entity-classification.json（分類の正本）
- views/recipe/new-item-entities.json へ category / acquisition / existingView /
  classificationNote / gaps を追記（既存フィールドは保持）

入手先は元データで裏が取れる範囲のみ:
recipe出力 / 釣り対応表 / 採集表 / Shop店売り / 料理副産物 / 進化表の素材獲得方法 /
既存itemビューの素材獲得方法。裏が取れないものは acquisition=[] + gaps に内部記録。
表示原則どおり、旧仕様・削除済み経路（深層Ⅳ〜Ⅵ、名誉あるアークロン勲章交換）は採用しない。
"""
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from lxml import html as LH

import build_item_views as B

import os
_KNOWLEDGE_DIR = Path(os.environ.get("TALWIKI_KNOWLEDGE_DIR")
                      or Path(__file__).resolve().parents[2] / "build" / "knowledge")
ROOT = _KNOWLEDGE_DIR
RECIPE_DIR = ROOT / "views" / "recipe"
ITEM_DIR = ROOT / "views" / "item"
DATE = "2026-12-18"

recipes = {r["id"]: r for r in json.loads(
    (RECIPE_DIR / "recipes.json").read_text(encoding="utf-8"))["recipes"]}
entities = json.loads(
    (RECIPE_DIR / "new-item-entities.json").read_text(encoding="utf-8"))["entities"]


def doc_of(name):
    page = B.BY_NAME[name]
    _lines, rec = B.body_lines(page)
    return LH.fromstring(rec["bodyHtml"])


def table_rows(doc, ti):
    table = doc.xpath("//table")[ti]
    return [[" ".join(" ".join(c.itertext()).split()) for c in r.xpath("./th|./td")]
            for r in table.xpath("./tr|./tbody/tr|./thead/tr")]


# ---------- 採集表 ----------
gathering = {}  # name -> (level, maps)
doc = doc_of("Skill/ライセンススキル/採集スキル")
for level, ti in enumerate(range(1, 7), start=1):
    for row in table_rows(doc, ti)[1:]:
        if len(row) >= 2 and row[0]:
            gathering[row[0]] = (level, row[1])

# ---------- 釣り対応表 ----------
fishing = defaultdict(list)  # name -> [(bait, region)]
doc = doc_of("Skill/ライセンススキル/釣りスキル")
regions = ["ナルビク/龍泉郷/セルバス平原/クライデン平原",
           "囁きの海岸/パレンシア海岸/ウーパールーパー浜/カンタパルス",
           "白い森/酷寒の地/万年雪の山荘", "忍桜の里", "ハゼのアイランド"]
for row in table_rows(doc, 2)[3:]:
    if not row or row[0].startswith("※"):
        continue
    if row[0].isdigit():
        bait, cells = row[1], row[3:]
    else:
        bait, cells = row[0], row[2:]
    for region, cell in zip(regions, cells):
        for name in re.split(r"[､,、]", cell):
            name = name.strip()
            if name and name not in ("(不可能)", "(釣れない)"):
                fishing[name].append((bait, region))
# 釣れる魚の割合表（エサ→結果）。地域が確定できないためエサのみ記録
for ti in (4, 5):
    for row in table_rows(doc, ti)[1:]:
        if len(row) >= 2:
            for name in re.split(r"[､,、\s]+", row[1]):
                if name and name not in fishing:
                    fishing[name].append((row[0], None))
# サンスルリア地方・疑似餌
for name in ["甲殻カタツムリ", "幽霊くらげ", "アツアツ魚", "ふにゃふにゃ海草"]:
    fishing[name].append(("疑似餌", "サンスルリア地方"))

# ---------- Shop店売り ----------
shop = defaultdict(list)
page = B.BY_TITLE["Shop"]
_lines, rec = B.body_lines(page)
doc = LH.fromstring(rec["bodyHtml"])
place = shopname = ""
for el in doc.iter():
    if el.tag == "h3":
        place = " ".join(" ".join(el.itertext()).split())
    elif el.tag == "h4":
        shopname = " ".join(" ".join(el.itertext()).split())
    elif el.tag == "table":
        for row in el.xpath("./tr|./tbody/tr"):
            cells = [" ".join(" ".join(c.itertext()).split())
                     for c in row.xpath("./th|./td")]
            for i in range(len(cells) - 1):
                name, price = cells[i], cells[i + 1]
                if not name or name == "商品名" or name.startswith("⇒"):
                    continue  # ⇒はレシピ販売
                if not re.match(r"^[\d,]+$", price or ""):
                    continue
                cond = ""
                m = re.search(r"[（(]好感度([\d,]+)[）)]", name)
                if m:
                    cond = f"好感度{m.group(1)}"
                    name = re.sub(r"\s*[（(]好感度[\d,]+[）)]", "", name).strip()
                shop[name].append({"place": place, "shop": shopname,
                                    "price": price, "condition": cond})

# ---------- 料理副産物・料理素材表 ----------
byproduct = defaultdict(list)
doc = doc_of("Skill/ライセンススキル/料理スキル")
for row in table_rows(doc, 9)[1:]:
    if len(row) >= 3 and row[2]:
        byproduct[row[2]].append(row[1])

# ---------- 既存itemビュー ----------
manifest = json.loads((ITEM_DIR / "index.json").read_text(encoding="utf-8"))
existing_view = {}
for e in manifest["equipment"] + manifest["materials"]:
    existing_view[e["name"]] = e["html"]
for v in B.PSYCHE.values():
    existing_view[f"プシーキーの破片 - {v}"] = existing_view["プシーキーの破片"]
existing_view["プシーキーの破片-破壊"] = existing_view["プシーキーの破片"]

# 解析エラー17件（効果文断片・材料セル連結・参照文）と表記ゆれ4件は
# 2026-12-18にrecipe抽出側（build_quest_recipe_views.py の材料分解・
# NAME_ALIASES正規化）で修正済みのため、ここでは扱わない。
QUEST_ONLY = {"生姜クッキーの生地"}  # クエスト（取引・床置き不可）

# 現行の入手経路が元データで裏付けられた素材（明示）
EXPLICIT_ACQUISITION = {
    "月見草": ("調合素材",
               [{"kind": "コンテンツ報酬",
                 "method": "異界の峡谷防衛戦『先鋒隊部隊長』討伐のランダム報酬",
                 "source": "ミニゲーム/異界の峡谷防衛戦"},
                {"kind": "コンテンツ報酬",
                 "method": "エクリプスダンジョン（喪失の森）一般マップの共通レアドロップ",
                 "source": "ミニゲーム/エクリプスダンジョン"}]),
    "神鳥の粉": ("調合素材",
                 [{"kind": "コンテンツ報酬",
                   "method": "神鳥の塒のクリア報酬（×200〜300、難易度により×600〜1000）",
                   "source": "ミニゲーム/神鳥の塒"}]),
    # 集約表記: 個別装備のitemビューで入手方法が裏付けられるもの
    "†アクィルス(双剣)": (
        "装備（進化系列・各種）",
        [{"kind": "進化（個別装備）",
          "method": "個別装備†アクィルスクリス／†アクィルスグラディウスを進化で作成。"
                    "進化元†インファーナルクリス／†インファーナルグラディウス、"
                    "材料：シトリン×5、古代精霊の霊薬×3、プシーキーの破片 - 破壊×2",
          "source": "装備システム/進化、Quest/武器作成"}],
        "双剣（メイン）をまとめた集約表記。個別装備はitemビュー側にある"),
    "†アクィルス(双剣sub)": (
        "装備（進化系列・各種）",
        [{"kind": "進化（個別装備）",
          "method": "個別装備†アクィルスクリス(Sub)／†アクィルスグラディウス(Sub)を"
                    "進化で作成。進化元†インファーナルクリス(sub)／"
                    "†インファーナルグラディウス(Sub)、材料：シトリン×5、"
                    "古代精霊の霊薬×3、プシーキーの破片 - 導き×2",
          "source": "装備システム/進化"}],
        "双剣（sub）をまとめた集約表記。個別装備はitemビュー側にある"),
}

# 入手先を付けない理由（内部記録のみ。ビューには出さない）
NO_ACQUISITION_REASONS = {
    "チョコボール": "言及は旧情報のバレンタインイベント報酬のみで、現行の入手経路は裏が取れない",
    "チョコレートケーキ": "言及は旧情報のバレンタインイベント報酬と好感度リストのみで、現行の入手経路は裏が取れない",
    "板チョコレート": "言及は旧情報のバレンタインイベント報酬と好感度リストのみで、現行の入手経路は裏が取れない",
    "泥玉": "料理レシピの材料としての言及のみで、入手経路は元データにない",
    "スカルウォーリアーの角": "言及は旧情報イベントとNPC好感度リストのみで、現行の入手経路は裏が取れない",
}


def clean_material_source(text):
    """進化表の素材獲得方法から旧経路を除いて整える。"""
    if not text:
        return ""
    text = re.sub(r"アビス-深層[ⅣⅤⅥ](?:/アビス-深層[ⅠⅡⅢⅣⅤⅥ])?", "", text)
    text = re.sub(r"アビス-深層[ⅠⅡⅢ]/アビス-深層[ⅣⅤⅥ]", "", text)
    text = text.replace("名誉あるアークロン勲章交換", "")
    text = text.strip(" /")
    if text.startswith("素材は分解でのみ入手"):
        return "素材は分解でのみ入手"
    if text.startswith("素材は夜明けの塔または分解で入手"):
        return "素材は夜明けの塔または分解で入手"
    return text


def recipe_acquisition(ent):
    out = []
    for rid in ent["outputOfRecipes"]:
        r = recipes[rid]
        mats = "、".join(
            f"{m['name']}×{m['quantity']}" if m.get("quantity") else m["name"]
            for m in r["materials"])
        desc = f"{r['method']}で作成"
        if r.get("skillLevel"):
            desc += f"（{r['method']}スキルLv{r['skillLevel']}）"
        if r.get("recipePlace"):
            desc += f"（{r['recipePlace']}）"
        desc += f"。材料：{mats}"
        if r.get("costSeed"):
            desc += f"。費用{r['costSeed']:,}SEED"
        if r.get("effect"):
            desc += f"。効果：{r['effect']}"
        out.append({"kind": "recipe出力", "method": desc,
                    "source": r["sourcePage"], "recipeId": rid,
                    "recipeFile": r["file"]})
    return out


def classify(ent):
    name = ent["name"]
    methods = {s["method"] for s in ent["sources"]}
    acq = []
    gaps = []
    note = ""
    view = existing_view.get(name)

    if "�" in name:
        fixed = name.replace("�", "")
        return ("表記ゆれ・文字化け", recipe_acquisition(ent),
                f"文字化けした名称（本来は凝縮された神鳥の粉）", view,
                ["元データの文字化け。名称の正規化が必要"])
    if name in EXPLICIT_ACQUISITION:
        cat, acq, *rest = EXPLICIT_ACQUISITION[name]
        return (cat, acq, rest[0] if rest else "", view, gaps)
    if name in QUEST_ONLY:
        return ("クエスト専用品", recipe_acquisition(ent),
                "クエスト用に作成する料理（取引・床置き不可）", view, [])

    # 既存素材ビューがあるものは素材として分類（交換出力になっても同じ）
    if name in B.MATERIAL_ACQ and view:
        text, src = B.MATERIAL_ACQ[name]
        acq = [{"kind": "装備素材", "method": text, "source": src}]
        if ent["outputOfRecipes"]:
            acq += recipe_acquisition(ent)
        cat = "勲章・通貨" if name in ("アークロン勲章", "月の女王の軍勲章", "ビスムト") \
            else "装備素材（進化）"
        return (cat, acq, "", view, gaps)
    if name == "クリムゾンシャード":
        return ("装備素材（進化）",
                [{"kind": "コンテンツ報酬",
                  "method": "レイティア報酬ボックス・設計者報酬ボックス（ノーマル／ハード）",
                  "source": "ミニゲーム/ゆがんだ村ボス戦"}], "", view, gaps)
    if name == "エオニス・ラピスの破片":
        return ("交換素材",
                [{"kind": "コンテンツ報酬",
                  "method": "ゆがんだ村ボス戦ハードのクリア報酬（追従する喜び×1〜10、"
                            "見つめる悲しみ×5〜20）",
                  "source": "ミニゲーム/ゆがんだ村ボス戦"}], "", view, gaps)
    if name == "同系統のヘリア・ブラッド防具":
        return ("装備（進化系列・各種）", [],
                "部位をまとめた集約表記", view,
                ["集約表記であり単独実体ではないため入手先は付けない"
                 "（個別のヘリア・ブラッド防具は進化recipe側で扱う）"])

    # recipe出力
    if ent["outputOfRecipes"]:
        acq = recipe_acquisition(ent)
        if "料理" in methods:
            return ("料理品", acq, "", view, gaps)
        if "調合" in methods:
            return ("調合品", acq, "", view, gaps)
        if "進化" in methods or "進化（武器）" in methods:
            return ("装備（進化系列・各種）", acq,
                    "部位をまとめた集約表記。個別装備はitemビュー側にある", view, gaps)
        if "交換" in methods:
            if "ボックス" in name or "宝箱" in name or "トローブ" in name:
                return ("装備ボックス（交換）", acq, "", view, gaps)
            return ("交換品", acq, "", view, gaps)
        return ("その他（recipe出力）", acq, "", view, gaps)

    # 材料のみ
    if name in gathering:
        level, maps = gathering[name]
        acq.append({"kind": "採集",
                    "method": f"採集スキルLv{level}で採集（出現マップ：{maps}）",
                    "source": "Skill/ライセンススキル/採集スキル"})
        return ("採集素材", acq, "", view, gaps)
    if name in fishing:
        seen = []
        for bait, region in fishing[name]:
            label = f"エサ「{bait}」" + (f"（{region}）" if region else "")
            if label not in seen:
                seen.append(label)
        acq.append({"kind": "釣り",
                    "method": "釣りで獲得。" + "、".join(seen[:6]),
                    "source": "Skill/ライセンススキル/釣りスキル"})
        return ("魚介（釣り）", acq, "", view, gaps)
    if name in shop:
        for s in shop[name][:6]:
            cond = f"（{s['condition']}）" if s["condition"] else ""
            acq.append({"kind": "店売り",
                        "method": f"{s['place']}・{s['shop']}で購入{cond}（{s['price']}SEED）",
                        "source": "Shop"})
        cat = "食材（店売り）" if "料理" in methods else "店売り素材"
        return (cat, acq, "", view, gaps)
    if name in byproduct:
        acq.append({"kind": "料理副産物",
                    "method": "料理の副産物として低確率で生成（"
                              + "、".join(byproduct[name][:8]) + "等）",
                    "source": "Skill/ライセンススキル/料理スキル"})
        return ("食材（料理副産物）", acq, "", view, gaps)
    if name in ("ランタンボックスの欠片", "霊魂"):
        acq.append({"kind": "コンテンツ報酬",
                    "method": "夜明けの塔の報酬アイテム",
                    "source": "夜明けの塔"})
        return ("AF製造素材", acq, "", view, gaps)
    if "AF製造" in methods:
        gaps.append(NO_ACQUISITION_REASONS.get(
            name, "入手先は元データで裏が取れない（NPC好感度リストへの言及のみ）"))
        return ("AF製造素材", acq, "", view, gaps)
    if "進化" in methods or "進化（武器）" in methods:
        if name in B.MATERIAL_ACQ:
            text, src = B.MATERIAL_ACQ[name]
            acq.append({"kind": "装備素材", "method": text, "source": src})
        else:
            sources = []
            for rid in ent["usedInRecipes"]:
                cleaned = clean_material_source(recipes[rid].get("materialSource") or "")
                if cleaned and cleaned not in sources:
                    sources.append(cleaned)
            for cleaned in sources:
                acq.append({"kind": "装備素材", "method": cleaned,
                            "source": "装備システム/進化"})
            if not sources:
                gaps.append("進化表の素材獲得方法が旧経路のみで、現行経路は裏が取れない")
        if "(各種" in name or "(双剣" in name or "※" in name:
            return ("装備（進化系列・各種）", acq,
                    "部位をまとめた集約表記。個別装備はitemビュー側にある", view, gaps)
        if "○○" in name:
            return ("装備素材（進化）", acq,
                    "武器ごとの古代素材をまとめた集約表記（進化表の参照表記）",
                    view, gaps)
        return ("装備素材（進化）", acq, "", view, gaps)
    if "交換" in methods:
        # 交換recipeに記録済みの勲章・コインの獲得手段（medalSource）を入手先とする
        seen = set()
        for rid in ent["usedInRecipes"]:
            r = recipes[rid]
            src = r.get("medalSource")
            if src and src not in seen:
                seen.add(src)
                acq.append({"kind": "交換素材の獲得手段",
                            "method": f"{src}で獲得",
                            "source": r["sourcePage"],
                            "recipeId": rid, "recipeFile": r["file"]})
        if not acq:
            gaps.append(NO_ACQUISITION_REASONS.get(
                name, "入手先は元データで裏が取れない"))
        return ("交換素材（勲章・コイン類）", acq, "", view, gaps)
    if "調合" in methods:
        gaps.append(NO_ACQUISITION_REASONS.get(
            name, "入手先は元データで裏が取れない"))
        return ("調合素材", acq, "", view, gaps)
    if "料理" in methods:
        gaps.append(NO_ACQUISITION_REASONS.get(
            name, "入手先は元データで裏が取れない"))
        return ("食材（その他）", acq, "", view, gaps)
    gaps.append("分類・入手先とも元データで裏が取れない")
    return ("その他", acq, note, view, gaps)


def main():
    classified = []
    for ent in entities:
        category, acq, note, view, gaps = classify(ent)
        record = {
            "name": ent["name"],
            "category": category,
            "acquisition": acq,
            "existingView": view,
            "classificationNote": note,
            "usedInRecipes": ent["usedInRecipes"],
            "outputOfRecipes": ent["outputOfRecipes"],
            "sources": ent["sources"],
            "gaps": gaps,
        }
        classified.append(record)
        ent["category"] = category
        ent["acquisition"] = acq
        ent["existingView"] = view
        ent["classificationNote"] = note
        ent["gaps"] = gaps

    counts = Counter(c["category"] for c in classified)
    with_acq = sum(1 for c in classified if c["acquisition"])
    out = {
        "generatedAt": DATE,
        "count": len(classified),
        "note": "新規アイテム実体の分類・入手先（元データで裏が取れる範囲）。"
                "acquisitionが空のものはgapsに理由を保持し、ビューには出さない。",
        "byCategory": dict(counts.most_common()),
        "withAcquisition": with_acq,
        "entities": classified,
    }
    (ITEM_DIR / "new-entity-classification.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

    data = json.loads((RECIPE_DIR / "new-item-entities.json").read_text(encoding="utf-8"))
    data["generatedAt"] = DATE
    data["count"] = len(entities)
    data["note"] = ("既存アイテム実体に照合できなかったrecipe出力・材料を新規アイテム実体として"
                    "起こしたもの（名前・出典付き）。category/acquisition/existingView/"
                    "classificationNote/gapsは分類作業（2026-12-18）で追記。"
                    "分類の正本は views/item/new-entity-classification.json。")
    data["byCategory"] = dict(counts.most_common())
    data["entities"] = entities
    (RECIPE_DIR / "new-item-entities.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"total={len(classified)} withAcquisition={with_acq}")
    for k, v in counts.most_common():
        print(f"  {k}: {v}")
    print("acquisitionなし:")
    for c in classified:
        if not c["acquisition"]:
            print(f"  {c['name']} [{c['category']}] {c['gaps']}")


if __name__ == "__main__":
    main()
