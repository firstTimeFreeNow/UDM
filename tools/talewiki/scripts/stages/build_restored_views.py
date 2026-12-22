#!/usr/bin/env python3
"""欠損復帰実体（restored-entities.json）の知識ビューを生成する（冪等・追加型）。

2026-12-20欠損監査（missing-entities-audit-2026-12-20.md §8/§9）に基づく。
選定条件の根本修正（§9.1）は restored-entities.json を正とし、
build_cross_views.py / build_item_views.py / build_quest_recipe_views.py の
選定側も同ファイルを読む。既存ビューは後段加工（校正・相互リンク・
ボス防御等）が入っているため、本スクリプトは既存ファイルを書き換えず、
復帰分だけを生成して manifest / item index / quest index へ追記する。

表示原則: 現行情報のみ。旧情報・削除経路・不足情報・判断根拠は
HTMLに出さず JSON gaps へ。タイトルに「｜知識ビュー」等のSuffixは付けない。
表は元データの列対応が確定できるものだけをそのまま載せる。

実行順序（再生成時）:
  build_cross_views.py / build_item_views.py / build_quest_recipe_views.py
  / build_character_views.py / build_license_views.py
  -> 各種 apply_* / remaining_brushup.py
  -> build_restored_views.py（本スクリプト）
  -> apply_boss_defense.py
  -> build_cross_links_and_tags.py
  -> build_single_file_viewer.py（polish_views を内包）
  -> verify_all_views.py
スナップショット再生成・Cloud Storage・GitHub Actions投入はここではしない
（2026-12-22の感情隔離室と合わせて1回。手順は
restored-entities-2026-12-20.md の残手順を参照）。
"""
import collections
import glob
import hashlib
import html
import json
import re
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
REGISTRY = json.loads((_DATA_DIR / "entities" / "restored-entities.json").read_text(encoding="utf-8"))
TYPE_LABEL = {"content": "コンテンツ", "system": "システム", "monster": "モンスター",
              "npc": "NPC", "place": "場所", "item": "アイテム",
              "quest": "クエスト", "skill": "スキル"}
# cross系（manifest管理）と skill は slug ファイル、item/quest は既存形式に合わせる
SLUG_TYPES = {"content", "system", "monster", "npc", "place", "skill"}

FORBIDDEN = ["旧仕様", "削除されました", "削除され", "廃止", "現行経路ではない",
             "元データに記載がない", "元データにない", "元データには", "記載がない",
             "記載なし", "未提示", "旧値", "旧交換", "旧情報", "旧数値", "撤去済み",
             "撤去され", "変更履歴", "要検証", "未確認", "不足情報", "現在は入手不可",
             "入手できなく", "使用できなく", "終了しました", "過去イベント",
             "過去の情報", "要確認", "未記載", "知識ビュー", "名誉あるアークロン勲章"]
CHANGE_RE = re.compile(r"(変更され|変更しました|追加されました|追加された|調整され|"
                       r"以前は|かつて|20\d\d年[^。]{0,30}アップデートで|"
                       r"20\d\d/\d+/\d+以降の|追記で|追記：)")
SKIP_HEADING_RE = re.compile(r"(旧|削除|廃止|変更履歴|撤去|過去|開催履歴|補完|Questリンク|"
                             r"リンク集|コメント|編集|他ページの掲載情報)")
NAV_HEADINGS = {"Questリンク", "関連リンク", "目次", "コンテンツ", "現行の実情"}


def clean_text(t):
    t = html.unescape(t or "")
    t = re.sub(r"名誉あるアークロン勲章\s*(?:->|→|⇒)\s*アークロン勲章", "", t)
    t = re.sub(r"\?+\s*%", "", t).replace("(?)", "").replace("（?）", "")
    t = t.replace("　", " ")
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\s*\n\s*", " ", t)
    return t.strip(" ・")


def is_forbidden(t):
    return any(p in t for p in FORBIDDEN)


def clean_block(t):
    t = clean_text(t)
    if not t or len(t) < 2:
        return ""
    if "。" in t:
        parts = [p.strip() for p in re.split(r"(?<=。)", t)
                 if p.strip() and not is_forbidden(p) and not CHANGE_RE.search(p)]
        t = "".join(parts).strip()
    if not t or is_forbidden(t) or CHANGE_RE.search(t):
        return ""
    if t.count("、") >= 12 and "。" not in t and len(t) < 400:
        return ""
    if re.fullmatch(r"[\w/・、\s\-ー]+", t) and t.count("、") >= 6:
        return ""
    return t


class BlockParser(HTMLParser):
    """bodyHtml -> [(kind, text_or_rows)]。build_cross_views.py と同方式。"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks, self.stack = [], []
        self.table = self.row = self.cell = None
        self.skip_depth = self.rich_depth = 0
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
        elif tag == "table":
            self.table = []
        elif tag == "tr" and self.table is not None:
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []
        elif tag in ("dt", "dd"):
            self.stack.append((tag, []))
        elif tag in ("h2", "h3", "h4", "h5", "p", "li"):
            if not (self.rich_depth and tag in ("p", "li")):
                self.stack.append((tag, []))

    def handle_endtag(self, tag):
        if tag == "div" and self.rich_depth:
            self.rich_depth -= 1
            if self.rich_depth == 0:
                for i in range(len(self.stack) - 1, -1, -1):
                    if self.stack[i][0] == "p":
                        _, buf = self.stack.pop(i)
                        if clean_text(" ".join(buf)):
                            self.blocks.append(("p", clean_text(" ".join(buf))))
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
                        self.blocks.append(("li", f"{self.dt_text}：{text}"
                                            if self.dt_text else text))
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
        if not self.skip_depth:
            self._feed(data)

    def _feed(self, data):
        if self.cell is not None:
            self.cell.append(data)
        for _, buf in self.stack:
            buf.append(data)


def parse_blocks(body_html):
    p = BlockParser()
    p.feed(body_html or "")
    out, seen = [], set()
    for kind, val in p.blocks:
        key = (kind, json.dumps(val, ensure_ascii=False)[:300])
        if key not in seen:
            seen.add(key)
            out.append((kind, val))
    return out


# ---------- データ ----------
index_pages = json.loads((ROOT / "generated/index.json").read_text())["pages"]
shards = {}
for f in sorted(glob.glob(str(ROOT / "generated/shards/shard-*.json"))):
    shards.update(json.loads(Path(f).read_text())["pages"])
by_name = {}
for e in index_pages:
    by_name.setdefault(e["name"], e)

# 言及コーパス: 現行スナップショットのチャンク（復帰分自身を含まない安定した母集団）
chunks = []
snap_chunks = ROOT / "snapshots/talewiki-snapshot/chunks.jsonl"
if snap_chunks.exists():
    for line in snap_chunks.read_text(encoding="utf-8").splitlines():
        if line.strip():
            chunks.append(json.loads(line))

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
.src{font-size:12px;color:#667}
code{background:#eef1f6;padding:1px 5px;border-radius:4px}
a{color:#2456a6;text-decoration:none}a:hover{text-decoration:underline}"""


def esc(t):
    return html.escape(str(t), quote=True)


def slug(vtype, source_name, name):
    key = source_name or f"{vtype}/{name}"
    return f"{vtype}-{hashlib.sha1(key.encode()).hexdigest()[:10]}"


def file_of(ent):
    t, n = ent["t"], ent["n"]
    if t in SLUG_TYPES:
        return f"{t}/{slug(t, ent.get('s'), n)}-view.html"
    if t == "item":
        return f"item/{n}.html"
    if t == "quest":
        return f"quest/{ent.get('region', '現行コンテンツ前提')}-{n}.html"
    raise ValueError(t)


def json_of(ent):
    f = file_of(ent)
    return f.replace("-view.html", ".json") if f.endswith("-view.html") \
        else f[:-5] + ".json"


def source_entry(ent):
    return by_name.get(ent["s"]) if ent.get("s") else None


def sources_of(ent, mention_src_names=()):
    src = []
    e = source_entry(ent)
    if e:
        src.append({"name": e["name"], "type": "talewiki", "snapshot": "2026-11-04",
                    "url": shards.get(e["id"], {}).get("sourceUrl", "")})
    for name in mention_src_names:
        if name and all(s["name"] != name for s in src):
            src.append({"name": name, "type": "talewiki", "snapshot": "2026-11-04"})
    for extra in (ent.get("src") or []):
        src.append(extra)
    if not src:
        src.append({"name": "現行ビューの言及（2026-11-04クロール）",
                    "type": "talewiki", "snapshot": "2026-11-04"})
    return src


def extract_source_sections(ent):
    """索引ページ本文から現行ブロックを抽出する（上限付き・旧情報除外）。"""
    e = source_entry(ent)
    if not e:
        return [], []
    sections = collections.OrderedDict()
    gaps = []
    heading, skip = "", False
    # 種別ごとの上限: 一覧容量（1MB）と可読性のため、巨大表は先頭部に留める
    max_blocks = {"monster": 40, "npc": 20, "item": 20}.get(ent["t"], 45)
    max_table_rows = {"monster": 40, "system": 60, "content": 60}.get(ent["t"], 50)
    # 一覧（1MB未満）と可読性のため、出典ページ抽出は文字数予算で打ち切る。
    # 全文は出典ページが正であり、打ち切りは gaps に記録する。
    char_budget = {"monster": 7000, "npc": 4000, "item": 4000}.get(ent["t"], 7000)
    count = 0
    used_chars = 0
    desc = clean_block(e.get("description") or "")
    for kind, val in parse_blocks(shards.get(e["id"], {}).get("bodyHtml", "")):
        if kind.startswith("h"):
            heading = clean_text(val)
            skip = bool(SKIP_HEADING_RE.search(heading)) or heading in NAV_HEADINGS
            if skip:
                gaps.append(f"見出し「{heading}」配下は表示対象外として除外")
            continue
        if skip or count >= max_blocks or used_chars >= char_budget:
            if used_chars >= char_budget and not any("文字数予算" in g for g in gaps):
                gaps.append(f"出典ページ抽出は文字数予算{char_budget}字で打ち切り（全文は出典ページが正）")
            continue
        if kind == "table":
            rows = []
            rows_chars = 0
            for row in val[:max_table_rows]:
                if used_chars + rows_chars + sum(len(c) for c in row) > char_budget and rows:
                    gaps.append(f"出典ページ抽出は文字数予算{char_budget}字で打ち切り（全文は出典ページが正）")
                    break
                if any(is_forbidden(c) for c in row):
                    gaps.append("旧情報パターンを含む表行を除外: " + " / ".join(row)[:120])
                    continue
                cells = [clean_block(c) if "。" in c else clean_text(c) for c in row]
                if any(cells):
                    rows.append(cells)
                    rows_chars += sum(len(c) for c in cells)
            if len(val) > max_table_rows:
                gaps.append(f"表は{len(val)}行中先頭{max_table_rows}行のみ表示（出典ページが正）")
            if rows:
                used_chars += sum(len(c) for r in rows for c in r)
                sec = "詳細"
                sections.setdefault(sec, []).append(
                    {"sub": heading if heading and heading != ent["n"] else "",
                     "table": rows})
                count += 1
        else:
            text = clean_block(val)
            if not text or text == desc or text == ent["sum"]:
                continue
            if len(text) > 600:
                text = text[:600]
            used_chars += len(text)
            sections.setdefault("詳細", []).append(
                {"sub": heading if heading and heading != ent["n"] else "",
                 "text": text})
            count += 1
    # 重複除去
    for sec in sections:
        seen, uniq = set(), []
        for item in sections[sec]:
            k = json.dumps({kk: vv for kk, vv in item.items() if kk != "sub"},
                           ensure_ascii=False)[:600]
            if k not in seen:
                seen.add(k)
                uniq.append(item)
        sections[sec] = uniq
    return [(s, v) for s, v in sections.items() if v], gaps


def mention_rows(ent, limit=8):
    """現行チャンクから言及文を抽出する。主流層・最上位層を優先し、言及元を分散させる。"""
    name = ent["n"]
    cands = []
    for c in chunks:
        body = c.get("body") or ""
        if name not in body:
            continue
        if "ボス防御データ" in (c.get("section_path") or ""):
            continue
        ent_key = c.get("entity_key") or ""
        if ent_key.endswith(":" + name) or ent_key.split(":")[-1] == name:
            continue
        for sent in re.split(r"(?<=。|\n)", body):
            if name not in sent:
                continue
            s = clean_block(sent)
            if not s or len(s) < 15 or len(s) > 280:
                continue
            # 表の行ダンプ・見出し断片・主観的言及は言及表に入れない
            if s.count("|") >= 2 or "寄生" in s:
                continue
            if "。" not in s and len(s) < 30:
                continue
            if s == ent["sum"]:
                continue
            reach_rank = 0 if c.get("reach") in ("mainstream", "top") else 1
            cands.append((reach_rank, ent_key, c.get("section_path") or "", s))
            break
    cands.sort(key=lambda x: (x[0], x[1]))
    rows, seen_src, seen_text = [], collections.Counter(), set()
    for _, ent_key, section, s in cands:
        src_label = ent_key.split(":", 1)[-1] if ":" in ent_key else ent_key
        if seen_src[src_label] >= 2 or s in seen_text:
            continue
        seen_src[src_label] += 1
        seen_text.add(s)
        rows.append([src_label, s])
        if len(rows) >= limit:
            break
    return rows


def basic_facts(ent):
    rows = [["区分", ent.get("k") or TYPE_LABEL[ent["t"]]]]
    e = source_entry(ent)
    if e and ent["t"] == "monster":
        desc = e.get("description") or ""
        m = re.search(r"Lv\s*(\d+)", desc)
        if m:
            rows.append(["レベル", f"Lv{m.group(1)}"])
        m = re.search(r"HP\s*([\d,]{4,})", desc)
        if m:
            rows.append(["HP", m.group(1)])
    if ent.get("difficulties"):
        for d in ent["difficulties"]:
            eta = f"エタの意志Lv{d['etaRequirement']}以上" if d.get("etaRequirement") else "—"
            rows.append([d["name"], f"{d['reach']}（{eta}）"])
    return rows


def render(ent):
    t, name = ent["t"], ent["n"]
    sections = collections.OrderedDict()
    sections["概要"] = [{"sub": "", "text": ent["sum"]}]
    sections["基本情報"] = [{"sub": "", "table": [["項目", "内容"]] + basic_facts(ent)}]
    for sec, texts in (ent.get("x") or []):
        sections.setdefault(sec, []).extend({"sub": "", "text": tx} for tx in texts)
    src_sections, gaps = extract_source_sections(ent)
    for sec, items in src_sections:
        sections.setdefault(sec, []).extend(items)
    mentions = mention_rows(ent)
    mention_srcs = []
    if mentions:
        sec_name = {"item": "入手・用途の記載", "npc": "役割の記載",
                    "quest": "前提・関連の記載", "skill": "前提・取得の記載"}.get(
                        t, "関連する記載")
        sections[sec_name] = [{"sub": "", "table": [["言及元", "記載"]] + mentions}]
        mention_srcs = [r[0] for r in mentions[:5]]
    gaps = list(ent.get("g") or []) + gaps
    if not mentions and not src_sections:
        gaps.append("言及・出典ページのいずれからも表示可能な現行ブロックが抽出できなかった")
    sources = sources_of(ent, mention_srcs)
    badges = [TYPE_LABEL[t], ent.get("k") or TYPE_LABEL[t],
              f"鮮度：{ent['f']}", f"実用度：{ent['r']}"]
    parts = ['<!DOCTYPE html>\n<html lang="ja">\n<head>\n<meta charset="utf-8">\n'
             '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
             f"<title>{esc(name)}</title>\n<style>\n{CSS}\n</style>\n</head>\n"
             '<body>\n<div class="wrap">']
    parts.append("<div>" + "".join(
        f'<span class="badge{" now" if b.startswith(("鮮度：現行", "鮮度：準現行")) else " unknown" if b.startswith("鮮度：") else ""}">{esc(b)}</span>'
        for b in badges) + "</div>")
    parts.append(f"<h1>{esc(name)}</h1>")
    parts.append(f"<p>{esc(ent['sum'])}</p>")
    for sec, items in sections.items():
        if sec == "概要":
            continue
        body_parts, last_sub = [], None
        for item in items:
            sub = item.get("sub", "")
            if sub and sub != last_sub and not is_forbidden(sub):
                body_parts.append(f"<h3>{esc(sub)}</h3>")
                last_sub = sub
            if "table" in item:
                trs = []
                for ri, row in enumerate(item["table"]):
                    tag = "th" if ri == 0 and len(item["table"]) > 1 else "td"
                    trs.append("<tr>" + "".join(f"<{tag}>{esc(c)}</{tag}>"
                                                for c in row) + "</tr>")
                body_parts.append("<table>" + "".join(trs) + "</table>")
            elif item.get("text"):
                body_parts.append(f"<p>{esc(item['text'])}</p>")
        if body_parts:
            parts.append(f"<h2>{esc(sec)}</h2>")
            parts.append('<div class="card">' + "".join(body_parts) + "</div>")
    src_lines = []
    for s in sources:
        if s.get("url"):
            src_lines.append(f'<li><a href="{esc(s["url"])}">{esc(s["name"])}</a></li>')
        else:
            src_lines.append(f"<li>{esc(s['name'])}</li>")
    parts.append("<h2>出典・鮮度</h2>")
    parts.append('<div class="card"><ul>' + "".join(src_lines) + "</ul>"
                 f'<p class="src">鮮度：{esc(ent["f"])}／実用度：{esc(ent["r"])}</p></div>')
    parts.append("</div>\n</body>\n</html>\n")
    out_html = "\n".join(parts)
    bad = [p for p in FORBIDDEN if p in out_html]
    assert not bad, f"forbidden pattern in {name}: {bad}"
    aliases = sorted({a["alias"] for a in REGISTRY["aliases"]
                      if a["target"] == name and a["targetType"] == t}
                     | set(ent.get("a") or []))
    entity = {"id": f"{t}:{slug(t, ent.get('s'), name)}" if t in SLUG_TYPES
              else f"{t}:restored:{name}",
              "type": t, "name": name, "sourceName": ent.get("s"),
              "summary": ent["sum"], "freshness": ent["f"], "reach": ent["r"],
              "aliases": aliases, "sources": sources, "restored": True,
              "restoredBasis": "2026-12-20欠損監査 §8（PixelWatch決定: 約90件全部）"}
    if ent.get("difficulties"):
        entity["difficulties"] = ent["difficulties"]
    if t == "item":
        entity["attributes"] = {"kind": ent.get("k") or "素材"}
        doc = {"entity": entity,
               "acquisition": [{"method": r[1], "freshness": ent["f"],
                                "source": r[0]} for r in mentions[:5]],
               "usedAsMaterialFor": [], "sections": dict(sections),
               "relations": [], "gaps": gaps}
    else:
        doc = {"entity": entity, "sections": dict(sections),
               "relations": [], "gaps": gaps}
    return out_html, doc, mentions


def main():
    generated = []
    for ent in REGISTRY["entities"]:
        out_html, doc, _ = render(ent)
        f = file_of(ent)
        (VIEWS / f).parent.mkdir(parents=True, exist_ok=True)
        (VIEWS / f).write_text(out_html, encoding="utf-8")
        if ent["t"] != "quest":
            (VIEWS / json_of(ent)).write_text(
                json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        generated.append((ent, f, doc))

    # manifest（cross系）へ追記・更新
    manifest_path = VIEWS / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    by_file = {v["file"]: v for v in manifest["views"]}
    for ent, f, doc in generated:
        if ent["t"] in ("content", "system", "monster", "npc", "place"):
            entry = {"type": ent["t"], "name": ent.get("s") or f"{ent['t']}/{ent['n']}",
                     "title": ent["n"], "file": f,
                     "freshness": ent["f"], "reach": ent["r"]}
            if ent.get("difficulties"):
                entry["difficulties"] = ent["difficulties"]
            by_file[f] = entry
    manifest["views"] = list(by_file.values())
    manifest["count"] = len(manifest["views"])
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1),
                             encoding="utf-8")

    # item index へ追記・更新
    item_index_path = VIEWS / "item/index.json"
    item_index = json.loads(item_index_path.read_text(encoding="utf-8"))
    mats = {m["name"]: m for m in item_index["materials"]}
    for ent, f, doc in generated:
        if ent["t"] == "item":
            mats[ent["n"]] = {"name": ent["n"], "kind": ent.get("k") or "素材",
                              "reverseCount": 0, "html": f.split("/", 1)[1],
                              "json": json_of(ent).split("/", 1)[1],
                              "restored": True}
    item_index["materials"] = list(mats.values())
    item_index_path.write_text(json.dumps(item_index, ensure_ascii=False, indent=1),
                               encoding="utf-8")

    # quest index / quests へ追記・更新（既存形式）
    quests_path = VIEWS / "quest/quests.json"
    quests_doc = json.loads(quests_path.read_text(encoding="utf-8"))
    q_by_name = {q["name"]: q for q in quests_doc["quests"]}
    for ent, f, doc in generated:
        if ent["t"] != "quest":
            continue
        region = ent.get("region", "現行コンテンツ前提")
        q = {"type": "quest", "rawName": ent["n"], "region": region,
             "section": region, "sourcePageId": None,
             "sourcePage": "現行ビューの言及（2026-11-04クロール）",
             "sourceUrl": "", "pageFreshness": ent["f"], "reach": ent["r"],
             "abolished": False, "repeatable": False, "nameMinLevel": None,
             "annotation": None, "name": ent["n"], "condition": None,
             "supplement": ent["sum"], "stepsText": "", "itemsText": "",
             "rewardText": "", "steps": [], "minLevel": None,
             "requiredItems": [], "rewardSeed": None, "rewardExp": None,
             "extraText": [], "extraTableCount": 0, "hasTable": False,
             "deletedQuest": False, "licenseSkillRelated": False,
             "keepReasons": ["2026-12-20欠損復帰（現行コンテンツ前提）"],
             "slug": f"{region}-{ent['n']}", "file": f.split("/", 1)[1],
             "id": f"quest:{hashlib.sha1(ent['n'].encode()).hexdigest()[:12]}",
             "summary": ent["sum"], "freshness": ent["f"],
             "gaps": doc["gaps"], "prerequisiteQuestIds": [],
             "successorQuestIds": [], "removedOldNotes": [], "restored": True}
        q_by_name[ent["n"]] = q
    quests_doc["quests"] = list(q_by_name.values())
    quests_doc["count"] = len(quests_doc["quests"])
    quests_path.write_text(json.dumps(quests_doc, ensure_ascii=False, indent=1),
                           encoding="utf-8")
    q_index_path = VIEWS / "quest/index.json"
    q_index = json.loads(q_index_path.read_text(encoding="utf-8"))
    qi_by_name = {q["name"]: q for q in q_index["quests"]}
    for q in quests_doc["quests"]:
        if q.get("restored"):
            qi_by_name[q["name"]] = {
                "id": q["id"], "name": q["name"], "region": q["region"],
                "section": q["section"], "file": q["file"],
                "repeatable": False, "minLevel": None,
                "licenseSkillRelated": False, "annotation": None,
                "keepReasons": q["keepReasons"]}
    q_index["quests"] = list(qi_by_name.values())
    q_index["count"] = len(q_index["quests"])
    q_index_path.write_text(json.dumps(q_index, ensure_ascii=False, indent=1),
                            encoding="utf-8")

    # alias 一覧（スナップショット再生成時に aliases.jsonl へ取り込む正）
    alias_out = {"generatedAt": "2026-12-20",
                 "note": "欠損復帰に伴うalias。スナップショット再生成時に "
                         "aliases.jsonl へマージすること。アビスコアマスター／"
                         "リンゴボスの対応はPixelWatch確認済み（2026-12-21）。"
                         "シオカンボスは元のシオカンヘイム要塞ボスではなく"
                         "エタの意志育成向け拡張コンテンツ（ボス討伐戦）側の"
                         "ボスを指すため、対応先はシオカンヘイムボス討伐戦"
                         "（同確認）。",
                 "aliases": REGISTRY["aliases"]}
    (VIEWS / "aliases-restored.json").write_text(
        json.dumps(alias_out, ensure_ascii=False, indent=1), encoding="utf-8")

    # 既存実体JSONの entity.aliases へも反映（検索・相互リンクの受け皿）
    existing_json = {}
    for p in VIEWS.rglob("*.json"):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        e = d.get("entity") or {}
        if e.get("name") and e.get("type"):
            existing_json.setdefault((e["type"], e["name"]), (p, d))
    # 付け替え前の対応先に残ったaliasを除去する（対応先変更への追随）
    alias_targets = {(a["targetType"], a["target"], a["alias"])
                     for a in REGISTRY["aliases"]}
    alias_names = {a["alias"] for a in REGISTRY["aliases"]}
    for (etype, ename), (p, d) in existing_json.items():
        aliases = d["entity"].get("aliases") or []
        kept = [x for x in aliases
                if x not in alias_names
                or (etype, ename, x) in alias_targets]
        if kept != aliases:
            d["entity"]["aliases"] = kept
            p.write_text(json.dumps(d, ensure_ascii=False, indent=1),
                         encoding="utf-8")
    alias_applied = []
    for a in REGISTRY["aliases"]:
        hit = existing_json.get((a["targetType"], a["target"]))
        if not hit:
            continue
        p, d = hit
        aliases = d["entity"].setdefault("aliases", [])
        if a["alias"] not in aliases:
            aliases.append(a["alias"])
            p.write_text(json.dumps(d, ensure_ascii=False, indent=1),
                         encoding="utf-8")
            alias_applied.append(a["alias"])

    counts = collections.Counter(ent["t"] for ent, _, _ in generated)
    print(json.dumps({"generated": len(generated), "byType": dict(counts),
                      "aliases": len(REGISTRY["aliases"]),
                      "aliasAppliedToExistingJson": alias_applied,
                      "manifestCount": manifest["count"],
                      "itemMaterials": len(item_index["materials"]),
                      "quests": quests_doc["count"]},
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
