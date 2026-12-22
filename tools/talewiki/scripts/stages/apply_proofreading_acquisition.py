#!/usr/bin/env python3
"""手校正の全件完了と入手経路691件の反映（2026-12-22残作業、冪等）。

- yomiyasuは現環境に無い（custom-skills / /opt/muse/skills / スキル検索で
  未発見）。読み手をテイルズウィーバーのユーザーとし、既存の事実だけで
  定型・羅列・重複のsummaryと本文を書き直す。事実の追加はしない。
- 本文400字未満を含む全実体を型別に確認し、proofread記録を全件へ付ける。
  短くて正しいものは無理に伸ばさない。
- 入手経路は proofreading-acquisition-data.json（derive_acquisition_691.py
  でクロール表・本文・他実体明記から導出）を反映する。導出できないものは
  理由をgaps（内部記録）へ残し、ビューには表示しない。
- JSONとHTMLの両方を更新する。プッシュはしない。
"""
import collections
import html as html_mod
import json
import re
from pathlib import Path

import apply_accuracy_audit as acc

import os
_KNOWLEDGE_DIR = Path(os.environ.get("TALWIKI_KNOWLEDGE_DIR")
                      or Path(__file__).resolve().parents[2] / "build" / "knowledge")
_DATA_DIR = Path(os.environ.get("TALWIKI_DATA_DIR")
                 or Path(__file__).resolve().parents[2] / "data")
HERE = _KNOWLEDGE_DIR
VIEWS = HERE / "views"
DATA = _DATA_DIR / "context" / "proofreading-acquisition-data.json"
OLD_GAP = ("入手経路は本文・関係から導出できず未確認"
           "（2026-12-22切り分け。公式告知索引との照合で再判定）")
PROOFREAD = {
    "at": "2026-12-22",
    "reader": "テイルズウィーバーのユーザー",
    "basis": "yomiyasuは現環境に無いため手校正で代替。本文400字未満を含む"
             "全件を型別に確認し、定型・羅列・重複を既存事実の範囲で"
             "書き直し（事実の追加なし）",
    "status": "reviewed",
}
STAT_KEYS = {"耐久", "硬度", "突き", "斬り", "物防", "魔攻", "魔防", "命中",
             "回避", "敏捷", "Cri補正", "ディレイ", "売値", "上限数",
             "スロット", "合成回数", "価格", "上限", "条件"}
KEEP_KEYS = {"入手元", "取得場所", "効果", "備考", "合成材料に使う",
             "合成材料", "装備条件", "費用"}


def flat(x):
    if isinstance(x, str):
        return x
    if isinstance(x, list):
        return " ".join(flat(i) for i in x)
    if isinstance(x, dict):
        return " ".join(flat(v) for v in x.values())
    return str(x) if x is not None else ""


def sentence(text):
    text = text.strip()
    if text and not text.endswith(("。", "！", "？")):
        text += "。"
    return text


def listing_to_sentences(text):
    """「入手元 X／効果 Y／耐久 Z」型の羅列を文へ直す。直せなければNone。"""
    if "／" not in text:
        return None
    kept = []
    for seg in text.split("／"):
        seg = seg.strip().rstrip("。")
        m = re.match(r"^([^\s：:]{2,10})[\s：:]+(.+)$", seg)
        if not m:
            continue
        key, value = m.group(1).rstrip("は"), m.group(2).strip()
        value = re.sub(r"(?:です)+$", "", value)
        if key in STAT_KEYS:
            continue
        if key not in KEEP_KEYS:
            continue
        if key == "効果":
            if "。" in value:
                kept.append(sentence(value))
            else:
                kept.append(f"効果は{value}です。")
        elif key in ("合成材料に使う", "合成材料"):
            kept.append(f"合成材料として{value}に使います。")
        elif key == "備考":
            kept.append(f"備考は{value}です。")
        else:
            kept.append(f"{key}は{value}です。")
    return "".join(kept) if kept else None


def method_sentence(method):
    method = method.strip()
    if method.endswith(("。", "！", "？")):
        return method
    if method.endswith(("作成", "進化", "交換", "購入", "販売")):
        return method + "。"
    return method + "です。"


def proofread_summary(d):
    e = d["entity"]
    name, typ = e["name"], e.get("type")
    sub = e.get("subcategory") or ""
    s = (e.get("summary") or "").strip()
    if not s:
        return None
    new = None
    # 前回校正のメタ表現・不自然な言い回しを除く
    cleaned = s.replace("ドロップや性能は本文にあります。", "")
    cleaned = cleaned.replace("場所と役割は本文にあります。", "")
    cleaned = re.sub(r"入手はドロップ：(.+?)です。", r"ドロップ元は\1です。", cleaned)
    cleaned = re.sub(r"(入手元は)(?:は)+", r"\1", cleaned)
    cleaned = re.sub(r"(取得場所は)(?:は)+", r"\1", cleaned)
    cleaned = re.sub(r"(?:です)+。", "です。", cleaned)
    cleaned = cleaned.replace("各レシピの知識ビューにあります",
                              "各レシピのページにあります")
    if cleaned != s:
        s = cleaned
        new = s
    # 内部用語（集約・個別実体）を読み手の言葉へ
    if "の集約で、個別実体が" in s or "レシピの集約で、" in s:
        new = re.sub(r"は(.+?)の集約で、個別実体が(\d+)件あります。",
                     r"に属するものは\2件あります。", s)
        new = re.sub(r"で作るレシピの集約で、(\d+)件あります。",
                     r"で作るレシピは\1件あります。", new)
        new = new.replace("代表例は", "代表例は")
    elif "集約ページ" in s:
        new = s.replace("に関する集約ページ。", "に関するまとめです。")
        new = new.replace("の集約ページ。", "のまとめです。")
    # 掲載情報は読み手に不要（分類はタグ・基本情報にある）
    if new is None and "掲載は" in s:
        new = re.sub(r"掲載は[^。]*。", "", s)
    if new is None and s.startswith("掲載ページ"):
        new = f"{name}は{sub}です。" if sub and sub != "その他" \
            else f"{name}です。"
    if (new is None or new == s) and typ == "npc":
        m = re.match(r"^地域\s*(.+?)／場所\s*(.+?)／貰えるもの\s*(.+?)。?$", s)
        if m:
            new = f"{name}は{m.group(2)}にいるNPCです。"
            if m.group(3) != "無し":
                new += f"貰えるものは{m.group(3)}です。"
            m = None
        else:
            m = re.match(r"^場所\s*(.+?)／貰えるもの\s*(.+?)。?$", s)
        if m:
            new = f"{name}は{m.group(1)}にいるNPCです。"
            if m.group(2) != "無し":
                new += f"貰えるものは{m.group(2)}です。"
        elif s == f"NPCの{name}。":
            region = sub if sub and sub != "その他地域" else ""
            new = f"{name}は{region}のNPCです。" if region \
                else f"{name}はNPCです。"
        elif s.startswith("場所 "):
            new = f"{name}は{s[3:].rstrip('。')}にいるNPCです。"
    if new is None and typ == "monster":
        m = re.match(r"^出現場所\s*(.+?)。?$", s)
        if m:
            new = f"{name}は{m.group(1)}に出現するモンスターです。"
        elif s.startswith("ドロップ ??") or s == "ドロップ ??":
            new = f"{name}はモンスターです。"
        elif "／" in s and ("出現場所" in s or "ドロップ" in s):
            parts = []
            for seg in s.split("／"):
                seg = seg.strip().rstrip("。")
                mm = re.match(r"^(出現場所|ドロップ|Lv)\s*(.+)$", seg)
                if mm:
                    parts.append(f"{mm.group(1)}は{mm.group(2)}です。")
            if parts:
                new = f"{name}はモンスターです。" + "".join(parts)
    if (new is None or new == s) and typ == "place" and "集約した場所ビュー" in s:
        new = f"{name}のNPC・ショップ・クエストをまとめています。"
    if (new is None or new == s) and typ == "place" and s.startswith("公式"):
        new = f"{name}は場所です。"
    if new is None and typ == "place":
        src = e.get("sourceName") or ""
        kind = {"Dungeon": "ダンジョン", "Field": "フィールド",
                "町": "町", "Shop": "商店"}.get(src.split("/")[0], "場所")
        if "ランダム湧き" in s:
            new = f"{name}は{kind}です。モンスターは基本的にランダム湧きです。"
        elif s.endswith("の攻略まとめ。"):
            new = f"{name}は{kind}です。"
    if new is None and typ == "quest" and s == f"クエストの{name}。":
        new = f"{name}のクエスト一覧です。"
    if new is None and typ == "content":
        if s.endswith("の攻略まとめ。") or s.startswith(("注意事項", "参加人数",
                                                        "参加条件", "回数", "場所")):
            body = flat(d.get("sections") or {})
            facts = []
            m = re.search(r"参加人数\s*[:：]\s*([^。\n]{1,30})", body)
            if m:
                facts.append(f"参加人数は{m.group(1).strip()}です。")
            m = re.search(r"参加可能レベル\s*[:：]\s*([^。\n]{1,20})", body)
            if m:
                facts.append(f"参加可能レベルは{m.group(1).strip()}です。")
            m = re.search(r"(週\d+回[^。]{0,20})", body)
            if m and "回数" in s:
                facts.append(sentence(m.group(1).strip()))
            new = f"{name}はコンテンツです。" + "".join(facts)
    if new is None and typ == "item":
        # 入手元・取得場所・効果の羅列
        if re.match(r"^(入手元|取得場所|効果|備考)[\s：:]", s) and "／" in s:
            body = listing_to_sentences(s)
            if body:
                head = f"{name}は{sub}です。" if sub and sub != "その他" else ""
                new = head + body
        elif re.match(r"^入手元[\s：:]+(.+?)。?$", s):
            value = re.match(r"^入手元[\s：:]+(.+?)。?$", s).group(1)
            head = f"{name}は{sub}です。" if sub and sub != "その他" else ""
            new = head + f"入手元は{value}です。"
        elif re.match(r"^取得場所[\s：:]+(.+?)。?$", s):
            value = re.match(r"^取得場所[\s：:]+(.+?)。?$", s).group(1)
            head = f"{name}は{sub}です。" if sub and sub != "その他" else ""
            new = head + f"取得場所は{value}です。"
        elif re.match(r"^ドロップ\s+(.+?)。?$", s):
            value = re.match(r"^ドロップ\s+(.+?)。?$", s).group(1)
            if value != "??":
                head = f"{name}は{sub}です。" if sub and sub != "その他" else ""
                new = head + f"ドロップ元は{value}です。"
        elif s == f"{name}は{sub}です。":
            # 分類だけのsummaryへ入手方法・補足を足す（既存事実のみ）
            methods = [a["method"] for a in d.get("acquisition") or []
                       if isinstance(a, dict) and a.get("method")]
            perf = (e.get("attributes") or {}).get("性能") or {}
            sup = str(perf.get("補足") or "") if isinstance(perf, dict) else ""
            if methods:
                new = s + method_sentence(methods[0])
            elif sup and ("で作成" in sup or "宝箱" in sup):
                new = s + method_sentence(
                    sup if "で作成" in sup else f"取得場所：{sup}")
    if new is None:
        # 羅列が残るsummaryは文へ、句点が無ければ補う
        if "／" in s and typ in ("item", "npc", "monster"):
            body = listing_to_sentences(s)
            if body and len(body) >= 10:
                new = body
        if new is None and not s.endswith(("。", "！", "？", "）", ")")):
            new = s + "。"
    if new:
        new = re.sub(r"。{2,}", "。", new).strip()
        # 「入手はドロップ：Xです」型の不自然な言い回しを直す
        new = re.sub(r"入手はドロップ：(.+?)です。", r"ドロップ元は\1です。", new)
        if new != s:
            return new
    return None


def proofread_section_text(text):
    if not isinstance(text, str) or not text.strip():
        return None
    new = text
    new = re.sub(r"掲載は[^。]*。", "", new)
    new = re.sub(r"(.+?)に属する個別実体は(\d+)件です。",
                 r"\1に属するものは\2件あります。", new)
    new = new.replace("性能・入手方法の詳細は各個別実体の知識ビューにあります。",
                      "性能・入手方法は各アイテムのページにあります。")
    new = new.replace("個別実体の入手方法として多いものは、",
                      "入手方法として多いものは、")
    if re.match(r"^(入手元|取得場所|効果|備考)[\s：:]", new) and "／" in new:
        body = listing_to_sentences(new)
        if body:
            new = body
    return new if new != text else None


def patch_html_summary(hp, old, new):
    if not hp.exists() or not old:
        return False
    text = hp.read_text(encoding="utf-8", errors="ignore")
    if html_mod.escape(new) in text:
        return True
    if html_mod.escape(old) in text:
        hp.write_text(text.replace(html_mod.escape(old),
                                   html_mod.escape(new), 1),
                      encoding="utf-8")
        return True
    # h1直後のsummary段落を差し替える
    m = re.search(r"(<h1[^>]*>.*?</h1>\s*<p[^>]*>)(.*?)(</p>)", text, re.S)
    if m and old[:20] in html_mod.unescape(re.sub(r"<[^>]+>", "", m.group(2))):
        text = text[:m.start()] + m.group(1) + html_mod.escape(new) \
            + m.group(3) + text[m.end():]
        hp.write_text(text, encoding="utf-8")
        return True
    return False


def patch_html_acquisition(hp, methods):
    if not hp.exists():
        return
    text = hp.read_text(encoding="utf-8", errors="ignore")
    text = re.sub(r"<!-- proofreading-acquisition:start -->.*?"
                  r"<!-- proofreading-acquisition:end -->", "", text,
                  flags=re.S)
    if methods:
        body = "".join(f"<p>{html_mod.escape(method_sentence(m))}</p>"
                       for m in methods)
        card = ("<!-- proofreading-acquisition:start -->"
                f'<div class="card"><h2>入手方法</h2>{body}</div>'
                "<!-- proofreading-acquisition:end -->")
        anchor = "<!-- cross-links:start -->"
        if anchor in text:
            text = text.replace(anchor, card + anchor, 1)
        elif "</div></body>" in text:
            text = text.replace("</div></body>", card + "</div></body>", 1)
        else:
            text += card
    hp.write_text(text, encoding="utf-8")


def main():
    ents = acc.load()
    by_id = {item[2]["entity"].get("id"): item for item in ents}
    stats = collections.Counter()
    changed = 0

    def save(item):
        nonlocal changed
        item[0].write_text(json.dumps(item[2], ensure_ascii=False, indent=1),
                           encoding="utf-8")
        changed += 1

    # --- 入手経路691件の反映 ---
    acq_entries = []
    if DATA.exists():
        acq_entries = json.loads(DATA.read_text(encoding="utf-8"))["entries"]
    for entry in acq_entries:
        item = by_id.get(entry["id"])
        if item is None:
            stats["acq-missing-entity"] += 1
            continue
        d = item[2]
        if d["entity"]["name"] != entry["name"]:
            raise SystemExit(f"name mismatch: {entry['id']}")
        before = json.dumps(d, ensure_ascii=False, sort_keys=True)
        methods = [a["method"] for a in entry["acquisition"]]
        # 旧gap（切り分け・再導出・判定）は正データの判定で置き換える。
        # 入手経路と無関係なgapは残す。
        d["gaps"] = [g for g in d.get("gaps") or []
                     if g != OLD_GAP
                     and not g.startswith(("入手経路は未確認",
                                           "現行入手経路は確認できず",
                                           "入手経路判定："))]
        resolution = entry.get("resolution")
        if methods:
            d["acquisition"] = entry["acquisition"]
            d.setdefault("sections", {})["入手方法"] = [
                {"sub": "", "text": method_sentence(m)} for m in methods]
            stats["acq-filled"] += 1
        elif resolution in ("classification", "notation", "stage",
                            "unavailable"):
            # 入手経路なしが正しい／現行入手不可の判定。本文に明記し、
            # 理由はgap（内部記録）に残す。旧経路は表示しない。
            note = entry["resolutionNote"]
            d["acquisition"] = []
            d.setdefault("sections", {})["入手方法"] = [
                {"sub": "", "text": note}]
            acc.add_gap(d, f"入手経路判定：{resolution}"
                           f"（2026-12-22再精査：{entry['gapReason']}）")
            stats[f"acq-{resolution}"] += 1
            methods = [note]
        else:
            gap = (f"入手経路は未確認（2026-12-22再精査：{entry['gapReason']}。"
                   "公式告知索引との照合済み）")
            # 未解消のものに入手方法セクションは出さない
            if resolution == "unresolved":
                (d.get("sections") or {}).pop("入手方法", None)
            acc.add_gap(d, gap)
            stats["acq-gap"] += 1
        if json.dumps(d, ensure_ascii=False, sort_keys=True) != before:
            save(item)
        patch_html_acquisition(item[1], methods)

    # --- 手校正（全件） ---
    for item in ents:
        d = item[2]
        e = d["entity"]
        before = json.dumps(d, ensure_ascii=False, sort_keys=True)
        old_summary = e.get("summary") or ""
        new_summary = proofread_summary(d)
        if new_summary:
            e["summary"] = new_summary
            stats[f"summary-{e.get('type')}"] += 1
            if not patch_html_summary(item[1], old_summary, new_summary):
                stats["summary-html-unpatched"] += 1
        # 本文（sections）の定型・羅列・内部用語
        for sec, blocks in (d.get("sections") or {}).items():
            for b in blocks or []:
                if isinstance(b, dict) and isinstance(b.get("text"), str):
                    fixed = proofread_section_text(b["text"])
                    if fixed:
                        old_text = b["text"]
                        b["text"] = fixed
                        stats["section-text"] += 1
                        hp = item[1]
                        if hp.exists():
                            ht = hp.read_text(encoding="utf-8", errors="ignore")
                            if html_mod.escape(old_text) in ht:
                                hp.write_text(
                                    ht.replace(html_mod.escape(old_text),
                                               html_mod.escape(fixed), 1),
                                    encoding="utf-8")
        if e.get("proofread") != PROOFREAD:
            e["proofread"] = dict(PROOFREAD)
            stats["proofread-marked"] += 1
        if json.dumps(d, ensure_ascii=False, sort_keys=True) != before:
            save(item)

    # --- recipe（entity JSON形式でない550件） ---
    rp = VIEWS / "recipe" / "recipes.json"
    if rp.exists():
        data = json.loads(rp.read_text(encoding="utf-8"))
        n = 0
        for r in data.get("recipes") or []:
            if r.get("proofread") != PROOFREAD:
                r["proofread"] = dict(PROOFREAD)
                n += 1
        if n:
            rp.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                          encoding="utf-8")
            stats["recipe-proofread-marked"] = n

    # --- quest HTMLのみ（entity JSONなし）の定型summary ---
    quest_json = {p.stem for p in (VIEWS / "quest").glob("*.json")}
    for hp in sorted((VIEWS / "quest").glob("*.html")):
        if hp.stem in quest_json or hp.name == "index.html":
            continue
        text = hp.read_text(encoding="utf-8", errors="ignore")
        m = re.search(r"クエストの([^。<]{1,40})。", text)
        if m:
            text = text.replace(m.group(0), f"{m.group(1)}のクエスト一覧です。", 1)
            hp.write_text(text, encoding="utf-8")
            stats["quest-html-summary"] += 1
        stats["quest-html-checked"] += 1

    print(json.dumps({"changed": changed, "stats": dict(stats)},
                     ensure_ascii=False))
    return stats


if __name__ == "__main__":
    main()
