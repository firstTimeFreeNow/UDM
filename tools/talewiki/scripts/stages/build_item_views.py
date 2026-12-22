#!/usr/bin/env python3
"""TaleWiki 知識ビュー横断展開: 現行装備帯item(208) + 改・セイクリッド52 + エクリプスAF16 + 素材・通貨item。

データ源: generated/index.json + generated/shards/shard-*.json (2026-11-04)
集約表: 装備システム/進化、Quest/武器作成、Quest/勲章交換(現行一覧)、
        ミニゲーム/アビス、ミニゲーム/エクリプスダンジョン、
        ミニゲーム/マーキュリアル洞窟、ミニゲーム/ゆがんだ村ボス戦
表示原則: ビューには現行情報のみ。旧仕様・不足情報はJSONのgapsにのみ保持。
再実行可能: views/item/ 配下の生成物(html/json)を再生成する。
"""
import html as html_lib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from lxml import html as LH

import os
_KNOWLEDGE_DIR = Path(os.environ.get("TALWIKI_KNOWLEDGE_DIR")
                      or Path(__file__).resolve().parents[2] / "build" / "knowledge")
_DATA_DIR = Path(os.environ.get("TALWIKI_DATA_DIR")
                 or Path(__file__).resolve().parents[2] / "data")
_ROOT_DIR = Path(os.environ.get("TALWIKI_ROOT_DIR")
                 or Path(__file__).resolve().parents[2] / "build")
ROOT = _ROOT_DIR
GEN = ROOT / "generated"
OUT = _KNOWLEDGE_DIR / "views" / "item"
SNAPSHOT = "2026-11-04"
VIEW_DATE = "2026-12-18"

BANDS = ["アクィルス", "アビス", "エクリプス", "セイクリッド"]
# 系列外として除外するもの（実測: アビス58・エクリプス68・セイクリッド104の内訳）
EXCLUDE_PREFIX = ("†改・", "†エクリプスの")  # 改・セイクリッド52 / エクリプスの力系16
EXCLUDE_TITLES = {"†ランテアビスク", "†ランテアビスクＲ", "アビスコアボックス"}

# 部位スロット判定（接尾辞）
SLOT_BY_SUFFIX = {}
for s in ["ヘルム"]:
    SLOT_BY_SUFFIX[s] = "兜"
for s in ["アミュレット"]:
    SLOT_BY_SUFFIX[s] = "頭"
for s in ["ウィング", "マント"]:
    SLOT_BY_SUFFIX[s] = "体"
for s in ["ガントレット"]:
    SLOT_BY_SUFFIX[s] = "手"
for s in ["ブーツ"]:
    SLOT_BY_SUFFIX[s] = "足"
for s in ["アーマー", "スーツ", "メイル", "リフレクトアーマー", "ローブ"]:
    SLOT_BY_SUFFIX[s] = "鎧"
for s in ["シールド", "クリスタル", "スペルブック", "ペンデュラム", "マガジン",
          "マナマガジン", "マジカルマガジン", "バングル", "バンド", "リスト",
          "クリス(Sub)", "グラディウス(Sub)"]:
    SLOT_BY_SUFFIX[s] = "盾"
TWIN_MAIN = {"クリス", "グラディウス"}       # 双剣（メイン）
TWIN_SUB = {"クリス(Sub)", "グラディウス(Sub)"}  # 双剣（サブ）
# 帯をまたぐ接尾辞の表記ゆれを同一スロットキーに寄せる
SUFFIX_CANON = {"ブレイド": "ブレード", "マナマガジン": "マジカルマガジン",
                "ウィング": "ウィング/マント", "マント": "ウィング/マント"}

PSYCHE = {"兜": "分離", "鎧": "断絶", "武器": "破壊", "盾": "導き",
          "頭": "形成", "体": "安定", "手": "固定", "足": "救援"}
ABYSS_PART = {  # スロット -> (古代騎士系, 要塞系)
    "兜": ("古代騎士の兜の破片", "要塞守護者の防具の欠片"),
    "鎧": ("古代騎士の鎧の破片", "要塞紋様入りの板金の欠片"),
    "盾": ("古代騎士の盾の破片", "要塞紋様入りの金属の破片"),
    "頭": ("古代騎士のペンダントの破片", "要塞紋様入りのネックレスの欠片"),
    "体": ("古代騎士の徽章の欠片", "要塞守護者の飾り羽根"),
    "手": ("古代騎士のガントレットの破片", "要塞紋様入りの革端切れ"),
    "足": ("古代騎士のグリーブの破片", "要塞守護者のブーツの欠片"),
}
ECLIPSE_PART = {  # スロット -> (部位素材, ドロップ元ボス)
    "兜": ("偽・月の女王の軍の兜の飾り", "メダルの司祭・ティロロス"),
    "鎧": ("偽・月の女王の軍の鎧の破片", "切り込み隊長、ロカゴス"),
    "武器": ("偽・月の女王の軍の武器の破片", "キシニク"),
    "盾": ("偽・月の女王の軍の盾の欠片", "凶暴なライコス"),
    "頭": ("偽・月の女王の軍のペンダントの破片", "サークレットの司祭・マティア"),
    "体": ("偽・月の女王の軍の徽章の飾り", "ゴイティア"),
    "手": ("偽・月の女王の軍のガントレットの破片", "袖の司祭・チェリア"),
    "足": ("偽・月の女王の軍のグリーブの破片", "捜索隊長、エートス"),
}
# アビス素材の深層（ミニゲーム/アビス ボスモンスターレアドロップ表 2025-08-27～）
ABYSS_LAYER = {}
for n in ["古代騎士のグリーブの破片", "古代騎士の兜の破片", "要塞紋様入りの板金の欠片",
          "古代騎士の鎧の破片", "古代騎士のペンダントの破片", "要塞紋様入りの革端切れ"]:
    ABYSS_LAYER[n] = "Ⅰ"
for n in ["古代騎士の徽章の欠片", "要塞紋様入りのネックレスの欠片", "要塞守護者のブーツの欠片",
          "古代騎士のガントレットの破片", "要塞守護者の防具の欠片", "要塞守護者の飾り羽根"]:
    ABYSS_LAYER[n] = "Ⅱ"
for n in ["古代騎士の武器の破片", "要塞紋様入りの金属の破片", "深淵のコア",
          "古代騎士の盾の破片", "要塞守護者の宝石の破片"]:
    ABYSS_LAYER[n] = "Ⅲ"
SACRED_COIN = {"武器": "セイクリッドコイン(武器)", "兜": "セイクリッドコイン(兜)",
               "鎧": "セイクリッドコイン(鎧)", "頭": "セイクリッドコイン(アミュレット)",
               "体": "セイクリッドコイン(マント)", "手": "セイクリッドコイン(ガントレット)",
               "足": "セイクリッドコイン(ブーツ)"}  # 盾は対応コイン名が元データに無い

# 素材の獲得方法（現行のみ。出典は各行末尾／JSON側に保持）
def abyss_mat_text(name):
    return (f"アビス・ボスモンスターレアドロップ（深層{ABYSS_LAYER[name]}）。"
            "ハードで出現、ヘル／EXで×1〜2、コアマスターで×2")

MATERIAL_ACQ = {}  # name -> (text, source)
def _reg(names, text, source):
    for n in names:
        MATERIAL_ACQ[n] = (text, source)

_reg(["シトリン"],
     "ビスムト交換（NPCキキ、リンゴの島、Lv300以上）。ビスムトはマーキュリアル洞窟のボス討伐報酬で1個獲得",
     "Quest/勲章交換、ミニゲーム/マーキュリアル洞窟")
_reg(["古代精霊の霊薬"],
     "合成：黄金団子×10、陽月の霊薬×10、花茸大丸丹×20、風精丹×20、費用10,000,000",
     "古代精霊の霊薬")
for _v in PSYCHE.values():
    _reg([f"プシーキーの破片 - {_v}"],
         "マーキュリアル洞窟の古代種族の宝箱（アクィルス装備素材各種）。"
         "ビスムト2個と交換（NPCキキ、リンゴの島）",
         "ミニゲーム/マーキュリアル洞窟、Quest/勲章交換")
for _n in ABYSS_LAYER:
    _reg([_n], abyss_mat_text(_n), "ミニゲーム/アビス")
_reg(["アークロン激闘の証"],
     "アークロン勲章1,000個と交換（NPCリラ、アークロン要塞、Lv300以上）。"
     "アビス（ヘル／コアマスター）の追加報酬チャンスでも2個獲得。"
     "アークロン地下要塞の次元の隙間の報酬にも含まれる",
     "Quest/勲章交換、ミニゲーム/アビス")
for _slot, (_n, _boss) in ECLIPSE_PART.items():
    _reg([_n],
         f"エクリプスダンジョン・{_boss}のドロップ。"
         "アフェティリアハード／EX・最後の決戦の共通ドロップでも獲得（EXでは×1〜2）",
         "ミニゲーム/エクリプスダンジョン、最後の決戦")
_reg(["加工された月の鉱物"],
     "クエスト「[エクリプス装備素材] 加工された月の鉱物」（記憶の森 前哨基地・モルベウス）で"
     "月の鉱物の原石を鑑定。材料は月の鉱物の原石、月光の粉×200、1,000万SEED",
     "Quest/月の島")
_reg(["ルーンの原石"],
     "調合スキルLv6（ルエラ、月の島）：月の実（HACK／STAB／INT／MR）各100個＋調合費1億SEED",
     "Skill/ライセンススキル/調合スキル")
_reg(["月の薬草"],
     "調合スキルLv6（ルエラ、月の島）：月見草×10、魔法草×10、地獄蔓×10＋調合費500万SEED",
     "Skill/ライセンススキル/調合スキル")
_reg(["偽・月の女王の軍の印章"],
     "月の女王の軍勲章100個と交換（NPCデスポイナ、記憶の森 前哨基地、Lv310以上）",
     "Quest/勲章交換")
_reg(list(SACRED_COIN.values()) + ["対応するセイクリッドコイン"],
     "クリムゾントローブ（クリムゾンシャード10個と交換、ゆがんだ村・ユキダルマン族の長）。"
     "セイクリッドコイン袋はレイティア報酬ボックス（ノーマル）・設計者報酬ボックス（ノーマル）",
     "ミニゲーム/ゆがんだ村ボス戦")
_reg(["セイクリッドコイン袋"],
     "レイティア報酬ボックス（ノーマル）・設計者報酬ボックス（ノーマル）",
     "ミニゲーム/ゆがんだ村ボス戦")
_reg(["セイクリッドルーンストーン"],
     "レイティア報酬ボックス（ノーマル）、クリムゾントローブ",
     "ミニゲーム/ゆがんだ村ボス戦")
_reg(["エモティス"],
     "設計者報酬ボックス（ノーマル）、クリムゾントローブ",
     "ミニゲーム/ゆがんだ村ボス戦")
_reg(["継承の結晶体(武器、盾)"],
     "喜びのレイティア報酬ボックス。"
     "ユキダルマン族長（ゆがんだ村、エタLv21～）ではセイクリッドコイン袋×65、"
     "セイクリッドルーンストーン×13、エモティス×7",
     "ミニゲーム/ゆがんだ村ボス戦、装備システム/進化")
_reg(["継承の結晶体(防具)"],
     "喜びのレイティア報酬ボックス。"
     "ユキダルマン族長（ゆがんだ村、エタLv21～）ではセイクリッドコイン袋×55、"
     "セイクリッドルーンストーン×11、エモティス×6",
     "ミニゲーム/ゆがんだ村ボス戦、装備システム/進化")
_reg(["ギャラクシーストーン"],
     "レイティア報酬ボックス（ハード）、設計者報酬ボックス（ハード）",
     "ミニゲーム/ゆがんだ村ボス戦")
_reg(["偽・月の女王の軍の紋様"],
     "エクリプスダンジョン・アフェティリアノーマルのセリニアコス／ゴイティアの持ち物袋。"
     "アフェティリアハード／EX・コアマスターの報酬、最後の決戦の宝箱（×1〜2）でも獲得",
     "ミニゲーム/エクリプスダンジョン、最後の決戦")
_reg(["月光変換装置"],
     "エクリプスダンジョン・アフェティリアノーマルのキシニクの持ち物袋。"
     "アフェティリアハードの報酬でも獲得",
     "ミニゲーム/エクリプスダンジョン")
_reg(["アークロン勲章"],
     "アビスの報酬（ボスモード：ハード／ヘル／EX／コアマスター、ディフェンスモード週間報酬、"
     "反復クエスト「[アビス深層] 深淵の使徒退治」）",
     "ミニゲーム/アビス、Quest/勲章交換")
_reg(["月の女王の軍勲章"],
     "エクリプスダンジョン／アフェティリアの報酬"
     "（アフェティリアノーマル確定ドロップ、ハード×2、EX×10、コアマスター×2）",
     "ミニゲーム/エクリプスダンジョン、Quest/勲章交換")
_reg(["ビスムト"],
     "マーキュリアル洞窟のボス討伐報酬で1個獲得。NPCキキ（リンゴの島）の交換で使う",
     "ミニゲーム/マーキュリアル洞窟、Quest/勲章交換")
_reg(["月の実(HACK)", "月の実(STAB)", "月の実(INT)", "月の実(MR)"],
     "モンスタードロップ（通常）：ベジピクシー、フラワーツリー、古のゴーレム、ナイトメア（4種共通）",
     "月の実(HACK)ほか4種、Item/消耗品")

STAT_ORDER = ["耐久", "硬度", "突き", "斬り", "物防", "魔攻", "魔防",
              "命中", "Cri補正", "回避", "敏捷", "ディレイ"]
BASIC_KEYS = {"掲載", "合成回数", "条件", "スロット"}

CSS = """  body{font-family:-apple-system,"Hiragino Kaku Gothic ProN","Noto Sans JP",sans-serif;margin:0;background:#f6f7f9;color:#1c2430;line-height:1.65}
  .wrap{max-width:880px;margin:0 auto;padding:24px 16px 64px}
  .badge{display:inline-block;padding:1px 8px;border-radius:999px;font-size:12px;background:#e8ecf3;color:#445;margin-right:6px}
  .badge.now{background:#dcefe2;color:#175c2e}.badge.unknown{background:#f3e8d8;color:#7a5410}
  h1{font-size:28px;margin:8px 0 4px} h2{font-size:19px;margin:32px 0 10px;border-bottom:2px solid #d5dbe6;padding-bottom:4px}
  h3{font-size:15px;margin:18px 0 6px}
  .card{background:#fff;border:1px solid #dde3ec;border-radius:12px;padding:16px 18px;margin:12px 0}
  table{width:100%;border-collapse:collapse;background:#fff}th,td{border:1px solid #dde3ec;padding:8px 10px;text-align:left;vertical-align:top;font-size:14px}
  th{background:#eef1f6;white-space:nowrap}
  ul{margin:6px 0;padding-left:20px}li{margin:3px 0}
  .src{font-size:12px;color:#667}
  .total{background:#eef4ff;border-color:#c3d4f5}
  a{color:#2456a6;text-decoration:none}a:hover{text-decoration:underline}"""

def esc(s):
    return html_lib.escape(str(s), quote=True)

def slug(name):
    s = name.replace("†", "").replace("(Sub)", "-sub").replace("/", "-")
    s = re.sub(r'[\\:*?"<>|]', "-", s)
    return s

# ---------- データ読み込み ----------
index = json.loads((GEN / "index.json").read_text(encoding="utf-8"))
PAGES = index["pages"]
BY_TITLE = {p["title"]: p for p in PAGES}
BY_NAME = {p["name"]: p for p in PAGES}
_shard_cache = {}

def body_lines(page):
    sh = page["shard"]
    if sh not in _shard_cache:
        _shard_cache[sh] = json.loads(
            (GEN / "shards" / f"shard-{sh:03d}.json").read_text(encoding="utf-8"))
    rec = _shard_cache[sh]["pages"][page["id"]]
    doc = LH.fromstring(rec["bodyHtml"])
    return [s.strip() for s in doc.itertext() if s.strip()], rec

def parse_equipment(page):
    """基本情報・性能を抽出。掲載別の項目情報（重複）は使わない。"""
    lines, _ = body_lines(page)
    basic, stats = {}, {}
    i = 0
    # 基本情報ブロック
    if "基本情報" in lines:
        i = lines.index("基本情報") + 1
        cur = None
        while i < len(lines) and lines[i] != "性能":
            if lines[i] in BASIC_KEYS:
                cur = lines[i]
                basic[cur] = []
            elif cur:
                basic[cur].append(lines[i])
            i += 1
    if "性能" in lines:
        i = lines.index("性能") + 1
        while i < len(lines) and lines[i] != "入手方法":
            if lines[i] in STAT_ORDER and i + 1 < len(lines):
                stats[lines[i]] = lines[i + 1]
                i += 2
            else:
                i += 1
    return {
        "掲載": "、".join(basic.get("掲載", [])),
        "合成回数": basic.get("合成回数", [None])[0],
        "条件": " ".join(basic.get("条件", [])),
        "スロット": basic.get("スロット", [None])[0],
        "stats": stats,
    }

def band_of(title):
    for b in BANDS:
        if title.startswith("†" + b):
            return b
    return None

def suffix_of(title, band):
    return title[len("†" + band):]

def slot_of(suffix):
    return SLOT_BY_SUFFIX.get(suffix, "武器")

def is_series(page):
    t = page["title"]
    if page["category"] != "アイテム・装備":
        return False
    if t.startswith(EXCLUDE_PREFIX) or t in EXCLUDE_TITLES:
        return False
    if t.startswith("アビス装備素材") or t.startswith("アビス武器素材"):
        return False
    return band_of(t) is not None

SERIES = [p for p in PAGES if is_series(p)]
# スロットキー -> {band: page}
CHAIN = defaultdict(dict)
for p in SERIES:
    b = band_of(p["title"])
    suf = suffix_of(p["title"], b)
    key = SUFFIX_CANON.get(suf, suf)
    CHAIN[key][b] = p

KAI_SERIES = [p for p in PAGES if p["title"].startswith("†改・セイクリッド")]
AF_SERIES = [p for p in PAGES if p["title"].startswith("†エクリプスの")]
# エクリプスAF: 本体8種とディフェンシオ8種。進化元はアークロンAFの変種
AF_BASE = {
    "†エクリプスの力": "†アークロンの力",
    "†エクリプスの斬力": "†アークロンの斬力",
    "†エクリプスの物理力": "†アークロンの物理力",
    "†エクリプスの突力": "†アークロンの突力",
    "†エクリプスの能力": "†アークロンの全能",
    "†エクリプスの魔力": "†アークロンの魔力",
    "†エクリプスの魔斬力": "†アークロンの魔斬力",
    "†エクリプスの魔防力": "†アークロンの魔防力",
}

def predecessor_name(page):
    """進化元（系列外のインファーナル含む）の表示名。"""
    b = band_of(page["title"])
    suf = suffix_of(page["title"], b)
    key = SUFFIX_CANON.get(suf, suf)
    idx = BANDS.index(b)
    if idx > 0:
        prev = CHAIN[key].get(BANDS[idx - 1])
        return prev["title"] if prev else None
    # アクィルスの進化元はインファーナル帯
    special = {"アミュレット": "†インファーナルネックレス",
               "クリス(Sub)": "†インファーナルクリス(sub)",
               "マナマガジン": "†インファーナルマジカルマガジン"}
    if suf in special:
        return special[suf]
    cand = "†インファーナル" + suf
    return cand if cand in BY_TITLE else cand

def successor_name(page):
    b = band_of(page["title"])
    suf = suffix_of(page["title"], b)
    key = SUFFIX_CANON.get(suf, suf)
    idx = BANDS.index(b)
    if idx < len(BANDS) - 1:
        nxt = CHAIN[key].get(BANDS[idx + 1])
        return nxt["title"] if nxt else None
    return "†改・セイクリッド" + suf  # セイクリッドの先

# ---------- 入手レシピ ----------
def acquisition(page):
    """[(経路名, 説明, [(素材名, 個数)], 出典)] を返す。素材に進化元は含めない。"""
    b = band_of(page["title"])
    suf = suffix_of(page["title"], b)
    slot = slot_of(suf)
    twin = suf in TWIN_MAIN or suf in TWIN_SUB
    pred = predecessor_name(page)
    if b == "アクィルス":
        q = (5, 3, 2) if twin else (10, 6, 4)
        mats = [("シトリン", q[0]), ("古代精霊の霊薬", q[1]),
                (f"プシーキーの破片 - {PSYCHE[slot]}", q[2])]
        return [("装備システム「進化」",
                 f"進化元の{pred}と下記素材を用意し、「進化」タブで作成する。",
                 mats, "装備システム/進化、Quest/武器作成")]
    if b == "アビス":
        if suf in TWIN_MAIN:
            mats = [("古代騎士の武器の破片", 3), ("要塞守護者の宝石の破片", 2),
                    ("深淵のコア", 1), ("アークロン激闘の証", 50)]
        elif suf in TWIN_SUB:
            mats = [("古代騎士の武器の破片", 3), ("要塞守護者の宝石の破片", 2),
                    ("アークロン激闘の証", 50)]
        elif slot == "武器":
            mats = [("古代騎士の武器の破片", 5), ("要塞守護者の宝石の破片", 3),
                    ("深淵のコア", 1), ("アークロン激闘の証", 100)]
        else:
            a, c = ABYSS_PART[slot]
            mats = [(a, 5), (c, 3), ("アークロン激闘の証", 50)]
        return [("装備システム「進化」",
                 f"進化元の{pred}と下記素材を用意し、「進化」タブで作成する。",
                 mats, "装備システム/進化、Quest/武器作成、ミニゲーム/アビス")]
    if b == "エクリプス":
        part = ECLIPSE_PART["武器" if twin else slot][0]
        if twin:
            mats = [(part, 2), ("加工された月の鉱物", 1), ("ルーンの原石", 10),
                    ("月の薬草", 40), ("偽・月の女王の軍の印章", 3)]
        else:
            mats = [(part, 3), ("加工された月の鉱物", 1), ("ルーンの原石", 20),
                    ("月の薬草", 100), ("偽・月の女王の軍の印章", 6)]
        return [("装備システム「進化」",
                 f"進化元の{pred}と下記素材を用意し、「進化」タブで作成する。"
                 "記憶の森前哨基地のデスポイナでは「偽・月の女王の軍の武具」を"
                 "アビス装備の代わりに使用して製作できる。",
                 mats, "装備システム/進化、Quest/武器作成、ミニゲーム/エクリプスダンジョン")]
    # セイクリッド: コイン交換／継承の結晶体アップグレードの2経路
    coin = SACRED_COIN.get(slot, "対応するセイクリッドコイン")
    crystal = "継承の結晶体(武器、盾)" if slot in ("武器", "盾") else "継承の結晶体(防具)"
    return [
        ("ユキダルマン族長との交換",
         "ゆがんだ村のユキダルマン族長（エタLv21～）で下記素材と交換する。",
         [(coin, 50), ("セイクリッドルーンストーン", 10), ("エモティス", 5)],
         "装備システム/進化、ミニゲーム/ゆがんだ村ボス戦"),
        ("継承の結晶体によるアップグレード",
         f"{crystal}を{pred}に使用してアップグレードする。",
         [(crystal, 1)], "装備システム/進化、ミニゲーム/ゆがんだ村ボス戦"),
    ]

def used_as_material(page):
    """素材としての用途（逆引き）: [(説明, [(素材名,個数)], リンク先title or None)]"""
    b = band_of(page["title"])
    suf = suffix_of(page["title"], b)
    slot = slot_of(suf)
    succ = successor_name(page)
    if b in ("アクィルス", "アビス"):
        nxt_page = BY_TITLE.get(succ)
        routes = acquisition(nxt_page) if nxt_page else []
        mats = routes[0][2] if routes else []
        return [(f"{succ}への進化元", mats, succ)]
    if b == "エクリプス":
        crystal = "継承の結晶体(武器、盾)" if slot in ("武器", "盾") else "継承の結晶体(防具)"
        return [(f"{succ}へのアップグレード元（{crystal}を使用）", [(crystal, 1)], succ)]
    # セイクリッド -> 改・セイクリッド
    return [(f"{succ}へのアップグレード元（ギャラクシーストーンを使用、成功率75%）",
             [("ギャラクシーストーン", 1)], succ)]

RELATED = {
    "アクィルス": "コンテンツ：マーキュリアル洞窟（ビスムト・プシーキーの破片）／"
                  "NPC・場所：キキ（リンゴの島、ビスムト交換）",
    "アビス": "コンテンツ：アビス（深層Ⅰ〜Ⅲボスモード）／"
              "NPC・場所：リラ（アークロン要塞、勲章交換）",
    "エクリプス": "コンテンツ：エクリプスダンジョン、アフェティリア（ノーマル／ハード／EX）、最後の決戦／"
                  "NPC・場所：デスポイナ・モルベウス（記憶の森 前哨基地）、ルエラ（月の島、調合）",
    "セイクリッド": "コンテンツ：ゆがんだ村ボス戦（追従する喜び／見つめる悲しみ／喜びの残像）／"
                    "NPC・場所：ユキダルマン族長（ゆがんだ村）",
}
REACH = {"アクィルス": "主流層", "アビス": "主流層", "エクリプス": "主流層",
         "セイクリッド": "最上位層"}

# 素材ビュー対象の判定に使う逆引き（装備ビュー直接使用）
def material_reverse():
    rev = defaultdict(list)  # material -> [(equipment title, qty, band)]
    for p in SERIES:
        for _route, _desc, mats, _src in acquisition(p):
            for name, qty in mats:
                rev[name].append((p["title"], qty, band_of(p["title"])))
    for p in KAI_SERIES:
        rev["ギャラクシーストーン"].append((p["title"], 1, "改・セイクリッド"))
    for title in AF_BASE:
        rev["偽・月の女王の軍の紋様"].append((title, 2, "エクリプスAF"))
        rev["月光変換装置"].append((title + " - ディフェンシオ", 2, "エクリプスAF"))
    return rev

# 素材エンティティ定義: 表示名 -> (種別, 概要, 入手方法[(説明,出典)], 逆引き対象素材名リスト, gaps)
# 逆引き件数>=5（装備ビュー直接）の素材＋勲章・通貨＋月の実（共通素材の入力）
MATERIAL_ENTITIES = [
    ("シトリン", "素材", "アクィルス装備への進化で使う共通素材。", ["シトリン"]),
    ("古代精霊の霊薬", "素材", "アクィルス装備への進化で使う共通素材。合成で作る。", ["古代精霊の霊薬"]),
    ("プシーキーの破片", "素材",
     "アクィルス装備への進化で使う部位別素材。分離（兜）・断絶（鎧）・破壊（武器）・導き（盾）・"
     "形成（頭）・安定（体）・固定（手）・救援（足）の8種。",
     [f"プシーキーの破片 - {v}" for v in PSYCHE.values()]),
    ("古代騎士の武器の破片", "素材", "アビス武器への進化で使う素材。", ["古代騎士の武器の破片"]),
    ("要塞守護者の宝石の破片", "素材", "アビス武器への進化で使う素材。", ["要塞守護者の宝石の破片"]),
    ("深淵のコア", "素材", "アビス武器への進化で使う素材。", ["深淵のコア"]),
    ("古代騎士の鎧の破片", "素材", "アビスの鎧への進化で使う素材。", ["古代騎士の鎧の破片"]),
    ("要塞紋様入りの板金の欠片", "素材", "アビスの鎧への進化で使う素材。", ["要塞紋様入りの板金の欠片"]),
    ("古代騎士の盾の破片", "素材", "アビスの盾・腕装備への進化で使う素材。", ["古代騎士の盾の破片"]),
    ("要塞紋様入りの金属の破片", "素材", "アビスの盾・腕装備への進化で使う素材。", ["要塞紋様入りの金属の破片"]),
    ("アークロン激闘の証", "素材", "アビス装備への進化で使う共通素材。", ["アークロン激闘の証"]),
    ("偽・月の女王の軍の武器の破片", "素材", "エクリプス武器への進化で使う素材。", ["偽・月の女王の軍の武器の破片"]),
    ("偽・月の女王の軍の鎧の破片", "素材", "エクリプスの鎧への進化で使う素材。", ["偽・月の女王の軍の鎧の破片"]),
    ("偽・月の女王の軍の盾の欠片", "素材", "エクリプスの盾・腕装備への進化で使う素材。", ["偽・月の女王の軍の盾の欠片"]),
    ("加工された月の鉱物", "素材", "エクリプス装備への進化で使う共通素材。", ["加工された月の鉱物"]),
    ("ルーンの原石", "素材",
     "アビス装備からエクリプス装備へ進化させる際の共通素材。1部位あたり20個（双剣は10個）必要で、"
     "調合スキルLv6で製造する。取引不可のため、使うキャラクター自身で用意する必要がある。",
     ["ルーンの原石"]),
    ("月の薬草", "素材", "エクリプス装備への進化で使う共通素材。調合スキルLv6で製造する。", ["月の薬草"]),
    ("偽・月の女王の軍の印章", "素材", "エクリプス装備への進化で使う共通素材。", ["偽・月の女王の軍の印章"]),
    ("セイクリッドコイン", "通貨",
     "セイクリッド装備との交換に使う部位別コイン（武器・兜・鎧・アミュレット・マント・ガントレット・ブーツ）。"
     "セイクリッドコイン袋は継承の結晶体との交換に使う。",
     list(SACRED_COIN.values()) + ["対応するセイクリッドコイン", "セイクリッドコイン袋"]),
    ("セイクリッドルーンストーン", "素材", "セイクリッド装備・継承の結晶体との交換で使う共通素材。",
     ["セイクリッドルーンストーン"]),
    ("エモティス", "素材", "セイクリッド装備・継承の結晶体との交換で使う共通素材。", ["エモティス"]),
    ("継承の結晶体(武器、盾)", "素材", "エクリプス装備（武器・盾）に使用してセイクリッド装備へアップグレードする。",
     ["継承の結晶体(武器、盾)"]),
    ("継承の結晶体(防具)", "素材", "エクリプス装備（防具）に使用してセイクリッド装備へアップグレードする。",
     ["継承の結晶体(防具)"]),
    ("ギャラクシーストーン", "素材", "セイクリッド装備に使用して改・セイクリッド装備へアップグレードする（成功率75%）。",
     ["ギャラクシーストーン"]),
    ("偽・月の女王の軍の紋様", "素材",
     "アークロンAF（リストア／ディフェンシオ／スピーディー）からエクリプスAFへの作成で使う素材。",
     ["偽・月の女王の軍の紋様"]),
    ("月光変換装置", "素材",
     "エクリプスAFからエクリプスAF - ディフェンシオへのアップグレードで使う素材。",
     ["月光変換装置"]),
    ("アークロン勲章", "勲章", "アビスの報酬勲章。アークロン激闘の証との交換に使う。", []),
    ("月の女王の軍勲章", "勲章", "エクリプスダンジョン／アフェティリアの報酬勲章。偽・月の女王の軍の印章との交換に使う。", []),
    ("ビスムト", "勲章", "マーキュリアル洞窟の報酬。シトリン・プシーキーの破片との交換に使う。", []),
    ("月の実", "素材",
     "ルーンの原石の調合材料。HACK／STAB／INT／MRの4種があり、各100個使う。取引不可。",
     []),
]
# 素材ビューの入手方法・用途の追加情報（逆引き対象外の通貨等）
MATERIAL_EXTRA = {
    "アークロン勲章": {
        "acq": [("アビスの報酬（ボスモード：ハード／ヘル／EX／コアマスター、"
                 "ディフェンスモード週間報酬、反復クエスト「[アビス深層] 深淵の使徒退治」）",
                 "ミニゲーム/アビス")],
        "uses": [("アークロン激闘の証1個と交換（1,000個、NPCリラ、アークロン要塞、Lv300以上）",
                  "Quest/勲章交換")],
    },
    "月の女王の軍勲章": {
        "acq": [("エクリプスダンジョン／アフェティリアの報酬"
                 "（アフェティリアノーマル確定ドロップ、ハード×2、EX×10、コアマスター×2）",
                 "ミニゲーム/エクリプスダンジョン")],
        "uses": [("偽・月の女王の軍の印章1個と交換（100個、NPCデスポイナ、記憶の森 前哨基地、Lv310以上）",
                  "Quest/勲章交換")],
    },
    "ビスムト": {
        "acq": [("マーキュリアル洞窟のボス討伐報酬で1個獲得", "ミニゲーム/マーキュリアル洞窟")],
        "uses": [("シトリンとの交換（NPCキキ、リンゴの島、Lv300以上）", "Quest/勲章交換"),
                 ("プシーキーの破片との交換（2個、NPCキキ、リンゴの島）", "Quest/勲章交換"),
                 ("古代種族の宝箱との交換（NPCキキ、リンゴの島）", "Quest/勲章交換")],
    },
    "月の実": {
        "acq": [("モンスタードロップ（通常）：ベジピクシー、フラワーツリー、古のゴーレム、ナイトメア（4種共通）",
                 "月の実(HACK)ほか4種、Item/消耗品"),
                ("月の実ボックス：50万SEEDで購入できる旨の価格観測がある（NPC販売、月の島ルエラ等）",
                 "VIP Wiki観測（2026-10-09）")],
        "uses": [("ルーンの原石の調合（4種各100個＋調合費1億SEED、調合スキルLv6、ルエラ／月の島）",
                  "Skill/ライセンススキル/調合スキル")],
    },
    "セイクリッドルーンストーン": {
        "uses": [("継承の結晶体(武器、盾)との交換で×13、継承の結晶体(防具)との交換で×11"
                  "（ユキダルマン族長、ゆがんだ村）", "装備システム/進化")],
    },
    "エモティス": {
        "uses": [("継承の結晶体(武器、盾)との交換で×7、継承の結晶体(防具)との交換で×6"
                  "（ユキダルマン族長、ゆがんだ村）", "装備システム/進化")],
    },
    "ルーンの原石": {
        "uses": [],
        "total": "ルーンの原石20個＝調合費20億SEED＋月の実（HACK／STAB／INT／MR）各2,000個。"
                 "エクリプス装備製作のSEED負担の中心を占める。",
    },
    "セイクリッドコイン": {
        "acq": [("クリムゾントローブ（クリムゾンシャード10個と交換、ゆがんだ村・ユキダルマン族の長）に"
                 "セイクリッドコイン(武器／兜／鎧／アミュレット／マント／ガントレット／ブーツ)",
                 "ミニゲーム/ゆがんだ村ボス戦"),
                ("セイクリッドコイン袋：レイティア報酬ボックス（ノーマル）・設計者報酬ボックス（ノーマル）",
                 "ミニゲーム/ゆがんだ村ボス戦")],
        "uses": [("セイクリッドコイン袋は継承の結晶体(武器、盾)との交換で×65、"
                  "継承の結晶体(防具)との交換で×55（ユキダルマン族長、ゆがんだ村）",
                  "装備システム/進化")],
    },
}
MATERIAL_GAPS = {
    "シトリン": ["Quest/勲章交換の表の交換比率（ビスムト40個／400個）は公式2026-11-18変更"
                 "（シトリン交換に必要なビスムトは1個）より前の値のため、比率は表示していない"],
    "古代精霊の霊薬": ["合成成功率は元データ表記「20?」で未確定のため表示していない",
                       "費用10,000,000の単位は元データに明記がない"],
    "プシーキーの破片": ["ビスムト交換で破片の種類を選べるかは元データから確定できない"],
    "セイクリッドコイン": ["盾・腕装備に対応するコイン名は元データに無く、装備ビューでは"
                           "「対応するセイクリッドコイン」と表記している",
                           "セイクリッドコインとセイクリッドコイン袋の換算は元データに記載がない"],
    "月の実": ["月の実ボックスの中身（種類・個数）は元データ・観測ともに記載がない"],
    "ルーンの原石": ["単独ページが無いため売値・上限数・所持制限は不明。取引不可は外部観測（VIP Wiki 2026-10-09）"],
}

# 欠損復帰（2026-12-20監査§9.1）: 逆引き閾値で落ちていた報酬ボックス・通貨・
# 2段目素材・持ち物袋等を restored-entities.json の明示リストで素材対象へ足す。
# 入手・用途の詳細生成は build_restored_views.py が言及から行う。
_restored_items = json.loads(
    (_DATA_DIR / "entities" / "restored-entities.json").read_text(encoding="utf-8"))
for _ent in _restored_items["entities"]:
    if _ent["t"] == "item" and all(m[0] != _ent["n"] for m in MATERIAL_ENTITIES):
        MATERIAL_ENTITIES.append((_ent["n"], _ent.get("k") or "素材", _ent["sum"], [_ent["n"]]))

def page_html(title, badges, body):
    badge_html = "".join(
        f'<span class="badge{" " + cls if cls else ""}">{esc(t)}</span>' for t, cls in badges)
    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<style>
{CSS}
</style>
</head>
<body>
<div class="wrap">
  <div>{badge_html}</div>
  <h1>{esc(title)}</h1>
{body}
</div>
</body>
</html>
"""

# リンク解決: 装備title / 素材名 -> ファイル名
FILE_OF = {}
for p in SERIES + KAI_SERIES + AF_SERIES:
    FILE_OF[p["title"]] = slug(p["title"]) + ".html"
for name, _kind, _summary, _targets in MATERIAL_ENTITIES:
    FILE_OF[name] = slug(name) + ".html"
# 素材名の別名 -> 素材ビュー
for _v in PSYCHE.values():
    FILE_OF[f"プシーキーの破片 - {_v}"] = FILE_OF["プシーキーの破片"]
for _n in list(SACRED_COIN.values()) + ["対応するセイクリッドコイン", "セイクリッドコイン袋"]:
    FILE_OF[_n] = FILE_OF["セイクリッドコイン"]
for _n in ["月の実(HACK)", "月の実(STAB)", "月の実(INT)", "月の実(MR)"]:
    FILE_OF[_n] = FILE_OF["月の実"]

def link(name):
    f = FILE_OF.get(name)
    return f'<a href="{esc(f)}">{esc(name)}</a>' if f else esc(name)

def mat_table(mats, show_pred=None):
    rows = []
    if show_pred:
        rows.append(f"<tr><td>{link(show_pred) if show_pred in FILE_OF else esc(show_pred)}（進化元）</td>"
                    f"<td>1</td><td>進化系列の前段階</td></tr>")
    for name, qty in mats:
        acq, _src = MATERIAL_ACQ.get(name, ("", ""))
        rows.append(f"<tr><td>{link(name)}</td><td>{qty}</td><td>{esc(acq)}</td></tr>")
    return ("<table>\n<tr><th>必要素材</th><th>個数</th><th>素材の獲得方法</th></tr>\n"
            + "\n".join(rows) + "\n</table>")

def build_equipment(page):
    title = page["title"]
    b = band_of(title)
    suf = suffix_of(title, b)
    slot = slot_of(suf)
    info = parse_equipment(page)
    pred, succ = predecessor_name(page), successor_name(page)
    # 性能比較（進化元・本人・進化先）
    cols = []
    for label, name in [("進化元", pred), (None, title), ("進化先", succ)]:
        pg = BY_TITLE.get(name)
        cols.append((label, name, parse_equipment(pg) if pg else None))
    stat_keys = [k for k in STAT_ORDER if any(c[2] and k in c[2]["stats"] for c in cols)]
    head = "".join(
        f"<th>{esc(name)}{'（' + label + '）' if label else ''}</th>" for label, name, _ in cols)
    rows = [f"<tr><th>項目</th>{head}</tr>"]
    rows.append("<tr><td>装備条件</td>" + "".join(
        f"<td>{esc(c[2]['条件']) if c[2] and c[2]['条件'] else '—'}</td>" for c in cols) + "</tr>")
    for k in stat_keys:
        cells = []
        for _label, name, inf in cols:
            v = inf["stats"].get(k, "—") if inf else "—"
            cells.append(f"<td><b>{esc(v)}</b></td>" if name == title else f"<td>{esc(v)}</td>")
        rows.append(f"<tr><td>{esc(k)}</td>" + "".join(cells) + "</tr>")
    perf = "<table>\n" + "\n".join(rows) + "\n</table>"

    routes = acquisition(page)
    acq_html = []
    acq_json = []
    for route, desc, mats, src in routes:
        if slot != "武器":
            src = src.replace("、Quest/武器作成", "")
        show_pred = pred if b in ("アクィルス", "アビス", "エクリプス") else None
        acq_html.append(
            f'<div class="card">\n<h3>{esc(route)}</h3>\n<p>{esc(desc)}</p>\n'
            f"{mat_table(mats, show_pred)}\n"
            f'<p class="src">出典：{esc(src)}</p>\n</div>')
        acq_json.append({
            "kind": route, "method": desc, "freshness": "現行", "source": src,
            "predecessor": pred if show_pred else None,
            "materials": [{"name": n, "quantity": q,
                           "acquisition": MATERIAL_ACQ.get(n, ("", ""))[0],
                           "source": MATERIAL_ACQ.get(n, ("", ""))[1]} for n, q in mats],
        })
    uses = used_as_material(page)
    use_items = []
    use_json = []
    for desc, mats, target in uses:
        mat_str = "、".join(f"{n}×{q}" for n, q in mats)
        if target and target in FILE_OF:
            rest = desc[len(target):] if desc.startswith(target) else desc
            use_items.append(f"<li><b>{link(target)}</b>{esc(rest)}。追加素材：{esc(mat_str)}。</li>")
        else:
            use_items.append(f"<li><b>{esc(desc)}</b>。追加素材：{esc(mat_str)}。</li>")
        use_json.append({"name": target or succ, "role": desc,
                         "materials": [{"name": n, "quantity": q} for n, q in mats]})
    chain_names = []
    key = SUFFIX_CANON.get(suf, suf)
    for band in BANDS:
        pg = CHAIN[key].get(band)
        if pg:
            chain_names.append(link(pg["title"]) if pg["title"] != title
                               else f"<b>{esc(title)}</b>")
    cond = info["条件"]
    summary = (f"装備条件は{esc(cond)}。掲載は{esc(info['掲載'] or slot)}。"
               f"装備の進化系列「{esc(pred)} → {esc(title)} → {esc(succ)}」に位置する{b}装備の1部位。")
    if info["合成回数"]:
        summary += f"合成回数{esc(info['合成回数'])}"
        summary += f"、スロット{esc(info['スロット'])}。" if info["スロット"] else "。"
    badges = [("アイテム", ""), (f"{page['subcategory']}・{slot}", ""),
              ("鮮度：時期不明（素材経路は現行）", "unknown"),
              (f"実用度：{REACH[b]}（{b}装備）", "")]
    body = f"""  <p>{summary}</p>

  <h2>性能</h2>
{perf}

  <h2>入手方法</h2>
{chr(10).join(acq_html)}

  <h2>素材としての用途（逆引き）</h2>
  <div class="card">
    <ul>
{chr(10).join(use_items)}
    </ul>
  </div>

  <h2>関連</h2>
  <div class="card">
    <p>進化系列：{" → ".join(chain_names)}<br>
    {esc(RELATED[b])}</p>
  </div>

  <p class="src">出典：TaleWikiクロール（{SNAPSHOT}）{esc(title)}、装備システム/進化、Quest/武器作成、Quest/勲章交換。鮮度は索引判定「時期不明」。知識ビュー（{VIEW_DATE}）。</p>"""
    gaps = ["索引の鮮度判定は「時期不明」、reachは「汎用」。現行装備帯としての位置づけは実情に基づく判断で、索引側のタグとは未整合",
            "売値・取引可否・上限数など基本属性は元データに記載なし"]
    if b == "アビス":
        gaps.append("アビスEXモード報酬表の「アビス装備」直接ドロップがこの部位を含むかは"
                    "元データから確定できないため入手経路に含めていない")
    if b == "エクリプス":
        gaps.append("アフェティリアEX宝箱の「エクリプス装備」がこの部位を含むかは"
                    "元データから確定できないため入手経路に含めていない")
        gaps.append("「偽・月の女王の軍の武具」の入手方法と、デスポイナ製作時の素材内訳は"
                    "元データから確定できない")
    if b == "セイクリッド":
        gaps.append("個別ページの入手元表記は「クエスト」のみで、経路は装備システム/進化の集約表から補った")
        if slot == "盾":
            gaps.append("盾・腕装備に対応するセイクリッドコイン名は元データに無い")
        gaps.append("継承の結晶体(防具)が兜・頭・体・手・足のアクセサリー部位に使えるかは"
                    "集約表の「防具」表記からの判断")
    if suf in TWIN_MAIN or suf in TWIN_SUB:
        gaps.append("双剣の必要素材数は集約表（装備システム/進化・Quest/武器作成）の半量表記を採用。"
                    "個別ページの素材数は通常武器と同数で集約表と食い違う")
    if slot in ("鎧", "盾") and b != "セイクリッド":
        gaps.append("個別ページに進化素材の記載が無く、素材は装備システム/進化の集約表"
                    f"（{slot}）の部位別行から対応付けた")
    data = {
        "entity": {
            "id": f"item:{page['id']}", "type": "item", "name": title,
            "aliases": [title.lstrip("†")], "band": b, "slot": slot,
            "subcategory": page["subcategory"],
            "summary": re.sub(r"<[^>]+>", "", summary),
            "attributes": {"掲載": info["掲載"], "条件": cond,
                           "合成回数": info["合成回数"], "スロット": info["スロット"],
                           "stats": info["stats"]},
            "freshness": page["freshness"], "reach": REACH[b],
            "reachNote": "索引のreachは汎用。現行装備帯の実情に基づく判断",
            "sources": [{"name": title, "snapshot": SNAPSHOT, "type": "talewiki"},
                        {"name": "装備システム/進化", "snapshot": SNAPSHOT, "type": "talewiki"},
                        {"name": "Quest/武器作成", "snapshot": SNAPSHOT, "type": "talewiki"},
                        {"name": "Quest/勲章交換", "snapshot": SNAPSHOT, "type": "talewiki"}],
        },
        "acquisition": acq_json,
        "usedAsMaterialFor": use_json,
        "relations": [
            {"from": pred, "to": title, "kind": "evolves_to" if b != "セイクリッド" else "upgrades_to",
             "freshness": "現行", "source": "装備システム/進化"},
            {"from": title, "to": succ, "kind": "evolves_to" if b in ("アクィルス", "アビス") else "upgrades_to",
             "freshness": "現行", "source": "装備システム/進化"},
        ],
        "gaps": gaps,
    }
    return page_html(title, badges, body), data

# ---------- 改・セイクリッド / エクリプスAF ----------
def _perf_table(cols, title):
    """cols: [(label, name, info)] info は parse_equipment 形式。"""
    stat_keys = [k for k in STAT_ORDER if any(c[2] and k in c[2]["stats"] for c in cols)]
    head = "".join(
        f"<th>{esc(name)}{'（' + label + '）' if label else ''}</th>" for label, name, _ in cols)
    rows = [f"<tr><th>項目</th>{head}</tr>"]
    rows.append("<tr><td>装備条件</td>" + "".join(
        f"<td>{esc(c[2]['条件']) if c[2] and c[2]['条件'] else '—'}</td>" for c in cols) + "</tr>")
    for k in stat_keys:
        cells = []
        for _label, name, inf in cols:
            v = inf["stats"].get(k, "—") if inf else "—"
            cells.append(f"<td><b>{esc(v)}</b></td>" if name == title else f"<td>{esc(v)}</td>")
        rows.append(f"<tr><td>{esc(k)}</td>" + "".join(cells) + "</tr>")
    return "<table>\n" + "\n".join(rows) + "\n</table>"

def build_kai(page):
    title = page["title"]
    suf = title[len("†改・セイクリッド"):]
    slot = slot_of(suf)
    info = parse_equipment(page)
    pred = "†セイクリッド" + suf
    tenebris = "†テネブリス" + suf
    has_tenebris = tenebris in BY_TITLE
    # テネブリスの性能は個別ページで韓国情報仮置きのため比較列に入れない
    cols = [("進化元", pred, parse_equipment(BY_TITLE[pred])), (None, title, info)]
    perf = _perf_table(cols, title)
    mats = [("ギャラクシーストーン", 1)]
    desc = (f"ギャラクシーストーンを{pred}に使用してアップグレードする（成功率75%）。"
            "アップグレード時には強化情報が転移し、シエナのオーラ抽出回数が+1される。")
    src = "装備システム/進化、ミニゲーム/ゆがんだ村ボス戦"
    acq_html = (f'<div class="card">\n<h3>ギャラクシーストーンによるアップグレード</h3>\n'
                f"<p>{esc(desc)}</p>\n{mat_table(mats, pred)}\n"
                f'<p class="src">出典：{esc(src)}</p>\n</div>')
    acq_json = [{
        "kind": "ギャラクシーストーンによるアップグレード", "method": desc,
        "freshness": "現行", "source": src, "predecessor": pred, "successRate": "75%",
        "materials": [{"name": n, "quantity": q,
                       "acquisition": MATERIAL_ACQ.get(n, ("", ""))[0],
                       "source": MATERIAL_ACQ.get(n, ("", ""))[1]} for n, q in mats],
    }]
    key = SUFFIX_CANON.get(suf, suf)
    chain_names = []
    for band in BANDS:
        pg = CHAIN[key].get(band)
        if pg:
            chain_names.append(link(pg["title"]))
    chain_names.append(f"<b>{esc(title)}</b>")
    related = f"進化系列：{' → '.join(chain_names)}<br>"
    if has_tenebris:
        related += (f"次の帯：{esc(tenebris)}（設計者報酬ボックス（ハード）から直接入手）<br>")
    related += esc(RELATED["セイクリッド"])
    summary = (f"装備条件は{esc(info['条件'])}。掲載は{esc(info['掲載'] or slot)}。"
               f"セイクリッド装備にギャラクシーストーンを使用してアップグレードする改・セイクリッド装備の1部位。")
    if info["合成回数"]:
        summary += f"合成回数{esc(info['合成回数'])}"
        summary += f"、スロット{esc(info['スロット'])}。" if info["スロット"] else "。"
    badges = [("アイテム", ""), (f"{page['subcategory']}・{slot}", ""),
              ("鮮度：時期不明（素材経路は現行）", "unknown"),
              ("実用度：最上位層（改・セイクリッド装備）", "")]
    body = f"""  <p>{summary}</p>

  <h2>性能</h2>
{perf}

  <h2>入手方法</h2>
{acq_html}

  <h2>関連</h2>
  <div class="card">
    <p>{related}</p>
  </div>

  <p class="src">出典：TaleWikiクロール（{SNAPSHOT}）{esc(title)}、装備システム/進化。鮮度は索引判定「時期不明」。知識ビュー（{VIEW_DATE}）。</p>"""
    gaps = ["索引の鮮度判定は「時期不明」、reachは「汎用」。最上位層としての位置づけは"
            "エタ30条件とギャラクシーストーンの入手先に基づく判断で、索引側のタグとは未整合",
            "売値・取引可否・上限数など基本属性は元データに記載なし",
            "改・セイクリッドを素材とする進化・アップグレード先は元データに無く、"
            "逆引きセクションは表示していない"]
    if has_tenebris:
        gaps.append("テネブリスの性能は個別ページで韓国情報仮置きのため比較列に入れていない")
    else:
        gaps.append("同部位のテネブリス装備は元データに無い")
    data = {
        "entity": {
            "id": f"item:{page['id']}", "type": "item", "name": title,
            "aliases": [title.lstrip("†")], "band": "改・セイクリッド", "slot": slot,
            "subcategory": page["subcategory"],
            "summary": re.sub(r"<[^>]+>", "", summary),
            "attributes": {"掲載": info["掲載"], "条件": info["条件"],
                           "合成回数": info["合成回数"], "スロット": info["スロット"],
                           "stats": info["stats"]},
            "freshness": page["freshness"], "reach": "最上位層",
            "reachNote": "索引のreachは汎用。エタ30条件と素材入手先に基づく判断",
            "sources": [{"name": title, "snapshot": SNAPSHOT, "type": "talewiki"},
                        {"name": "装備システム/進化", "snapshot": SNAPSHOT, "type": "talewiki"},
                        {"name": "ミニゲーム/ゆがんだ村ボス戦", "snapshot": SNAPSHOT,
                         "type": "talewiki"}],
        },
        "acquisition": acq_json,
        "usedAsMaterialFor": [],
        "relations": [
            {"from": pred, "to": title, "kind": "upgrades_to",
             "freshness": "現行", "source": "装備システム/進化"},
        ],
        "gaps": gaps,
    }
    return page_html(title, badges, body), data

_ARTIFACT_CACHE = None
def artifact_stats():
    """アーティファクト一覧表からエクリプスAF16件の性能・効果を抽出する。"""
    global _ARTIFACT_CACHE
    if _ARTIFACT_CACHE is not None:
        return _ARTIFACT_CACHE
    page = BY_TITLE["アーティファクト"]
    _lines, rec = body_lines(page)
    doc = LH.fromstring(rec["bodyHtml"])
    result = {}
    for table in doc.xpath("//table"):
        rows = table.xpath("./tr|./tbody/tr")
        for i, row in enumerate(rows):
            cells = [" ".join(" ".join(c.itertext()).split())
                     for c in row.xpath("./th|./td")]
            if len(cells) == 2 and cells[0] in FILE_OF and cells[0].startswith("†エクリプスの"):
                if i + 1 >= len(rows):
                    continue
                vals = [" ".join(" ".join(c.itertext()).split())
                        for c in rows[i + 1].xpath("./th|./td")]
                # [取得場所, 価格, 耐久, 硬度, 突き, 斬り, 物防, 魔攻, 魔防, 命中,
                #  Cri補正, 回避, 敏捷, 合成回数, 条件, 備考]
                keys = ["耐久", "硬度", "突き", "斬り", "物防", "魔攻", "魔防",
                        "命中", "Cri補正", "回避", "敏捷"]
                stats = {}
                for k, v in zip(keys, vals[2:13]):
                    if v and v != "-" and "?" not in v:
                        stats[k] = v
                result[cells[0]] = {
                    "掲載": "アーティファクト（アクセサリー用装備）",
                    "合成回数": vals[13] if len(vals) > 13 else None,
                    "条件": vals[14] if len(vals) > 14 else "",
                    "スロット": None, "stats": stats,
                    "effect": vals[15] if len(vals) > 15 else "",
                    "creation": cells[1],
                }
    _ARTIFACT_CACHE = result
    return result

def build_af(page):
    title = page["title"]
    is_def = title.endswith(" - ディフェンシオ")
    base = title[:-len(" - ディフェンシオ")] if is_def else title
    stats_map = artifact_stats()
    info = stats_map[title]
    if is_def:
        pred = base
        succ = None
        mats = [("月光変換装置", 2)]
        route = "クエスト「†エクリプスのAFアップグレード」"
        desc = (f"記憶の森前哨基地のデスポイナからクエストを受け、{pred}と"
                "月光変換装置×2を渡してアップグレードする（条件：Lv310、"
                f"{pred}を所持）。")
    else:
        pred = AF_BASE[title] + " [リストア／ディフェンシオ／スピーディー]"
        succ = title + " - ディフェンシオ"
        mats = [("偽・月の女王の軍の紋様", 2)]
        route = "クエスト「†エクリプスのAF」"
        desc = (f"記憶の森前哨基地のデスポイナからクエストを受け、{pred}と"
                "偽・月の女王の軍の紋様×2を渡して作成する（条件：Lv310、"
                f"{pred}を所持）。")
    src = "ミニゲーム/エクリプスダンジョン、アーティファクト"
    # 性能比較（進化元/進化先はエクリプスAF同士のみ。アークロンAFは変種のため列にしない）
    if is_def:
        cols = [("進化元", base, stats_map[base]), (None, title, info)]
    else:
        cols = [(None, title, info), ("進化先", succ, stats_map[succ])]
    perf = _perf_table(cols, title)
    if info["effect"]:
        perf += f"\n  <p>効果：{esc(info['effect'])}</p>"
    show_pred = base if is_def else None
    acq_html = (f'<div class="card">\n<h3>{esc(route)}</h3>\n<p>{esc(desc)}</p>\n'
                f"{mat_table(mats, show_pred)}\n"
                f'<p class="src">出典：{esc(src)}</p>\n</div>')
    if not is_def:
        # 進化元（アークロンAF変種）は素材表の先頭行として明示する
        acq_html = acq_html.replace(
            "<tr><th>必要素材</th><th>個数</th><th>素材の獲得方法</th></tr>",
            "<tr><th>必要素材</th><th>個数</th><th>素材の獲得方法</th></tr>\n"
            f"<tr><td>{esc(pred)}（進化元）</td><td>1</td>"
            "<td>アビス報酬・勲章交換等で作成するアークロンAF</td></tr>")
    acq_json = [{
        "kind": route, "method": desc, "freshness": "現行", "source": src,
        "predecessor": pred,
        "materials": [{"name": n, "quantity": q,
                       "acquisition": MATERIAL_ACQ.get(n, ("", ""))[0],
                       "source": MATERIAL_ACQ.get(n, ("", ""))[1]} for n, q in mats],
    }]
    use_section = ""
    use_json = []
    if succ:
        use_section = f"""
  <h2>素材としての用途（逆引き）</h2>
  <div class="card">
    <ul>
<li><b>{link(succ)}</b>へのアップグレード元。追加素材：月光変換装置×2。</li>
    </ul>
  </div>"""
        use_json = [{"name": succ, "role": f"{succ}へのアップグレード元",
                     "materials": [{"name": "月光変換装置", "quantity": 2}]}]
    chain = (f"{esc(AF_BASE[base])} [リストア／ディフェンシオ／スピーディー] → "
             + (link(base) if is_def else f"<b>{esc(base)}</b>")
             + " → "
             + (f"<b>{esc(title)}</b>" if is_def else link(succ)))
    summary = (f"装備条件は{esc(info['条件'])}。掲載はアーティファクト（アクセサリー用装備）。"
               f"エクリプスダンジョン素材で作成するエクリプスAFの1種。")
    if info["effect"]:
        summary += esc(info["effect"])
    badges = [("アイテム", ""), ("アクセサリー用装備・アーティファクト", ""),
              ("鮮度：時期不明（素材経路は現行）", "unknown"),
              ("実用度：主流層（エクリプスAF）", "")]
    body = f"""  <p>{summary}</p>

  <h2>性能</h2>
{perf}

  <h2>入手方法</h2>
{acq_html}
{use_section}
  <h2>関連</h2>
  <div class="card">
    <p>進化系列：{chain}<br>
    コンテンツ：エクリプスダンジョン、アフェティリア（ノーマル／ハード／EX）、最後の決戦／
    NPC・場所：デスポイナ（記憶の森 前哨基地）</p>
  </div>

  <p class="src">出典：TaleWikiクロール（{SNAPSHOT}）{esc(title)}、アーティファクト、ミニゲーム/エクリプスダンジョン。鮮度は索引判定「時期不明」。知識ビュー（{VIEW_DATE}）。</p>"""
    gaps = ["索引の鮮度判定は「時期不明」、reachは「汎用」。主流層としての位置づけは"
            "Lv310条件とアフェティリア素材経路に基づく判断で、索引側のタグとは未整合",
            "売値・取引可否・上限数など基本属性は元データに記載なし"]
    if len(info["stats"]) < 11:
        gaps.append("アーティファクト一覧表で「??」表記の性能値は表示していない")
    if is_def:
        gaps.append("ディフェンシオを素材とする進化・アップグレード先は元データに無く、"
                    "逆引きセクションは表示していない")
    else:
        gaps.append("進化元アークロンAFはリストア／ディフェンシオ／スピーディーの変種が"
                    "対象のため、性能比較列には含めていない")
    data = {
        "entity": {
            "id": f"item:{page['id']}", "type": "item", "name": title,
            "aliases": [title.lstrip("†")], "band": "エクリプスAF", "slot": "アーティファクト",
            "subcategory": page["subcategory"],
            "summary": re.sub(r"<[^>]+>", "", summary),
            "attributes": {"掲載": info["掲載"], "条件": info["条件"],
                           "合成回数": info["合成回数"], "スロット": None,
                           "stats": info["stats"], "effect": info["effect"]},
            "freshness": page["freshness"], "reach": "主流層",
            "reachNote": "索引のreachは汎用。Lv310条件と素材経路に基づく判断",
            "sources": [{"name": title, "snapshot": SNAPSHOT, "type": "talewiki"},
                        {"name": "アーティファクト", "snapshot": SNAPSHOT, "type": "talewiki"},
                        {"name": "ミニゲーム/エクリプスダンジョン", "snapshot": SNAPSHOT,
                         "type": "talewiki"}],
        },
        "acquisition": acq_json,
        "usedAsMaterialFor": use_json,
        "relations": [
            {"from": pred, "to": title, "kind": "upgrades_to",
             "freshness": "現行", "source": "ミニゲーム/エクリプスダンジョン"},
        ] + ([{"from": title, "to": succ, "kind": "upgrades_to",
               "freshness": "現行", "source": "ミニゲーム/エクリプスダンジョン"}]
             if succ else []),
        "gaps": gaps,
    }
    return page_html(title, badges, body), data

def build_material(name, kind, summary, targets, rev):
    uses = []  # (equipment title, qty, band)
    for t in targets:
        uses.extend(rev.get(t, []))
    # 同一装備の重複（コイン袋等）を統合
    seen = {}
    for title, qty, band in uses:
        seen.setdefault(title, []).append((qty, band))
    extra = MATERIAL_EXTRA.get(name, {})
    acq_list = extra.get("acq")
    if acq_list is None:
        # 代表素材の獲得方法（部位別素材は共通文）
        first = targets[0] if targets else name
        text, src = MATERIAL_ACQ.get(first, ("", ""))
        acq_list = [(text, src)] if text else []
    acq_html = "\n".join(
        f'<div class="card">\n<p>{esc(t)}</p>\n<p class="src">出典：{esc(s)}</p>\n</div>'
        for t, s in acq_list)
    # 逆引き: 帯ごとにグループ化
    by_band = defaultdict(list)
    for title, qbands in seen.items():
        qty = qbands[0][0]
        by_band[qbands[0][1]].append((title, qty))
    use_rows = []
    for band in BANDS + ["改・セイクリッド", "エクリプスAF"]:
        items = sorted(by_band.get(band, []))
        if not items:
            continue
        qtys = Counter(q for _t, q in items)
        qty_str = "、".join(f"×{q}（{c}件）" for q, c in sorted(qtys.items()))
        links = "、".join(link(t) for t, _q in items)
        band_label = f"{band}装備"
        use_rows.append(f"<tr><td>{esc(band_label)}</td><td>{len(items)}件</td>"
                        f"<td>{esc(qty_str)}</td><td>{links}</td></tr>")
    extra_uses = extra.get("uses", [])
    use_section = ""
    if use_rows or extra_uses:
        parts = []
        if use_rows:
            parts.append("<table>\n<tr><th>用途</th><th>件数</th><th>必要数</th><th>対象</th></tr>\n"
                         + "\n".join(use_rows) + "\n</table>")
        if extra_uses:
            parts.append("<ul>" + "".join(f"<li>{esc(t)}</li>" for t, _s in extra_uses) + "</ul>")
        use_section = f"""
  <h2>素材としての用途（逆引き）</h2>
  <div class="card">
{chr(10).join(parts)}
  </div>"""
    total_html = ""
    if extra.get("total"):
        total_html = f"""
  <div class="card total">
    <h3>1部位分のコスト換算</h3>
    <p>{esc(extra['total'])}</p>
  </div>"""
    badges = [("アイテム", ""), (kind, ""), ("鮮度：現行", "now"),
              ("実用度：主流層（現行装備帯）", "")]
    src_names = sorted({s for _t, s in acq_list} | {s for _t, s in extra_uses})
    body = f"""  <p>{esc(summary)}</p>

  <h2>入手方法</h2>
{acq_html}
{use_section}
{total_html}
  <p class="src">出典：TaleWikiクロール（{SNAPSHOT}）{esc('、'.join(src_names))}。知識ビュー（{VIEW_DATE}）。</p>"""
    data = {
        "entity": {
            "id": f"item:material:{slug(name)}", "type": "item", "name": name,
            "aliases": [], "attributes": {"kind": kind}, "summary": summary,
            "freshness": "現行", "reach": "主流層",
            "sources": [{"name": s, "snapshot": SNAPSHOT, "type": "talewiki"}
                        for s in src_names],
        },
        "acquisition": [{"method": t, "freshness": "現行", "source": s} for t, s in acq_list],
        "usedAsMaterialFor": [
            {"name": title, "quantity": qbands[0][0], "band": qbands[0][1]}
            for title, qbands in sorted(seen.items())],
        "extraUses": [{"method": t, "source": s} for t, s in extra_uses],
        "reverseCount": len(seen),
        "gaps": MATERIAL_GAPS.get(name, ["単独ページが無い素材は言及・関係から実体化した。"
                                         "売値・取引可否・上限数は元データに記載なし"]
                                  if name not in BY_TITLE else []),
    }
    return page_html(name, badges, body), data

def build_index(equip, materials, rev):
    sections = []
    for band in BANDS:
        items = [p for p in SERIES if band_of(p["title"]) == band]
        items.sort(key=lambda p: p["title"])
        links = "\n".join(f'<li>{link(p["title"])}（{esc(slot_of(suffix_of(p["title"], band)))}）</li>'
                          for p in items)
        sections.append(f"<h2>{esc(band)}装備（{len(items)}件）</h2>\n"
                        f'<div class="card"><ul>\n{links}\n</ul></div>')
    kai_items = sorted(KAI_SERIES, key=lambda p: p["title"])
    links = "\n".join(
        f'<li>{link(p["title"])}（{esc(slot_of(p["title"][len("†改・セイクリッド"):]))}）</li>'
        for p in kai_items)
    sections.append(f"<h2>改・セイクリッド装備（{len(kai_items)}件）</h2>\n"
                    f'<div class="card"><ul>\n{links}\n</ul></div>')
    af_items = sorted(AF_SERIES, key=lambda p: p["title"])
    links = "\n".join(f'<li>{link(p["title"])}（アーティファクト）</li>' for p in af_items)
    sections.append(f"<h2>エクリプスAF（{len(af_items)}件）</h2>\n"
                    f'<div class="card"><ul>\n{links}\n</ul></div>')
    mat_items = []
    for name, kind, _summary, targets in materials:
        cnt = len({t for tg in targets for t, _q, _b in rev.get(tg, [])})
        note = f"逆引き{cnt}件" if cnt else "共通素材の交換・調合入力"
        mat_items.append(f'<li>{link(name)}（{esc(kind)}、{note}）</li>')
    sections.append(f"<h2>素材・勲章・通貨（{len(materials)}件）</h2>\n"
                    f'<div class="card"><ul>\n{chr(10).join(mat_items)}\n</ul></div>')
    body = (f"  <p>現行装備帯（アクィルス／アビス／エクリプス／セイクリッド各52件、計{len(equip)}件）、"
            f"改・セイクリッド{len(KAI_SERIES)}件、エクリプスAF{len(AF_SERIES)}件と"
            f"共通素材・勲章・通貨{len(materials)}件の知識ビュー一覧。</p>\n"
            + "\n".join(sections)
            + f'\n  <p class="src">出典：TaleWikiクロール（{SNAPSHOT}）。知識ビュー（{VIEW_DATE}）。</p>')
    return page_html("アイテム知識ビュー一覧", [("アイテム", ""), ("一覧", "")], body)

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for old in list(OUT.glob("*.html")) + list(OUT.glob("*.json")):
        if old.name == "new-entity-classification.json":
            continue  # 分類JSONは build_new_entity_classification.py の生成物
        old.unlink()
    rev = material_reverse()
    manifest = {"generatedAt": VIEW_DATE, "snapshot": SNAPSHOT,
                "equipment": [], "materials": []}
    for p in SERIES:
        html_text, data = build_equipment(p)
        (OUT / FILE_OF[p["title"]]).write_text(html_text, encoding="utf-8")
        (OUT / (slug(p["title"]) + ".json")).write_text(
            json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        manifest["equipment"].append({
            "name": p["title"], "band": band_of(p["title"]),
            "slot": slot_of(suffix_of(p["title"], band_of(p["title"]))),
            "html": FILE_OF[p["title"]], "json": slug(p["title"]) + ".json"})
    for p in KAI_SERIES:
        html_text, data = build_kai(p)
        (OUT / FILE_OF[p["title"]]).write_text(html_text, encoding="utf-8")
        (OUT / (slug(p["title"]) + ".json")).write_text(
            json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        manifest["equipment"].append({
            "name": p["title"], "band": "改・セイクリッド",
            "slot": slot_of(p["title"][len("†改・セイクリッド"):]),
            "html": FILE_OF[p["title"]], "json": slug(p["title"]) + ".json"})
    for p in AF_SERIES:
        html_text, data = build_af(p)
        (OUT / FILE_OF[p["title"]]).write_text(html_text, encoding="utf-8")
        (OUT / (slug(p["title"]) + ".json")).write_text(
            json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        manifest["equipment"].append({
            "name": p["title"], "band": "エクリプスAF", "slot": "アーティファクト",
            "html": FILE_OF[p["title"]], "json": slug(p["title"]) + ".json"})
    for name, kind, summary, targets in MATERIAL_ENTITIES:
        html_text, data = build_material(name, kind, summary, targets, rev)
        (OUT / FILE_OF[name]).write_text(html_text, encoding="utf-8")
        (OUT / (slug(name) + ".json")).write_text(
            json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        manifest["materials"].append({
            "name": name, "kind": kind, "reverseCount": data["reverseCount"],
            "html": FILE_OF[name], "json": slug(name) + ".json"})
    (OUT / "index.html").write_text(
        build_index(SERIES, MATERIAL_ENTITIES, rev), encoding="utf-8")
    (OUT / "index.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"equipment={len(SERIES)} kai={len(KAI_SERIES)} af={len(AF_SERIES)} "
          f"materials={len(MATERIAL_ENTITIES)} "
          f"bands={dict(Counter(band_of(p['title']) for p in SERIES))}")
    for m in manifest["materials"]:
        print(f"  material {m['name']} reverse={m['reverseCount']}")


BANNED = ["旧仕様", "削除されました", "廃止", "現行経路ではない", "元データに記載がない",
          "旧名誉あるアークロン勲章交換", "名誉あるアークロン勲章",
          "深層Ⅳ", "深層Ⅴ", "深層Ⅵ", "削除", "旧情報", "不足情報",
          "記載がない", "記載なし", "未確定", "要検証", "旧交換", "撤去済み"]

def verify():
    errors = []
    manifest = json.loads((OUT / "index.json").read_text(encoding="utf-8"))
    equip, mats = manifest["equipment"], manifest["materials"]
    print(f"manifest equipment={len(equip)} materials={len(mats)}")
    print("bands:", dict(Counter(e["band"] for e in equip)))
    print("slots:", dict(Counter(e["slot"] for e in equip)))
    html_files = sorted(OUT.glob("*.html"))
    json_files = sorted(OUT.glob("*.json"))
    print(f"files html={len(html_files)} json={len(json_files)}")
    if len(html_files) != len(equip) + len(mats) + 1:
        errors.append("html file count mismatch")
    extra_json = 1 if (OUT / "new-entity-classification.json").exists() else 0
    if len(json_files) != len(equip) + len(mats) + 1 + extra_json:
        errors.append("json file count mismatch")
    # JSON妥当性 + 必須キー
    for jf in json_files:
        try:
            data = json.loads(jf.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            errors.append(f"json parse {jf.name}: {e}")
            continue
        if jf.name not in ("index.json", "new-entity-classification.json"):
            for k in ("entity", "acquisition", "usedAsMaterialFor", "gaps"):
                if k not in data:
                    errors.append(f"{jf.name} missing {k}")
    # 旧情報注記パターン全件検索 + リンク整合 + セクション
    banned_hits = Counter()
    link_count = 0
    for hf in html_files:
        text = hf.read_text(encoding="utf-8")
        for pat in BANNED:
            if pat in text:
                banned_hits[pat] += 1
                errors.append(f"banned '{pat}' in {hf.name}")
        for href in re.findall(r'href="([^"]+)"', text):
            link_count += 1
            if not (OUT / href).exists():
                errors.append(f"broken link {hf.name} -> {href}")
        if hf.name != "index.html":
            if "入手方法" not in text:
                errors.append(f"{hf.name} missing section 入手方法")
            # 改・セイクリッドとエクリプスAFディフェンシオは進化先が無く逆引きを出さない
            terminal = (hf.name.startswith("改・セイクリッド")
                        or hf.name.endswith("- ディフェンシオ.html"))
            if not terminal and hf.name not in {m["html"] for m in mats}:
                if "素材としての用途（逆引き）" not in text:
                    errors.append(f"{hf.name} missing section 素材としての用途（逆引き）")
            # 空セクション（見出し直後に次の見出し/終了）がないこと
            if re.search(r"<h2>[^<]+</h2>\s*(<h2>|</div>\s*</body>)", text):
                errors.append(f"{hf.name} has empty section")
    print(f"links checked={link_count} banned_hits={dict(banned_hits)}")
    # 装備: 性能・条件が空でないこと、個別ページの必要素材との突き合わせ
    checked = 0
    for p in SERIES:
        info = parse_equipment(p)
        if not info["stats"] or not info["条件"]:
            errors.append(f"empty stats/condition {p['title']}")
        lines, _ = body_lines(p)
        for line in lines:
            if line.startswith("必要素材:"):
                # 例: 必要素材: シトリン×10、古代精霊の霊薬×6、...
                want = {}
                for part in line[len("必要素材:"):].strip().split("、"):
                    m = re.match(r"(.+?)×(\d+)$", part.strip())
                    if m:
                        want[m.group(1)] = int(m.group(2))
                got = dict(acquisition(p)[0][2])
                if want != got:
                    errors.append(f"material mismatch {p['title']}: page={want} view={got}")
                checked += 1
    print(f"individual-page material cross-check pages={checked}")
    for p in KAI_SERIES:
        info = parse_equipment(p)
        if not info["stats"] or not info["条件"]:
            errors.append(f"empty stats/condition {p['title']}")
    af_stats = artifact_stats()
    if len(af_stats) != len(AF_SERIES):
        errors.append(f"artifact stats {len(af_stats)} != {len(AF_SERIES)}")
    for p in AF_SERIES:
        info = af_stats.get(p["title"], {})
        if not info.get("stats") or not info.get("条件"):
            errors.append(f"empty af stats/condition {p['title']}")
    # 逆引き整合: 素材JSONのusedAsMaterialForが実在装備を指すこと
    equip_names = {e["name"] for e in equip}
    for m in mats:
        data = json.loads((OUT / m["json"]).read_text(encoding="utf-8"))
        for u in data["usedAsMaterialFor"]:
            if u["name"] not in equip_names:
                errors.append(f"material {m['name']} reverse -> unknown {u['name']}")
        if data["reverseCount"] != len(data["usedAsMaterialFor"]):
            errors.append(f"material {m['name']} reverseCount mismatch")
    if errors:
        print("VERIFY FAILED")
        for e in errors[:50]:
            print(" -", e)
        return 1
    print("VERIFY OK")
    return 0

if __name__ == "__main__":
    if "--verify" in sys.argv:
        sys.exit(verify())
    main()
