#!/usr/bin/env python3
"""難易度単位reach / 索引タグ付け直し案 / 種別間相互リンク を生成する（ローカルのみ）。

- difficulty-reach.json: content難易度別reach。対象contentのJSON(entity.difficulties)と
  HTML(難易度別の実用度セクション)にも反映。
- index-tag-realignment.json: 索引(generated/index.json)自体は書き換えず、付け直し案を出力。
- cross-links.json: 全種別間の相互リンク関係。全種別HTML（item/recipe含む）に
  既存リンクと重複しない分だけ「関連ビュー（種別間）」セクションとして追加
  （マーカーで冪等。再実行しても二重にならない）。
  item/recipe/quest HTMLを再生成した場合は本スクリプトの再実行で反映し直す。
表示原則: HTMLには現行情報のみ。判断根拠の詳細・不足情報はJSON/notes側に保持。
"""
import json, re, html, glob, collections
from pathlib import Path
from urllib.parse import unquote

import os
_KNOWLEDGE_DIR = Path(os.environ.get("TALWIKI_KNOWLEDGE_DIR")
                      or Path(__file__).resolve().parents[2] / "build" / "knowledge")
_DATA_DIR = Path(os.environ.get("TALWIKI_DATA_DIR")
                 or Path(__file__).resolve().parents[2] / "data")
_ROOT_DIR = Path(os.environ.get("TALWIKI_ROOT_DIR")
                 or Path(__file__).resolve().parents[2] / "build")
ROOT = _ROOT_DIR
KNOW = _KNOWLEDGE_DIR
VIEWS = KNOW / "views"
CROSS = ["content", "system", "monster", "npc", "place"]
TYPE_LABEL = {"content": "コンテンツ", "system": "システム", "monster": "モンスター",
              "npc": "NPC", "place": "場所", "item": "アイテム", "quest": "クエスト", "recipe": "レシピ",
              "skill": "スキル"}

def load(p): return json.loads(Path(p).read_text())
def dump(p, obj): Path(p).write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n")
def esc(s): return html.escape(str(s), quote=True)

# ---------- レジストリ ----------
registry = []  # {type,name,file,aliases}
def reg(type_, name, file, aliases=()):
    registry.append({"type": type_, "name": name, "file": file, "aliases": list(aliases)})

manifest = load(VIEWS / "manifest.json")
cross_docs = {}  # file -> doc
for v in manifest["views"]:
    reg(v["type"], v["title"], v["file"])
    cross_docs[v["file"]] = load(VIEWS / v["file"].replace("-view.html", ".json"))

item_index = load(VIEWS / "item/index.json")
item_docs = {}
for grp in ("equipment", "materials"):
    for it in item_index[grp]:
        d = load(VIEWS / "item" / it["json"]); item_docs[it["name"]] = d
        reg("item", it["name"], "item/" + it["html"], d["entity"].get("aliases", []))

# 欠損復帰スキル（共通スキル11件、views/skill/）もレジストリへ入れる
skill_docs = {}
for _p in sorted((VIEWS / "skill").glob("*.json")) if (VIEWS / "skill").exists() else []:
    _d = load(_p); skill_docs[_d["entity"]["name"]] = _d
    reg("skill", _d["entity"]["name"],
        "skill/" + _p.name.replace(".json", "-view.html"),
        _d["entity"].get("aliases", []))

quests = load(VIEWS / "quest/quests.json")["quests"]
for q in quests:
    reg("quest", q["name"], "quest/" + q["file"])
recipes = load(VIEWS / "recipe/recipes.json")["recipes"]
for r in recipes:
    reg("recipe", f"{r['name']}（{r['method']}）", "recipe/" + r["file"])

# 欠損復帰alias・略語aliasを対象エントリの別名へ合流させる
for _alias_name in ("aliases-restored.json", "aliases-abbreviations.json"):
  _alias_file = VIEWS / _alias_name
  if _alias_file.exists():
    for _a in load(_alias_file)["aliases"]:
        for _e in registry:
            if _e["type"] == _a["targetType"] and _e["name"] == _a["target"] \
                    and _a["alias"] not in _e["aliases"]:
                _e["aliases"].append(_a["alias"])

by_file = {e["file"]: e for e in registry}
by_name = collections.defaultdict(list)
for e in registry:
    by_name[e["name"]].append(e)
    for a in e["aliases"]:
        by_name[a].append(e)

index_pages = load(ROOT / "generated/index.json")["pages"]
index_by_name = {}
for e in index_pages:
    index_by_name.setdefault(e["name"], e)
index_by_id = {e["id"]: e for e in index_pages}
item_file_by_index_id = {}
for grp in ("equipment", "materials"):
    for it in item_index[grp]:
        eid = item_docs[it["name"]]["entity"]["id"]
        if eid.startswith("item:") and len(eid) > 20:
            item_file_by_index_id[eid[5:]] = "item/" + it["html"]

# ---------- 1. 難易度単位の実用度分割 ----------
# 判定基準: 主流層=Lv310前提・日常/週間・現行装備帯・エタ40以下到達可能 /
#           最上位層=エタ41以降要求等（エタ21要求の最後の決戦・異界の峡谷防衛戦は確定）/
#           コアマスターダンジョンはエタ無関係で主流層 / アカドラトは主流層ではない（成長区間）
DIFFICULTY = {
 "エクリプスダンジョン": [
   {"name": "アフェティリア（ノーマル）", "reach": "主流層", "etaRequirement": 5, "basis": "入場条件エタの意志Lv5以上。週7回無料クリアの週間コンテンツ"},
   {"name": "アフェティリア（ハード）", "reach": "主流層", "etaRequirement": 10, "basis": "入場条件エタの意志Lv10以上・テシスコア120。アビス装備がそろってきた程度で到達可能"},
   {"name": "アフェティリアEX", "reach": "最上位層", "etaRequirement": 41, "basis": "入場条件エタの意志Lv41以上・テシスコア480。高難易度ソロモード"}],
 "アビス": [
   {"name": "ボスモード（一般）", "reach": "主流層", "etaRequirement": None, "basis": "Lv300〜・週間コンテンツ。現行装備帯アビスの入手先"},
   {"name": "ボスモード（ハード）", "reach": "主流層", "etaRequirement": None, "basis": "週間コンテンツ。装備能力値条件は一般より高いがエタ要求はない"},
   {"name": "ボスモード（ヘル）", "reach": "主流層", "etaRequirement": None, "basis": "週間コンテンツ。エタ要求の記載はない"},
   {"name": "EXモード", "reach": "主流層", "etaRequirement": None, "basis": "報酬表（2025/8/27〜）とTP表（週7回）で現行確認。入場エタ条件は元データに無く、最上位層へ上げる根拠がないため主流層に置く"}],
 "ルミナの回廊": [
   {"name": "ノーマル", "reach": "主流層", "etaRequirement": 1, "basis": "参加条件エタレベル1以上・ルーンレベル40以上"},
   {"name": "ハード", "reach": "最上位層", "etaRequirement": None, "basis": "難易度目安が「最後の決戦」（エタ21要求・最上位層で確定）"},
   {"name": "ヘル", "reach": "最上位層", "etaRequirement": None, "basis": "難易度目安が「ゆがんだ村H」（エタ61要求）"}],
 "ゆがんだ村ボス戦": [
   {"name": "ノーマル", "reach": "最上位層", "etaRequirement": 41, "basis": "参加条件エタの意志41以上（喜びの残像は51以上）"},
   {"name": "ハード", "reach": "最上位層", "etaRequirement": 61, "basis": "参加条件エタの意志61以上"}],
 "異界の峡谷防衛戦": [
   {"name": "エタLv21〜40", "reach": "最上位層", "etaRequirement": 21, "basis": "参加条件エタの意志Lv21以上。最上位層で確定済み"},
   {"name": "エタLv41〜", "reach": "最上位層", "etaRequirement": 41, "basis": "報酬区分がエタLv41〜で分かれる（ジェネロ・ジェマ）"}],
 "最後の決戦": [
   {"name": "全体", "reach": "最上位層", "etaRequirement": 21, "basis": "参加条件エタの意志Lv21以上。最上位層で確定済み"}],
 "空虚の領域": [
   {"name": "全体", "reach": "最上位層", "etaRequirement": 41, "basis": "参加条件エタの意志41以上"}],
 "コアマスターダンジョン": [
   {"name": "全体", "reach": "主流層", "etaRequirement": None, "basis": "エタレベルと関係なく主流層で確定済み。週間7回クリア可能"}],
 "アカドラト": [
   {"name": "全体", "reach": "汎用", "etaRequirement": None, "basis": "Lv285〜。Lv310到達前の成長区間で主流層ではない"}],
 "忘却のアカドラト": [
   {"name": "全体", "reach": "汎用", "etaRequirement": None, "basis": "Lv285〜。アカドラト進入クエストが前提で、主流層ではない"}],
 "メルカルト研究所": [
   {"name": "ノーマル", "reach": "主流層", "etaRequirement": None, "basis": "Lv310〜・1日2回"},
   {"name": "ハードコア", "reach": "主流層", "etaRequirement": 1, "basis": "Lv310〜・エタLv1以上。死亡時強制退場のみが差分"}],
 "神鳥の塒": [
   {"name": "ノーマル", "reach": "主流層", "etaRequirement": None, "basis": "Lv310〜・全難易度合わせて週7回"},
   {"name": "ハード", "reach": "主流層", "etaRequirement": None, "basis": "Lv310〜・全難易度合わせて週7回。エタ要求はない"}],
 "時の寺院": [
   {"name": "オルリー防衛戦（ノーマル）", "reach": "汎用", "etaRequirement": None, "basis": "条件Lv190以上。Lv310前提の主流層ではない"},
   {"name": "オルリー防衛戦（ハード）", "reach": "汎用", "etaRequirement": None, "basis": "条件Lv190以上・ノーマルクリアで解放"},
   {"name": "オルリー防衛戦（ヘル）", "reach": "主流層", "etaRequirement": 1, "basis": "エタの意志Lv1以上・週7回進行可能"}],
 "忘却の地下墓所": [
   {"name": "一般", "reach": "主流層", "etaRequirement": None, "basis": "全体タグ主流層を継承。全難易度合わせて週5回"},
   {"name": "ハード", "reach": "主流層", "etaRequirement": None, "basis": "全体タグ主流層を継承"},
   {"name": "ヘル", "reach": "主流層", "etaRequirement": None, "basis": "全体タグ主流層を継承。エタ要求の記載はない"}],
 "ルミナスの試練": [
   {"name": "通常", "reach": "主流層", "etaRequirement": None, "basis": "Lv300以上・1日1回。報酬はELSO支給（2026-11-18以降の記載）"},
   {"name": "EX", "reach": "主流層", "etaRequirement": None, "basis": "TP表にルミナスEX（週7回）の記載。入場エタ条件は元データに無く、最上位層へ上げる根拠がないため主流層に置く"}],
}
REVIEWED_NO_SPLIT = [
 {"name": "古代レリックの聖域", "reason": "段階1〜10の難易度目安はアビス(ヘル)〜エクリプスボス(ソロ)だが、入場エタ条件が元データに無く全体判定（最上位層）を段階別に割る根拠が不足。段階別reachは付けず全体タグを維持"},
 {"name": "アバンドンロード", "reason": "難易度1〜6段階・Lv260〜。段階ごとのエタ要求が元データに無く、層の境界を確定できないため全体タグ（主流層）を維持"},
 {"name": "シオカンヘイム要塞", "reason": "一般/ハード・Lv255〜260。全体タグ（時期不明／汎用）と同層のため分割しない"},
 {"name": "精霊戦争", "reason": "ハード表記はあるが入場条件・層を分ける根拠が元データに無いため全体タグを維持"},
 {"name": "月の女王の軍の訓練所", "reason": "単一難易度（エタLv10以上）で全体タグ主流層と一致"},
 {"name": "混乱した大地", "reason": "単一難易度（エタ20以上）で全体タグ主流層と一致"},
]

def replace_marked(text, marker, block, anchor):
    pat = re.compile(r"<!-- " + marker + r":start -->.*?<!-- " + marker + r":end -->\n?", re.S)
    if pat.search(text):
        return pat.sub(block, text, count=1)
    if anchor in text:
        return text.replace(anchor, block + anchor, 1)
    return text.replace("</body>", block + "</body>", 1)

difficulty_out = {"generatedAt": "2026-12-18",
  "criteria": "主流層=Lv310前提・日常/週間コンテンツ・現行装備帯・エタ40以下到達可能。最上位層=エタ41以降要求等（エタ21要求の最後の決戦・異界の峡谷防衛戦は最上位層で確定）。コアマスターダンジョンはエタ無関係で主流層。アカドラトは主流層ではない（Lv310到達前の成長区間）。",
  "contents": [], "reviewedNoSplit": REVIEWED_NO_SPLIT}
content_by_name = {}
for v in manifest["views"]:
    if v["type"] == "content":
        content_by_name[v["title"]] = v
for name, diffs in DIFFICULTY.items():
    v = content_by_name[name]
    doc = cross_docs[v["file"]]
    doc["entity"]["difficulties"] = diffs
    split = len({d["reach"] for d in diffs}) > 1
    difficulty_out["contents"].append({
        "name": name, "file": v["file"], "entityReach": v["reach"],
        "layerSplit": split, "difficulties": diffs})
    dump(VIEWS / v["file"].replace("-view.html", ".json"), doc)
    rows = "".join(
        f"<tr><td>{esc(d['name'])}</td><td>{esc(d['reach'])}</td>"
        f"<td>{('エタの意志Lv' + str(d['etaRequirement']) + '以上') if d['etaRequirement'] else '—'}</td></tr>"
        for d in diffs)
    block = (f"<!-- difficulty-reach:start -->\n<h2>難易度別の実用度</h2>\n"
             f"<div class=\"card\"><table><tr><th>難易度</th><th>実用度</th><th>入場条件（エタの意志）</th></tr>{rows}</table></div>\n"
             f"<!-- difficulty-reach:end -->\n")
    p = VIEWS / v["file"]; text = p.read_text()
    p.write_text(replace_marked(text, "difficulty-reach", block, "<h2>出典・鮮度</h2>"))
    v["difficulties"] = diffs
dump(VIEWS / "difficulty-reach.json", difficulty_out)

# ---------- 2. 索引の鮮度・実用度タグ付け直し案 ----------
proposals = []
def propose(group, index_entry, current, proposed, view_file, basis):
    if current and current == proposed:
        return  # 索引へ適用済み（tag-overrides.json 経由）の分は再提案しない
    proposals.append({"group": group,
        "indexId": index_entry["id"] if index_entry else None,
        "indexName": index_entry["name"] if index_entry else None,
        "category": index_entry["category"] if index_entry else None,
        "current": current, "proposed": proposed,
        "viewFile": view_file, "basis": basis})

# 装備208: 索引 時期不明/汎用 -> 準現行 / ビューreach（主流156・最上位52）
for it in item_index["equipment"]:
    e = item_docs[it["name"]]["entity"]
    x = index_by_name.get(it["name"])
    propose("equipment", x, {"freshness": x["freshness"], "reach": x["reach"]},
            {"freshness": "準現行", "reach": e["reach"]}, "item/" + it["html"],
            f"現行装備帯（{e.get('band')}）で入手経路が現行コンテンツで確認できる。個別ページ自体の更新時期は不明なため鮮度は現行でなく準現行。reachはビュー判定（{e.get('reachNote','現行装備帯の実情')}）に合わせる")
# 素材・勲章・通貨28: ビュー 現行/主流。索引にあるのは古代精霊の霊薬のみ
for it in item_index["materials"]:
    e = item_docs[it["name"]]["entity"]
    x = index_by_name.get(it["name"])
    if x:
        propose("material-index", x, {"freshness": x["freshness"], "reach": x["reach"]},
                {"freshness": e["freshness"], "reach": e["reach"]}, "item/" + it["html"],
                "現行装備帯の共通素材で、入手経路が現行コンテンツで確認できる。ビュー判定に合わせる")
    else:
        propose("material-new-entity", None, None,
                {"freshness": e["freshness"], "reach": e["reach"]}, "item/" + it["html"],
                "索引に単独ページが無く言及・関係から実体化した現行素材。索引へ実体として追加する場合のタグ案")
# モンスター54: 時期不明/主流 のうち現行・準現行content出現が確認できるもの -> 準現行
current_contents = {v["title"] for v in manifest["views"]
                    if v["type"] == "content" and v["freshness"] in ("現行", "準現行")}
monster_reviewed = 0
for v in manifest["views"]:
    if v["type"] != "monster" or v["freshness"] != "時期不明":
        continue
    doc = cross_docs[v["file"]]
    text = json.dumps(doc["sections"], ensure_ascii=False)
    hit = sorted(c for c in current_contents if c in text)
    x = index_by_name.get(doc["entity"]["sourceName"])
    if hit and x:
        propose("monster-freshness", x, {"freshness": x["freshness"], "reach": x["reach"]},
                {"freshness": "準現行", "reach": x["reach"]}, v["file"],
                f"主流層モンスターで、現行・準現行コンテンツ（{'、'.join(hit[:3])}）への出現がビュー本文で確認できる。個別ページの更新時期は不明なため準現行")
    else:
        monster_reviewed += 1
# 場所: 同名contentが現行・準現行で場所側が時期不明のもの -> content側鮮度へ。reachも汎用なら合わせる（アカドラト系は汎用のまま）
for v in manifest["views"]:
    if v["type"] != "place":
        continue
    c = content_by_name.get(v["title"])
    doc = cross_docs[v["file"]]
    x = index_by_name.get(doc["entity"].get("sourceName", ""))
    if c and x and v["freshness"] == "時期不明" and c["freshness"] in ("現行", "準現行"):
        propose("place-freshness", x, {"freshness": x["freshness"], "reach": x["reach"]},
                {"freshness": c["freshness"], "reach": c["reach"]}, v["file"],
                f"同名コンテンツ「{v['title']}」の鮮度・実用度（{c['freshness']}／{c['reach']}）に合わせる")
    elif not x:
        propose("place-new-entity", None, None,
                {"freshness": v["freshness"], "reach": v["reach"]}, v["file"],
                "場所ページが無くNPC・クエスト地域ページから合成した町。索引へ実体として追加する場合のタグ案（現状は時期不明／汎用）")
# NPC: 好感度索引に同名があるものはビュー判定へ。無いものは新規実体タグ案
npc_index_by_leaf = {}
for e in index_pages:
    if e["category"] == "NPC・好感度":
        npc_index_by_leaf.setdefault(e["name"].split("/")[-1], e)
for v in manifest["views"]:
    if v["type"] != "npc":
        continue
    x = npc_index_by_leaf.get(v["title"])
    if x and (x["freshness"], x["reach"]) != (v["freshness"], v["reach"]):
        propose("npc-align", x, {"freshness": x["freshness"], "reach": x["reach"]},
                {"freshness": v["freshness"], "reach": v["reach"]}, v["file"],
                "現行・準現行コンテンツ本文の言及・役割（商店・交換・入場窓口）から判定したビュー側タグに合わせる")
    elif not x:
        agg = v["title"].endswith("のNPC")
        propose("npc-new-entity", None, None,
                {"freshness": v["freshness"], "reach": v["reach"]}, v["file"],
                ("好感度NPCの地域集約ビュー。索引へ集約実体として追加する場合のタグ案" if agg
                 else "好感度リストに無い機能NPCで言及から実体化。索引へ実体として追加する場合のタグ案"))
# content: ルミナスの試練 時期不明 -> 現行（2026-11-18以降ELSO支給の記載・TP表ルミナスEX）
v = content_by_name["ルミナスの試練"]
x = index_by_name.get(cross_docs[v["file"]]["entity"]["sourceName"])
propose("content-freshness", x, {"freshness": x["freshness"], "reach": x["reach"]},
        {"freshness": "現行", "reach": x["reach"]}, v["file"],
        "ビュー本文に2026-11-18以降の報酬支給（ELSO）の記載があり、TP表にもルミナスEX（週7回）が載る現行コンテンツ")

tag_out = {"generatedAt": "2026-12-18",
  "note": "索引に実体がある321件はtag-overrides.json経由で索引へ適用済みのため再提案しない。残りは索引に実体が無い新規実体のタグ案で、取り込みには索引への実体追加が必要。鮮度の線引きは2022年以降=新しい。個別ページの更新時期が不明でも入手経路・出現先が現行で確認できるものは準現行とした。判断材料はindex-tag-realignment-decision.md。",
  "reviewedNoChange": [
    {"group": "monster-freshness", "count": monster_reviewed, "reason": "時期不明／主流層だが現行・準現行コンテンツへの出現がビュー本文で確認できず、鮮度を上げなかった"},
    {"group": "content/system", "reason": "content51・system47は索引タグとビュー判定が一致（ルミナスの試練を除く）。時期不明system25件は旧ガイド系が混在し一括では上げない"},
    {"group": "quest", "reason": "クエスト1189件は地域ページ単位の鮮度しか無く、反復149件も旧地域中心のため一括付け直しはしない。主流層18件（プラバ前哨基地・ラルサ）は現行タグのまま"},
    {"group": "recipe-output", "reason": "レシピ出力369件が索引上時期不明／汎用だが、装備・素材としてビュー化した分はequipment/material群で扱う。残りは料理・調合出力等の薄い実体で一括付け直しはしない"},
    {"group": "place", "reason": "時期不明／汎用の場所78件の大半は旧フィールドで、同名現行コンテンツがある分だけ提案した"}],
  "summary": dict(collections.Counter(p["group"] for p in proposals)),
  "total": len(proposals), "proposals": proposals}
dump(VIEWS / "index-tag-realignment.json", tag_out)

# ---------- 3. 種別間相互リンク ----------
links = {}  # (from_file,to_file,kind) -> record
KIND_LABEL = {"mentions": "関連", "related": "関連", "recipe-output": "製作レシピ",
  "recipe-material": "材料として使うレシピ", "output-item": "出力アイテム",
  "material-item": "材料アイテム", "required-item": "必要アイテム",
  "prerequisite-quest": "前提クエスト", "successor-quest": "後続クエスト",
  "evolves-to": "進化先", "evolves-from": "進化元", "used-as-material": "素材としての用途",
  "acquisition-mention": "入手に関わる", "drop-item": "ドロップ", "exchange-item": "交換・商店アイテム",
  "related-quest": "関連クエスト", "region-place": "地域", "mention-item": "関連アイテム",
  "mention-npc": "関連NPC", "mention-place": "関連場所", "mention-content": "関連コンテンツ",
  "mention-monster": "関連モンスター", "mention-quest": "関連クエスト", "related-recipe": "関連レシピ"}
def add_link(frm, to, kind, evidence):
    if not frm or not to or frm["file"] == to["file"]:
        return
    key = (frm["file"], to["file"], kind)
    if key not in links:
        links[key] = {"from": {"type": frm["type"], "name": frm["name"], "file": frm["file"]},
                      "to": {"type": to["type"], "name": to["name"], "file": to["file"]},
                      "kind": kind, "evidence": evidence}

def unique_entry(name, types=None):
    cand = [e for e in by_name.get(name, []) if types is None or e["type"] in types]
    files = {e["file"] for e in cand}
    return cand[0] if len(files) == 1 else None

# 既存relations（content/system/monster/npc/place）
for v in manifest["views"]:
    frm = by_file[v["file"]]
    for r in cross_docs[v["file"]].get("relations", []):
        to = by_file.get(r.get("file", ""))
        if to:
            add_link(frm, to, r["kind"], "既存relations")
# recipe <-> item（構造化）
for r in recipes:
    frm = by_file["recipe/" + r["file"]]
    out_file = item_file_by_index_id.get(r.get("outputItemId") or "")
    if not out_file:
        e = unique_entry(r["name"], ("item",)) or unique_entry("†" + r["name"], ("item",))
        out_file = e["file"] if e else None
    if out_file:
        add_link(frm, by_file[out_file], "output-item", "recipe.outputItemId/出力名")
        add_link(by_file[out_file], frm, "recipe-output", "recipe.outputItemId/出力名")
    for m in r["materials"]:
        mf = item_file_by_index_id.get(m.get("itemId") or "")
        if not mf:
            e = unique_entry(m["name"], ("item",)) or unique_entry("†" + m["name"], ("item",))
            mf = e["file"] if e else None
        if mf:
            add_link(frm, by_file[mf], "material-item", "recipe.materials")
            add_link(by_file[mf], frm, "recipe-material", "recipe.materials")
    # 交換recipe: outputs[] / exchangeNpc / exchangePlace / questName
    for o in r.get("outputs", []):
        e = unique_entry(o["name"], ("item",)) or unique_entry("†" + o["name"], ("item",))
        if e:
            add_link(frm, e, "output-item", "recipe.outputs")
            add_link(e, frm, "recipe-output", "recipe.outputs")
    for field, types, kind in (("exchangeNpc", ("npc",), "mention-npc"),
                               ("exchangePlace", ("place",), "mention-place"),
                               ("questName", ("quest",), "mention-quest")):
        if r.get(field):
            e = unique_entry(r[field], types)
            if e:
                add_link(frm, e, kind, f"recipe.{field}")
                add_link(e, frm, "related-recipe", f"recipe.{field}")
# quest 構造化
quest_by_id = {q["id"]: q for q in quests}
for q in quests:
    frm = by_file["quest/" + q["file"]]
    for pid in q["prerequisiteQuestIds"]:
        if pid in quest_by_id:
            add_link(frm, by_file["quest/" + quest_by_id[pid]["file"]], "prerequisite-quest", "quest.prerequisiteQuestIds")
    for sid in q["successorQuestIds"]:
        if sid in quest_by_id:
            add_link(frm, by_file["quest/" + quest_by_id[sid]["file"]], "successor-quest", "quest.successorQuestIds")
    for ri in q["requiredItems"]:
        e = unique_entry(ri["name"], ("item",)) or unique_entry("†" + ri["name"], ("item",))
        if e:
            add_link(frm, e, "required-item", "quest.requiredItems")
    for region in (q["region"], q["section"]):
        e = unique_entry(region, ("place",))
        if e:
            add_link(frm, e, "region-place", "quest.region/section")
# item 構造化（進化・素材用途）
for name, d in item_docs.items():
    frm = unique_entry(name, ("item",))
    for rel in d.get("relations", []):
        if rel.get("kind") == "evolves_to":
            to = unique_entry(rel["to"], ("item",)); src = unique_entry(rel["from"], ("item",))
            if src and to:
                add_link(src, to, "evolves-to", "item.relations")
                add_link(to, src, "evolves-from", "item.relations")
    for u in d.get("usedAsMaterialFor", []):
        to = unique_entry(u["name"], ("item",))
        if to:
            add_link(frm, to, "used-as-material", "item.usedAsMaterialFor")

# 言及マッチング
STOP = {"その他", "関連", "概要", "ステータス", "移動速度", "状態異常", "狩り場情報一覧"}
def mention_targets(types):
    out = []
    for e in registry:
        if e["type"] not in types or e["name"] in STOP:
            continue
        names = [e["name"]] + [a for a in e["aliases"] if a != e["name"]]
        out.append((e, names))
    return out

def scan_mentions(frm, text, targets, kind_by_type, evidence, quoted_only_types=()):
    if not text:
        return
    for e, names in targets:
        if e["file"] == frm["file"]:
            continue
        for nm in names:
            if len(nm) < 3:
                hit = (f"「{nm}」" in text or f"{nm}に話しかけ" in text or
                       f"{nm}から" in text or f"{nm}を通じて" in text)
            elif e["type"] in quoted_only_types and len(nm) < 6:
                hit = f"「{nm}」" in text
            else:
                # †デリーカーラ の中の「カーラ」のような部分一致を避ける境界ガード
                hit = bool(re.search(r"(?<![ァ-ヶー・†])" + re.escape(nm) + r"(?![ァ-ヶー])", text))
            if hit:
                # 同名が複数ビューにある場合は曖昧なので付けない（quest名など）
                if len({x["file"] for x in by_name.get(nm, []) if x["type"] == e["type"]}) > 1:
                    break
                add_link(frm, e, kind_by_type[e["type"]], evidence)
                break

def sections_text(doc, only=None):
    parts = []
    for sec, items in doc.get("sections", {}).items():
        if only and sec not in only:
            continue
        for it in items:
            parts.append(it.get("sub", ""))
            parts.append(it.get("text", ""))
            for row in it.get("table", []):
                parts.extend(row)
    return " ".join(parts)

item_targets = mention_targets(("item",))
npc_targets = mention_targets(("npc",))
place_targets = mention_targets(("place",))
content_targets = mention_targets(("content",))
monster_targets = mention_targets(("monster",))
quest_targets = mention_targets(("quest",))

for v in manifest["views"]:
    frm = by_file[v["file"]]; doc = cross_docs[v["file"]]
    t = v["type"]
    if t == "monster":
        scan_mentions(frm, sections_text(doc, ("ドロップ",)), item_targets,
                      {"item": "drop-item"}, "monster.sections.ドロップ")
        scan_mentions(frm, sections_text(doc, ("出現場所・入場条件",)),
                      place_targets + content_targets,
                      {"place": "mention-place", "content": "mention-content"},
                      "monster.sections.出現場所・入場条件")
    elif t == "npc":
        scan_mentions(frm, sections_text(doc, ("交換一覧（現行）", "商店（商品・価格）", "好感度")),
                      item_targets, {"item": "exchange-item"}, "npc.sections.交換・商店・好感度")
        scan_mentions(frm, sections_text(doc, ("関連クエスト", "入場窓口のコンテンツ")),
                      quest_targets, {"quest": "related-quest"}, "npc.sections.関連クエスト",
                      quoted_only_types=("quest",))
        scan_mentions(frm, sections_text(doc, ("場所・役割",)), place_targets,
                      {"place": "mention-place"}, "npc.sections.場所・役割")
    elif t == "place":
        scan_mentions(frm, sections_text(doc), npc_targets + monster_targets,
                      {"npc": "mention-npc", "monster": "mention-monster"}, "place.sections")
    elif t == "content":
        scan_mentions(frm, sections_text(doc, ("報酬", "関連装備・素材")), item_targets,
                      {"item": "mention-item"}, "content.sections.報酬・関連装備・素材")
        scan_mentions(frm, sections_text(doc, ("入場条件", "進行・難易度")), npc_targets,
                      {"npc": "mention-npc"}, "content.sections.入場条件・進行")
        scan_mentions(frm, sections_text(doc), quest_targets,
                      {"quest": "mention-quest"}, "content.sections", quoted_only_types=("quest",))
    elif t == "system":
        scan_mentions(frm, sections_text(doc), item_targets + quest_targets,
                      {"item": "mention-item", "quest": "mention-quest"}, "system.sections",
                      quoted_only_types=("quest",))

# quest本文 -> npc/place/content/monster/item
for q in quests:
    frm = by_file["quest/" + q["file"]]
    text = " ".join(str(q.get(k) or "") for k in
                    ("condition", "stepsText", "itemsText", "rewardText", "supplement"))
    scan_mentions(frm, text, npc_targets + place_targets + content_targets + monster_targets,
                  {"npc": "mention-npc", "place": "mention-place",
                   "content": "mention-content", "monster": "mention-monster"}, "quest本文")
# item入手経路 -> content/npc
for name, d in item_docs.items():
    frm = unique_entry(name, ("item",))
    text = json.dumps(d.get("acquisition", []), ensure_ascii=False)
    scan_mentions(frm, text, content_targets + npc_targets,
                  {"content": "acquisition-mention", "npc": "acquisition-mention"},
                  "item.acquisition")

# 欠損復帰分（2026-12-20）: 既存ビュー本文 -> 復帰実体、復帰ビュー本文 -> 全実体。
# 復帰ビューのセクション名（詳細／関連する記載等）は種別別スキャンの対象外のため、
# ここで全セクションを対象に言及を張る。
_restored_names = {(e["t"], e["n"]) for e in
                   load(_DATA_DIR / "entities" / "restored-entities.json")["entities"]}
_all_targets = mention_targets(("content", "system", "monster", "npc", "place",
                                "item", "quest", "skill"))
# 既存ビュー -> 復帰実体は、ボス・コンテンツ・NPC・場所・クエストへの
# 言及だけに絞る。アビリティ等のsystem/skillや素材itemへの汎用言及まで
# 張ると全ページに同型リンクが増えて一覧容量を圧迫するため。
_restored_targets = [(e, names) for e, names in _all_targets
                     if (e["type"], e["name"]) in _restored_names
                     and e["type"] in ("monster", "content", "npc", "place", "quest")]
# 復帰ビュー -> 既存実体も system/skill への汎用言及は除く
_out_targets = [(e, names) for e, names in _all_targets
                if e["type"] not in ("system", "skill")]
_kind_all = {t: f"mention-{t}" for t in
             ("content", "system", "monster", "npc", "place", "item", "quest", "skill")}
for v in manifest["views"]:
    frm = by_file[v["file"]]; doc = cross_docs[v["file"]]
    if doc.get("entity", {}).get("restored"):
        scan_mentions(frm, sections_text(doc), _out_targets, _kind_all,
                      "restored.sections")
    else:
        scan_mentions(frm, sections_text(doc), _restored_targets, _kind_all,
                      "mention-restored")
for _name, _d in skill_docs.items():
    _frm = unique_entry(_name, ("skill",))
    if _frm:
        scan_mentions(_frm, sections_text(_d), _out_targets, _kind_all,
                      "restored.sections")
for q in quests:
    if q.get("restored"):
        frm = by_file["quest/" + q["file"]]
        scan_mentions(frm, q.get("supplement") or "", _out_targets, _kind_all,
                      "restored.quest")
for name, d in item_docs.items():
    if d.get("entity", {}).get("restored"):
        frm = unique_entry(name, ("item",))
        if frm:
            scan_mentions(frm, sections_text(d), _out_targets, _kind_all,
                          "restored.sections")

link_list = sorted(links.values(), key=lambda x: (x["from"]["file"], x["kind"], x["to"]["file"]))
cross_out = {"generatedAt": "2026-12-20",
  "note": "種別間相互リンク。全種別HTML（item/recipe含む）に既存リンクと重複しない分を関連ビュー（種別間）として追加した（上限24件/ページ）。言及マッチングは同名複数ビューを除外し、2文字NPC名は「」付き等の文脈がある場合のみ、短いクエスト名は「」付きの場合のみ付けた。",
  "registryCounts": dict(collections.Counter(e["type"] for e in registry)),
  "total": len(link_list),
  "byKind": dict(collections.Counter(x["kind"] for x in link_list)),
  "byTypePair": dict(collections.Counter(f"{x['from']['type']}->{x['to']['type']}" for x in link_list)),
  "links": link_list}
dump(VIEWS / "cross-links.json", cross_out)

# HTMLへ追加（全種別、既存hrefと重複しない分、上限24件/ページ）
# item/recipeは構造化関係（製作レシピ・材料・進化・入手先）を出す。
# 他種別は従来どおり言及・前提/後続等の関係のみ（本文の関係セクションと重複させない）。
PRIORITY = ["prerequisite-quest", "successor-quest", "required-item", "related-quest", "related-recipe",
            "drop-item", "exchange-item", "region-place", "mention-quest", "mention-item",
            "mention-npc", "mention-place", "mention-content", "mention-monster"]
ITEM_PRIORITY = ["recipe-output", "evolves-to", "evolves-from", "used-as-material",
                 "recipe-material", "acquisition-mention"]
RECIPE_PRIORITY = ["output-item", "material-item", "mention-quest",
                   "mention-npc", "mention-place"]
def priority_for(file):
    if file.startswith("item/"):
        return ITEM_PRIORITY
    if file.startswith("recipe/"):
        return RECIPE_PRIORITY
    return PRIORITY
by_from = collections.defaultdict(list)
for x in link_list:
    if x["kind"] in priority_for(x["from"]["file"]):
        by_from[x["from"]["file"]].append(x)
html_updated = 0; html_links_added = 0
html_updated_by_type = collections.Counter()
html_links_by_type = collections.Counter()
for file, xs in by_from.items():
    p = VIEWS / file
    if not p.exists():
        continue
    text = p.read_text()
    # 既存セクションを除いた本文のhrefを重複判定に使う
    stripped = re.sub(r"<!-- cross-links:start -->.*?<!-- cross-links:end -->\n?", "", text, flags=re.S)
    existing = set()
    for href in re.findall(r'href="([^"]+)"', stripped):
        if href.startswith("http"):
            continue
        href = unquote(href.split("#")[0])
        existing.add(str((Path(file).parent / href).as_posix()))
        # ../ を正規化
        parts = []
        for seg in (Path(file).parent / href).parts:
            if seg == "..":
                if parts: parts.pop()
            elif seg != ".":
                parts.append(seg)
        existing.add("/".join(parts))
    prio = priority_for(file)
    xs = sorted(xs, key=lambda x: (prio.index(x["kind"]), x["to"]["type"], x["to"]["name"]))
    seen_to, chosen = set(), []
    for x in xs:
        if x["to"]["file"] in existing or x["to"]["file"] in seen_to:
            continue
        seen_to.add(x["to"]["file"]); chosen.append(x)
        if len(chosen) >= 24:
            break
    if not chosen:
        if "<!-- cross-links:start -->" in text:
            p.write_text(replace_marked(text, "cross-links", "", "<h2>出典・鮮度</h2>"))
        continue
    lis = "".join(
        f'<li><a href="../{esc(x["to"]["file"])}">{esc(x["to"]["name"])}（{TYPE_LABEL[x["to"]["type"]]}）</a>'
        f' <span class="src">{esc(KIND_LABEL.get(x["kind"], x["kind"]))}</span></li>' for x in chosen)
    block = (f"<!-- cross-links:start -->\n<h2>関連ビュー（種別間）</h2>\n"
             f"<div class=\"card\"><ul>{lis}</ul></div>\n<!-- cross-links:end -->\n")
    anchor = "<h2>出典・鮮度</h2>" if "<h2>出典・鮮度</h2>" in text else '<p class="src">出典：'
    new = replace_marked(text, "cross-links", block, anchor)
    if new != text:
        p.write_text(new); html_updated += 1; html_links_added += len(chosen)
        html_updated_by_type[file.split("/")[0]] += 1
        html_links_by_type[file.split("/")[0]] += len(chosen)

# 出力リンクが無くなったファイルの古い関連ビューセクションを除去する
# （quest再判定で資料棚へ移ったクエストへのリンク残存防止）
for p in sorted(VIEWS.glob("*/*.html")):
    if p.name == "index.html":
        continue
    rel = str(p.relative_to(VIEWS))
    if rel in by_from:
        continue
    text = p.read_text()
    if "<!-- cross-links:start -->" in text:
        new = replace_marked(text, "cross-links", "", "<h2>出典・鮮度</h2>")
        if new != text:
            p.write_text(new); html_updated += 1
            html_updated_by_type[rel.split("/")[0]] += 1

# manifest / index 更新（件数は既存ベースのまま、補足ファイルへの参照を追加）
manifest["supplements"] = {
    "difficultyReach": {"file": "difficulty-reach.json", "contents": len(difficulty_out["contents"]),
                        "layerSplit": sum(1 for c in difficulty_out["contents"] if c["layerSplit"])},
    "indexTagRealignment": {"file": "index-tag-realignment.json", "total": tag_out["total"],
                            "summary": tag_out["summary"]},
    "crossLinks": {"file": "cross-links.json", "total": cross_out["total"],
                   "byTypePair": cross_out["byTypePair"]}}
dump(VIEWS / "manifest.json", manifest)

# views/index.html は build_single_file_viewer.py が唯一の正規生成経路。
# ここで一覧HTMLを書き換えると単体ファイル閲覧形式を壊すため触らない。
# 補足データへの参照は manifest.json の supplements に記録済み。

print(json.dumps({
  "difficultyContents": len(difficulty_out["contents"]),
  "layerSplit": [c["name"] for c in difficulty_out["contents"] if c["layerSplit"]],
  "tagProposals": tag_out["total"], "tagSummary": tag_out["summary"],
  "monsterReviewedNoChange": monster_reviewed,
  "crossLinks": cross_out["total"], "byKind": cross_out["byKind"],
  "byTypePair": cross_out["byTypePair"],
  "registryCounts": cross_out["registryCounts"],
  "htmlUpdated": html_updated, "htmlLinksAdded": html_links_added,
  "htmlUpdatedByType": dict(html_updated_by_type),
  "htmlLinksByType": dict(html_links_by_type),
}, ensure_ascii=False, indent=1))
