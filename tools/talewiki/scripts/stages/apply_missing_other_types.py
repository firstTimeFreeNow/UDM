#!/usr/bin/env python3
"""item以外の種別の欠損実体を網羅的に生成する（冪等・追加型）。

2026-12-22 PixelWatch指示：スキーマの欠損をすべて埋める。
スコープを縮小しない。記事索引の全カテゴリを対象とし、
既存実体が無い個別ページを種別ごとに実体化する。
鮮度が旧情報のものはビューを作らず資料棚へ理由付きで落とす。
一覧ページは単体実体にせず、集約として資料棚へ記録する。
本文はクロールシャードから構造抽出（apply_missing_items.extract_body）。
プッシュ・packed再生成はここではしない。
"""
import collections
import glob
import hashlib
import html
import json
import re
from pathlib import Path

import apply_missing_items as ami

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

TYPE_LABEL = {"monster": "モンスター", "npc": "NPC", "place": "場所",
              "content": "コンテンツ", "system": "システム",
              "skill": "スキル", "quest": "クエスト",
              "character": "キャラクター", "recipe": "レシピ"}

LIST_SUBS = {"Lv別一覧", "50音順一覧", "種族別一覧", "攻撃タイプ別一覧",
             "時間湧きモンスター", "NPC一覧", "イベント一覧", "マップ"}
LIST_NAMES = {"NPC好感度リスト", "NPC好感度リスト/その他", "Event",
              "Skill", "Quest/List"}


def norm(s):
    return ami.norm(s)


def existing_names():
    """種別 -> norm名集合（既存実体＋alias）。本スクリプト生成分は除く。"""
    out = collections.defaultdict(set)
    for typ in TYPE_LABEL:
        for f in glob.glob(str(VIEWS / typ / "*.json")):
            try:
                d = json.loads(Path(f).read_text(encoding="utf-8"))
            except Exception:
                continue
            e = d.get("entity") or {}
            if not e.get("name") or e.get("missingOtherRestored"):
                continue
            out[typ].add(norm(e["name"]))
            for a in e.get("aliases") or []:
                out[typ].add(norm(a))
            if e.get("sourceName"):
                out[typ].add(norm(e["sourceName"].split("/")[-1]))
    # quest / recipe は集約JSON側
    for typ, fn, key in (("quest", "quest/quests.json", "quests"),
                         ("recipe", "recipe/recipes.json", "recipes")):
        d = ami.load_json(VIEWS / fn, {key: []})
        for r in d.get(key) or []:
            out[typ].add(norm(r["name"]))
    # ライセンススキル6件は skill 直下の *-skill-view.html
    for f in glob.glob(str(_DATA_DIR / "entities" / "*-skill.json")):
        try:
            d = json.loads(Path(f).read_text(encoding="utf-8"))
        except Exception:
            continue
        e = d.get("entity") or {}
        if e.get("name"):
            out["skill"].add(norm(e["name"]))
    return out


def type_of(p):
    cat, sub = p.get("category"), p.get("subcategory")
    if cat == "モンスター":
        return "monster"
    if cat == "NPC・好感度":
        return "npc"
    if cat == "場所":
        return "place"
    if cat == "イベント":
        return "content"
    if cat == "システム・仕組み":
        return "content" if sub in ("ミニゲーム", "要塞戦") else "system"
    if cat == "クエスト・ストーリー":
        return "quest"
    if cat == "スキル・育成":
        # キャラ別は character 実体側（極限のみ skill）
        if sub == "キャラ別" and not p["name"].endswith("極限"):
            return "character"
        return "skill"
    return None


def render(typ, p, summary, basic_rows, perf_rows, acqs, extra, source_url):
    name = p["title"]
    fresh = p.get("freshness") or "時期不明"
    if fresh.startswith("資料"):
        fresh_disp = "時期不明"
    else:
        fresh_disp = fresh
    label = TYPE_LABEL[typ]
    sections = collections.OrderedDict()
    basic = [["区分", p.get("subcategory") or label], ["鮮度", fresh_disp]]
    if p.get("region"):
        basic.append(["地域", p["region"]])
    if p.get("lvBand"):
        basic.append(["レベル帯", str(p["lvBand"])])
    basic += [[r[0], r[1]] for r in basic_rows[:12] if len(r) >= 2]
    sections["基本情報"] = [{"table": [["項目", "内容"]] + basic}]
    if perf_rows:
        rows = [["項目", "内容"]] + [[r[0], r[1]] for r in perf_rows[:30]
                                   if len(r) >= 2]
        if len(rows) > 1:
            sections["性能・詳細"] = [{"table": rows}]
    if acqs:
        sections["入手・参加方法"] = [{"text": t} for t in acqs[:6]]
    for head, lines in (extra or [])[:4]:
        if lines:
            # extract_body の extra は行のリスト。文字列として描画すると
            # Python のリスト表記が本文へ出るため、list として保持する。
            if isinstance(lines, str):
                lines = [lines]
            sections[head] = [{"list": [str(x) for x in lines if str(x).strip()]}]
    src = {"name": p["name"], "snapshot": "2026-11-04", "type": "talewiki"}
    if source_url:
        src["url"] = source_url
    badges = [label, p.get("subcategory") or label, f"鮮度：{fresh_disp}"]
    parts = ['<!DOCTYPE html>\n<html lang="ja">\n<head>\n<meta charset="utf-8">\n'
             '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
             f"<title>{ami.esc(name)}</title>\n<style>\n{ami.CSS}\n</style>\n"
             '</head>\n<body>\n<div class="wrap">']
    parts.append("<div>" + "".join(
        f'<span class="badge{" now" if b.startswith(("鮮度：現行", "鮮度：準現行")) else " unknown" if b.startswith("鮮度：") else ""}">{ami.esc(b)}</span>'
        for b in badges) + "</div>")
    parts.append(f"<h1>{ami.esc(name)}</h1>")
    parts.append(f"<p>{ami.esc(summary)}</p>")
    for sec, items in sections.items():
        body = []
        for item in items:
            if "table" in item:
                trs = []
                for ri, row in enumerate(item["table"]):
                    tag = "th" if ri == 0 else "td"
                    trs.append("<tr>" + "".join(
                        f"<{tag}>{ami.esc(x)}</{tag}>" for x in row) + "</tr>")
                body.append("<table>" + "".join(trs) + "</table>")
            elif "list" in item:
                body.append("<ul>" + "".join(
                    f"<li>{ami.esc(x)}</li>" for x in item["list"]) + "</ul>")
            elif item.get("text"):
                body.append(f"<p>{ami.esc(item['text'])}</p>")
        if body:
            parts.append(f"<h2>{ami.esc(sec)}</h2>")
            parts.append('<div class="card">' + "".join(body) + "</div>")
    src_line = (f'<li><a href="{ami.esc(source_url)}">{ami.esc(p["name"])}</a></li>'
                if source_url else f"<li>{ami.esc(p['name'])}</li>")
    parts.append("<h2>出典・鮮度</h2>")
    parts.append('<div class="card"><ul>' + src_line + "</ul>"
                 f'<p class="src">鮮度：{ami.esc(fresh_disp)}</p></div>')
    parts.append("</div>\n</body>\n</html>\n")
    out_html = "\n".join(parts)
    bad = [x for x in ami.FORBIDDEN if x in out_html]
    assert not bad, f"forbidden pattern in {name}: {bad}"
    gaps = []
    if fresh.startswith("資料"):
        gaps.append(f"鮮度判定は{fresh}（表示は時期不明）")
    if not perf_rows and not acqs and not extra:
        gaps.append("本文から性能・入手等の構造抽出ができず（概要のみ）")
    entity = {
        "id": f"{typ}:missing:" + hashlib.sha1(
            (typ + p["name"]).encode()).hexdigest()[:16],
        "type": typ, "name": name, "sourceName": p["name"],
        "aliases": [], "subcategory": p.get("subcategory"),
        "summary": summary, "freshness": fresh_disp,
        "reach": p.get("reach") or "汎用", "sources": [src],
        "missingOtherRestored": True,
        "restoredBasis": "2026-12-22他種別欠損監査（PixelWatch指示: すべて埋める）",
    }
    doc = {"entity": entity, "sections": dict(sections),
           "relations": [], "gaps": gaps}
    return out_html, doc


def main():
    existing = existing_names()
    index_pages = ami.load_json(
        ROOT / "generated/index.json", {"pages": []})["pages"]
    shard_pages = ami.load_shard_pages()
    generated, archive = [], []
    seen = collections.defaultdict(set)
    for p in index_pages:
        typ = type_of(p)
        if typ is None:
            if p.get("category") == "旧情報（資料）":
                archive.append({"name": p["title"], "type": "資料",
                                "freshness": p.get("freshness"),
                                "reason": "旧情報（資料）のため資料棚",
                                "source": p["name"],
                                "snapshot": "2026-11-04"})
            continue
        title = p["title"]
        if norm(title) in existing[typ] or norm(title) in seen[typ]:
            continue
        fresh = p.get("freshness") or "時期不明"
        if p.get("subcategory") in LIST_SUBS or p["name"] in LIST_NAMES:
            archive.append({"name": title, "type": typ,
                            "freshness": fresh,
                            "reason": "一覧ページのため単体実体にせず集約として資料棚",
                            "source": p["name"], "snapshot": "2026-11-04"})
            continue
        if fresh in ("旧情報", "旧情報（資料）"):
            archive.append({"name": title, "type": typ,
                            "freshness": fresh,
                            "reason": "鮮度が旧情報のため資料棚（ビュー生成しない）",
                            "source": p["name"], "snapshot": "2026-11-04"})
            continue
        seen[typ].add(norm(title))
        shard = shard_pages.get(p["id"]) or {}
        summary, basic_rows, perf_rows, acqs, extra = ami.extract_body(
            shard.get("bodyHtml") or "")
        desc = ami.clean_sentence(p.get("description") or "")
        summary = summary or desc or f"{TYPE_LABEL[typ]}の{title}。"
        out_html, doc = render(typ, p, summary, basic_rows, perf_rows,
                               acqs, extra, shard.get("sourceUrl"))
        slug = hashlib.sha1((typ + p["name"]).encode()).hexdigest()[:10]
        fname = f"{typ}-missing-{slug}.html"
        (VIEWS / typ).mkdir(parents=True, exist_ok=True)
        (VIEWS / typ / fname).write_text(out_html, encoding="utf-8")
        (VIEWS / typ / (fname[:-5] + ".json")).write_text(
            json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        generated.append((typ, title, fname, doc["gaps"]))

    # 生成対象から外れた復帰ファイルを掃除する
    gen_files = {(t, f) for t, _, f, _ in generated}
    for typ in TYPE_LABEL:
        for f in glob.glob(str(VIEWS / typ / "*.json")):
            try:
                d = json.loads(Path(f).read_text(encoding="utf-8"))
            except Exception:
                continue
            if (d.get("entity") or {}).get("missingOtherRestored") and \
                    (typ, Path(f).with_suffix(".html").name) not in gen_files:
                Path(f).unlink()
                hp = Path(f).with_suffix(".html")
                if hp.exists():
                    hp.unlink()

    # 資料棚へ追記・更新（生成済み実体名は除く）
    shelf_path = VIEWS / "archive-shelf.json"
    shelf = ami.load_json(shelf_path, {"items": []})
    items = shelf.get("items") or []
    by_key = {(i.get("type"), i.get("name")): i for i in items
              if isinstance(i, dict)}
    gen_keys = {(t, n) for t, n, _, _ in generated}
    for a in archive:
        if (a.get("type"), a["name"]) not in gen_keys:
            by_key[(a.get("type"), a["name"])] = a
    for k in gen_keys:
        by_key.pop(k, None)
    shelf["items"] = list(by_key.values())
    shelf["count"] = len(shelf["items"])
    shelf_path.write_text(json.dumps(shelf, ensure_ascii=False, indent=1),
                          encoding="utf-8")

    registry = {
        "generatedAt": "2026-12-22",
        "note": "他種別欠損実体化の生成結果。apply_missing_other_types.py が正。",
        "count": len(generated),
        "byType": dict(collections.Counter(t for t, _, _, _ in generated)),
        "archived": len(archive),
        "entities": [{"type": t, "name": n, "file": f, "gaps": g}
                     for t, n, f, g in generated],
    }
    (_DATA_DIR / "entities" / "missing-other-types-entities.json").write_text(
        json.dumps(registry, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: registry[k] for k in ("count", "byType", "archived")},
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
