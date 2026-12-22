#!/usr/bin/env python3
"""quest全件 + recipe全系統の知識ビュー生成（2026-12-18）。

入力: generated/index.json（pages配列）+ generated/shards/shard-*.json
出力: knowledge/views/quest/ , knowledge/views/recipe/ ,
      knowledge/views/quest-recipe-notes.md , knowledge/views/verification.json
表示原則: ビューには現行情報のみ。旧仕様・削除済み・不足情報の注記は
HTMLに出さず、JSONの gaps / removedOldNotes にのみ保持する。
【廃止】クエスト・表なし見出し・削除済みクエスト・作成不可能レシピは
資料棚（archive.json）へ落とし、ビューを生成しない。
交換recipeは現行一覧（Quest/勲章交換＋公式変更）と突き合わせ済みのものだけを
キュレーションして生成する（parse_exchange）。裏が取れない候補は資料棚へ記録する。
再実行可能: 出力ディレクトリの生成物（*.html / *.json）を毎回作り直す。
"""
import collections, glob, hashlib, html as html_lib, json, os, re, unicodedata
from urllib.parse import quote, unquote
from lxml import html as LH

_KNOWLEDGE_DIR = (os.environ.get("TALWIKI_KNOWLEDGE_DIR")
                  or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "..", "..", "build", "knowledge"))
_DATA_DIR = (os.environ.get("TALWIKI_DATA_DIR")
             or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "data"))
_ROOT_DIR = (os.environ.get("TALWIKI_ROOT_DIR")
             or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "build"))
HERE = _KNOWLEDGE_DIR
BASE = _ROOT_DIR
GEN = os.path.join(BASE, "generated")
VIEWS = os.path.join(HERE, "views")
QDIR = os.path.join(VIEWS, "quest")
RDIR = os.path.join(VIEWS, "recipe")
GENERATED_AT = "2026-12-18"

CSS = """  body{font-family:-apple-system,"Hiragino Kaku Gothic ProN","Noto Sans JP",sans-serif;margin:0;background:#f6f7f9;color:#1c2430;line-height:1.65}
  .wrap{max-width:880px;margin:0 auto;padding:24px 16px 64px}
  .badge{display:inline-block;padding:1px 8px;border-radius:999px;font-size:12px;background:#e8ecf3;color:#445;margin-right:6px}
  .badge.now{background:#dcefe2;color:#175c2e}.badge.unknown{background:#f3e8d8;color:#7a5410}
  h1{font-size:28px;margin:8px 0 4px} h2{font-size:19px;margin:32px 0 10px;border-bottom:2px solid #d5dbe6;padding-bottom:4px}
  h3{font-size:15px;margin:18px 0 6px}
  .card{background:#fff;border:1px solid #dde3ec;border-radius:12px;padding:16px 18px;margin:12px 0}
  .step{display:flex;gap:14px}.stepno{flex:0 0 34px;height:34px;border-radius:50%;background:#2f5fb3;color:#fff;font-weight:700;display:flex;align-items:center;justify-content:center}
  .stepbody{flex:1}.stepbody h3{margin-top:4px}
  table{width:100%;border-collapse:collapse;background:#fff}th,td{border:1px solid #dde3ec;padding:8px 10px;text-align:left;vertical-align:top;font-size:14px}
  th{background:#eef1f6;white-space:nowrap}
  ul{margin:6px 0;padding-left:20px}li{margin:3px 0}
  .src{font-size:12px;color:#667}.gap{background:#fff8ec;border-color:#ecd9ae}
  .total{background:#eef4ff;border-color:#c3d4f5}
  code{background:#eef1f6;padding:1px 5px;border-radius:4px}
  a{color:#2f5fb3}"""

FORBIDDEN = ["旧仕様", "削除されました", "廃止", "現行経路ではない",
             "元データに記載がない", "旧情報", "撤去済み", "現在作成不可能", "未確認"]
OLD_SEGMENT_RE = re.compile(
    r"旧仕様|削除されました|削除された|廃止|現行経路ではない|元データに記載がない"
    r"|撤去済み|現在作成不可能|旧情報|未確認|【旧】|（旧）|\(旧\)|^旧[\s　]"
    r"|変更されました|減少しました|増加しました|文字化け|不要になった|新方式に移行")
DEEP_OLD_RE = re.compile(r"[^、／/\s]*深層[ⅣⅤⅥ][^、／/\s]*")


def esc(s):
    return html_lib.escape(str(s), quote=True)


def txt(e):
    return re.sub(r"\s+", " ", e.text_content()).strip()


def norm(s):
    return unicodedata.normalize("NFKC", s or "").replace(" ", "").replace("　", "")


def slugify(s, limit=70):
    s = unicodedata.normalize("NFKC", s or "")
    s = re.sub(r'[\\/:*?"<>|#%]+', "-", s)
    s = re.sub(r"\s+", "-", s).strip("-.")
    return (s[:limit].rstrip("-.") or "untitled")


class Slugger:
    def __init__(self):
        self.used = {}

    def slug(self, base):
        base = slugify(base)
        if base not in self.used:
            self.used[base] = 1
            return base
        self.used[base] += 1
        cand = f"{base}-{self.used[base]}"
        while cand in self.used:
            self.used[base] += 1
            cand = f"{base}-{self.used[base]}"
        self.used[cand] = 1
        return cand


def sanitize(text):
    """表示用に旧情報セグメントを除去。(clean, removed[]) を返す。"""
    if not text:
        return "", []
    removed = []
    if "名誉あるアークロン勲章交換クエスト" in text:
        removed.append("名誉あるアークロン勲章交換クエスト")
        text = text.replace("名誉あるアークロン勲章交換クエスト", "／")
    def _deep(m):
        removed.append(m.group(0))
        return ""
    text = DEEP_OLD_RE.sub(_deep, text)
    text = re.sub(r"[／/、]{2,}", "／", text).strip(" ／/、")
    parts = re.split(r"(?<=。)|(?=※)|(?<=\n)", text)
    kept = []
    for part in parts:
        p = part.strip()
        if not p:
            continue
        if OLD_SEGMENT_RE.search(p):
            removed.append(p)
        else:
            kept.append(p)
    clean = "".join(kept).strip()
    clean = re.sub(r"\s+", " ", clean).strip(" ／/、")
    return clean, removed


def expand_table(tb):
    """rowspan/colspanを展開したセル文字列グリッドを返す。"""
    grid, spans = [], {}
    for tr in tb.findall(".//tr"):
        row, col, ci = [], 0, 0
        cells = tr.xpath("./th|./td")
        while ci < len(cells) or col in spans:
            if col in spans:
                val, rem = spans[col]
                row.append(val)
                if rem - 1 == 0:
                    del spans[col]
                else:
                    spans[col] = (val, rem - 1)
                col += 1
            else:
                c = cells[ci]; ci += 1
                v = txt(c)
                rs = int(c.get("rowspan") or 1); cs = int(c.get("colspan") or 1)
                for _ in range(cs):
                    row.append(v)
                    if rs > 1:
                        spans[col] = (v, rs - 1)
                    col += 1
        if any(row):
            grid.append(row)
    return grid


def load():
    idx = json.load(open(os.path.join(GEN, "index.json")))
    pages = idx.get("pages") or idx.get("items")
    bodies = {}
    for f in sorted(glob.glob(os.path.join(GEN, "shards/shard-*.json"))):
        bodies.update(json.load(open(f))["pages"])
    return pages, bodies


pages, bodies = load()
by_title = {}
for p in pages:
    by_title.setdefault(p["title"], []).append(p)


def name_dict(category):
    d = {}
    for p in pages:
        if p["category"] != category:
            continue
        for cand in {p["title"], p["name"]}:
            for key in {norm(cand), norm(cand).lstrip("†")}:
                if key:
                    d.setdefault(key, []).append(p["id"])
    return d


ITEMS = name_dict("アイテム・装備")
ITEM_NAMES = sorted({p["title"] for p in pages if p["category"] == "アイテム・装備"}
                    | {p["name"] for p in pages if p["category"] == "アイテム・装備"},
                    key=len, reverse=True)
ITEM_NAME_SET_NORM = {norm(n).lstrip("†"): n for n in ITEM_NAMES}


# 表記ゆれの正規化（2026-12-18）。材料名として現れる別表記を既存実体の名前に寄せる。
# †アクィルスブレード: 武器系列の接尾辞ゆれ（実体は†アクィルスブレイド）。
# 豚の炭火焼き/浄化P(小): レシピ出力名（豚の炭火焼/浄化(小)）の別表記。
# 幽霊クラゲ: 釣り対応表の幽霊くらげと同一。
NAME_ALIASES = {
    "†アクィルスブレード": "†アクィルスブレイド",
    "豚の炭火焼き": "豚の炭火焼",
    "幽霊クラゲ": "幽霊くらげ",
    "浄化P(小)": "浄化(小)",
}


def canonical_name(name):
    name = (name or "").strip()
    if name in NAME_ALIASES:
        return NAME_ALIASES[name]
    for alias, canonical in NAME_ALIASES.items():
        if norm(alias) == norm(name):  # 全角Ｐ等の幅ゆれを吸収
            return canonical
    return name


def match_item(name):
    name = canonical_name(name)
    ids = ITEMS.get(norm(name).lstrip("†")) or ITEMS.get(norm(name))
    return ids[0] if ids else None


def tokenize(text):
    tokens, depth, cur = [], 0, ""
    for ch in text or "":
        if ch in "(（":
            depth += 1
        elif ch in ")）":
            depth = max(0, depth - 1)
        if depth == 0 and ch in "、,，;；､":
            tokens.append(cur); cur = ""
        else:
            cur += ch
    if cur:
        tokens.append(cur)
    return [t.strip() for t in tokens if t.strip()]


def parse_item_tokens(text):
    out = []
    for tok in tokenize(text):
        tok = tok.lstrip("⇒").strip()
        if tok in ("なし", "無し", "-", "―", ""):
            continue
        note = None
        m = re.search(r"[（(]([^()（）]*)[）)]\s*$", tok)
        core = tok
        if m and not re.search(r"[x×ｘ]\s*\d+\s*$", tok):
            note, core = m.group(1), tok[:m.start()].strip()
        # 区切りなしで連結された「名前x個数名前x個数…」を分解する
        # （例: アクィルス武器x1古代騎士の武器の破片x5、深淵のコアx1アークロン激闘の証x100）。
        # 個数マーカーが2つ以上あり、末尾が個数（＋注記）で終わる場合のみ。
        markers = list(re.finditer(r"[x×ｘ]\s*([0-9]+(?:[~〜\-][0-9]+)?)", core))
        if len(markers) >= 2:
            trailing = core[markers[-1].end():].strip()
            tm = re.fullmatch(r"[（(]([^()（）]*)[）)]", trailing) if trailing else None
            if not trailing or tm:
                pos = 0
                for mk in markers:
                    name = canonical_name(core[pos:mk.start()])
                    if name:
                        out.append({"name": name, "quantity": mk.group(1),
                                    "note": note, "itemId": match_item(name),
                                    "raw": tok})
                    pos = mk.end()
                continue
        m = re.match(r"^(.+?)[x×ｘ]\s*([0-9]+(?:[~〜\-][0-9]+)?)\s*(?:[（(]([^()（）]*)[）)])?$", core)
        if m:
            name, qty, note2 = m.group(1).strip(), m.group(2), m.group(3)
            note = note or note2
        else:
            # 「古代○○(武器素材)×8アルカ・ブラッド武器作成を参照」のような
            # 個数の後に参照文が続く表記は、参照文を注記として切り分ける。
            m = re.match(r"^(.+?)[x×ｘ]\s*([0-9]+(?:[~〜\-][0-9]+)?)\s*(.+を参照)$", core)
            if m:
                name, qty = m.group(1).strip(), m.group(2)
                note = note or m.group(3).strip()
            else:
                name, qty = core.strip(), None
        name = canonical_name(name)
        out.append({"name": name, "quantity": qty, "note": note,
                    "itemId": match_item(name), "raw": tok})
    return out


def parse_materials_concat(text):
    text = re.sub(r"([x×ｘ]\d+?)(\d{1,3}(?:,\d{3})+)(SEED|P\.P)",
                  r"\1 \2\3", text, flags=re.I)
    cost_seed = cost_pp = None
    m = re.search(r"([\d,]+)\s*SEED", text, re.I)
    if m:
        cost_seed = int(m.group(1).replace(",", ""))
        text = text[:m.start()] + text[m.end():]
    m = re.search(r"([\d,]+)\s*P\.P", text)
    if m:
        cost_pp = int(m.group(1).replace(",", ""))
        text = text[:m.start()] + text[m.end():]
    mats, pos = [], 0
    for m in re.finditer(r"(.+?)[x×ｘ]\s*(\d+)", text):
        name = canonical_name(m.group(1).strip(" 、,，"))
        if name:
            mats.append({"name": name, "quantity": int(m.group(2)),
                         "itemId": match_item(name)})
        pos = m.end()
    residual = text[pos:].strip(" 、,，") if mats else text.strip()
    return mats, cost_seed, cost_pp, residual


def clean_recipe_name(raw):
    name = raw.strip().lstrip("⇒").strip()
    flags = {}
    m = re.search(r"好感度\s*([\d,]+)", name)
    if m:
        flags["affinity"] = int(m.group(1).replace(",", ""))
        name = re.sub(r"好感度\s*[\d,]+", "", name).strip()
    for tag in ("闇商品", "クエスト"):
        if f"({tag})" in name or f"（{tag}）" in name:
            flags[tag] = True
            name = name.replace(f"({tag})", "").replace(f"（{tag}）", "").strip()
    return name, flags


LABEL_MAP = {"条件": "condition", "補足": "supplement", "概要": "stepsText",
             "ITEM": "itemsText", "Item": "itemsText", "報酬": "rewardText",
             "備考": "note", "依頼書": "requestText"}
LICENSE_RE = re.compile(
    r"(調合|料理|AF製造|採集|釣り|漁獲|ライセンス)[^）)]*(習得|レベルアップ|Lvアップ)"
    r"|(習得|レベルアップ)[^）)]*(調合|料理|AF製造|採集|釣り|漁獲)"
    r"|(調合|料理|採集|釣り)スキルクエスト|アーティファクト製造スキル(習得|\(1\))")
DELETED_QUEST_RE = re.compile(r"クエストは[^。]*削除されました|削除されました[^。]*クエスト")


def parse_quest_page(page):
    root = LH.fromstring(bodies[page["id"]]["bodyHtml"])
    quests, section = [], None
    els = [e for e in root.iter() if isinstance(e.tag, str)]
    for i, e in enumerate(els):
        if e.tag == "h3":
            section = txt(e)
        if e.tag != "h4":
            continue
        raw_name = txt(e)
        block = []
        for e2 in els[i + 1:]:
            if e2.tag in ("h2", "h3", "h4"):
                break
            block.append(e2)
        table = next((x for x in block if x.tag == "table"), None)
        q = {"type": "quest", "rawName": raw_name, "region": page["title"],
             "section": section, "sourcePageId": page["id"],
             "sourcePage": page["name"], "sourceUrl": bodies[page["id"]]["sourceUrl"],
             "pageFreshness": page["freshness"], "reach": page["reach"]}
        name = raw_name
        q["abolished"] = "【廃止】" in name
        name = name.replace("【廃止】", "").strip()
        q["repeatable"] = bool(re.search(r"[（(]反復[）)]", name))
        name = re.sub(r"[（(]反復[）)]", "", name).strip()
        m = re.search(r"[（(]\s*Lv\s*(\d+)\s*以上\s*[）)]", name)
        q["nameMinLevel"] = int(m.group(1)) if m else None
        name = re.sub(r"[（(]\s*Lv\s*\d+\s*以上\s*[）)]", "", name).strip()
        m = re.search(r"[（(]([^()（）]*(?:習得|レベルアップ|進入クエスト|クエスト)[^()（）]*)[）)]\s*$", name)
        q["annotation"] = m.group(1) if m else None
        if m:
            name = name[:m.start()].strip()
        q["name"] = name
        fields, other = {}, {}
        if table is not None:
            last_key = None
            for tr in table.findall("./tbody/tr") or table.findall(".//tr"):
                cells = tr.xpath("./th|./td")
                if len(cells) >= 2:
                    label, val = txt(cells[0]), txt(cells[1])
                    key = LABEL_MAP.get(label)
                    if key:
                        fields[key] = (fields[key] + " / " + val) if key in fields else val
                        last_key = key
                    elif val:
                        other[label] = (other[label] + " / " + val) if label in other else val
                        last_key = None
                elif len(cells) == 1 and txt(cells[0]):
                    if last_key:
                        fields[last_key] += "\n" + txt(cells[0])
                    else:
                        other.setdefault("_single", []).append(txt(cells[0]))
        q.update(fields)
        if other:
            q["otherFields"] = other
        steps_text = fields.get("stepsText", "")
        parts = re.split(r"\n|(?=[①-⑳])", steps_text)
        q["steps"] = [p.strip() for p in parts if p.strip()] or ([steps_text] if steps_text else [])
        m = re.search(r"Lv\s*(\d+)\s*以上", fields.get("condition", ""))
        q["minLevel"] = int(m.group(1)) if m else q["nameMinLevel"]
        q["requiredItems"] = parse_item_tokens(fields["itemsText"]) if fields.get("itemsText") else []
        reward = fields.get("rewardText", "")
        m = re.search(r"([\d,]+)\s*seed", reward, re.I)
        q["rewardSeed"] = int(m.group(1).replace(",", "")) if m else None
        m = re.search(r"経験値\s*([\d,]+)", reward)
        q["rewardExp"] = int(m.group(1).replace(",", "")) if m else None
        q["extraText"] = [txt(x) for x in block if x.tag in ("p", "ul") and txt(x)]
        q["extraTableCount"] = len([x for x in block if x.tag == "table"][1:])
        q["hasTable"] = table is not None
        joined = " ".join(str(fields.get(k, "")) for k in
                          ("condition", "supplement", "stepsText", "rewardText", "note"))
        q["deletedQuest"] = bool(DELETED_QUEST_RE.search(joined))
        q["licenseSkillRelated"] = bool(LICENSE_RE.search(
            raw_name + " " + (q["annotation"] or "") + " " + fields.get("rewardText", "")))
        quests.append(q)
    return quests


# 2026-12-18 実態調査（quest-reality-research-2026-12-18.md）に基づく保持基準。
# (a) 現行の日課・週課・反復で主流層が回すもの
#     公式2026-06-17で主要コンテンツは日課→週課化。毎日残るのは挑戦課題・
#     毎日課題と明示的な毎日反復のみ。喪失の島[毎日]軍営ボス討伐4種は削除済み
#     （抽出範囲に無し）。プシーキーの再試練はマーキュリアル週間クエスト
#     （公式2026-11-18報酬変更）、虚像退治(1日)はクラブボス反復（公式2026-09-30）。
# (b) 現行コンテンツ連動
#     エクリプス素材、オルリー防衛戦（公式報酬表2026-11-18更新で週間7回）、
#     プラバ前哨基地系（公式2026-11-18で毎日/週間報酬ELSO化。主流層中心では
#     ないが現行）、ラルサ（主流層タグ・週7回/毎日反復、アカドラト/
#     ティルカルラグ連動）、精霊の神殿（入場報酬ELSO現行・ハード解放と反復）、
#     時の寺院（現行コンテンツ。オルリー防衛戦/革命の花火の前提チェーン）。
# (c) 一回限りだが現行必須
#     スキル習得・覚醒（極限は条件として言及のみで単独クエスト抽出なし）、
#     AF/ディフェンシオ製作（アカド→プシーキー→アークロン→エクリプスの
#     分岐製作。抽出範囲ではプラバAF・プシーキーAF）、オルランヌ制服
#     （報酬文で判定。公式2026-07-29現行確認）、エタの意志（公式2026-06-17
#     統合のルイナ・ジェネロ）。
# 機能していないため資料棚（2026-12-18 PixelWatch指摘＋クロール確認）:
#     [ルーン]系・一歩一歩（報酬がルーンスキル初期化/ルーン経験値の旧クエスト群。
#     初期化はルーンスキル初期化スクロール（公式ショップ販売）等が現行手段で、
#     前提の[ルーン]妖精との出会いは2026-09-02にシステムガイド統合で削除）、
#     [基本教育]ロングソードの生活案内（2018年影の塔チュートリアル。
#     2026-09-02にゼリッピガイドがUIベースへ改編され案内はガイドミッション側）、
#     [おしらせ]オルリー防衛戦攻略（ネニャフル寮情報の案内反復。防衛戦自体は
#     コンテンツ側で扱う）、アーティファクト製造スキル習得/(1)～(5)
#     （AF製造自体が現行主流AF帯と別系統。習得・レベルアップは
#     ライセンス習得スクロール（アーティファクト）等が公式ショップに現行販売）、
#     【共通スキル】キュアレイション/ディスペル（外伝1完了後のNPC取得で
#     クエストとして機能していない）。
# 資料棚のままにするもの（形骸化・旧地域・重複ポインタ）:
#     アルカディア反復（Lv240・主流層到達前）、デリンセヒル進入/ボス討伐と
#     シオカンヘイム導線（Lv205/250の旧地域チェーン、主流層の週課確認なし）、
#     狂った戦場（Lv265・時期不明、コイン交換はrecipe側）、カリル家大邸宅
#     報酬交換（Lv120ファッション交換）、[おしらせ]攻略のうちオルリー防衛戦
#     以外（旧ダンジョン案内。異界の峡谷攻略は防衛戦ではなく旧コンテンツ）、
#     交換ポインタのみのクエスト（ラルサ[交換]・勲章/コイン交換は交換recipeと
#     重複。白獅子の勲章交換は現行数値未提示でrecipe化できないため例外保持）、
#     本文空の見出し（[ルーン]ルーンマスター等）、名前の部分一致による誤判定
#     （ボンバープラバは曲がり坂の旧地域クエスト、[外伝2]ボルテールの要塞脱出は
#     外伝クリア後のLv130反復で進行ゲートではない、プラバ前哨基地ページの
#     「4次覚醒」は覚醒クエストへのポインタのみで重複）。
# 判定フィールドは名前・出典・セクション・手順に加え条件文・報酬文・補足文も
# 見る（エタ/オルランヌ制服/ディフェンシオは条件・報酬にしか出ないため）。
# ただし「プラバ」は素材・モンスター名の誤ヒットを避けるため出典ページと
# 明示名でのみ判定し、「オルランヌ」は「オルランヌ制服」まで一致させる。
QUEST_KEEP_EXPLICIT = {
    # (region, name) -> 理由
    ("ラルサ", "追従者討伐"): "ラルサ系（主流層反復）",
    ("ラルサ", "アカド・ネルガル降伏"): "ラルサ系（主流層反復）",
    ("ラルサ", "アブリエンキラ"): "ラルサ系（主流層反復）",
    ("ラルサ", "[交換] 割れた器"): "ラルサ系（主流層反復）",
    ("精霊師の村", "通過儀礼 (1)～(2)"): "精霊の神殿",
    ("精霊師の村", "7つの修練"): "精霊の神殿",
    ("カンタパルス", "時の寺院"): "時の寺院（現行コンテンツ前提）",
    ("精霊の森", "神のお告げの現場"): "時の寺院（現行コンテンツ前提）",
    ("精霊の森", "神のお告げの意味"): "時の寺院（現行コンテンツ前提）",
    ("精霊の森", "革命の完成"): "時の寺院（現行コンテンツ前提）",
    ("精霊の森", "嵐の如き革命"): "時の寺院（現行コンテンツ前提）",
    ("精霊の森", "暴君への反発"): "時の寺院（現行コンテンツ前提）",
}
QUEST_DROP_EXPLICIT = {
    # 機能していないクエスト（2026-12-18 PixelWatch指摘＋クロール確認）
    ("ネニャフル", "[ おしらせ ] オルリー防衛戦攻略"),
    ("カンタパルス", "アーティファクト製造スキル習得(1)(2)"),
    ("カンタパルス", "アーティファクト製造スキル(1)～(5)"),
    ("サンスル", "【共通スキル】 キュアレイション/ディスペル"),
    ("ルーンの庭園", "一歩一歩"),
    ("曲がり坂", "ボンバープラバ"),
    ("レンム軍の前哨基地", "[外伝2]ボルテールの要塞脱出"),
    ("プラバ前哨基地", "4次覚醒"),  # 覚醒クエストへのポインタのみ（重複）
    ("ルーンの庭園", "[ルーン] ルーンマスター"),  # 本文空の見出し
}


# 欠損復帰（2026-12-20監査§5.4）: 現行コンテンツ前提クエストは
# restored-entities.json の明示リストで保持する（「[外伝6] 旧友の遺品」は
# 名前に「旧」を含むが現行前提であり、下の旧字判定で落としてはいけない）。
# 言及のみで抽出範囲に無い分は build_restored_views.py が生成する。
import pathlib as _pathlib
RESTORED_QUEST_NAMES = {
    e["n"] for e in json.loads(
        (_pathlib.Path(_DATA_DIR) / "entities" / "restored-entities.json")
        .read_text(encoding="utf-8"))["entities"] if e["t"] == "quest"}

def quest_keep_reasons(q):
    """実態調査に基づく保持判定。基準は QUEST_KEEP_EXPLICIT 直上のコメント参照。"""
    name = q.get("name") or q.get("rawName") or ""
    region = q.get("region") or ""
    if name in RESTORED_QUEST_NAMES:
        return ["2026-12-20欠損復帰（現行コンテンツ前提）"]
    if "旧" in name:
        return []
    if (region, name) in QUEST_DROP_EXPLICIT:
        return []
    # 機能していないクエスト群（同上）: ルーン初期化報酬系・影の塔チュートリアル
    if name.startswith("[ルーン]") or "基本教育" in name:
        return []
    # 本文（条件・手順・報酬・補足）が空の見出しはビュー化しない
    if not any((q.get(k) or "").strip() for k in
               ("condition", "stepsText", "rewardText", "supplement", "note")) \
            and not q.get("extraText"):
        return []
    hay = name + q.get("sourcePage", "") + (q.get("section") or "")
    steps = q.get("stepsText", "") or ""
    cond = q.get("condition", "") or ""
    reward = q.get("rewardText", "") or ""
    supp = q.get("supplement", "") or ""
    reasons = []
    explicit = QUEST_KEEP_EXPLICIT.get((region, name))
    if explicit:
        reasons.append(explicit)
    for kw in ("マーキュリアル", "アビス", "エクリプス", "ルビコナ"):
        if kw in hay or kw in steps:
            reasons.append(kw)
    # プシーキー系: 再試練（マーキュリアル週間）・虚像退治（毎日）・AF製作
    if region == "リンゴの島" and ("プシーキーの再試練" in name
                                    or "プシーキーの虚像退治" in name):
        reasons.append("プシーキー再試練・虚像（現行反復）")
    if "ディフェンシオ" in cond + steps + reward and "AF" in name:
        reasons.append("AF／ディフェンシオ製作")
    if "オルリー防衛" in name + steps:
        reasons.append("オルリー防衛戦")
    if q.get("sourcePage") == "Quest/プラバ前哨基地":
        reasons.append("プラバ前哨基地系")
    if q.get("licenseSkillRelated") or "スキル" in name or "覚醒" in name:
        reasons.append("スキル系")
    if "エタの意志" in name or "エタの意志" in cond:
        reasons.append("エタの意志系")
    if "オルランヌ制服" in name + reward:
        reasons.append("オルランヌ制服取得")
    if re.search(r"Chapter|チャプター", hay):
        reasons.append("チャプター系")
    # 重複除去（順序保持）
    return list(dict.fromkeys(reasons))


def collect_quests():
    quest_pages = [p for p in pages if p["subcategory"] == "クエスト" and p["title"] != "List"]
    all_q = []
    for p in quest_pages:
        all_q += parse_quest_page(p)
    active, archive = [], []
    for q in all_q:
        reasons = []
        if q["abolished"]:
            reasons.append("abolished")
        if not q["hasTable"]:
            reasons.append("noTableNonQuestHeading")
        if q["deletedQuest"]:
            reasons.append("deletedQuest")
        keep = quest_keep_reasons(q)
        if keep:
            q["keepReasons"] = keep
        elif not reasons:
            reasons.append("notCurrentlyPlayed")
        if reasons:
            q["archiveReasons"] = reasons
            archive.append(q)
        else:
            active.append(q)
    return quest_pages, all_q, active, archive


def base_recipe(method, name, page, source_page):
    name = canonical_name(name)
    return {"type": "recipe", "method": method, "name": name,
            "outputItemId": match_item(name), "materials": [],
            "sourcePage": source_page, "sourceUrl": bodies[page["id"]]["sourceUrl"],
            "gaps": []}


def split_effect_materials(text, output_names_norm):
    """調合の「効能／材料」連結セルを切り分ける。材料名辞書の最長接尾辞照合を使う。"""
    cost_seed = None
    m = re.search(r"[（(]調合費[:：]\s*([\d,]+)\s*seed[）)]", text, re.I)
    if m:
        cost_seed = int(m.group(1).replace(",", ""))
        text = (text[:m.start()] + text[m.end():]).strip()
    effect = None
    if "／" in text:
        effect, text = text.split("／", 1)
        effect = effect.strip() or None
    # effect_parts は (文, 断片フラグ)。断片（HP、但し等）は読点でつなぐ。
    mats, effect_parts = [], [(effect, False)] if effect else []
    for tok in tokenize(text):
        m = re.match(r"^(.+?)[x×ｘ]\s*(\d+)(.*)$", tok, re.S)
        if m:
            core, qty, trailing = m.group(1).strip(), int(m.group(2)), m.group(3).strip()
            if trailing:
                effect_parts.append((trailing.strip("｡。"), False))
        else:
            core, qty = tok.strip(), None
        if "｡" in core or "。" in core:
            head, _, tail = re.split(r"[｡。]", core)[0], None, re.split(r"[｡。]", core)[-1]
            if tail and tail != core:
                effect_parts.append((core[:len(core) - len(tail)].strip("｡。"), False))
                core = tail
        # 辞書（アイテム実体＋調合出力）の最長接尾辞で材料名を確定する
        best = None
        core_norm = norm(core)
        for cand_norm, cand in list(ITEM_NAME_SET_NORM.items()) + list(output_names_norm.items()):
            if core_norm.endswith(cand_norm) and (best is None or len(cand_norm) > len(best[0])):
                best = (cand_norm, cand)
        if best and len(best[0]) < len(core_norm):
            prefix = core[:len(core) - len(best[1])].strip(" ｡。")
            if prefix:
                effect_parts.append((prefix, False))
            name = best[1]
        elif best:
            name = best[1]
        else:
            name = core
        name = canonical_name(name)
        # 個数が無く、辞書（アイテム実体・調合出力）にも無いトークンは
        # 材料ではなく効果文の断片（HP/MP、15分間 STAB、但し、使用した後等）。
        if qty is None and match_item(name) is None \
                and norm(name).lstrip("†") not in output_names_norm:
            if core:
                effect_parts.append((core.strip(" ｡。"), True))
            continue
        mats.append({"name": name, "quantity": qty, "itemId": match_item(name), "raw": tok})
    effect = None
    prev_fragment = False
    for part, is_fragment in effect_parts:
        if not part:
            continue
        if effect is None:
            effect = part
        elif prev_fragment:
            # 断片の続きは読点でつなぐ（但し、使用した後、20分間は…）
            effect += "、" + part
        elif is_fragment:
            effect += "。" + part
        else:
            effect += "。" + part
        prev_fragment = is_fragment
    if effect:
        effect = re.sub(r"｡", "。", effect)
    return effect, mats, cost_seed


def parse_chogo():
    page = by_title["調合スキル"][0]
    root = LH.fromstring(bodies[page["id"]]["bodyHtml"])
    grid = expand_table(root.findall(".//table")[1])
    output_names_norm = {}
    for row in grid:
        nm, _ = clean_recipe_name(row[0])
        output_names_norm[norm(nm).lstrip("†")] = nm
    recipes = []
    for row in grid:
        if len(row) < 6 or row[0] in ("レシピ名", "料理名"):
            continue
        name_raw, source, cell, level, condition, pp = row[:6]
        name, flags = clean_recipe_name(name_raw)
        effect, mats, cost_seed = split_effect_materials(cell, output_names_norm)
        r = base_recipe("調合", name, page, "Skill/ライセンススキル/調合スキル")
        r.update({"rawName": name_raw, "skillLevel": int(level) if level.isdigit() else None,
                  "condition": condition if condition not in ("-", "") else None,
                  "costPP": int(pp.replace(",", "")) if re.fullmatch(r"[\d,]+", pp) else None,
                  "costSeed": cost_seed, "effect": effect, "materials": mats,
                  "materialsRaw": cell, "recipeSource": source or None, "flags": flags})
        if r["skillLevel"] is None:
            r["gaps"].append(f"調合Lvが数値でない: {level}")
        recipes.append(r)
    # 闇レシピ表・系統図との突合（内部メモ用）
    dark_names = []
    for row in expand_table(root.findall(".//table")[2]):
        if len(row) >= 3 and row[0] != "購入先":
            for s in row[2].split("⇒"):
                s = re.sub(r"[（(]好感度[^）)]*[）)]", "", s).strip()
                if s:
                    dark_names.append(s)
    table_norm = {norm(r["name"]) for r in recipes}
    dark_unmatched = sorted({d for d in dark_names
                             if norm(canonical_name(d)) not in table_norm})
    body_text = txt(root)
    memo = {"tableRows": len(recipes), "bodyMentions113": "113" in body_text,
            "darkRecipeNames": len(dark_names), "darkNamesNotInTable": dark_unmatched}
    return recipes, memo


def parse_cooking():
    page = by_title["料理スキル"][0]
    root = LH.fromstring(bodies[page["id"]]["bodyHtml"])
    recipes, notes = [], []
    for ti, tb in enumerate(root.findall(".//table")[1:7], start=1):
        for tr in tb.findall("./tbody/tr"):
            cells = [txt(c) for c in tr.xpath("./th|./td")]
            if len(cells) == 1:
                notes.append({"skillLevel": ti, "note": cells[0],
                              "afterRecipe": recipes[-1]["name"] if recipes else None})
                continue
            if len(cells) == 11:
                cells = cells[1:]
            if len(cells) != 10:
                notes.append({"skillLevel": ti, "note": f"想定外のセル数{len(cells)}: {cells}"})
                continue
            for side in (cells[:5], cells[5:]):
                name_raw, mats_text, effect, supplement, source = side
                if not name_raw or name_raw == "-":
                    continue
                name, flags = clean_recipe_name(name_raw)
                mats, seed, pp, residual = parse_materials_concat(mats_text)
                r = base_recipe("料理", name, page, "Skill/ライセンススキル/料理スキル")
                r.update({"rawName": name_raw, "skillLevel": ti, "materials": mats,
                          "materialsRaw": mats_text, "costSeed": seed, "costPP": pp,
                          "effect": effect or None,
                          "prerequisiteChain": supplement if supplement not in ("", "-") else None,
                          "recipeSource": source or None, "flags": flags})
                if residual:
                    r["gaps"].append(f"材料分解の残差: {residual}")
                recipes.append(r)
    # 「現在作成不可能なレシピ」表（最終表）は資料棚へ
    archive = []
    last = root.findall(".//table")[-1]
    for row in expand_table(last):
        if len(row) >= 3 and row[1] and row[1] != "料理名":
            archive.append({"method": "料理", "name": row[1],
                            "archiveReasons": ["currentlyUncraftable"],
                            "sourcePage": "Skill/ライセンススキル/料理スキル",
                            "sourceUrl": bodies[page["id"]]["sourceUrl"]})
    return recipes, notes, archive


def parse_af():
    page = by_title["AF製造スキル"][0]
    root = LH.fromstring(bodies[page["id"]]["bodyHtml"])
    tb = root.findall(".//table")[1]
    recipes, cur_level, pending = [], None, None
    for tr in tb.findall("./tbody/tr"):
        cells = [txt(c) for c in tr.xpath("./th|./td")]
        if len(cells) == 2:
            method, mats_text = cells
            mats = [{"name": t["name"],
                     "quantity": int(t["quantity"]) if t["quantity"] and t["quantity"].isdigit() else t["quantity"],
                     "itemId": t["itemId"]} for t in parse_item_tokens(mats_text)]
            pending.update({"recipeSource": method, "materials": mats, "materialsRaw": mats_text})
            recipes.append(pending); pending = None
            continue
        name_raw, place, bonus = cells[0], cells[1], cells[2]
        rest = cells[3:]
        level, pp, condition = cur_level, None, None
        nums = [c for c in rest if re.fullmatch(r"[\d,]+", c)]
        texts = [c for c in rest if c and c != "-" and not re.fullmatch(r"[\d,]+", c)]
        if len(nums) == 2:
            level, pp = int(nums[0]), int(nums[1].replace(",", ""))
        elif len(nums) == 1:
            pp = int(nums[0].replace(",", ""))
        if texts:
            condition = texts[0]
        cur_level = level
        name, flags = clean_recipe_name(name_raw)
        pending = base_recipe("AF製造", name, page, "Skill/ライセンススキル/AF製造スキル")
        pending.update({"rawName": name_raw, "skillLevel": level, "recipePlace": place,
                        "equipmentBonus": bonus, "costPP": pp, "condition": condition,
                        "flags": flags})
    return recipes


def parse_synthesis():
    recipes = []
    for p in pages:
        body = bodies[p["id"]]["bodyHtml"]
        if "合成材料</h2>" not in body:
            continue
        root = LH.fromstring(body)
        for h in root.findall(".//h2"):
            if txt(h) != "合成材料":
                continue
            lis = [txt(x) for x in h.getparent().findall(".//li")]
            mats = []
            for li in lis:
                m = re.match(r"^(.+?)\s*[×x]\s*(\d+)$", li)
                if m:
                    nm = canonical_name(m.group(1).strip())
                    mats.append({"name": nm, "quantity": int(m.group(2)),
                                 "itemId": match_item(nm)})
                else:
                    nm = canonical_name(li)
                    mats.append({"name": nm, "quantity": None, "itemId": match_item(nm)})
            r = base_recipe("合成", p["title"], p, p["name"])
            r.update({"outputItemId": p["id"], "materials": mats, "materialsRaw": "、".join(lis)})
            recipes.append(r)
    return recipes


def parse_evolution():
    page = by_title["進化"][0]
    root = LH.fromstring(bodies[page["id"]]["bodyHtml"])
    part, rows = None, []
    for el in root.iter():
        if el.tag in ("h2", "h3", "h4") and txt(el) in ("兜", "鎧", "武器", "盾", "頭", "体", "手", "足"):
            part = txt(el)
        if el.tag == "table":
            grid = expand_table(el)
            if grid and grid[0][:4] == ["進化前", "必要素材", "進化後", "素材獲得方法"]:
                for row in grid[1:]:
                    if len(row) >= 4:
                        rows.append((part, row))
    groups = {}
    for part, row in rows:
        groups.setdefault((part, row[2]), []).append(row)
    recipes = []
    for (part, after), grows in groups.items():
        r = base_recipe("進化", after, page, "装備システム/進化")
        alternatives = []
        for before_raw, mats_text, _after, source in grows:
            before = canonical_name(before_raw)
            mats = [{"name": before, "quantity": 1, "itemId": match_item(before),
                     "role": "進化元"}]
            for t in parse_item_tokens(mats_text):
                mat = {"name": t["name"],
                       "quantity": int(t["quantity"]) if t["quantity"] and str(t["quantity"]).isdigit() else t["quantity"],
                       "itemId": t["itemId"]}
                if t.get("note"):
                    mat["note"] = t["note"]
                mats.append(mat)
            alternatives.append({"before": before, "materials": mats,
                                 "materialsRaw": mats_text, "materialSource": source or None})
        r.update({"part": part, "alternatives": alternatives,
                  "materials": alternatives[0]["materials"],
                  "materialSource": alternatives[0]["materialSource"]})
        recipes.append(r)
    return recipes, len(rows)


WEAPON_SERIES = [  # (作成系列, 進化元系列) 武器作成ページの必要アイテム表より
    ("アクィルス", "インファーナル"), ("アビス", "アクィルス"), ("エクリプス", "アビス")]


def parse_weapon_series():
    page = by_title["武器作成"][0]
    root = LH.fromstring(bodies[page["id"]]["bodyHtml"])
    grid = expand_table(root.findall(".//table")[2])
    series_rows = {}
    for row in grid:
        if len(row) >= 3:
            m = re.match(r"^(アクィルス|アビス|エクリプス)\(Lv", row[0])
            if m and m.group(1) not in series_rows:
                series_rows[m.group(1)] = row
    recipes = []
    for series, prev in WEAPON_SERIES:
        row = series_rows[series]
        # 必要アイテム欄から系列武器（進化元）以外の素材を取る
        mats_template = []
        for t in parse_item_tokens(row[1]):
            if t["name"].endswith("武器") and series not in t["name"]:
                continue  # 進化元は個別武器名に置換する
            mats_template.append({"name": t["name"],
                                  "quantity": int(t["quantity"]) if t["quantity"] and str(t["quantity"]).isdigit() else t["quantity"],
                                  "itemId": t["itemId"]})
        weapons = [p for p in pages if p["title"].startswith("†" + series)
                   and p["subcategory"] == "武器"]
        for w in weapons:
            suffix = w["title"][len("†" + series):]
            before = canonical_name("†" + prev + suffix)
            r = base_recipe("進化（武器）", w["title"], page, "Quest/武器作成")
            r.update({"outputItemId": w["id"], "part": "武器", "series": series,
                      "materials": [{"name": before, "quantity": 1,
                                     "itemId": match_item(before), "role": "進化元"}]
                                   + [dict(m) for m in mats_template],
                      "materialSource": row[2] or None})
            if series == "アビス":
                r["gaps"].append("双剣・双剣(sub)向けの素材数が別行にあるが、個別武器との対応は元データで確定できないため通常行の素材を採用")
            recipes.append(r)
    return recipes



# ---------------------------------------------------------------- 交換recipe
# 現行一覧との突き合わせ済みのみ採用する（2026-12-18）。
# 根拠: Quest/勲章交換の交換表（NPC交換一覧14件と一致）＋同ページ冒頭に反映された
# 公式「2026年11月18日アップデートのお知らせ」の変更（シトリン／プシーキーの破片／
# 金冠装飾）。白獅子の勲章交換は必要数調整・報酬ELSO化の新数値が公式未提示のため
# 本文の数値を採用せず見送る。名誉あるアークロン勲章との交換は日本版でできないため
# 採用しない。勲章交換以外では、現行ページにレートが明記されたものだけを採用する。
EXCHANGE_MAT5 = [("陽月の霊薬", 1), ("ゲシュタルトの破片", 1), ("変質したコア", 1),
                 ("イウェリドの予言書", 1), ("†輝く隕石かけら", 1)]
# (クエスト, 勲章, 必要数, NPC, 場所, Lv条件, 出力[(名前,個数[,注記])], 備考, 勲章の獲得手段)
EXCHANGE_ROWS = [
    ("名誉の勲章交換(1)", "名誉の勲章", 16, "アンタキア", "時の寺院", 190,
     [("武器ボックス(Lv.215)", 1), ("防具ボックス(Lv.215)", 1), ("盾ボックス(Lv.215)", 1)],
     "各装備品は操作キャラ用のみ選択可能", "オルリー防衛戦(ノーマル)／革命の花火"),
    ("名誉の勲章交換(2)", "名誉の勲章", 40, "アンタキア", "時の寺院", 190,
     [("アビリティ初期化スクロール", 1)], None, "オルリー防衛戦(ノーマル)／革命の花火"),
    ("信頼の勲章交換", "信頼の勲章", 8, "アンタキア", "時の寺院", 190,
     [("武器ボックス(Lv.215)", 1), ("防具ボックス(Lv.215)", 1), ("盾ボックス(Lv.215)", 1)],
     "各装備品は操作キャラ用のみ選択可能", "オルリー防衛戦(ハード)"),
    ("勇士の勲章交換(1)", "勇士の勲章", 62, "アシュル", "サンスル", 200,
     [("ルベ武器ボックス", 1), ("防具ボックス(Lv.240)", 1), ("盾ボックス(Lv.230)", 1),
      ("アーティファクトボックス(Lv.210)", 1)],
     "各装備品は操作キャラ用のみ選択可能。アーティファクトボックスの中身はランダム",
     "デリンセヒルボス(一般)討伐／反撃の夜"),
    ("勇士の勲章交換(2)", "勇士の勲章", 200, "アシュル", "サンスル", 200,
     EXCHANGE_MAT5, None, "デリンセヒルボス(一般)討伐／反撃の夜"),
    ("守護者の勲章交換(1)", "守護者の勲章", 60, "アシュル", "サンスル", 200,
     [("ベイラス武器ボックス", 1), ("防具ボックス(Lv.245)", 1), ("盾ボックス(Lv.245)", 1),
      ("アーティファクトボックス(Lv.235)", 1)],
     "各装備品は操作キャラ用のみ選択可能。アーティファクトボックスの中身はランダム",
     "デリンセヒルボス(ハード)討伐"),
    ("守護者の勲章交換(2)", "守護者の勲章", 200, "アシュル", "サンスル", 200,
     EXCHANGE_MAT5, None, "デリンセヒルボス(ハード)討伐"),
    ("勝利の勲章交換(1)", "勝利の勲章", 22, "ヘルイン", "レンム軍の前哨基地/作戦指揮所", 240,
     [("シエナ武器ボックス", 1), ("防具ボックス(Lv.255)", 1), ("盾ボックス(Lv.250)", 1),
      ("アーティファクトボックス(Lv.245)", 1)],
     "各装備品は操作キャラ用のみ選択可能。アーティファクトボックスの中身はランダム",
     "シオカンヘイム要塞ボス(一般)討伐／酷寒の支配者(ノーマル)"),
    ("勝利の勲章交換(2)", "勝利の勲章", 55, "ヘルイン", "レンム軍の前哨基地/作戦指揮所", 240,
     EXCHANGE_MAT5, None, "シオカンヘイム要塞ボス(一般)討伐／酷寒の支配者(ノーマル)"),
    ("征服の勲章交換(1)", "征服の勲章", 22, "ジナパ", "レンム軍の前哨基地/作戦指揮所", 240,
     [("ブリニクル武器ボックス", 1), ("防具ボックス(Lv.260)", 1), ("盾ボックス(Lv.260)", 1),
      ("アーティファクトボックス(Lv.255)", 1)],
     "各装備品は操作キャラ用のみ選択可能。アーティファクトボックスの中身はランダム",
     "シオカンヘイム要塞ボス(ハード)討伐／酷寒の支配者(ハード)"),
    ("征服の勲章交換(2)", "征服の勲章", 55, "ジナパ", "レンム軍の前哨基地/作戦指揮所", 240,
     EXCHANGE_MAT5, None, "シオカンヘイム要塞ボス(ハード)討伐／酷寒の支配者(ハード)"),
    ("大地のコイン交換", "大地のコイン", 140, "レヴ", "精霊師の村", 265,
     [("レーテ武器ボックス", 1), ("オブリビオ防具ボックス", 1), ("オブリビオ盾ボックス", 1)],
     "鎧は操作キャラ用のみ選択可能", "時空の狭間／狂った戦場／最後の祝祭"),
    ("火炎のコイン交換", "火炎のコイン", 100, "レヴ", "精霊師の村", 265,
     [("アニマ武器ボックス", 1), ("ドレイク防具ボックス", 1), ("ドレイク盾ボックス", 1)],
     "鎧は操作キャラ用のみ選択可能", "時空の狭間／狂った戦場／最後の祝祭"),
    ("海原のコイン交換", "海原のコイン", 98, "パートリス", "精霊師の村", 265,
     [("アクア防具ボックス", 1), ("アクア盾ボックス", 1), ("アーティファクトボックス(Lv.260)", 1)],
     "鎧は操作キャラ用のみ選択可能", "精霊の神殿ボス(一般)討伐"),
    ("暗黒のコイン交換", "暗黒のコイン", 84, "パートリス", "精霊師の村", 265,
     [("カリゴ防具ボックス", 1), ("カリゴ盾ボックス", 1), ("アーティファクトボックス(Lv.260)", 1)],
     "鎧は操作キャラ用のみ選択可能", "精霊の神殿ボス(ハード、ヘル)討伐／精霊戦争"),
    ("[交換] 超越の加護（兜・頭・手・脚）", "アブリエンキラ", 900, "浄化されたエヌマ", "ティルカルラグ", 290,
     [("†エンキリア・サークレット", 1, "兜"), ("†エンキリア・ゴルゲット", 1, "頭"),
      ("†エンキリア・ガントレット", 1, "手"), ("†エンキリア・ブーツ", 1, "脚")],
     "エンキリアセット装備", "ティルカルラグ"),
    ("[交換] 超越の加護（鎧）", "アブリエンキラ", 1050, "浄化されたエヌマ", "ティルカルラグ", 290,
     [("†エンキリア・アーマー", 1, "軽鎧"), ("†エンキリア・メイル", 1, "重鎧"),
      ("†エンキリア・リフレクトアーマー", 1, "魔鎧"), ("†エンキリア・スーツ", 1, "スーツ"),
      ("†エンキリア・ローブ", 1, "ローブ")],
     "エンキリア鎧。全ての鎧から選択可能", "ティルカルラグ"),
    ("[交換] 超越の加護（体）", "アブリエンキラ", 1200, "浄化されたエヌマ", "ティルカルラグ", 290,
     [("†エンキリア・ウィング", 1, "体")], None, "ティルカルラグ"),
    ("[交換] 極限の加護（セット装備アップグレード）", "アブリエンキラ", 300, "浄化されたエヌマ", "ティルカルラグ", 290,
     [("エンキリアセット装備", 1)], "同系統のヘリア・ブラッド防具と併せて交換", "ティルカルラグ"),
    ("[交換] 極限の加護（鎧アップグレード）", "アブリエンキラ", 450, "浄化されたエヌマ", "ティルカルラグ", 290,
     [("エンキリア鎧", 1)], "同系統のヘリア・ブラッド防具と併せて交換", "ティルカルラグ"),
    ("[交換] 極限の加護（体アップグレード）", "アブリエンキラ", 600, "浄化されたエヌマ", "ティルカルラグ", 290,
     [("†エンキリア・ウィング", 1, "体")], "同系統のヘリア・ブラッド防具と併せて交換", "ティルカルラグ"),
    ("[交換] 無意識からの贈り物", "マムド・デュシア", 500, "マアミ", "ラルサ", 285,
     [("パンドラの箱", 1), ("アカドの証", 1), ("エリドゥ合金", 2),
      ("エンキリア盾ボックス", 1), ("精霊の魂", 1)],
     None, "アカドラト／アカドラト深層"),
    ("[地下墓所] 約束と信念のモノグラム", "地下墓所の勲章", 90, "マルコム", "ケルティカ広場", 290,
     [("インファーナル素材", 1)], None, "忘却の地下墓所"),
    ("ビスムト交換（古代種族の宝箱1個）", "ビスムト", 8, "キキ", "リンゴの島", 300,
     [("古代種族の宝箱", 1)], None, "マーキュリアル洞窟"),
    ("ビスムト交換（古代種族の宝箱10個）", "ビスムト", 80, "キキ", "リンゴの島", 300,
     [("古代種族の宝箱", 10)], None, "マーキュリアル洞窟"),
    ("ビスムト交換（古代種族の宝箱100個）", "ビスムト", 800, "キキ", "リンゴの島", 300,
     [("古代種族の宝箱", 100)], None, "マーキュリアル洞窟"),
    ("試練の勲章交換（宝物箱1個）", "試練の勲章", 50, "メイリオナ・メルカルト", "アルカディア中心部", 310,
     [("メルカルト・キマイラの宝物箱", 1)], None, "メルカルト研究所"),
    ("試練の勲章交換（宝物箱10個）", "試練の勲章", 500, "メイリオナ・メルカルト", "アルカディア中心部", 310,
     [("メルカルト・キマイラの宝物箱", 10)], None, "メルカルト研究所"),
    ("[アークロン要塞] リラと会話", "アークロン勲章", 1000, "リラ", "アークロン要塞", 300,
     [("アークロン激闘の証", 1)], None, "アビス"),
    ("[記憶の森 前哨基地] デスポイナと会話", "月の女王の軍勲章", 100, "デスポイナ", "記憶の森 前哨基地", 310,
     [("偽・月の女王の軍の印章", 1)], None, "エクリプスダンジョン"),
]

EXCHANGE_OFFICIAL_NOTE = "公式「2026年11月18日アップデートのお知らせ」"
# 公式変更で裏が取れた交換（Quest/勲章交換冒頭に反映済み）
EXCHANGE_OFFICIAL_ROWS = [
    {"quest": "ビスムト交換1個（シトリン）", "medal": "ビスムト", "qty": 1,
     "npc": "キキ", "place": "リンゴの島", "minLevel": 300,
     "outputs": [("シトリン", 1)], "note": "「ビスムト交換10個（シトリン）」クエストもある",
     "medalSource": "マーキュリアル洞窟"},
    {"quest": "ビスムト交換（プシーキーの破片）", "medal": "ビスムト", "qty": 2,
     "npc": "キキ", "place": "リンゴの島", "minLevel": 300,
     "outputs": [("プシーキーの破片", None)], "note": None,
     "medalSource": "マーキュリアル洞窟",
     "gaps": ["出力個数は公式告知・元データに明記なし"]},
    {"quest": "金冠装飾交換", "medal": "地下墓所の勲章", "qty": 10,
     "npc": "マルコム", "place": "ケルティカ広場", "minLevel": None,
     "outputs": [("金冠装飾", 1)], "note": "キャラクターにつき1週間に5個まで（毎週月曜日00:00リセット）。交換した金冠装飾はテイルズID帰属で交換取引・TOM取引不可",
     "medalSource": "忘却の地下墓所"},
]

# 勲章交換以外で現行ページにレートが明記された交換
EXCHANGE_OTHER_ROWS = [
    {"quest": "プシーキーの破片交換", "medal": "プシーキーの痕跡", "qty": 1000,
     "npc": None, "place": "リンゴの島", "minLevel": None,
     "outputs": [("プシーキーの破片", 1, "1種を選択")],
     "note": "テイルズIDに帰属される", "medalSource": "エターナルケーブ",
     "sourcePage": "ミニゲーム/エターナルケーブ", "pageTitle": "エターナルケーブ",
     "gaps": ["交換窓口NPCは元データに明記なし（入場はリンゴの島のNPC「祭司長」のメニュー）"]},
    {"quest": "エオニス・ラピス交換", "medal": "エオニス・ラピスの破片", "qty": 10000,
     "npc": None, "place": None, "minLevel": None,
     "outputs": [("エオニス・ラピス", 1)],
     "note": "破片10,000個との交換で獲得する分はテイルズID帰属で、2026-12-02以降は帰属解除もできない。コンテンツ報酬等で入手する取引可能なエオニス・ラピスとは扱いが異なる", "medalSource": None,
     "sourcePage": "エタの意志", "pageTitle": "エタの意志",
     "gaps": ["交換窓口NPC・場所は元データに明記なし"]},
    {"quest": "クリムゾントローブ交換", "medal": "クリムゾンシャード", "qty": 10,
     "npc": "ユキダルマン族の長", "place": "ゆがんだ村", "minLevel": None,
     "outputs": [("クリムゾントローブ", 1)],
     "note": None, "medalSource": "ゆがんだ村ボス戦",
     "sourcePage": "ミニゲーム/ゆがんだ村ボス戦", "pageTitle": "ゆがんだ村ボス戦"},
]

# 裏が取れずビュー化しない交換候補（内部記録のみ。HTMLには出さない）
EXCHANGE_REJECTED = [
    {"method": "交換", "name": "白獅子の勲章交換（5行）", "archiveReasons": ["currentNumbersUnconfirmed"],
     "note": "公式2026-11-18で必要勲章数が調整され報酬SEEDがELSOへ変更されたが新数値は公式告知に未提示。本文の必要数・SEED額は旧値のため採用しない。ゲーム内実測待ち",
     "sourcePage": "Quest/勲章交換"},
    {"method": "交換", "name": "ビスムト交換（シトリン40個／400個の行）", "archiveReasons": ["supersededByOfficialChange"],
     "note": "公式2026-11-18でビスムト1個でシトリン1個が現行。旧表の40／400は採用しない",
     "sourcePage": "Quest/勲章交換"},
    {"method": "交換", "name": "名誉あるアークロン勲章との交換", "archiveReasons": ["notAvailableInJapanVersion"],
     "note": "日本版ではできないため採用しない。旧交換表由来の記述は表示から除去する",
     "sourcePage": "Quest/武器作成"},
    {"method": "交換", "name": "ゼリッP交換所", "archiveReasons": ["oldInformation"],
     "note": "鮮度が旧情報のため採用しない", "sourcePage": "ゼリッP交換所"},
    {"method": "交換", "name": "過去イベントの交換一覧", "archiveReasons": ["oldInformation"],
     "note": "タイアップ・季節イベント等の交換は旧情報のため採用しない", "sourcePage": "Event/各イベント"},
    {"method": "交換", "name": "異空間の旅行日誌コイン交換", "archiveReasons": ["eventEnded"],
     "note": "交換アイテムに2026年6月4日メンテナンスにて削除予定の記載があり現行として採用しない",
     "sourcePage": "Event/異空間の旅行日誌"},
    {"method": "交換", "name": "回廊ポイント交換（エクリプスコア材料箱300／エオニス破片500等）",
     "archiveReasons": ["noCurrentListInSourceData"],
     "note": "主観観測（VIP Wiki、2026-11-13観測）の言及のみで、現行一覧・交換窓口・条件が元データにないため採用しない",
     "sourcePage": "supplements/reality/observations.json"},
    {"method": "交換", "name": "アクレアの魔晶石交換", "archiveReasons": ["rateUnconfirmed"],
     "note": "公式2026-12-02で一括交換が追加されたことは確認できるが、等級ごとの交換レートが元データにないため採用しない",
     "sourcePage": "ミニゲーム/アバンドンロード"},
    {"method": "交換", "name": "挑戦課題の交換（たいへんよくできましたッピ／完了スタンプ）",
     "archiveReasons": ["buffRewardNotItemRecipe"],
     "note": "出力がバフ・SEEDでアイテムrecipeの形に合わないため、システム側の知識として保持しrecipe化しない",
     "sourcePage": "挑戦課題"},
    {"method": "交換", "name": "カリル家大邸宅の報酬交換クエスト", "archiveReasons": ["notCurrentlyPlayed"],
     "note": "Lv120の旧地域ファッション交換で現行の主流層コンテンツ連動ではないため、quest・recipeとも資料棚（2026-12-18再判定）",
     "sourcePage": "Quest/カリル家大邸宅"},
    {"method": "交換", "name": "木曜はぷにょりを掃除のクーポン交換", "archiveReasons": ["boxContentsNotExchangeRate"],
     "note": "ボックスの中身一覧であり交換レートとして確定できないため採用しない",
     "sourcePage": "ミニゲーム/木曜はぷにょりを掃除"},
    {"method": "交換", "name": "ルイナ・ラピス／ジェネロ・ラピスの上位素材交換",
     "archiveReasons": ["oldMethod"],
     "note": "元データに旧方式と明記されているため採用しない", "sourcePage": "エタの意志"},
]


def _exchange_recipe(row, page, source_page, basis, source_note=None):
    outputs = []
    for o in row["outputs"]:
        outputs.append({"name": canonical_name(o[0]),
                        "quantity": o[1] if len(o) > 1 else 1,
                        "note": o[2] if len(o) > 2 else None,
                        "itemId": match_item(o[0])})
    if len(outputs) == 1:
        name = outputs[0]["name"]
        if outputs[0]["quantity"] and outputs[0]["quantity"] > 1:
            name = f"{name}×{outputs[0]['quantity']}"
    else:
        name = row["quest"]
    r = base_recipe("交換", name, page, source_page)
    materials = [{"name": canonical_name(row["medal"]), "quantity": row["qty"],
                  "itemId": match_item(row["medal"])}]
    if "極限の加護" in row["quest"]:
        materials.append({"name": "同系統のヘリア・ブラッド防具", "quantity": None,
                          "itemId": None, "role": "併せて交換"})
    r.update({
        "questName": row["quest"], "exchangeNpc": row.get("npc"),
        "exchangePlace": row.get("place"), "minLevel": row.get("minLevel"),
        "outputs": outputs, "outputChoice": len(outputs) > 1,
        "outputItemId": outputs[0]["itemId"] if len(outputs) == 1 else None,
        "materials": materials,
        "materialsRaw": f"{row['medal']}×{row['qty']}",
        "note": row.get("note"), "medalSource": row.get("medalSource"),
        "basis": basis, "sourceNote": source_note,
        "gaps": list(row.get("gaps", [])),
    })
    return r


def parse_exchange():
    page = by_title["勲章交換"][0]
    recipes = []
    for quest, medal, qty, npc, place, lv, outputs, note, medal_source in EXCHANGE_ROWS:
        row = {"quest": quest, "medal": medal, "qty": qty, "npc": npc,
               "place": place, "minLevel": lv, "outputs": outputs,
               "note": note, "medalSource": medal_source}
        recipes.append(_exchange_recipe(
            row, page, "Quest/勲章交換",
            "Quest/勲章交換の現行交換表（NPC交換一覧と一致）"))
    for row in EXCHANGE_OFFICIAL_ROWS:
        recipes.append(_exchange_recipe(
            row, page, "Quest/勲章交換",
            "公式2026-11-18アップデート（Quest/勲章交換冒頭に反映）",
            source_note=EXCHANGE_OFFICIAL_NOTE))
    for row in EXCHANGE_OTHER_ROWS:
        other_page = by_title[row["pageTitle"]][0]
        recipes.append(_exchange_recipe(
            row, other_page, row["sourcePage"],
            "現行ページにレートが明記された交換"))
    rejected = [dict(x, sourceUrl=bodies[page["id"]]["sourceUrl"])
                for x in EXCHANGE_REJECTED]
    memo = {"adopted": len(recipes),
            "medalTableRows": len(EXCHANGE_ROWS),
            "officialRows": len(EXCHANGE_OFFICIAL_ROWS),
            "otherRows": len(EXCHANGE_OTHER_ROWS),
            "rejectedEntries": len(rejected)}
    return recipes, rejected, memo


# ---------------------------------------------------------------- HTML生成
def page_html(title, badges, body):
    badge_html = "".join(f'<span class="badge">{esc(b)}</span>' for b in badges)
    return ("<!DOCTYPE html>\n<html lang=\"ja\">\n<head>\n<meta charset=\"utf-8\">\n"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
            f"<title>{esc(title)}</title>\n<style>\n{CSS}\n</style>\n</head>\n"
            f"<body>\n<div class=\"wrap\">\n  <div>{badge_html}</div>\n{body}\n</div>\n</body>\n</html>\n")


def section(title, inner):
    return f"\n  <h2>{esc(title)}</h2>\n{inner}" if inner else ""


def card(inner):
    return f'  <div class="card">{inner}</div>'


def link_list(items):
    # items: [(label, href or None)]
    lis = []
    for label, href in items:
        lis.append(f'<li><a href="{esc(quote(href))}">{esc(label)}</a></li>' if href
                   else f"<li>{esc(label)}</li>")
    return "<ul>" + "".join(lis) + "</ul>" if lis else ""


def render_quest(q, recipe_link, quest_by_id):
    removed = []
    def clean(text):
        c, r = sanitize(text or "")
        removed.extend(r)
        return c
    badges = ["クエスト", q["region"]]
    if q["section"] and q["section"] != q["region"]:
        badges.append(q["section"])
    if q["repeatable"]:
        badges.append("反復")
    if q["minLevel"] is not None:
        badges.append(f"Lv{q['minLevel']}以上")
    if q["licenseSkillRelated"]:
        badges.append("ライセンススキル関連")
    body = f"  <h1>{esc(q['name'])}</h1>"
    if q["annotation"]:
        body += f"\n  <p>{esc(clean(q['annotation']))}</p>"
    cond = clean(q.get("condition", ""))
    if cond:
        body += section("条件", card(f"<p>{esc(cond)}</p>"))
    steps = [clean(s) for s in q["steps"]]
    steps = [s for s in steps if s]
    if steps:
        inner = ""
        for i, s in enumerate(steps, 1):
            inner += (f'  <div class="card step"><div class="stepno">{i}</div>'
                      f'<div class="stepbody"><p>{esc(s)}</p></div></div>\n')
        body += section("手順", inner.rstrip())
    if q["requiredItems"]:
        items = []
        for t in q["requiredItems"]:
            label = t["name"] + (f"×{t['quantity']}" if t["quantity"] else "")
            if t.get("note"):
                label += f"（{t['note']}）"
            items.append((label, recipe_link(t["name"], prefix="../recipe/")))
        body += section("必要アイテム", card(link_list(items)))
    reward = clean(q.get("rewardText", ""))
    if reward:
        body += section("報酬", card(f"<p>{esc(reward)}</p>"))
    supp = clean(q.get("supplement", ""))
    note = clean(q.get("note", ""))
    extra = [clean(x) for x in q["extraText"]]
    extra = [x for x in extra if x]
    supp_parts = [p for p in [supp, note] + extra if p]
    if supp_parts:
        body += section("補足", card("".join(f"<p>{esc(p)}</p>" for p in supp_parts)))
    related = []
    for pid in q.get("prerequisiteQuestIds", []):
        pq = quest_by_id[pid]
        related.append((f"前提：{pq['name']}（{pq['region']}）", pq["file"]))
    for sid in q.get("successorQuestIds", []):
        sq = quest_by_id[sid]
        related.append((f"後続：{sq['name']}（{sq['region']}）", sq["file"]))
    if related:
        body += section("関連クエスト", card(link_list(related)))
    body += (f'\n  <p class="src">出典：<a href="{esc(q["sourceUrl"])}">{esc(q["sourcePage"])}</a>'
             f"（TaleWikiクロール）</p>")
    q["removedOldNotes"] = removed
    return page_html(q["name"], badges, body)


def render_recipe(r, recipe_link, quest_links_for_output, used_by):
    removed = []
    def clean(text):
        c, rm = sanitize(text or "")
        removed.extend(rm)
        return c
    badges = ["レシピ", r["method"]]
    if r.get("skillLevel") is not None:
        badges.append(f"必要スキルLv{r['skillLevel']}")
    if r.get("part"):
        badges.append(r["part"])
    if r.get("exchangeNpc"):
        badges.append(f"NPC：{r['exchangeNpc']}")
    if r.get("minLevel") is not None:
        badges.append(f"Lv{r['minLevel']}以上")
    body = f"  <h1>{esc(r['name'])}</h1>"
    if r.get("questName"):
        body += f"\n  <p>交換クエスト：{esc(clean(r['questName']))}</p>"
    out_parts = []
    effect = clean(r.get("effect", ""))
    if effect:
        out_parts.append(f"<p>効果：{esc(effect)}</p>")
    if r.get("equipmentBonus"):
        out_parts.append(f"<p>装備補正：{esc(clean(r['equipmentBonus']))}</p>")
    if r.get("recipePlace"):
        out_parts.append(f"<p>入手場所：{esc(clean(r['recipePlace']))}</p>")
    if r.get("outputs"):
        items = []
        for o in r["outputs"]:
            label = o["name"] + (f"×{o['quantity']}" if o.get("quantity") else "")
            if o.get("note"):
                label += f"（{o['note']}）"
            href = recipe_link(o["name"])
            items.append((label, href if href and href != r["file"] else None))
        if r.get("outputChoice"):
            out_parts.append("<p>いずれか1つを選択</p>")
        out_parts.append(link_list(items))
    if out_parts:
        body += section("出力", card("".join(out_parts)))
    alternatives = r.get("alternatives") or [{"before": None, "materials": r["materials"],
                                              "materialSource": r.get("materialSource")}]
    mat_inner = ""
    for alt in alternatives:
        if len(alternatives) > 1 and alt.get("before"):
            mat_inner += f"<h3>進化元：{esc(alt['before'])}</h3>"
        items = []
        for m in alt["materials"]:
            label = m["name"] + (f"×{m['quantity']}" if m.get("quantity") else "")
            if m.get("role"):
                label += f"（{m['role']}）"
            href = recipe_link(m["name"])
            if href and href != r["file"]:
                items.append((label, href))
            else:
                items.append((label, None))
        mat_inner += link_list(items)
        src = clean(alt.get("materialSource", ""))
        if src:
            mat_inner += f"<p>素材の獲得方法：{esc(src)}</p>"
    if mat_inner:
        body += section("材料", card(mat_inner))
    cost_parts = []
    if r.get("costSeed"):
        cost_parts.append(f"費用：{r['costSeed']:,}SEED")
    if r.get("costPP"):
        cost_parts.append(f"消費P.P：{r['costPP']:,}")
    cond = clean(r.get("condition", ""))
    if cond:
        cost_parts.append(f"条件：{cond}")
    if r.get("exchangeNpc"):
        place = f"（{r['exchangePlace']}）" if r.get("exchangePlace") else ""
        cost_parts.append(f"交換NPC：{r['exchangeNpc']}{place}")
    elif r.get("exchangePlace"):
        cost_parts.append(f"交換場所：{r['exchangePlace']}")
    if r.get("minLevel") is not None:
        cost_parts.append(f"条件：Lv{r['minLevel']}以上")
    if r.get("medalSource"):
        cost_parts.append(f"交換素材の獲得手段：{clean(r['medalSource'])}")
    if r.get("note"):
        cost_parts.append(f"備考：{clean(r['note'])}")
    flags = r.get("flags") or {}
    if flags.get("affinity"):
        cost_parts.append(f"好感度：{flags['affinity']:,}")
    if cost_parts:
        body += section("費用・条件", card("".join(f"<p>{esc(p)}</p>" for p in cost_parts)))
    src_parts = []
    rsrc = clean(r.get("recipeSource", ""))
    if rsrc and rsrc != "-":
        src_parts.append(f"<p>{esc(rsrc)}</p>")
    chain = clean(r.get("prerequisiteChain", ""))
    if chain:
        src_parts.append(f"<p>前提レシピ：{esc(chain)}</p>")
    if src_parts:
        body += section("レシピ入手先", card("".join(src_parts)))
    reverse = []
    for other in used_by.get(norm(r["name"]).lstrip("†"), []):
        if other["file"] != r["file"]:
            reverse.append((f"{other['name']}（{other['method']}）", other["file"]))
    for qlabel, qhref in quest_links_for_output(r["name"]):
        reverse.append((qlabel, qhref))
    # 重複除去（順序保持）
    seen, uniq = set(), []
    for item in reverse:
        if item not in seen:
            seen.add(item); uniq.append(item)
    if uniq:
        body += section("この出力を使うもの", card(link_list(uniq[:60])))
    source_note = f"／{esc(r['sourceNote'])}" if r.get("sourceNote") else ""
    body += (f'\n  <p class="src">出典：<a href="{esc(r["sourceUrl"])}">{esc(r["sourcePage"])}</a>'
             f"（TaleWikiクロール）{source_note}</p>")
    r["removedOldNotes"] = removed
    return page_html(r["name"], badges, body)


# ---------------------------------------------------------------- メイン
def write_json(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def main():
    for d in (QDIR, RDIR):
        os.makedirs(d, exist_ok=True)
        for f in glob.glob(os.path.join(d, "*.html")) + glob.glob(os.path.join(d, "*.json")):
            os.remove(f)

    quest_pages, all_quests, quests, quest_archive = collect_quests()
    chogo, chogo_memo = parse_chogo()
    cooking, cooking_notes, recipe_archive = parse_cooking()
    af = parse_af()
    synthesis = parse_synthesis()
    evolution, evolution_rows = parse_evolution()
    weapon = parse_weapon_series()
    exchange, exchange_rejected, exchange_memo = parse_exchange()
    recipe_archive = recipe_archive + exchange_rejected
    recipes = chogo + cooking + af + synthesis + evolution + weapon + exchange

    qslug = Slugger()
    for q in quests:
        base = f"{q['region']}-{q['name']}"
        if q["annotation"]:
            base += f"-{q['annotation']}"
        q["slug"] = qslug.slug(base)
        q["file"] = q["slug"] + ".html"
        q["id"] = "quest:" + hashlib.sha1(
            f"{q['region']}|{q['rawName']}|{q['slug']}".encode()).hexdigest()[:12]
        q["gaps"] = []
        if not q.get("condition"):
            q["gaps"].append("条件欄なし")
        if not q.get("stepsText"):
            q["gaps"].append("概要（手順）欄なし")
        if not q.get("rewardText"):
            q["gaps"].append("報酬欄なし")
        if q["extraTableCount"]:
            q["gaps"].append(f"表外の追加表{q['extraTableCount']}件は未構造化")
    rslug = Slugger()
    for r in recipes:
        r["slug"] = rslug.slug(f"{r['method']}-{r['name']}")
        r["file"] = r["slug"] + ".html"
        r["id"] = "recipe:" + hashlib.sha1(
            f"{r['method']}|{r['name']}|{r['slug']}".encode()).hexdigest()[:12]

    quest_by_id = {q["id"]: q for q in quests}
    by_name = collections.defaultdict(list)
    for q in quests:
        if len(q["name"]) >= 3:
            by_name[q["name"]].append(q)
    names_sorted = sorted(by_name, key=len, reverse=True)
    for q in quests:
        cond = q.get("condition", "")
        prereqs = []
        if cond and re.search(r"クリア|達成|完了", cond):
            for nm in names_sorted:
                if nm in cond and nm != q["name"]:
                    cands = by_name[nm]
                    cand = next((c for c in cands if c["region"] == q["region"]), cands[0])
                    if cand["id"] not in prereqs:
                        prereqs.append(cand["id"])
                if len(prereqs) >= 5:
                    break
        q["prerequisiteQuestIds"] = prereqs
        q["successorQuestIds"] = []
    for q in quests:
        for pid in q["prerequisiteQuestIds"]:
            quest_by_id[pid]["successorQuestIds"].append(q["id"])

    method_priority = {"料理": 0, "調合": 1, "AF製造": 2, "合成": 3, "進化": 4,
                       "進化（武器）": 5, "交換": 6}
    output_recipe = {}
    for r in sorted(recipes, key=lambda x: method_priority.get(x["method"], 9)):
        output_recipe.setdefault(norm(r["name"]).lstrip("†"), r)
        # 交換の選択出力も入手経路として引けるようにする（製作系を優先）
        for o in r.get("outputs") or []:
            output_recipe.setdefault(norm(o["name"]).lstrip("†"), r)
    used_by = collections.defaultdict(list)
    for r in recipes:
        mats = []
        for alt in r.get("alternatives") or [{"materials": r["materials"]}]:
            mats += alt["materials"]
        for m in mats:
            used_by[norm(m["name"]).lstrip("†")].append(r)
    quest_requiring = collections.defaultdict(list)
    for q in quests:
        for t in q["requiredItems"]:
            quest_requiring[norm(t["name"]).lstrip("†")].append(q)

    def recipe_link(name, prefix=""):
        r = output_recipe.get(norm(name).lstrip("†"))
        return prefix + r["file"] if r else None

    def quest_links_for_output(name):
        return [(f"クエスト「{q['name']}」（{q['region']}）の必要アイテム",
                 "../quest/" + q["file"])
                for q in quest_requiring.get(norm(name).lstrip("†"), [])]

    for q in quests:
        with open(os.path.join(QDIR, q["file"]), "w", encoding="utf-8") as f:
            f.write(render_quest(q, recipe_link, quest_by_id))

    # 資料棚HTML（knowledge/archive/quest/）を判定結果と同期する。
    # notCurrentlyPlayed のみHTML化し、保持へ復帰した分・判定が変わった分の
    # 古いファイルは削除する。【廃止】・表なし・削除済みはHTML化しない。
    archive_dir = os.path.join(HERE, "archive", "quest")
    os.makedirs(archive_dir, exist_ok=True)
    archive_html = []
    for q in quest_archive:
        base = f"{q['region']}-{q['name']}"
        if q["annotation"]:
            base += f"-{q['annotation']}"
        q["slug"] = qslug.slug(base)
        q["file"] = q["slug"] + ".html"
        q["id"] = "quest:" + hashlib.sha1(
            f"{q['region']}|{q['rawName']}|{q['slug']}".encode()).hexdigest()[:12]
        q.setdefault("gaps", [])
        q["prerequisiteQuestIds"] = []
        q["successorQuestIds"] = []
        if q["archiveReasons"] == ["notCurrentlyPlayed"]:
            def archive_recipe_link(name, prefix=""):
                r = output_recipe.get(norm(name).lstrip("†"))
                return "../../views/recipe/" + r["file"] if r else None
            with open(os.path.join(archive_dir, q["file"]), "w", encoding="utf-8") as f:
                f.write(render_quest(q, archive_recipe_link, {}))
            archive_html.append(q["file"])
    for f in glob.glob(os.path.join(archive_dir, "*.html")):
        if os.path.basename(f) not in set(archive_html):
            os.remove(f)

    for r in recipes:
        with open(os.path.join(RDIR, r["file"]), "w", encoding="utf-8") as f:
            f.write(render_recipe(r, recipe_link, quest_links_for_output, used_by))

    new_entities = {}
    for r in recipes:
        roles = []
        if not r["outputItemId"] and not r.get("outputs"):
            roles.append(("output", r["name"]))
        for o in r.get("outputs") or []:
            if not o.get("itemId"):
                roles.append(("output", o["name"]))
        mats = []
        for alt in r.get("alternatives") or [{"materials": r["materials"]}]:
            mats += alt["materials"]
        for m in mats:
            if not m.get("itemId") and norm(m["name"]).lstrip("†") not in output_recipe:
                roles.append(("material", m["name"]))
        for role, nm in roles:
            key = norm(nm).lstrip("†")
            ent = new_entities.setdefault(key, {
                "type": "item", "name": nm, "isNewEntity": True,
                "sources": [], "usedInRecipes": [], "outputOfRecipes": []})
            src = {"page": r["sourcePage"], "url": r["sourceUrl"], "method": r["method"]}
            if src not in ent["sources"]:
                ent["sources"].append(src)
            lst = ent["outputOfRecipes"] if role == "output" else ent["usedInRecipes"]
            if r["id"] not in lst:
                lst.append(r["id"])
    new_entity_list = sorted(new_entities.values(), key=lambda e: e["name"])

    def quest_summary(q):
        return {"id": q["id"], "name": q["name"], "region": q["region"],
                "section": q["section"], "file": q["file"],
                "repeatable": q["repeatable"], "minLevel": q["minLevel"],
                "licenseSkillRelated": q["licenseSkillRelated"],
                "annotation": q["annotation"],
                "keepReasons": q.get("keepReasons", [])}

    def recipe_summary(r):
        s = {"id": r["id"], "name": r["name"], "method": r["method"],
             "file": r["file"], "skillLevel": r.get("skillLevel"),
             "outputItemId": r["outputItemId"]}
        if r["method"] == "交換":
            s.update({"questName": r.get("questName"),
                      "exchangeNpc": r.get("exchangeNpc"),
                      "outputs": [o["name"] for o in r.get("outputs") or []]})
        return s

    write_json(os.path.join(QDIR, "index.json"), {
        "generatedAt": GENERATED_AT, "count": len(quests),
        "quests": [quest_summary(q) for q in quests]})
    write_json(os.path.join(QDIR, "quests.json"), {
        "generatedAt": GENERATED_AT, "count": len(quests), "quests": quests})
    write_json(os.path.join(QDIR, "archive.json"), {
        "generatedAt": GENERATED_AT, "count": len(quest_archive),
        "note": "資料棚：ビュー生成しないクエスト・見出し",
        "archived": quest_archive})
    write_json(os.path.join(RDIR, "index.json"), {
        "generatedAt": GENERATED_AT, "count": len(recipes),
        "byMethod": dict(collections.Counter(r["method"] for r in recipes)),
        "recipes": [recipe_summary(r) for r in recipes]})
    write_json(os.path.join(RDIR, "recipes.json"), {
        "generatedAt": GENERATED_AT, "count": len(recipes), "recipes": recipes})
    write_json(os.path.join(RDIR, "archive.json"), {
        "generatedAt": GENERATED_AT, "count": len(recipe_archive),
        "note": "資料棚：ビュー生成しないレシピ。交換候補のうち現行一覧と"
                "突き合わせて裏が取れなかったものは理由付きでここに記録する",
        "archived": recipe_archive})
    write_json(os.path.join(RDIR, "new-item-entities.json"), {
        "generatedAt": GENERATED_AT, "count": len(new_entity_list),
        "note": "既存アイテム実体に照合できなかったrecipe出力・材料を新規アイテム実体として起こしたもの（名前・出典付き）",
        "entities": new_entity_list})

    qbody = "  <h1>クエスト知識ビュー一覧</h1>"
    for region in sorted({q["region"] for q in quests}):
        items = [(q["name"] + ("（反復）" if q["repeatable"] else ""), q["file"])
                 for q in quests if q["region"] == region]
        qbody += section(f"{region}（{len(items)}件）", card(link_list(items)))
    with open(os.path.join(QDIR, "index.html"), "w", encoding="utf-8") as f:
        f.write(page_html("クエスト知識ビュー一覧", ["クエスト", f"{len(quests)}件"], qbody))
    rbody = "  <h1>レシピ知識ビュー一覧</h1>"
    for method in ["調合", "料理", "AF製造", "合成", "進化", "進化（武器）", "交換"]:
        items = [(r["name"], r["file"]) for r in recipes if r["method"] == method]
        if items:
            rbody += section(f"{method}（{len(items)}件）", card(link_list(items)))
    with open(os.path.join(RDIR, "index.html"), "w", encoding="utf-8") as f:
        f.write(page_html("レシピ知識ビュー一覧", ["レシピ", f"{len(recipes)}件"], rbody))

    stats = {
        "questPages": len(quest_pages), "questExtracted": len(all_quests),
        "questViews": len(quests), "questArchived": len(quest_archive),
        "questArchiveReasons": dict(collections.Counter(
            reason for q in quest_archive for reason in q["archiveReasons"])),
        "questKeepReasons": dict(collections.Counter(
            reason for q in quests for reason in q.get("keepReasons", []))),
        "questArchiveHtml": len(archive_html),
        "questRepeatable": sum(1 for q in quests if q["repeatable"]),
        "questLicenseSkillRelated": sum(1 for q in quests if q["licenseSkillRelated"]),
        "questLicenseNames": [f"{q['region']}/{q['name']}" for q in quests if q["licenseSkillRelated"]],
        "questWithPrereq": sum(1 for q in quests if q["prerequisiteQuestIds"]),
        "recipesByMethod": dict(collections.Counter(r["method"] for r in recipes)),
        "recipeViews": len(recipes), "recipeArchived": len(recipe_archive),
        "synthesisMaterialRelations": sum(len(r["materials"]) for r in synthesis),
        "evolutionTableRows": evolution_rows,
        "chogoMemo": chogo_memo, "cookingNotes": cooking_notes,
        "exchangeMemo": exchange_memo,
        "exchangeRejectedNames": [x["name"] for x in exchange_rejected],
        "newItemEntities": len(new_entity_list),
        "cookingNewEntities": sum(1 for e in new_entity_list
                                  if any(s["method"] == "料理" for s in e["sources"])),
    }
    verification = verify(quests, recipes)
    stats["verification"] = verification
    write_json(os.path.join(VIEWS, "verification.json"), verification)
    write_notes(stats)
    print(json.dumps(stats, ensure_ascii=False, indent=1))


def verify(quests, recipes):
    html_files = sorted(glob.glob(os.path.join(QDIR, "*.html"))
                        + glob.glob(os.path.join(RDIR, "*.html")))
    forbidden_hits, broken_links, link_count = [], [], 0
    empty_sections, old_medal_hits = [], []
    for path in html_files:
        text = open(path, encoding="utf-8").read()
        for pat in FORBIDDEN:
            if pat in text:
                forbidden_hits.append({"file": os.path.relpath(path, VIEWS), "pattern": pat})
        if "名誉あるアークロン勲章" in text:
            old_medal_hits.append(os.path.relpath(path, VIEWS))
        # 空セクション: h2の直後にh2または出典行が来るもの
        for m in re.finditer(r"<h2>([^<]+)</h2>\s*(<h2>|<p class=\"src\">|</div>)", text):
            empty_sections.append({"file": os.path.relpath(path, VIEWS),
                                   "section": m.group(1)})
        for href in re.findall(r'href="([^"]+)"', text):
            if href.startswith(("http://", "https://", "#")):
                continue
            link_count += 1
            target = os.path.normpath(os.path.join(os.path.dirname(path), unquote(href)))
            if not os.path.exists(target):
                broken_links.append({"file": os.path.relpath(path, VIEWS), "href": href})
    json_files = sorted(glob.glob(os.path.join(QDIR, "*.json"))
                        + glob.glob(os.path.join(RDIR, "*.json")))
    json_ok = []
    for path in json_files:
        json.load(open(path, encoding="utf-8"))
        json_ok.append(os.path.relpath(path, VIEWS))
    return {"htmlFiles": len(html_files), "questHtml": len(quests) + 1,
            "recipeHtml": len(recipes) + 1,
            "forbiddenPatternHits": forbidden_hits,
            "internalLinksChecked": link_count, "brokenLinks": broken_links,
            "jsonFilesValid": json_ok,
            "emptySections": empty_sections,
            "oldMedalExchangeHits": old_medal_hits,
            "questSlugsUnique": len({q["slug"] for q in quests}) == len(quests),
            "recipeSlugsUnique": len({r["slug"] for r in recipes}) == len(recipes)}


def write_notes(s):
    v = s["verification"]
    lines = [
        "# quest・recipe横断展開メモ（内部メモ）",
        "",
        f"生成日: {GENERATED_AT}。生成スクリプト: `../build_quest_recipe_views.py`（再実行可能）。",
        "プッシュ・マージ・リリースはしていない（ローカル生成のみ）。",
        "",
        "## 生成件数",
        f"- quest: 対象{s['questPages']}ページから{s['questExtracted']}件抽出、"
        f"ビュー{s['questViews']}件、資料棚{s['questArchived']}件"
        f"（内訳: {s['questArchiveReasons']}）。",
        f"- quest内訳: 反復{s['questRepeatable']}件、ライセンススキル関連"
        f"{s['questLicenseSkillRelated']}件、前提クエスト関係付けあり{s['questWithPrereq']}件。",
        f"- recipe: ビュー{s['recipeViews']}件（{s['recipesByMethod']}）、"
        f"資料棚{s['recipeArchived']}件。",
        f"- 新規アイテム実体（未照合の出力・材料）: {s['newItemEntities']}件"
        f"（うち料理由来{s['cookingNewEntities']}件）。`recipe/new-item-entities.json`。",
        "",
        "## 判断・突合メモ",
        f"- 調合: レシピ表は{s['chogoMemo']['tableRows']}行。現行本文に「113」の表記は"
        f"{'ある' if s['chogoMemo']['bodyMentions113'] else 'ない'}。"
        f"闇レシピ表の名前{s['chogoMemo']['darkRecipeNames']}件のうち表に無いものは"
        f"{s['chogoMemo']['darkNamesNotInTable']}（NFKC正規化後）。"
        "本文「全113レシピ」との差18件は元データ内で確認できないため、"
        "表95件を正として生成し、差分はここに記録のみ（ビューには出さない）。",
        f"- 合成: 出力{s['recipesByMethod'].get('合成')}件・材料関係"
        f"{s['synthesisMaterialRelations']}件。設計書値418関係との差は現行データ実測を正とした。",
        f"- 進化: 進化表{s['evolutionTableRows']}行を出力単位に集約して"
        f"{s['recipesByMethod'].get('進化')}件（武器の進化元違いは alternatives として保持）。"
        "設計書値54件との差は現行データ実測を正とした。",
        f"- 武器: アクィルス／アビス／エクリプス各31種＝{s['recipesByMethod'].get('進化（武器）')}件を"
        "個別武器レシピとして生成（素材は武器作成ページの系列行、進化元は同系統の前系列武器）。"
        "アビスの双剣・双剣(sub)別素材行は個別武器との対応が確定できないため通常行を採用し、"
        "各JSONの gaps に記録した。",
        f"- 交換recipe: 現行一覧と突き合わせて{s['exchangeMemo']['adopted']}件生成"
        f"（勲章交換表{s['exchangeMemo']['medalTableRows']}行＋公式2026-11-18変更"
        f"{s['exchangeMemo']['officialRows']}件＋現行ページ明記の他交換"
        f"{s['exchangeMemo']['otherRows']}件）。採用根拠は各JSONの basis に記録。"
        "シトリンはビスムト1個で1個、プシーキーの破片はビスムト2個（出力個数は"
        "未明記のため表示しない）、金冠装飾は地下墓所の勲章10個で1個・週5個まで、"
        "アークロン激闘の証はアークロン勲章1,000個（NPCリラ）を現行として採用した。",
        f"- 交換の見送り: {s['exchangeMemo']['rejectedEntries']}区分を理由付きで"
        f"recipe/archive.json に記録（ビュー化しない）: {s['exchangeRejectedNames']}。"
        "白獅子の勲章交換は新数値が公式未提示のため本文数値を採用せず、"
        "名誉あるアークロン勲章との交換は日本版でできないため採用していない。"
        "既存の進化（武器）31件の素材獲得方法に残っていた同文字列は表示から除去し、"
        "各JSONの removedOldNotes に保持した。",
        "- 料理の販売注記行（単独セル）は帰属が表構造から確定できないため、"
        f"ビューには出さずここに記録: {json.dumps(s['cookingNotes'], ensure_ascii=False)}",
        "- ライセンススキル関連クエストの判定は見出し注記・報酬文の"
        "「（調合/料理/AF製造/採集/釣り/漁獲）…習得/レベルアップ」パターンによる機械判定。"
        f"該当: {s['questLicenseNames']}。"
        "設計書値15件との差は、AF製造の習得見出しとレベルアップ見出しを別々に数えたことによる（実測16件）。",
        "- 前提クエスト関係は条件文中のクエスト名照合（同地域優先、最大5件）。"
        "自由記述のため誤照合の可能性があり、JSONの prerequisiteQuestIds として保持する。",
        "- 表示原則対応: 旧仕様・削除済み・変更経緯・深層Ⅳ〜Ⅵ言及のセグメントは"
        "HTMLから除去し、各JSONの removedOldNotes に保持した。空セクションは出していない。",
        "- 【廃止】・削除済みクエスト・表なし見出しは資料棚（quest/archive.json）へ落とし、"
        "ビューを生成していない。料理の作成不可能レシピも同様（recipe/archive.json）。",
        "",
        "## 検証結果",
        f"- HTML {v['htmlFiles']}ファイル（quest {v['questHtml']} / recipe {v['recipeHtml']}、一覧含む）。",
        f"- 旧情報注記パターン {FORBIDDEN} のHTML混入: {len(v['forbiddenPatternHits'])}件"
        f"{v['forbiddenPatternHits'][:10]}",
        f"- 内部リンク {v['internalLinksChecked']}件を検査、リンク切れ {len(v['brokenLinks'])}件"
        f"{v['brokenLinks'][:10]}",
        f"- JSON妥当性: {v['jsonFilesValid']} を全てパース確認。",
        f"- slug一意性: quest={v['questSlugsUnique']} / recipe={v['recipeSlugsUnique']}。",
        f"- 空セクション: {len(v['emptySections'])}件{v['emptySections'][:10]}",
        f"- 名誉あるアークロン勲章のHTML混入: {len(v['oldMedalExchangeHits'])}件"
        f"{v['oldMedalExchangeHits'][:10]}",
        "",
        "## 残作業",
        "- 白獅子の勲章交換の現行数値確認（公式未提示のためゲーム内実測が必要）。",
        "- 回廊ポイント交換・アクレア魔晶石交換の現行一覧確認（裏が取れれば交換recipeへ追加）。",
        "- 調合113表記との差18件の所在確認（外部出典があれば補完）。",
        "- 前提クエスト・開始NPCの関係化精度の確認（名前照合の誤り点検）。",
        "- 新規アイテム実体の分類・入手先は build_new_entity_classification.py が"
        "item/new-entity-classification.json に出力する（本スクリプト再実行後は再実行が必要）。",
        "- 種別間相互リンクは build_cross_links_and_tags.py が cross-links.json と"
        "全種別HTMLの「関連ビュー（種別間）」へ反映する（本スクリプト再実行後は再実行が必要）。",
        "",
        "## 2026-12-18 quest保持判定のやり直し（実態調査に基づく）",
        "- 根拠: `../quest-reality-research-2026-12-18.md`（公式2026-06-17日課→週課化、"
        "2026-11-18プラバ/マーキュリアル報酬変更、2026-09-30クラブボス、"
        "2026-07-29オルランヌ制服現行確認）と `../quest-archive-inventory-2026-12-18.md`（棚卸し）。",
        "- 保持基準: (a)現行の日課・週課・反復で主流層が回すもの、(b)現行コンテンツ連動、"
        "(c)一回限りだが現行必須（スキル習得・覚醒、AF/ディフェンシオ製作、"
        "オルランヌ制服、エタ・ルーン・基本教育等の現行システム連動）。"
        "形骸化・旧地域クエストは資料棚。判定は条件文・報酬文も対象にし、"
        "「プラバ」「オルランヌ」は誤ヒット防止のため明示一致に限定した"
        "（詳細は build_quest_recipe_views.py の quest_keep_reasons 直上コメント）。",
        f"- 結果: questビュー {s['questViews']}件（保持理由別・重複あり: {s['questKeepReasons']}）。"
        f"資料棚 {s['questArchived']}件（内訳: {s['questArchiveReasons']}、"
        f"HTMLは knowledge/archive/quest/ に {s['questArchiveHtml']}件を同期）。",
        "- 資料棚から復帰39件: [エタの意志]ルイナ・ジェネロ2件、特別なもの"
        "（オルランヌ制服）1件、プシーキーAF2件・再試練4件・虚像退治1件、"
        "ラルサ反復3件＋[交換]割れた器1件、精霊の神殿2件、[ルーン]12件＋一歩一歩1件、"
        "基本教育4件（ルーンスキル編は既存保持）、時の寺院チェーン6件。",
        "- 保持から資料棚へ3件: ボンバープラバ（名前部分一致の誤判定・旧地域）、"
        "[外伝2]ボルテールの要塞脱出（外伝クリア後のLv130反復で進行ゲートではない）、"
        "プラバ前哨基地「4次覚醒」（覚醒クエストへのポインタのみで重複）。",
        "- 資料棚のまま: アルカディア反復4件（Lv240・主流層到達前）、"
        "デリンセヒル進入/ボス討伐・シオカンヘイム導線（Lv205/250旧地域チェーン）、"
        "狂った戦場3件（Lv265・時期不明、コイン交換はrecipe側）、"
        "カリル家大邸宅報酬交換10件（Lv120ファッション交換、recipe見送り理由も更新）、"
        "[おしらせ]攻略15件（オルリー防衛戦攻略のみ保持。異界の峡谷攻略は防衛戦ではない旧案内）、"
        "ラルサ[交換]4件・勲章/コイン交換ポインタ（交換recipeと重複）、"
        "[ルーン]ルーンマスター（本文空）、反復145件の残り（旧地域中心で現行週課/日課の確認なし）。",
        "- ディフェンシオは日課ではなく一回限りの製作・分岐として保持"
        "（抽出範囲ではプラバAF・プシーキーAF。アークロン/エクリプス世代の"
        "個別クエストは抽出範囲に無し）。喪失の島[毎日]軍営ボス討伐4種は削除済みで抽出範囲に無し。",
        "- ビューには旧情報・不足注記を出さない（判定根拠は本メモとJSONの keepReasons のみ）。",
    ]
    with open(os.path.join(VIEWS, "quest-recipe-notes.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
