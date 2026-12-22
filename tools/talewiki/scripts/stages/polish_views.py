#!/usr/bin/env python3
"""知識ビュー本文の校正（読みやすさ）パス。冪等。

PixelWatch指摘（2026-12-18）: 参加条件の表が崩れてテキスト羅列になり、
同じ条件ブロックが難易度ごとに重複する等、本文が読みにくい。

方針: 情報は元データにあるものだけを使い、捏造しない。表示原則は現行情報のみ。
変換:
 1. 冒頭要約と「概要」カード先頭の重複、公式資料リンク羅列などのナビ残骸を除去
 2. 参加条件の平文化（表崩れ）を「項目／条件」表へ再構成。同一条件の重複は統合し、
    難易度名・装備制限などの差分注記だけ残す
 3. (1)：(2)：… の番号羅列段落を <ol> へ。1セル巨大表も同様に段落/リスト化
 4. 長段落（>280字）は文単位で分割。・区切りの羅列は箇条書き化
 5. 「参加人数：… 参加可能レベル：…」等の key:value 羅列を定義表へ
 6. 同一カード内の重複段落・重複表（本文が他ブロックに包含されるもの）を除去
 7. 表の行幅を揃え、空行・全空列を除去。連続する同名 h3 を統合
 8. 読みやすさ用CSS（表の横スクロール、折り返し、定義表）を各ビューへ追加

再生成フロー: 各 build_*.py / apply_*.py の後に本スクリプトを実行し、
最後に build_single_file_viewer.py で一覧を再生成する。
build_single_file_viewer.py は冒頭で本パスを自動実行する。
"""
import collections
import html
import os
import re
import sys
from html.parser import HTMLParser

_KNOWLEDGE_DIR = (os.environ.get("TALWIKI_KNOWLEDGE_DIR")
                  or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "..", "..", "build", "knowledge"))
BASE = _KNOWLEDGE_DIR
VIEWS = os.path.join(BASE, "views")
VOID = {"br", "img", "hr", "meta", "link", "input"}

POLISH_CSS = """
/* polish_views: 読みやすさ */
.card{overflow-wrap:anywhere}
.card table{display:block;overflow-x:auto;-webkit-overflow-scrolling:touch;margin:10px 0}
.card table tbody{display:table;width:100%;border-collapse:collapse}
.card th,.card td{overflow-wrap:anywhere}
.card ol,.card ul{margin:8px 0;padding-left:24px}
.card li{margin:5px 0}
.card p{margin:8px 0}
table.cond th{width:11em;white-space:normal;background:#eef1f6}
.note{color:#445}
"""

# 残存崩れ対策（2026-12-18再監査）: 平文壁の行分割・巨大リンクセルの
# リスト化・空列除去等に対応する追加CSS。既存ファイルにも追記される。
POLISH_CSS_V2 = """
/* polish_views v2: 残存崩れ対策 */
.card ul.flat{list-style:none;padding-left:2px}
.card ul.flat li{margin:4px 0;padding:4px 8px;background:#f6f8fb;border-radius:6px}
.card td ul.compact{list-style:none;margin:0;padding:0}
.card td ul.compact li{display:inline-block;margin:2px 6px 2px 0}
.card table{font-size:14px}
.card th{white-space:normal}
"""


class Node:
    def __init__(self, tag, attrs=None):
        self.tag = tag
        self.attrs = attrs or []
        self.children = []  # Node | str

    def text(self):
        out = []
        for c in self.children:
            out.append(c.text() if isinstance(c, Node) else c)
        return "".join(out)

    def find_all(self, tag):
        res = []
        for c in self.children:
            if isinstance(c, Node):
                if c.tag == tag:
                    res.append(c)
                res.extend(c.find_all(tag))
        return res

    def render(self):
        if self.tag == "#comment":
            return f"<!--{self.children[0]}-->"
        attrs = "".join(
            f' {k}="{html.escape(v, quote=True)}"' if v is not None else f" {k}"
            for k, v in self.attrs)
        if self.tag in VOID:
            return f"<{self.tag}{attrs}>"
        inner = "".join(
            c.render() if isinstance(c, Node) else html.escape(c, quote=False)
            for c in self.children)
        return f"<{self.tag}{attrs}>{inner}</{self.tag}>"


class Parser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("root")
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        n = Node(tag, attrs)
        self.stack[-1].children.append(n)
        if tag not in VOID:
            self.stack.append(n)

    def handle_startendtag(self, tag, attrs):
        self.stack[-1].children.append(Node(tag, attrs))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        if data:
            self.stack[-1].children.append(data)

    def handle_decl(self, decl):
        pass

    def handle_comment(self, data):
        # cross-links 等のマーカーコメントは再生成用に保持する
        n = Node("#comment")
        n.children = [data]
        self.stack[-1].children.append(n)


def parse(s):
    p = Parser()
    p.feed(s)
    return p.root


def norm(t):
    return re.sub(r"\s+", " ", t or "").strip()


def el(tag, children=None, cls=None):
    n = Node(tag, [("class", cls)] if cls else [])
    n.children = children or []
    return n


def has_link(node):
    return bool(node.find_all("a"))


STATS = {}


def bump(k, n=1):
    STATS[k] = STATS.get(k, 0) + n


# ---------- 参加条件の再構成 ----------
SKILL_RE = re.compile(
    r"(ハイパーリミット|スーパーリミット|ストロングウェポン|プロテクトアーマー|"
    r"パワーウェポン|コートアーマー|エレメンタルブレイク|オーバースキル|"
    r"シャープネスビジョン|アイアンハート|改・アイアンハート|改・プロテクトアーマー|"
    r"オーグメント)\s*Lv\s*\d+")


def parse_condition(core):
    """平文化した参加条件テキストを (項目, 条件) 行へ。解釈できない場合は None。"""
    t = norm(core)
    if "装備能力値" not in t:
        return None
    rows = []
    # 前提クエスト等の前文（「…をクリアすることでポータルが表示される」）
    pre = re.split(r"(レベル|ルーンレベル|エタの意志|覚醒)\s", t, maxsplit=1)[0].strip()
    if len(pre) >= 10 and "。" not in pre:
        rows.append(("前提", pre))
    m = re.search(r"レベル\s+Lv\s*(\d+)\s*以上", t)
    if m:
        rows.append(("レベル", f"Lv{m.group(1)}以上"))
    m = re.search(r"ルーンレベル.*?Lv\s*(\d+)\s*以上", t)
    if m:
        rows.append(("ルーンレベル", f"Lv{m.group(1)}以上"))
    if "エタの意志" in t:
        m = re.search(r"(?:Lv\s*)?(\d+)\s*以上", t.split("装備能力値")[-1])
        if m:
            rows.append(("エタの意志", f"Lv{m.group(1)}以上"))
    awak = [x for x in ("3次覚醒", "4次覚醒", "5次覚醒", "1次極限", "2次極限") if x in t]
    if awak:
        rows.append(("覚醒・極限", "／".join(awak)))
    # テシスコア値は「2次極限 120」「41以上 60以上」の形で現れる
    tm = re.search(r"テシスコア能力値\s*\(([^)]+)\)", t)
    if tm:
        tail = t.split("装備能力値")[-1]
        nums = re.findall(r"(\d[\d,]*)\s*以上|(?<=\s)-(?=\s)", tail)
        m2 = re.search(r"2次極限\s+(\d[\d,]*)\s", t)
        val = None
        if m2:
            val = m2.group(1)
        elif len(nums) >= 2 and nums[1]:
            val = nums[1] + "以上"
        if val:
            rows.append((f"テシスコア能力値（{tm.group(1)}）", val))
    skills = [norm(s) for s in SKILL_RE.findall(t)]
    # findall はグループのみ返すため全体を再取得
    skills = [norm(m.group(0)) for m in SKILL_RE.finditer(t)]
    if skills:
        rows.append(("必要スキル", "、".join(skills)))
    vals = re.findall(r"[\d,]+～", t)
    kinds = "／".join(k for k in ["HACK", "INT", "STAB", "MR", "HACK+INT", "HACK+STAB"] if k in t)
    if vals:
        rows.append(("装備能力値（いずれか1項目）",
                     f"{kinds} のいずれか：{' ／ '.join(vals)}" if kinds else " ／ ".join(vals)))
    return rows or None


def condition_table(rows):
    trs = [el("tr", [el("th", ["項目"]), el("th", ["条件"])])]
    for k, v in rows:
        trs.append(el("tr", [el("td", [k]), el("td", [v])]))
    return el("table", trs, cls="cond")


# ---------- 段落変換 ----------
NAV_JUNK_RE = re.compile(
    r"^(日本公式資料|韓国公式資料|公式情報|今後の拡張予定|公式資料|翻訳版|[\s（）()]*)+$")
KV_LABELS = ["参加人数", "参加可能レベル", "参加条件", "入場条件", "入場回数制限",
             "場所", "出現場所", "報酬", "制限時間", "必要レベル", "対象レベル"]


def split_sentences(t):
    parts = re.split(r"(?<=。)", t)
    return [p.strip() for p in parts if p.strip()]


def numbered_items(t):
    """(1)：…(2)：… 形式なら項目リストを返す。"""
    if not re.search(r"\(1\)\s*[:：]", t):
        return None
    parts = re.split(r"\(\d+\)\s*[:：]\s*", t)
    head, items = parts[0].strip(), [p.strip() for p in parts[1:] if p.strip()]
    if len(items) < 3:
        return None
    return head, items


KNOWN_LABELS = ["参加条件", "参加人数", "参加可能レベル", "場所", "回数",
                "入場条件", "入場回数制限", "制限時間", "報酬", "難易度",
                "出現場所", "属性・ステータス", "スキル・備考", "ドロップ",
                "ミッションマップクリア報酬(共通)", "概要"]


def _li(text):
    if len(text) > 280:
        blocks = split_long_text(text)
        if blocks:
            return el("li", blocks)
    return el("li", [text])


def _ul(items, cls=None):
    return el("ul", [_li(i) for i in items if i], cls=cls)


def _head_blocks(head):
    """分割時の見出し部分。空ラベルは落とし、長ければさらに分ける。"""
    head = (head or "").strip()
    if not head or re.fullmatch(r"[^：:]{1,20}\s*[:：]\s*", head):
        return []
    if len(head) > 280:
        return split_long_text(head) or [el("p", [head])]
    return [el("p", [head])]


def _chunk_wall(t, width=76):
    """境界の無い平文壁を、対応付けを推測せず行単位に分ける。"""
    tokens = t.split(" ")
    lines, buf = [], ""
    if len(tokens) >= 8:
        for tok in tokens:
            if buf and len(buf) + 1 + len(tok) > width:
                lines.append(buf)
                buf = tok
            else:
                buf = f"{buf} {tok}" if buf else tok
        if buf:
            lines.append(buf)
    else:
        lines = [t[i:i + 90] for i in range(0, len(t), 90)]
    return lines


def split_long_text(t):
    """長段落・羅列段落を表/箇条書き/分割段落へ。該当なしは None。

    列対応が確定できない平文化表は、表に戻さず行分割（ul.flat）に留める。
    """
    # マーカー羅列（●▲■◼◆・）: ボス攻撃一覧等
    if len(t) > 150 and len(re.findall(r"[●▲■◼◆]", t)) >= 2:
        parts = re.split(r"(?=[●▲■◼◆])", t)
        head = parts[0].strip()
        items = []
        for p in parts[1:]:
            # ・項目も同じ一覧として分ける
            sub = [x.strip() for x in re.split(r"\s・\s|\s・(?=\S)", p) if x.strip()]
            items.extend(sub)
        if len(items) >= 3:
            bump("marker_list_v2")
            out = _head_blocks(head)
            out.append(_ul(items))
            return out
    if len(t) > 180 and len(re.findall(r"(?:^|\s)・\s*\S", t)) >= 3:
        parts = re.split(r"\s・\s*|(?<=^)・\s*", t)
        head, items = parts[0].strip(), [p.strip() for p in parts[1:] if p.strip()]
        if len(items) >= 3:
            bump("dot_items_v2")
            out = _head_blocks(head) if head and not head.startswith("・") else []
            if head.startswith("・"):
                items.insert(0, head.lstrip("・ ").strip())
            out.append(_ul(items))
            return out
    # 番号羅列 1）2）3） / ①②③
    if len(t) > 150:
        for pat in (r"(?<!\d)([1-9])）\s*", r"([①②③④⑤⑥⑦⑧⑨])\s*"):
            ms = list(re.finditer(pat, t))
            if len(ms) >= 3:
                head = t[:ms[0].start()].strip()
                items = [t[ms[i].end():ms[i + 1].start() if i + 1 < len(ms)
                           else len(t)].strip() for i in range(len(ms))]
                items = [i for i in items if i]
                if len(items) >= 3:
                    bump("numbered_v2")
                    out = _head_blocks(head)
                    out.append(el("ol", [_li(i) for i in items]))
                    return out
    # 手順番号羅列 6．…7.…8.…（連番が3つ以上）
    if len(t) > 200:
        ms = list(re.finditer(r"(?<!\d)([1-9]\d?)[．.](?=\S)", t))
        nums = [int(m.group(1)) for m in ms]
        if len(ms) >= 3 and nums == sorted(nums) and \
                len(set(nums)) == len(nums):
            head = t[:ms[0].start()].strip()
            items = [t[ms[i].end():ms[i + 1].start() if i + 1 < len(ms)
                       else len(t)].strip() for i in range(len(ms))]
            items = [i for i in items if i]
            if len(items) >= 3:
                bump("step_numbered_v2")
                return _head_blocks(head) + \
                    [el("ol", [_li(i) for i in items])]
    # ドロップ羅列: 「通常 X 通常 Y …」
    if len(t) > 180 and t.count("通常 ") >= 4:
        head, _, rest = t.partition("通常 ")
        items = [x.strip() for x in rest.split("通常 ") if x.strip()]
        if len(items) >= 4:
            bump("drop_list_v2")
            out = _head_blocks(head)
            out.append(_ul(items))
            return out
    # 既知ラベル境界で分割（参加条件/場所/回数/報酬…の羅列）
    if len(t) > 220:
        label_re = re.compile(
            r"(?=(?:" + "|".join(re.escape(x) for x in KNOWN_LABELS) +
            r")\s*[:：])")
        parts = [p.strip() for p in label_re.split(t) if p.strip()]
        labelled = [p for p in parts
                    if any(p.startswith(x) for x in KNOWN_LABELS)]
        if len(parts) >= 3 and len(labelled) >= 3:
            bump("label_split_v2")
            out = []
            for p in parts:
                if len(p) > 280:
                    out.extend(split_long_text(p) or [el("p", [p])])
                else:
                    out.append(el("p", [p]))
            # 連続する短いラベル段落は定義表化は kv_runs 側に任せる
            return out
    # [見出し] 羅列
    if len(t) > 200 and len(re.findall(r"\[[^\]]{1,30}\]", t)) >= 2:
        parts = [p.strip() for p in re.split(r"(?=\[[^\]]{1,30}\])", t) if p.strip()]
        if len(parts) >= 3:
            bump("bracket_list_v2")
            head = parts[0] if not parts[0].startswith("[") else ""
            items = parts[1:] if head else parts
            out = _head_blocks(head)
            out.append(_ul(items))
            return out
    # ※注記の分離
    if len(t) > 200 and "※" in t:
        chunks = [c.strip() for c in re.split(r"(?<=。)\s*(?=※)|(?=※)", t)
                  if c.strip()]
        if len(chunks) >= 2 and max(len(c) for c in chunks) < len(t):
            bump("note_split_v2")
            out = []
            for c in chunks:
                if len(c) > 180 and not c.startswith("※"):
                    out.extend(split_long_text(c) or [el("p", [c])])
                else:
                    out.append(el("p", [c], cls="note" if c.startswith("※") else None))
            return out
    # 文分割（閾値を下げた）
    if len(t) > 240 and t.count("。") >= 2:
        sents = split_sentences(t)
        out, buf = [], ""
        for s in sents:
            if buf and len(buf) + len(s) > 200:
                out.append(buf)
                buf = s
            else:
                buf += s
        if buf:
            out.append(buf)
        if len(out) > 1:
            bump("long_p_split_v2")
            blocks = []
            for c in out:
                if len(c) > 180:
                    blocks.extend(split_long_text(c) or [el("p", [c])])
                else:
                    blocks.append(el("p", [c]))
            return blocks
    # スラッシュ羅列（アイテム名 / アイテム名 / …）
    if len(t) > 200 and t.count(" / ") >= 5 and t.count("。") <= 1:
        items = [x.strip() for x in t.split(" / ") if x.strip()]
        if len(items) >= 6:
            bump("slash_list_v2")
            return [_ul(items)]
    # 質問羅列（FAQ: …？ …？ …？）
    if len(t) > 250 and t.count("？") >= 4:
        parts = [x.strip() for x in re.split(r"(?<=？)\s*", t) if x.strip()]
        if len(parts) >= 4:
            bump("question_list_v2")
            head = parts[0] if "？" not in parts[0] else ""
            items = parts[1:] if head else parts
            return _head_blocks(head) + [_ul(items)]
    # 順位・ラベル羅列（1位：… 2位：…／12時方向：… 等）
    if len(t) > 160:
        ms = list(re.finditer(r"(?:^|\s)([^\s：:]{2,14})：", t))
        if len(ms) >= 4:
            head = t[:ms[0].start()].strip()
            items = []
            for i, m in enumerate(ms):
                start = m.start() + (1 if t[m.start()] == " " else 0)
                end = ms[i + 1].start() if i + 1 < len(ms) else len(t)
                items.append(t[start:end].strip())
            if len(items) >= 4:
                bump("label_items_v2")
                return _head_blocks(head) + [_ul(items)]
    # 最終手段: 平文壁を行分割（列対応は推測しない）
    if len(t) > 280 or (len(t) > 160 and len(re.findall(r"\d", t)) >= 12
                         and t.count("。") <= 1):
        bump("flat_wall_lines")
        return [_ul(_chunk_wall(t), cls="flat")]
    return None


def split_br_segments(node):
    """<br> 区切りの子ノード列をセグメントへ分ける。"""
    segs, cur = [], []
    for c in node.children:
        if isinstance(c, Node) and c.tag == "br":
            segs.append(cur)
            cur = []
        else:
            cur.append(c)
    segs.append(cur)
    return [s for s in segs if norm("".join(
        x.text() if isinstance(x, Node) else x for x in s))]


def transform_paragraph(node):
    """<p> を 0..n ブロックへ。リンク入りは原則そのまま（重複除去は別途）。"""
    t = norm(node.text())
    if not t:
        return []
    if NAV_JUNK_RE.match(t) and len(t) < 60:
        bump("nav_junk_removed")
        return []
    if re.fullmatch(r"(条件|備考)\s*[:：]\s*\??", t):
        bump("empty_label_removed")
        return []
    # 空ラベル段落（場所：/進入制限：等、値が無いもの）
    if re.fullmatch(r"[^：:]{1,20}\s*[:：]\s*", t):
        if "ボーナス" in t or "完成" in t:
            bump("empty_label_heading")
            return [el("p", [t.rstrip("：: ").strip()])]
        bump("empty_label_removed_v2")
        return []
    # 値の無い【HP】行（ソロ:/PT:、S:,H:… 等、数値なし）
    if "【HP】" in t and len(t) < 60 and not re.search(r"\d", t):
        bump("empty_hp_removed")
        return []
    if re.fullmatch(r"[●▲■◼]?\s*【HP】\s*(備考\s*[:：])?", t):
        bump("empty_hp_removed")
        return []
    # <br> 区切り: ラベル付きは定義表、そうでなければ段落分割（リンク保持）
    if any(isinstance(c, Node) and c.tag == "br" for c in node.children):
        segs = split_br_segments(node)
        if len(segs) >= 2:
            rows, ok = [], True
            for seg in segs:
                st = norm("".join(x.text() if isinstance(x, Node) else x
                                   for x in seg))
                m = re.match(r"^([^：:]{2,15})\s*[:：]\s*(.*)$", st)
                if not m:
                    ok = False
                    break
                # 先頭テキストノードからラベル部分を取り除く
                rest = list(seg)
                if rest and isinstance(rest[0], str):
                    rest[0] = re.sub(r"^[^：:]{2,15}\s*[:：]\s*", "", rest[0])
                    if not rest[0].strip():
                        rest = rest[1:]
                rows.append((m.group(1).strip(), rest))
            if ok and len(rows) >= 2:
                bump("br_kv_to_table")
                trs = [el("tr", [el("th", ["項目"]), el("th", ["条件"])])]
                for label, rest in rows:
                    trs.append(el("tr", [el("td", [label]), el("td", rest)]))
                return [el("table", trs, cls="cond")]
            if len(segs) >= 3 or len(t) > 200:
                bump("br_split")
                return [el("p", seg) for seg in segs]
    if has_link(node):
        return [node]
    # 残存崩れ: マーカー/番号/ラベル羅列・長段落・平文壁
    if len(t) > 150 or (len(t) > 120 and len(re.findall(r"\d", t)) >= 12
                         and t.count("。") <= 1):
        blocks = split_long_text(t)
        if blocks:
            return blocks
    # 末尾の空ラベル除去
    t2 = re.sub(r"\s*(備考|条件)\s*[:：]\s*$", "", t)
    if t2 != t and len(t2) >= 10:
        bump("empty_label_stripped")
        t = t2
        node = el("p", [t])
    # 前提レシピの矢印チェーン → ol
    if t.startswith("前提レシピ") and t.count("⇒") >= 3:
        items = [x.strip() for x in re.split(r"⇒", t.split("：", 1)[-1]) if x.strip()]
        if len(items) >= 3:
            bump("chain_to_ol")
            return [el("p", ["前提レシピ"]), el("ol", [el("li", [i]) for i in items])]
    # ■/● マーカー羅列 → ul
    if len(re.findall(r"[■●]", t)) >= 3 and len(t) > 120:
        parts = re.split(r"[■●]\s*", t)
        head, items = parts[0].strip(), [p.strip() for p in parts[1:] if p.strip()]
        if len(items) >= 3:
            out = _head_blocks(head)
            out.append(el("ul", [el("li", [i]) for i in items]))
            bump("marker_to_ul")
            return out
    # 番号羅列 → ol
    num = numbered_items(t)
    if num:
        head, items = num
        out = []
        if head:
            out.append(el("p", [head]))
        out.append(el("ol", [_li(i) for i in items]))
        bump("numbered_to_ol")
        return out
    # key:value 羅列 → 定義表（参加条件の平文は別処理済み想定）
    kv_hits = [(m.start(), m.group(1)) for m in
               re.finditer(r"(参加人数|参加可能レベル|入場回数制限|制限時間)\s*[:：]", t)]
    if len(kv_hits) >= 2 and len(t) < 300:
        rows = []
        for i, (pos, label) in enumerate(kv_hits):
            end = kv_hits[i + 1][0] if i + 1 < len(kv_hits) else len(t)
            val = t[pos:end].split("：", 1)[-1].split(":", 1)[-1].strip()
            rows.append((label, val))
        bump("kv_to_table")
        return [condition_table(rows)]
    # ・区切り羅列 → ul
    if t.count("・") >= 5 and "。" not in t and len(t) > 80:
        items = [x.strip() for x in t.split("・") if x.strip()]
        if len(items) >= 5 and max(len(x) for x in items) < 80:
            bump("dot_list_to_ul")
            return [el("ul", [el("li", [i]) for i in items])]
    # 長段落 → 文分割
    if len(t) > 200 and "※" in t and t.count("。") >= 2:
        chunks = [c.strip() for c in re.split(r"(?<=。)\s*(?=※)", t) if c.strip()]
        if len(chunks) >= 2:
            bump("note_split")
            return [el("p", [c], cls="note" if c.startswith("※") else None)
                    for c in chunks]
    if len(t) > 280 and t.count("。") >= 3:
        sents = split_sentences(t)
        out, buf = [], ""
        for s in sents:
            if buf and len(buf) + len(s) > 220:
                out.append(el("p", [buf]))
                buf = s
            else:
                buf += s
        if buf:
            out.append(el("p", [buf]))
        if len(out) > 1:
            bump("long_p_split")
            return out
    return [node]


def transform_table(node):
    rows = []
    for tr in node.find_all("tr"):
        cells = [c for c in tr.children if isinstance(c, Node) and c.tag in ("td", "th")]
        rows.append(cells)
    if not rows:
        return []
    # 1セル巨大表 → 段落/リスト化
    if len(rows) == 1 and len(rows[0]) == 1:
        t = norm(rows[0][0].text())
        if len(t) > 120 and not has_link(rows[0][0]):
            bump("single_cell_table_unwrapped")
            return transform_paragraph(el("p", [t]))
        return [node]
    # セル内の段落・リストも校正する（表内平文壁の残存対策）
    for r in rows:
        for cell in r:
            polish_children(cell)
    # 巨大セル: リンク羅列はリスト化、長文セルは行分割（リンク保持）
    for r in rows:
        for cell in r:
            ct = norm(cell.text())
            links = cell.find_all("a")
            if len(links) >= 8 and len(ct) > 300:
                items, cur = [], None
                for c in cell.children:
                    if isinstance(c, Node) and c.tag == "a":
                        cur = el("li", [c])
                        items.append(cur)
                    elif isinstance(c, str) and c.strip(" 、,・"):
                        if cur is not None:
                            cur.children.append(c.strip(" 、,"))
                        else:
                            items.append(el("li", [c.strip()]))
                    elif isinstance(c, Node):
                        if cur is not None:
                            cur.children.append(c)
                        else:
                            items.append(el("li", [c]))
                if len(items) >= 8:
                    cell.children = [el("ul", items, cls="compact")]
                    bump("huge_link_cell_to_list")
            elif len(ct) > 300 and not links and \
                    not any(isinstance(c, Node) and
                            c.tag in ("p", "ul", "ol", "table")
                            for c in cell.children):
                blocks = split_long_text(ct)
                if blocks:
                    cell.children = blocks
                    bump("huge_cell_split")
    # 全空行除去・全空列除去・行幅統一・見出し行のcolspan化
    texts = [[norm(c.text()) for c in r] for r in rows]
    keep = [i for i, r in enumerate(texts) if any(r)]
    if not keep:
        bump("empty_table_removed")
        return []
    width = max(len(rows[i]) for i in keep)
    changed = len(keep) != len(rows)
    grid = []
    for i in keep:
        cells = list(rows[i])
        while len(cells) < width:
            cells.append(el("td", [""]))
            changed = True
        grid.append(cells)
    # 全空列を落とす（少なくとも1列は残す）
    empty_cols = [j for j in range(width)
                  if all(not norm(grid[i][j].text()) for i in range(len(grid)))]
    if empty_cols and len(empty_cols) < width:
        grid = [[c for j, c in enumerate(r) if j not in empty_cols]
                for r in grid]
        width -= len(empty_cols)
        changed = True
        bump("table_empty_col_removed", len(empty_cols))
    new_rows = []
    for cells in grid:
        nonempty = [c for c in cells if norm(c.text())]
        if width > 1 and len(nonempty) == 1 and \
                cells[0] is nonempty[0]:
            # 「報酬見出し＋空セル…」型は colspan 見出し行にする
            head = nonempty[0]
            if dict(head.attrs).get("colspan") != str(width):
                head.attrs = [(k, v) for k, v in head.attrs
                              if k != "colspan"] + [("colspan", str(width))]
                changed = True
                bump("table_header_colspan")
            new_rows.append(el("tr", [head]))
        else:
            new_rows.append(el("tr", cells))
    if changed:
        bump("table_rows_normalized")
        cls = dict(node.attrs).get("class")
        return [el("table", new_rows, cls=cls)]
    return [node]


def polish_children(parent, in_card=False):
    """子ブロック列を校正する（再帰）。"""
    out = []
    seen_texts = []  # (norm_text, out_index) 重複・包含判定用
    seen_conditions = set()
    last_h3 = None
    for child in parent.children:
        if not isinstance(child, Node):
            if child.strip():
                out.append(child)
            continue
        if child.tag == "li":
            polish_children(child, in_card=in_card)
            # 長大な leaf li（ボス攻撃・ドロップ羅列等）を分割する
            lt = norm(child.text())
            leaf = not any(isinstance(c, Node) and
                           c.tag in ("p", "ul", "ol", "table", "div")
                           for c in child.children)
            if leaf and len(lt) > 200 and not has_link(child):
                blocks = split_long_text(lt)
                if blocks:
                    child.children = blocks
                    bump("long_li_split")
            out.append(child)
            continue
        if child.tag in ("html", "body", "div", "section", "td", "th", "ul", "ol"):
            polish_children(child, in_card=in_card or
                            "card" in dict(child.attrs).get("class", ""))
            out.append(child)
            continue
        if child.tag == "h3":
            t = norm(child.text())
            if t and t == last_h3:
                bump("dup_h3_removed")
                continue
            last_h3 = t
            out.append(child)
            continue
        blocks = None
        if child.tag == "p":
            t = norm(child.text())
            # 参加条件・入場条件の平文ブロック
            m = re.search(
                r"(?:参加条件|入場条件(?:（[^）]*）)?(?:\([^)]*\))?)"
                r"\s*[:：]?\s*(.*)$", t)
            if not m and "装備能力値" in t and "覚醒" in t and len(t) > 150:
                m = re.search(r"(覚醒.*)$", t)
            if m and "装備能力値" in t and not has_link(child):
                rows = parse_condition(m.group(1))
                if rows:
                    prefix = t[:m.start()].strip()
                    key = tuple(rows)
                    blocks = []
                    # 差分注記（難易度名・装備制限・回数制限）は残す
                    notes = []
                    dm = re.match(r"難易度\s*[:：]\s*(\S+)\s*(.*)$", prefix)
                    if dm:
                        notes.append(f"難易度：{dm.group(1)}")
                        prefix = dm.group(2).strip()
                    if prefix:
                        notes.append(prefix)
                    if key in seen_conditions:
                        bump("dup_condition_merged")
                        for n in notes:
                            if norm(n) not in [x[0] for x in seen_texts]:
                                note = el("p", [n], cls="note")
                                if n.startswith("難易度："):
                                    # 難易度名は直前の条件表の見出しとして前へ移す
                                    for i in range(len(out) - 1, -1, -1):
                                        if isinstance(out[i], Node) and out[i].tag == "table":
                                            out.insert(i, note)
                                            break
                                    else:
                                        blocks.append(note)
                                else:
                                    blocks.append(note)
                                seen_texts.append((norm(n), len(out)))
                    else:
                        seen_conditions.add(key)
                        for n in notes:
                            blocks.append(el("p", [n], cls="note"))
                            seen_texts.append((norm(n), len(out)))
                        blocks.append(condition_table(rows))
                        bump("condition_to_table")
                    out.extend(blocks)
                    continue
            blocks = transform_paragraph(child)
        elif child.tag == "table":
            blocks = transform_table(child)
        else:
            out.append(child)
            continue
        for b in blocks:
            bt = norm(b.text())
            # 同一ブロック内の重複・包含（表と段落の二重掲載等）
            if len(bt) >= 60:
                dup = False
                for st, _ in seen_texts:
                    if bt == st or (len(bt) > 120 and bt in st) or \
                            (len(st) > 120 and st in bt and b.tag == "table"):
                        dup = True
                        break
                if dup:
                    bump("dup_block_removed")
                    continue
                seen_texts.append((bt, len(out)))
            out.append(b)
    parent.children = out


def polish_document(text):
    root = parse(text)
    # 冒頭要約（h1直後のp）と概要カード先頭の重複除去
    h1s = root.find_all("h1")
    summary = ""
    if h1s:
        # h1 の親を探す簡易走査
        def find_parent(node, target):
            for c in node.children:
                if c is target:
                    return node
                if isinstance(c, Node):
                    r = find_parent(c, target)
                    if r:
                        return r
            return None
        parent = find_parent(root, h1s[0])
        if parent:
            idx = parent.children.index(h1s[0])
            for c in parent.children[idx + 1:]:
                if isinstance(c, Node) and c.tag == "p":
                    summary = norm(c.text())
                    break
                if isinstance(c, Node) and c.tag == "h2":
                    break
    def dedupe_coverage():
        # 平文化した表・構造化表示の二重掲載除去（トークン被覆率）
        # 長段落の語彙が文書内の他箇所（表・構造化ブロック）にほぼ全て
        # 含まれていれば、その段落は平文潰しの重複として落とす。
        # 収束するまで繰り返し、1回の実行で冪等になるようにする。
        def _tokens(t):
            return collections.Counter(
                re.findall(r"[^\s、，,・／/：:；;（）()\[\]【】「」『』]+", t))

        def _parent_map(node, parent, acc):
            for c in node.children:
                if isinstance(c, Node):
                    acc[id(c)] = parent
                    _parent_map(c, c, acc)
            return acc

        bodies = root.find_all("body")
        scope = bodies[0] if bodies else root
        for _round in range(6):
            total = _tokens(norm(scope.text()))
            parents = _parent_map(scope, scope, {})
            removed = 0
            candidates = []
            for tag in ("p", "li"):
                for n in scope.find_all(tag):
                    t = norm(n.text())
                    if has_link(n):
                        continue
                    if tag == "p" and len(t) >= 120:
                        candidates.append((n, t))
                    elif tag == "li" and len(t) >= 280 and not any(
                            isinstance(c, Node) and
                            c.tag in ("p", "ul", "ol", "table")
                            for c in n.children):
                        candidates.append((n, t))
            for n, t in candidates:
                parent = parents.get(id(n))
                if parent is None or n not in parent.children:
                    continue
                ct = _tokens(t)
                if not ct:
                    continue
                rest = total.copy()
                rest.subtract(ct)
                cov = sum(min(v, rest[k]) for k, v in ct.items()) / sum(ct.values())
                table_like = (len(re.findall(r"\d", t)) >= 8 or
                              t.count("。") <= 1 or
                              len(re.findall(r"[●▲■◼◆]", t)) >= 2)
                if (len(t) >= 200 and cov >= 0.90) or \
                        (len(t) >= 120 and cov >= 0.97 and table_like):
                    parent.children.remove(n)
                    total.subtract(ct)
                    removed += 1
                    bump("flat_dup_removed_v2")
            if not removed:
                break

    dedupe_coverage()
    polish_children(root)
    # 連続する key:value 段落 → 定義表
    def kv_runs(node):
        for c in node.children:
            if isinstance(c, Node):
                kv_runs(c)
        out, i = [], 0
        kids = node.children
        while i < len(kids):
            run = []
            while i < len(kids) and isinstance(kids[i], Node) and kids[i].tag == "p" \
                    and re.match(r"^[^：:]{2,15}[：:]\s*\S", norm(kids[i].text())) \
                    and len(norm(kids[i].text())) < 220 and not has_link(kids[i]):
                run.append(kids[i])
                i += 1
            if len(run) >= 3:
                rows = []
                for p in run:
                    label, _, val = norm(p.text()).partition("：")
                    if not val:
                        label, _, val = norm(p.text()).partition(":")
                    rows.append((label.strip(), val.strip()))
                out.append(condition_table(rows))
                bump("kv_run_to_table")
            else:
                out.extend(run)
            if i < len(kids):
                out.append(kids[i])
                i += 1
        node.children = out
    kv_runs(root)
    # 文書全体の重複・包含段落除去（構造化表示＋平文潰しの二重表示対策）
    def dedupe_doc(node, seen, others_text):
        kids = []
        for c in node.children:
            if isinstance(c, Node) and c.tag == "p":
                t = norm(c.text())
                if len(t) >= 40 and t in seen:
                    bump("doc_dup_p_removed")
                    continue
                if len(t) > 300 and t in others_text.replace(t, "", 1):
                    bump("doc_contained_p_removed")
                    continue
                if len(t) >= 40:
                    seen.add(t)
            if isinstance(c, Node):
                dedupe_doc(c, seen, others_text)
            kids.append(c)
        node.children = kids
    all_p = [norm(p.text()) for p in root.find_all("p")]
    dedupe_doc(root, set(), "\n".join(all_p))
    dedupe_coverage()
    if summary and len(summary) >= 30:
        for card in root.find_all("div"):
            if "card" not in dict(card.attrs).get("class", ""):
                continue
            for c in list(card.children):
                if isinstance(c, Node) and c.tag == "p":
                    t = norm(c.text())
                    if t == summary or (t.startswith(summary) and len(t) - len(summary) < 200):
                        rest = t[len(summary):].strip()
                        if rest:
                            c.children = [rest]
                        else:
                            card.children.remove(c)
                        bump("summary_dup_removed")
                    break
            break
    # 空カード・空セクション見出し除去
    def prune(node):
        changed = True
        while changed:
            changed = False
            kids = node.children
            for i, c in enumerate(kids):
                if not isinstance(c, Node):
                    continue
                prune(c)
                if c.tag == "div" and "card" in dict(c.attrs).get("class", "") \
                        and not norm(c.text()):
                    kids.pop(i)
                    changed = True
                    bump("empty_card_removed")
                    break
                if c.tag == "h2":
                    nxt = kids[i + 1] if i + 1 < len(kids) else None
                    if nxt is None or (isinstance(nxt, Node) and nxt.tag == "h2"):
                        kids.pop(i)
                        changed = True
                        bump("empty_section_removed")
                        break
    prune(root)
    # CSS追加
    for style in root.find_all("style"):
        if "polish_views" not in style.text():
            style.children.append(POLISH_CSS)
        if "polish_views v2" not in style.text():
            style.children.append(POLISH_CSS_V2)
    body = "".join(c.render() if isinstance(c, Node) else html.escape(c)
                   for c in root.children)
    return "<!DOCTYPE html>\n" + body


def collect_files():
    files = []
    for root, _dirs, names in os.walk(VIEWS):
        for f in sorted(names):
            if f.endswith(".html") and f != "index.html":
                files.append(os.path.join(root, f))
    for f in sorted(os.listdir(BASE)):
        if f.endswith("-skill-view.html"):
            files.append(os.path.join(BASE, f))
    return files


def main():
    # 分割で生まれたブロックへの再適用まで含め、収束するまで繰り返す
    # （再生成1回で現在の校正済み状態と一致させるため）
    changed = 0
    for _pass in range(3):
        pass_changed = 0
        for path in collect_files():
            text = open(path, encoding="utf-8").read()
            new = polish_document(text)
            if new != text:
                pass_changed += 1
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(new)
        changed += pass_changed
        if not pass_changed:
            break
    print(f"polished files changed: {changed}")
    for k in sorted(STATS):
        print(f"  {k}: {STATS[k]}")


if __name__ == "__main__":
    main()
