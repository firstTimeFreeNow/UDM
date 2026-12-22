#!/usr/bin/env python3
"""TaleWiki知識ビュー横断展開: content/system/monster/npc/place をローカル生成する。
表示原則: 現行情報のみ。旧仕様・削除済み・変更経緯・不足情報はHTMLに出さずJSON gapsへ。
再実行可能: views/{content,system,monster,npc,place} を作り直す。プッシュ等はしない。
"""
import json, re, html, hashlib, glob, shutil, collections
from html.parser import HTMLParser
from pathlib import Path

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
TYPES = ["content", "system", "monster", "npc", "place"]
TYPE_LABEL = {"content": "コンテンツ", "system": "システム", "monster": "モンスター", "npc": "NPC", "place": "場所"}

FORBIDDEN = ["旧仕様", "削除されました", "削除され", "アップデートにより削除", "廃止", "現行経路ではない",
             "元データに記載がない", "元データにない", "元データには", "記載がない", "記載なし", "未提示",
             "旧値", "旧交換", "旧勲章", "旧情報", "旧数値", "撤去済み", "撤去され", "変更履歴",
             "要検証", "未確認", "不足情報", "現在は入手不可", "入手できなく", "使用できなく",
             "終了しました", "過去イベント", "過去の情報", "旧名誉"]
CHANGE_RE = re.compile(r"(変更され|変更しました|追加されました|追加された|調整され|据え置き|従来通り|以前は|かつて|"
                       r"20\d\d年[^。]{0,30}アップデートで|20\d\d/\d+/\d+以降の|以降のコンテンツ情報に基づく|追記で|追記：)")
SKIP_HEADING_RE = re.compile(r"(旧|削除|廃止|変更履歴|撤去|過去|他ページの掲載情報|Questリンク|リンク集|コメント|編集)")
NAV_HEADINGS = {"Questリンク", "関連リンク", "目次"}

def clean_text(t):
    t = html.unescape(t or "")
    # 日本版ではできない旧交換（名誉あるアークロン勲章→アークロン勲章）は表示しない。
    # 名声ポイント交換リスト中の同名アイテム自体の記載は現行のため残す。
    t = re.sub(r"名誉あるアークロン勲章\s*(?:->|→|⇒)\s*アークロン勲章", "", t)
    t = re.sub(r"\?+\s*%", "", t)
    t = t.replace("(?)", "").replace("（?）", "")
    t = t.replace("\u3000", " ")
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\s*\n\s*", " ", t)
    return t.strip(" ・")

def is_forbidden(t):
    return any(p in t for p in FORBIDDEN)

def clean_sentences(t):
    """段落は文単位で旧情報・変更経緯の文を落とす。"""
    if not t:
        return ""
    parts = re.split(r"(?<=。)", t)
    kept = [p.strip() for p in parts if p.strip() and not is_forbidden(p) and not CHANGE_RE.search(p)]
    return "".join(kept).strip()

def clean_block(t):
    t = clean_text(t)
    if not t or len(t) < 2:
        return ""
    if is_forbidden(t) and "。" not in t:
        return ""
    t = clean_sentences(t) if "。" in t else t
    if not t or is_forbidden(t) or CHANGE_RE.search(t):
        return ""
    # リンク羅列・ナビゲーションらしきブロックを除外
    if t.count("、") >= 12 and "。" not in t and len(t) < 400:
        return ""
    if re.fullmatch(r"[\w/・、\s\-ー]+", t) and t.count("、") >= 6:
        return ""
    return t

class BlockParser(HTMLParser):
    """bodyHtml -> [(kind, text_or_rows)] kind: h2..h5/p/li/table。表は行×セルのテキスト。"""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks = []
        self.stack = []          # (tag, buf list)
        self.table = None        # list of rows
        self.row = None
        self.cell = None
        self.skip_depth = 0
        self.rich_depth = 0
        self.dt_text = ""
    def handle_starttag(self, tag, attrs):
        if tag == "div" and "tw-rich" in dict(attrs).get("class", ""):
            self.rich_depth += 1
            self.stack.append(("p", []))
            return
        if tag in ("script", "style"):
            self.skip_depth += 1
            return
        if tag == "br":
            self._feed(" ")
            return
        if tag == "table":
            self.table = []
        elif tag == "tr" and self.table is not None:
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []
        elif tag in ("dt", "dd"):
            self.stack.append((tag, []))
        elif tag in ("h2", "h3", "h4", "h5", "p", "li"):
            if self.rich_depth and tag in ("p", "li"):
                return
            self.stack.append((tag, []))
    def handle_endtag(self, tag):
        if tag == "div" and self.rich_depth:
            self.rich_depth -= 1
            if self.rich_depth == 0:
                for i in range(len(self.stack) - 1, -1, -1):
                    if self.stack[i][0] == "p":
                        _, buf = self.stack.pop(i)
                        text = clean_text(" ".join(buf))
                        if text:
                            self.blocks.append(("p", text))
                        break
            return
        if tag in ("script", "style"):
            self.skip_depth = max(0, self.skip_depth - 1)
            return
        if tag in ("td", "th") and self.cell is not None:
            if self.row is not None:
                self.row.append(clean_text(" ".join(self.cell)))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            if any(c for c in self.row) and self.table is not None:
                self.table.append(self.row)
            self.row = None
        elif tag == "table" and self.table is not None:
            if self.table:
                self.blocks.append(("table", self.table))
            self.table = None
        elif tag in ("dt", "dd"):
            for i in range(len(self.stack) - 1, -1, -1):
                if self.stack[i][0] == tag:
                    _, buf = self.stack.pop(i)
                    text = clean_text(" ".join(buf))
                    if tag == "dt":
                        self.dt_text = text
                    elif text:
                        self.blocks.append(("li", f"{self.dt_text}：{text}" if self.dt_text else text))
                        self.dt_text = ""
                    break
        elif tag in ("h2", "h3", "h4", "h5", "p", "li"):
            if self.rich_depth and tag in ("p", "li"):
                return
            for i in range(len(self.stack) - 1, -1, -1):
                if self.stack[i][0] == tag:
                    _, buf = self.stack.pop(i)
                    text = clean_text(" ".join(buf))
                    if text:
                        self.blocks.append((tag, text))
                    break
    def handle_data(self, data):
        if self.skip_depth:
            return
        self._feed(data)
    def _feed(self, data):
        if self.cell is not None:
            self.cell.append(data)
        for _, buf in self.stack:
            buf.append(data)

def parse_blocks(body_html):
    p = BlockParser()
    p.feed(body_html or "")
    # li の中に p がある場合の重複を除去（同一テキストの連続）
    out, seen = [], set()
    for kind, val in p.blocks:
        key = (kind, json.dumps(val, ensure_ascii=False)[:300])
        if key in seen:
            continue
        seen.add(key)
        out.append((kind, val))
    return out

def plain_text(body_html):
    return clean_text(re.sub(r"<[^>]+>", " ", body_html or ""))

# ---------- データ読み込み ----------
index = json.loads((ROOT / "generated/index.json").read_text())["pages"]
shards = {}
for f in sorted(glob.glob(str(ROOT / "generated/shards/shard-*.json"))):
    shards.update(json.loads(Path(f).read_text())["pages"])
by_id = {e["id"]: e for e in index}
by_name = {}
for e in index:
    by_name.setdefault(e["name"], e)
    by_name.setdefault(e["title"], e)

def body(e):
    return shards.get(e["id"], {}).get("bodyHtml", "")
def source_url(e):
    return shards.get(e["id"], {}).get("sourceUrl", "")

# ---------- セクション分類 ----------
def classify(vtype, heading, text):
    h = heading or ""
    if vtype == "content":
        if re.search(r"入場条件|参加条件|参加人数|入場可能|参加可能レベル|入場制限", text): return "入場条件"
        if re.search(r"報酬\s*[:：]|ドロップ\s*[:：]|獲得アイテム|報酬アイテム", text): return "報酬"
        if re.search(r"回数制限|1日\d+回|週\d+回|毎週|毎日.*入場|日課|週課", text): return "周回位置づけ"
        if re.search(r"入場|参加|条件", h): return "入場条件"
        if re.search(r"報酬|ドロップ|獲得|交換|宝箱|箱$", h): return "報酬"
        if re.search(r"周回|日課|週課|回数|制限|実情", h): return "周回位置づけ"
        if re.search(r"関連|装備|素材", h): return "関連装備・素材"
        if h in ("", "概要"): return "概要"
        return "進行・難易度"
    if vtype == "system":
        if re.search(r"上げ方|入手|獲得|取得|開放|商店|交換|購入|入場", h): return "上げ方・入手方法"
        if re.search(r"関連|実情", h): return "関連コンテンツ"
        if h in ("", "概要"): return "概要"
        return "仕組み・数値"
    if vtype == "monster":
        if re.search(r"ドロップ", h) or re.search(r"通常ドロップ|レアドロップ", text): return "ドロップ"
        if re.search(r"出現場所|入場条件|出現条件", text) or text.startswith("Lv：") or re.search(r"出現|入場", h): return "出現場所・入場条件"
        if re.search(r"関連|実情", h): return "関連コンテンツ"
        if h in ("", "概要"): return "概要"
        return "戦闘の要点"
    if vtype == "place":
        if re.search(r"モンスター", h) or re.search(r"出現モンスター|モンスター一覧", text): return "出現モンスター"
        if re.search(r"入場条件|移動方法|行き方|入場方法|ポータルから|移動できる|入れる", text): return "入場・移動"
        if re.search(r"入場|移動|行き方|クエスト|侵入", h): return "入場・移動"
        if re.search(r"関連|実情", h): return "関連"
        if h in ("", "概要"): return "概要"
        return "NPC・コンテンツ"
    return h or "概要"

SECTION_ORDER = {
    "content": ["概要", "入場条件", "進行・難易度", "報酬", "周回位置づけ", "関連装備・素材", "関連", "出典・鮮度"],
    "system": ["概要", "仕組み・数値", "上げ方・入手方法", "関連コンテンツ", "関連", "出典・鮮度"],
    "monster": ["概要", "出現場所・入場条件", "戦闘の要点", "ドロップ", "関連コンテンツ", "関連", "出典・鮮度"],
    "npc": ["概要", "場所・役割", "交換一覧（現行）", "商店（商品・価格）", "関連クエスト", "入場窓口のコンテンツ", "好感度", "関連", "出典・鮮度"],
    "place": ["概要", "入場・移動", "NPC・コンテンツ", "出現モンスター", "関連", "出典・鮮度"],
}

def extract_sections(vtype, e, max_blocks=110):
    """本文ブロックを分類し、旧情報ブロックは gaps へ回す。"""
    sections = collections.OrderedDict()
    gaps = []
    heading = ""
    skip_section = False
    count = 0
    for kind, val in parse_blocks(body(e)):
        if kind.startswith("h"):
            heading = clean_text(val)
            skip_section = bool(SKIP_HEADING_RE.search(heading)) or heading in NAV_HEADINGS
            if skip_section:
                gaps.append(f"見出し「{heading}」配下は表示対象外として除外")
            continue
        if skip_section or count >= max_blocks:
            continue
        if kind == "table":
            rows = []
            for row in val[:170]:
                cells = [clean_block(c) if "。" in c else ("" if is_forbidden(c) or CHANGE_RE.search(c) else clean_text(c)) for c in row]
                if any(cells) and not all(is_forbidden(c) for c in cells if c):
                    # 旧情報セルを含む行は行ごと除外（旧数値の混入防止）
                    if any(is_forbidden(c) for c in row):
                        gaps.append("旧情報パターンを含む表行を除外: " + " / ".join(row)[:120])
                        continue
                    rows.append(cells)
            if not rows:
                continue
            if vtype == "monster":
                groups = collections.OrderedDict()
                cur = "戦闘の要点"
                for row in rows:
                    label = row[0] if row else ""
                    joined = " ".join(row)
                    if re.search(r"^(Lv|出現場所|HP|属性)", label) or "出現場所" in label:
                        cur = "出現場所・入場条件"
                    elif re.search(r"ドロップ", label) or label in ("通常", "レア", "素材"):
                        cur = "ドロップ"
                    elif re.search(r"スキル|備考|攻略|注意", label):
                        cur = "戦闘の要点"
                    if "（参照）" in joined and len(joined) < 40:
                        continue
                    if joined.strip() in ("なし", "その他・注記 なし"):
                        continue
                    groups.setdefault(cur, []).append(row)
                for sec_name, grows in groups.items():
                    if grows:
                        sections.setdefault(sec_name, []).append(
                            {"sub": heading if heading and heading != sec_name else "", "table": grows})
                        count += 1
                continue
            text_for_class = heading + " " + " ".join(rows[0])
            sec = classify(vtype, heading, text_for_class)
            if vtype == "monster" and any("ドロップ" in c for r in rows[:3] for c in r):
                sec = "ドロップ"
            if vtype == "monster" and sec != "ドロップ" and any("出現場所" in c for r in rows for c in r):
                sec = "出現場所・入場条件"
            if vtype == "place" and any("モンスター" in c for c in rows[0]):
                sec = "出現モンスター"
            sections.setdefault(sec, []).append({"sub": heading if heading and heading != sec else "", "table": rows})
            count += 1
        else:
            text = clean_block(val)
            if not text:
                if val and (is_forbidden(val) or CHANGE_RE.search(val)):
                    gaps.append("旧情報・変更経緯ブロックを除外: " + clean_text(val)[:120])
                continue
            if text == (e.get("description") or "").strip() or text in ("なし", "その他・注記 なし"):
                continue
            sec = classify(vtype, heading, text)
            sections.setdefault(sec, []).append({"sub": heading if heading and heading not in (sec, "概要") else "", "text": text})
            count += 1
    # 同一テキスト重複除去
    for sec in sections:
        seen, uniq = set(), []
        for item in sections[sec]:
            k = json.dumps({kk: vv for kk, vv in item.items() if kk != "sub"}, ensure_ascii=False)[:600]
            if k not in seen:
                seen.add(k); uniq.append(item)
        sections[sec] = uniq
    return sections, gaps

CSS = """body{font-family:-apple-system,"Hiragino Kaku Gothic ProN","Noto Sans JP",sans-serif;margin:0;background:#f6f7f9;color:#1c2430;line-height:1.65}
.wrap{max-width:880px;margin:0 auto;padding:24px 16px 64px}
.badge{display:inline-block;padding:1px 8px;border-radius:999px;font-size:12px;background:#e8ecf3;color:#445;margin-right:6px}
.badge.now{background:#dcefe2;color:#175c2e}.badge.unknown{background:#f3e8d8;color:#7a5410}
h1{font-size:28px;margin:8px 0 4px}h2{font-size:19px;margin:32px 0 10px;border-bottom:2px solid #d5dbe6;padding-bottom:4px}
h3{font-size:15px;margin:18px 0 6px}
.card{background:#fff;border:1px solid #dde3ec;border-radius:12px;padding:16px 18px;margin:12px 0}
table{width:100%;border-collapse:collapse;background:#fff}th,td{border:1px solid #dde3ec;padding:8px 10px;text-align:left;vertical-align:top;font-size:14px}
th{background:#eef1f6;white-space:nowrap}
ul{margin:6px 0;padding-left:20px}li{margin:3px 0}
.src{font-size:12px;color:#667}.total{background:#eef4ff;border-color:#c3d4f5}
code{background:#eef1f6;padding:1px 5px;border-radius:4px}"""

def esc(t):
    return html.escape(str(t), quote=True)

def slug(vtype, name):
    return f"{vtype}-{hashlib.sha1(name.encode()).hexdigest()[:10]}"

manifest = []          # {type,name,title,file,freshness,reach}
view_file_by_title = {}  # title -> (type, filename)

def render(vtype, name, title, summary, badges, sections, sources, gaps, relations):
    """sections: OrderedDict sec->[items]; item: {sub,text}|{sub,table}|{sub,links:[(label,href)]}"""
    order = SECTION_ORDER[vtype]
    secs = [(s, sections[s]) for s in order if sections.get(s)]
    secs += [(s, v) for s, v in sections.items() if s not in order and v]
    fname = slug(vtype, name) + "-view.html"
    parts = [f'<!DOCTYPE html>\n<html lang="ja">\n<head>\n<meta charset="utf-8">\n'
             f'<meta name="viewport" content="width=device-width, initial-scale=1">\n'
             f'<title>{esc(title)}</title>\n<style>\n{CSS}\n</style>\n</head>\n<body>\n<div class="wrap">']
    parts.append("<div>" + "".join(
        f'<span class="badge{" now" if b.startswith("鮮度：現行") or b.startswith("鮮度：準現行") else " unknown" if b.startswith("鮮度：") else ""}">{esc(b)}</span>'
        for b in badges) + "</div>")
    parts.append(f"<h1>{esc(title)}</h1>")
    if summary:
        parts.append(f"<p>{esc(summary)}</p>")
    for sec, items in secs:
        if sec == "概要" and summary and all("text" in i and i["text"] in summary for i in items):
            continue
        body_parts, last_sub = [], None
        for item in items:
            sub = item.get("sub", "")
            if sub and sub != last_sub and not is_forbidden(sub):
                body_parts.append(f"<h3>{esc(sub)}</h3>")
                last_sub = sub
            if "table" in item:
                rows = item["table"]
                if not rows:
                    continue
                trs = []
                for ri, row in enumerate(rows):
                    tag = "th" if ri == 0 and len(rows) > 1 else "td"
                    trs.append("<tr>" + "".join(f"<{tag}>{esc(c)}</{tag}>" for c in row) + "</tr>")
                body_parts.append("<table>" + "".join(trs) + "</table>")
            elif "links" in item:
                lis = "".join(f'<li><a href="{esc(href)}">{esc(label)}</a></li>' for label, href in item["links"])
                body_parts.append(f"<ul>{lis}</ul>")
            elif item.get("text"):
                body_parts.append(f"<p>{esc(item['text'])}</p>")
        if body_parts:
            parts.append(f"<h2>{esc(sec)}</h2>")
            parts.append('<div class="card">' + "".join(body_parts) + "</div>")
    # 出典
    src_lines = []
    for s in sources:
        label = s["name"]
        if s.get("url"):
            src_lines.append(f'<li><a href="{esc(s["url"])}">{esc(label)}</a></li>')
        else:
            src_lines.append(f"<li>{esc(label)}</li>")
    parts.append("<h2>出典・鮮度</h2>")
    parts.append('<div class="card"><ul>' + "".join(src_lines) + "</ul>"
                 f'<p class="src">鮮度：{esc(badges[2].split("：",1)[1] if len(badges)>2 else "")}／実用度：{esc(badges[3].split("：",1)[1] if len(badges)>3 else "")}（索引判定）</p></div>')
    parts.append("</div>\n</body>\n</html>\n")
    out_html = "\n".join(parts)
    assert not is_forbidden(out_html), f"forbidden pattern in {title}: {[p for p in FORBIDDEN if p in out_html]}"
    (VIEWS / vtype / fname).write_text(out_html)
    doc = {"entity": {"id": f"{vtype}:{slug(vtype, name)}", "type": vtype, "name": title,
                      "sourceName": name, "summary": summary,
                      "freshness": badges[2].split("：", 1)[1] if len(badges) > 2 else None,
                      "reach": badges[3].split("：", 1)[1] if len(badges) > 3 else None,
                      "sources": sources},
           "sections": {s: items for s, items in secs},
           "relations": relations, "gaps": gaps}
    (VIEWS / vtype / (slug(vtype, name) + ".json")).write_text(json.dumps(doc, ensure_ascii=False, indent=1))
    manifest.append({"type": vtype, "name": name, "title": title, "file": f"{vtype}/{fname}",
                     "freshness": doc["entity"]["freshness"], "reach": doc["entity"]["reach"]})
    view_file_by_title.setdefault(title, (vtype, fname))
    return fname

def summary_of(e):
    s = clean_sentences(clean_text(e.get("description") or ""))
    if s and not is_forbidden(s):
        return s[:400]
    for kind, val in parse_blocks(body(e)):
        if kind in ("p", "li"):
            t = clean_block(val)
            if t and len(t) >= 20:
                return t[:400]
    return ""

def badges_of(vtype, e, extra=None):
    return [TYPE_LABEL[vtype], extra or e.get("subcategory") or e.get("region") or TYPE_LABEL[vtype],
            f"鮮度：{e.get('freshness') or '時期不明'}", f"実用度：{e.get('reach') or '汎用'}"]

def sources_of(e, extra_names=()):
    src = [{"name": e["name"], "type": "talewiki", "snapshot": "2026-11-04", "url": source_url(e)}]
    for n in extra_names:
        x = by_name.get(n)
        if x and x["name"] != e["name"]:
            src.append({"name": x["name"], "type": "talewiki", "snapshot": "2026-11-04", "url": source_url(x)})
    return src

# ---------- 対象選定 ----------
sys_entries = [e for e in index if e["category"] == "システム・仕組み"]
def is_content(e):
    return e["subcategory"] == "ミニゲーム" and not e["name"].startswith("職業")
content_targets = [e for e in sys_entries if is_content(e) and e["freshness"] != "旧情報"]
content_archive = [e for e in sys_entries if is_content(e) and e["freshness"] == "旧情報"]
system_targets = [e for e in sys_entries if not is_content(e) and e["freshness"] != "旧情報"]
system_archive = [e for e in sys_entries if not is_content(e) and e["freshness"] == "旧情報"]
monster_targets = [e for e in index if e["category"] == "モンスター" and e["reach"] == "主流層"]
place_targets = [e for e in index if e["category"] == "場所" and e["subcategory"] in ("ダンジョン", "フィールド")]
# 欠損復帰（2026-12-20監査§9.1）: 索引reachタグの誤りで落ちていた現行ボス等を
# restored-entities.json の明示リストで選定へ戻す。monster選定を索引reach=主流層
# だけに依存させない。単独ページが無い実体（レイティア等）は
# build_restored_views.py が言及から生成するため、ここでは索引ページがある分だけ足す。
# systemは装備システム系（カテゴリ「アイテム・装備」内）・勲章交換/武器作成（Quest集約）、
# contentは現行イベント・巨人族殲滅戦、placeは月の島/リンゴの島/ネニャフル（Quest地域ページ）。
_restored = json.loads((_DATA_DIR / "entities" / "restored-entities.json").read_text(encoding="utf-8"))
_restored_targets = {"content": content_targets, "system": system_targets,
                     "monster": monster_targets, "place": place_targets}
for _ent in _restored["entities"]:
    _targets = _restored_targets.get(_ent["t"])
    if _targets is None or not _ent.get("s"):
        continue
    _page = by_name.get(_ent["s"])
    if _page and all(e["name"] != _page["name"] for e in _targets):
        _targets.append(_page)
# 巨人族殲滅戦は資料棚（content_archive）からも外す
content_archive = [e for e in content_archive
                   if e["name"] not in {x["name"] for x in content_targets}]
shop_pages = [e for e in index if e["category"] == "場所" and e["subcategory"] == "ショップ"]
map_pages = [e for e in index if e["category"] == "場所" and e["subcategory"] == "マップ"]
npc_all = [e for e in index if e["category"] == "NPC・好感度"]
npc_individual = [e for e in npc_all if e["name"].count("/") == 2]
npc_old = [e for e in npc_all if e["freshness"] == "旧情報"]
event_old = [e for e in index if e["category"] == "イベント" and e["freshness"] in ("旧情報", "旧情報（資料）")]
monster_old = [e for e in index if e["category"] == "モンスター" and e["freshness"] == "旧情報"]

for t in TYPES:
    d = VIEWS / t
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)

# 関連リンク候補（生成対象タイトル）。本文言及から逆引きする。
target_titles = {}
for vtype, targets in [("content", content_targets), ("system", system_targets),
                       ("monster", monster_targets), ("place", place_targets)]:
    for e in targets:
        target_titles.setdefault(e["title"], (vtype, e))

def related_links(vtype, e, limit=12):
    text = plain_text(body(e))
    hits = []
    for title, (t, x) in target_titles.items():
        if len(title) < 3 or title == e["title"] or title in ("概要",):
            continue
        if title in text:
            hits.append((0 if x.get("reach") in ("主流層", "最上位層") else 1, t, title, x))
    hits.sort(key=lambda z: (z[0], z[2]))
    links, rel = [], []
    for _, t, title, x in hits[:limit]:
        fname = slug(t, x["name"]) + "-view.html"
        links.append((f"{title}（{TYPE_LABEL[t]}）", f"../{t}/{fname}"))
        rel.append({"kind": "mentions", "to": title, "toType": t, "file": f"{t}/{fname}"})
    return links, rel

stats = collections.Counter()
notes = {"content_system": [], "monster": [], "npc": [], "place": []}

# ---------- content / system ----------
for vtype, targets in [("content", content_targets), ("system", system_targets)]:
    for e in sorted(targets, key=lambda x: (0 if x["reach"] in ("主流層", "最上位層") else 1, x["name"])):
        sections, gaps = extract_sections(vtype, e)
        links, rel = related_links(vtype, e)
        if links:
            sec = "関連" if vtype == "content" else "関連コンテンツ"
            sections.setdefault(sec, []).append({"sub": "関連ビュー", "links": links})
        if not sections:
            gaps.append("表示可能な現行ブロックが抽出できなかった")
            sections["概要"] = [{"sub": "", "text": summary_of(e)}] if summary_of(e) else []
        render(vtype, e["name"], e["title"], summary_of(e), badges_of(vtype, e), sections, sources_of(e), gaps, rel)
        stats[vtype] += 1

# ---------- monster（ドロップ両方向突き合わせ） ----------
# 使う側（アイテム等）の「○○のドロップ」記載を索引化
item_entries = [e for e in index if e["category"] == "アイテム・装備"]
monster_short = {e["title"]: e for e in monster_targets}
reverse_drops = collections.defaultdict(list)   # monster title -> [(item title, sentence, source name)]
for e in item_entries + content_targets + system_targets:
    text = plain_text(body(e))
    if "ドロップ" not in text:
        continue
    for title in monster_short:
        if len(title) >= 3 and title in text:
            for sent in re.split(r"(?<=。)", text):
                if title in sent and "ドロップ" in sent:
                    s = clean_block(sent)
                    if s and len(s) < 300:
                        reverse_drops[title].append((e["title"], s, e["name"]))
                    break

for e in sorted(monster_targets, key=lambda x: x["name"]):
    sections, gaps = extract_sections("monster", e)
    # ドロップ区分の明示（通常/レア/素材）
    rev = reverse_drops.get(e["title"], [])
    seen_items = set()
    rev_rows = []
    for item_title, sent, src_name in rev:
        if item_title in seen_items or item_title == e["title"]:
            continue
        seen_items.add(item_title)
        kind = "素材" if re.search(r"素材|進化|製作|交換", sent) else "ドロップ"
        rev_rows.append([kind, item_title, sent])
    if rev_rows:
        sections.setdefault("ドロップ", []).append(
            {"sub": "使う側の記載から確認できるドロップ", "table": [["区分", "アイテム", "用途・記載"]] + rev_rows[:30]})
    elif not sections.get("ドロップ"):
        gaps.append("ドロップの個別品目が本文・使う側の記載から確認できなかった")
    links, rel = related_links("monster", e)
    if links:
        sections.setdefault("関連コンテンツ", []).append({"sub": "関連ビュー", "links": links})
    extra_src = [src for _, _, src in rev[:5]]
    render("monster", e["name"], e["title"], summary_of(e), badges_of("monster", e, e.get("region") or "モンスター"),
           sections, sources_of(e, extra_src), gaps, rel)
    stats["monster"] += 1
notes["monster"].append(f"主流層モンスター{len(monster_targets)}件を生成。使う側の記載からドロップを補えたのは"
                        f"{sum(1 for e in monster_targets if reverse_drops.get(e['title']))}件。")

# ---------- place ----------
for e in sorted(place_targets, key=lambda x: (x["subcategory"], x["name"])):
    sections, gaps = extract_sections("place", e)
    links, rel = related_links("place", e)
    if links:
        sections.setdefault("関連", []).append({"sub": "関連ビュー", "links": links})
    if e["title"] == "狩り場情報一覧":
        gaps.append("索引型ページのため、場所ビューとしては一覧の集約として生成。個別の狩り場は各フィールドビューを正とする判断が必要")
    render("place", e["name"], e["title"], summary_of(e), badges_of("place", e), sections, sources_of(e), gaps, rel)
    stats["place"] += 1

# ---------- npc（機能NPCの対象選定） ----------
npc_info = {}  # name -> dict(roles set, places set, contexts [], shop [(shop,products,source)], exchanges [], sources set, freshness, reach)
def npc_get(name):
    return npc_info.setdefault(name, {"roles": set(), "places": set(), "contexts": [], "shop": [],
                                      "exchanges": [], "sources": set(), "freshness": "時期不明", "reach": "汎用"})
BLACKLIST = {"好感度", "エリア", "一覧", "に使用すると", "を追加", "イン", "と会話すれば再び貰えます"}

# 1) ショップNPC（Shop/* 22ページ、Shopルートは重複のため除外。NPC名は店舗見出し内）
for e in shop_pages:
    if e["name"] == "Shop":
        continue
    heading, current = "", None
    for kind, val in parse_blocks(body(e)):
        if kind.startswith("h"):
            heading = clean_text(val)
            m = re.search(r"NPC[:：]\s*([^\s（(]+)", heading)
            if m:
                name = m.group(1).strip()
                current = npc_get(name)
                current["roles"].add("商店")
                current["places"].add(e["title"].replace("周辺", ""))
                current["sources"].add(e["name"])
                current["_shop_name"] = re.split(r"NPC[:：]", heading)[0].strip() or e["title"]
            continue
        text = val if kind != "table" else ""
        m = re.search(r"NPC[:：]\s*([^\s（(]+)", text) if text else None
        if m:
            name = m.group(1).strip()
            current = npc_get(name)
            current["roles"].add("商店")
            current["places"].add(e["title"].replace("周辺", ""))
            current["sources"].add(e["name"])
            current["_shop_name"] = heading or e["title"]
            continue
        if kind == "table" and current is not None:
            products = []
            for row in val:
                cells = [clean_text(c) for c in row]
                for i in range(len(cells) - 1):
                    if cells[i] and cells[i] != "商品名" and re.fullmatch(r"[\d,]+", cells[i + 1] or "") \
                            and not is_forbidden(cells[i]):
                        products.append([cells[i], cells[i + 1]])
            if products:
                current["shop"].append((current.get("_shop_name", e["title"]), products, e["name"]))
                current = None

# 2) 勲章交換NPC（Quest/勲章交換の表: 開始NPC(所在) セル）
exchange_page = by_name.get("Quest/勲章交換")
if exchange_page:
    for kind, val in parse_blocks(body(exchange_page)):
        if kind != "table":
            continue
        for row in val:
            joined = " / ".join(row)
            if is_forbidden(joined):
                continue
            for cell in row:
                m = re.fullmatch(r"([^\s（(]{2,16})\s*[（(]([^）)]{2,30})[）)]", clean_text(cell))
                if m and re.search(r"交換|個", joined):
                    info = npc_get(m.group(1))
                    info["roles"].add("勲章交換")
                    info["places"].add(m.group(2))
                    info["sources"].add("Quest/勲章交換")
                    info["freshness"] = "準現行"
                    detail = " / ".join(c for c in row if c and c != cell)
                    if detail and detail not in info["exchanges"]:
                        info["exchanges"].append(detail[:300])

# 3) 言及抽出（リラ型）: 現行・準現行のcontent/system＋勲章交換・商店系systemから
mention_sources = [e for e in content_targets + system_targets if e["freshness"] in ("現行", "準現行")]
if exchange_page:
    mention_sources.append(exchange_page)
for e in mention_sources:
    text = plain_text(body(e))
    for pat in [r"NPC[「『]([^」』]{2,16})[」』]", r"([^\s、。・「」『』（(]{2,12})に話しかけ",
                r"([^\s、。・「」『』（(]{2,12})を通じて入場", r"([^\s、。・「」『』（(]{2,12})から入場"]:
        for m in re.finditer(pat, text):
            name = m.group(1).strip("「」『』")
            if name in BLACKLIST or "NPC" in name or "メニュー" in name or name.startswith(("の", "という", "開始")) \
                    or re.search(r"(好感度|クエスト|コンテンツ|ダンジョン|モード|週間|毎日|選択|場合|という)$", name):
                continue
            sents = re.split(r"(?<=。)", text)
            ctx = clean_block(next((s for s in sents if name in s and re.search(r"入場|交換|クエスト|受注|報酬|商店|話しかけ|鑑定|分解|受け取れる", s)), ""))
            if not ctx or not re.search(r"入場|交換|クエスト|受注|報酬|商店|話しかけ|鑑定|分解|受け取れる", ctx):
                continue
            info = npc_get(name)
            if re.search(r"入場", ctx): info["roles"].add("入場窓口")
            if re.search(r"交換", ctx): info["roles"].add("交換")
            if re.search(r"クエスト|受注", ctx): info["roles"].add("クエスト")
            if re.search(r"商店", ctx): info["roles"].add("商店")
            info["sources"].add(e["name"])
            if e["freshness"] == "現行":
                info["freshness"] = "現行"
            if e.get("reach") in ("主流層", "最上位層"):
                info["reach"] = e["reach"]
            if ctx not in info["contexts"]:
                info["contexts"].append((ctx, e["name"], e["title"]))

# 好感度個別ページとの照合（場所のみ取り込む）
fav_by_title = {}
for e in npc_individual:
    fav_by_title.setdefault(e["title"], e)
for name, info in npc_info.items():
    fav = fav_by_title.get(name)
    if fav:
        m = re.match(r"場所\s*([^／]+)／", fav.get("description") or "")
        if m:
            info["places"].add(clean_text(m.group(1)))
        info["sources"].add(fav["name"])
        info["fav"] = fav

# 欠損復帰NPC（モルベウス型: item入手方法内の「（場所・NPC名）」形式や
# 鑑定・入場窓口・分解の役割語で拾う対象）は明示リストでも対象に含める。
# 実体の生成自体は build_restored_views.py が行うため、ここでは選定から
# 落ちないことの保証として selected へ入れる。
for _ent in _restored["entities"]:
    if _ent["t"] == "npc":
        _info = npc_get(_ent["n"])
        _info["roles"].add(_ent.get("k") or "機能NPC")
        if _ent["f"] in ("現行", "準現行"):
            _info["freshness"] = _ent["f"]
        _info["reach"] = _ent["r"]

# 対象選定: 役割が1つ以上あり、商店のみの場合は商品表があるもの。言及のみで文脈が弱いものは除外しメモへ。
selected, rejected = {}, []
for name, info in npc_info.items():
    if not info["roles"] or name in ("開始NPC", "NPC", "商店", "交換"):
        rejected.append(name); continue
    if info["roles"] == {"商店"} and not info["shop"] and not info["contexts"]:
        rejected.append(name); continue
    selected[name] = info

for name in sorted(selected):
    info = selected[name]
    sections = collections.OrderedDict()
    gaps = []
    places = "、".join(sorted(p for p in info["places"] if p)) 
    roles = "・".join(sorted(info["roles"]))
    summary = f"{places + 'の' if places else ''}NPC。役割は{roles}。"
    role_rows = [["場所", places]] if places else []
    role_rows.append(["役割", roles])
    sections["場所・役割"] = [{"sub": "", "table": [["項目", "内容"]] + role_rows}]
    if info["exchanges"]:
        sections["交換一覧（現行）"] = [{"sub": "", "table": [["交換クエスト・必要数・交換可能アイテム"]] +
                                        [[x] for x in info["exchanges"][:60]]}]
    for shop_name, products, src in info["shop"][:3]:
        sections.setdefault("商店（商品・価格）", []).append(
            {"sub": shop_name, "table": [["商品名", "価格"]] + products[:140]})
    quest_ctx = [(c, s) for c, s, _ in info["contexts"] if re.search(r"クエスト|受注|報酬|交換", c)]
    entry_ctx = [(c, s, t) for c, s, t in info["contexts"] if "入場" in c]
    if quest_ctx:
        sections["関連クエスト"] = [{"sub": "", "text": c} for c, _ in quest_ctx[:20]]
    if entry_ctx:
        items = []
        for c, s, t in entry_ctx[:20]:
            items.append({"sub": t, "text": c})
        sections["入場窓口のコンテンツ"] = items
    if info.get("fav"):
        desc = clean_sentences(clean_text(info["fav"].get("description") or ""))
        if desc and not is_forbidden(desc):
            sections["好感度"] = [{"sub": "", "text": desc}]
    # 関連ビュー: 文脈に出るcontent/place
    links, rel = [], []
    ctx_text = " ".join(c for c, _, _ in info["contexts"]) + places
    for title, (t, x) in target_titles.items():
        if len(title) >= 3 and title in ctx_text and title != name:
            fname = slug(t, x["name"]) + "-view.html"
            links.append((f"{title}（{TYPE_LABEL[t]}）", f"../{t}/{fname}"))
            rel.append({"kind": "related", "to": title, "toType": t, "file": f"{t}/{fname}"})
    if links:
        sections["関連"] = [{"sub": "関連ビュー", "links": links[:12]}]
    sources = []
    for sname in sorted(info["sources"]):
        x = by_name.get(sname)
        if x:
            sources.append({"name": x["name"], "type": "talewiki", "snapshot": "2026-11-04", "url": source_url(x)})
    badges = ["NPC", roles, f"鮮度：{info['freshness']}", f"実用度：{info['reach']}"]
    render("npc", f"NPC/{name}", name, summary, badges, sections, sources, gaps, rel)
    stats["npc_functional"] += 1

# 好感度NPCの地域集約ビュー（個別ビュー化しない）
regions = collections.defaultdict(list)
for e in npc_individual:
    if e["freshness"] == "旧情報":
        continue
    regions[e["subcategory"]].append(e)
for region in sorted(regions):
    rows = [["NPC", "場所", "貰えるもの"]]
    for e in sorted(regions[region], key=lambda x: x["title"]):
        desc = e.get("description") or ""
        mdesc = re.match(r"場所\s*([^／]+)／貰えるもの\s*(.+)$", desc)
        place = clean_text(mdesc.group(1)) if mdesc else ""
        gifts = clean_text(mdesc.group(2)) if mdesc else ""
        gifts = re.split(r"未確認", gifts)[0].strip(" ,、")
        rows.append([e["title"], place, gifts[:200]])
    sections = collections.OrderedDict()
    sections["場所・役割"] = [{"sub": f"{region}のNPC一覧", "table": rows}]
    gaps = ["好感度NPCは個別ビュー化せず地域集約とした。反応アイテムの詳細は元ページを正とする"]
    badges = ["NPC", f"{region}（地域集約）", "鮮度：時期不明", "実用度：汎用"]
    src_entry = next((e for e in npc_all if e["subcategory"] == region and e["name"].count("/") == 1), None)
    sources = sources_of(src_entry) if src_entry else [{"name": "NPC好感度リスト", "type": "talewiki", "snapshot": "2026-11-04",
                                                         "url": source_url(by_name["NPC好感度リスト"])}]
    render("npc", f"NPC地域集約/{region}", f"{region}のNPC", f"{region}にいるNPCの場所と、好感度で貰えるものの一覧。",
           badges, sections, sources, gaps, [])
    stats["npc_region"] += 1

# ---------- 町など場所ページが無いものの合成ビュー ----------
place_titles = {e["title"] for e in place_targets}
quest_region = {e["title"]: e for e in index if e["name"].startswith("Quest/") and e["category"] == "クエスト・ストーリー"}
shop_region = {}
for e in shop_pages:
    if e["name"] != "Shop":
        shop_region[e["title"].replace("周辺", "")] = e
town_candidates = sorted(set(list(regions.keys()) + list(shop_region.keys())) - place_titles - {"その他地域", "NPC一覧", "要塞"})
town_generated = []
for town in town_candidates:
    if town not in shop_region and town not in quest_region:
        continue
    sections = collections.OrderedDict()
    gaps = ["場所ページが無いため、NPC好感度・ショップ・クエストの地域ページから合成した。移動方法・出現モンスターは元データの地域ページに無いため表示していない"]
    npc_items = []
    # 機能NPC（この町）
    func = [n for n, i in selected.items() if any(town in p for p in i["places"])]
    if func:
        links = [(f"{n}（NPC）", f"../npc/{slug('npc', 'NPC/' + n)}-view.html") for n in sorted(func)]
        npc_items.append({"sub": "機能NPC", "links": links})
    if town in regions:
        npc_items.append({"sub": "好感度NPC", "links": [(f"{town}のNPC（地域集約）",
                                                        f"../npc/{slug('npc', 'NPC地域集約/' + town)}-view.html")]})
        rows = [["NPC", "場所"]] + [[e["title"], clean_text((re.match(r"場所\s*([^／]+)／", e.get("description") or "") or [None, ""])[1])]
                                     for e in sorted(regions[town], key=lambda x: x["title"])[:80]]
        npc_items.append({"sub": f"{town}のNPC", "table": rows})
    if npc_items:
        sections["NPC・コンテンツ"] = npc_items
    if town in quest_region:
        q = quest_region[town]
        heads = [h for h in q.get("headings", []) if h and not SKIP_HEADING_RE.search(h)][:40]
        if heads:
            sections.setdefault("NPC・コンテンツ", []).append(
                {"sub": "この地域のクエスト", "text": "、".join(heads)})
    if not sections:
        continue
    sources = []
    for src_e in [shop_region.get(town), quest_region.get(town)]:
        if src_e:
            sources.append({"name": src_e["name"], "type": "talewiki", "snapshot": "2026-11-04", "url": source_url(src_e)})
    badges = ["場所", "町（合成）", "鮮度：時期不明", "実用度：汎用"]
    render("place", f"町/{town}", town, f"{town}のNPC・ショップ・クエストを集約した場所ビュー。",
           badges, sections, sources, gaps, [])
    stats["place_town"] += 1
    town_generated.append(town)

# ---------- 資料棚・マニフェスト・索引・ノート ----------
archive = {
    "content_old": [e["name"] for e in content_archive],
    "system_old": [e["name"] for e in system_archive],
    "monster_old": [e["name"] for e in monster_old],
    "npc_old": [e["name"] for e in npc_old],
    "event_old_count": len(event_old),
    "shop_aggregated_to_npc": [e["name"] for e in shop_pages],
    "map_excluded": [e["name"] for e in map_pages],
    "npc_individual_aggregated_by_region": len(npc_individual),
    "monster_not_mainstream_not_generated": len([e for e in index if e["category"] == "モンスター"]) - len(monster_targets),
    "npc_mention_rejected": sorted(rejected),
}
(VIEWS / "archive-shelf.json").write_text(json.dumps(archive, ensure_ascii=False, indent=1))
(VIEWS / "manifest.json").write_text(json.dumps({"count": len(manifest), "views": manifest}, ensure_ascii=False, indent=1))

# 索引ページ（views/index.html）はここでは生成しない。
# 単体ファイル表示で遷移できる一覧は build_single_file_viewer.py が
# 唯一の正規生成経路（iframe禁止・直接DOM描画・1MB未満）。
# 相対リンク一覧で上書きすると sandbox プレビューで遷移できなくなる。

(VIEWS / "content-system-notes.md").write_text(f"""# content/systemビュー生成メモ（内部）

- content: ミニゲーム（職業ページを除く）67件のうち旧情報{len(content_archive)}件を資料棚へ、{stats['content']}件生成（主流層・最上位層を優先順に生成）。
- system: 純system（職業ページ含む）69件のうち旧情報{len(system_archive)}件を資料棚へ、{stats['system']}件生成。
- 資料棚の内訳は archive-shelf.json。旧情報ブロック・変更経緯文はHTMLに出さず各JSONのgapsへ記録。
- 判断メモ: TWFAQ/TWBGM/サーバー一覧/先行情報/バグ情報等の時期不明systemも「旧情報を除く対象」として生成した。ビューとしての価値が低いものは後段で資料棚判定を再検討する。
- 難易度単位のreach（アフェティリアEX等）は索引がページ単位のため未分割。content内セクションで難易度を保持。
- 交換一覧は現行表のみ採用し、旧交換パターンを含む行は除外してgapsへ記録した。
""")
(VIEWS / "monster-npc-place-notes.md").write_text(f"""# monster/npc/placeビュー生成メモ（内部）

- monster: 主流層{stats['monster']}件生成。{notes['monster'][0] if notes['monster'] else ''}
  非主流層モンスター{archive['monster_not_mainstream_not_generated']}件は未生成（旧情報{len(monster_old)}件は資料棚）。
- npc機能NPC: {stats['npc_functional']}件生成。選定は(1)Shop22ページの商店NPC、(2)Quest/勲章交換の開始NPC、(3)現行・準現行content/system本文の言及抽出（リラ型: NPC「X」/Xに話しかけ/Xを通じて入場/Xから入場＋役割語）。
  言及のみで役割が確定できず除外した候補{len(rejected)}件は archive-shelf.json の npc_mention_rejected。
- npc好感度: 個別{len(npc_individual)}件は個別ビュー化せず、地域集約{stats['npc_region']}件を生成（判断: 反応アイテム詳細は元ページが正で、個別ビューは薄い実体の量産になるため。場所・貰えるものは地域表に集約）。旧情報NPC{len(npc_old)}件は資料棚。
- place: ダンジョン47＋フィールド42＝{stats['place']}件生成。ショップ{len(shop_pages)}件はNPC側へ集約、マップ{len(map_pages)}件は除外。
  町など場所ページが無いものは合成可と判断し、{stats['place_town']}件（{'、'.join(town_generated)}）をNPC好感度・ショップ・クエスト地域ページから合成生成。移動方法・出現モンスターは元データに無いため表示せずgapsへ記録。
  狩り場情報一覧は索引型ページだがフィールド42件に含まれるため生成し、gapsに判断メモを残した。
- 過去イベント（旧情報）{len(event_old)}件は資料棚（ビュー生成なし）。
- セクションカバー率（生成時点）: monster出現場所・戦闘は54/54、ドロップ36/54（残りは個別品目が本文・使う側記載から確認できずgapsへ）。place入場・移動は元ページに移動情報があるもののみ。content入場条件42/51・報酬34/51（無いものは空セクションを出さない）。
- 薄いビュー: 召喚・石像系モンスター（魂・境界・手下・石像各種等）は元データ自体がLv・出現場所・備考のみのため短い。統合（軍営ボス配下等）は後段判断。
""")
print(json.dumps({"stats": dict(stats), "total": len(manifest),
                  "archive": {k: (len(v) if isinstance(v, list) else v) for k, v in archive.items()}},
                 ensure_ascii=False, indent=1))
