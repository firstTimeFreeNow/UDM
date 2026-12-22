#!/usr/bin/env python3
"""知識ビューをRAG用データ（索引＋本文バンドル）へパックする。

入力:  ~/workspace/talewiki/knowledge/views/{type}/*.html
       ~/workspace/talewiki/knowledge/*-skill-view.html（ライセンススキル6種）
出力:  ~/workspace/talewiki/generated/packed/knowledge-index.txt
       ~/workspace/talewiki/generated/packed/knowledge/bundle-NNN.txt
形式は本番記事データと同じ gzip+base64 テキスト。
索引メタは TaleWikiPageMeta 互換＋ source:"knowledge" / kind（知識種別）。
本文は body 内側HTML（style/script除去）。ビュー間リンクは
/talewiki/view/?p=<kv-id> 形式へ書き換え、rag.ts の関係グラフ探索で辿れるようにする。
"""
import base64
import gzip
import hashlib
import html as html_lib
import json
import os
import re

_KNOWLEDGE_DIR = (os.environ.get("TALWIKI_KNOWLEDGE_DIR")
                  or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "..", "..", "build", "knowledge"))
_ROOT_DIR = (os.environ.get("TALWIKI_ROOT_DIR")
             or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "build"))
ROOT = _KNOWLEDGE_DIR
DST = os.path.join(_ROOT_DIR, "generated", "packed")
BUNDLE_LIMIT = 4_100_000

TYPE_KIND = {
    "character": "キャラクター",
    "content": "コンテンツ",
    "system": "システム",
    "item": "アイテム",
    "recipe": "レシピ",
    "quest": "クエスト",
    "monster": "モンスター",
    "npc": "NPC",
    "place": "場所",
    "skill": "スキル",
}
SKILL_FILES = {
    "chogo-skill-view.html": "調合スキル",
    "tsuri-skill-view.html": "釣りスキル",
    "gyokaku-skill-view.html": "漁獲スキル",
    "ryori-skill-view.html": "料理スキル",
    "saishu-skill-view.html": "採集スキル",
    "af-seizo-skill-view.html": "AF製造スキル",
}


def encode(obj):
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()
    return base64.b64encode(gzip.compress(raw, 9, mtime=0)).decode("ascii")


def strip_tags(fragment):
    text = re.sub(r"<[^>]+>", " ", fragment)
    return re.sub(r"\s+", " ", html_lib.unescape(text)).strip()


def view_id(relpath):
    return "kv" + hashlib.sha1(relpath.encode()).hexdigest()[:16]


def collect():
    """(type, relpath, abspath) の一覧。relpath は views/ からの相対（skillは ../）。"""
    out = []
    for vtype in TYPE_KIND:
        d = os.path.join(ROOT, "views", vtype)
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if fn.endswith(".html") and fn != "index.html":
                out.append((vtype, f"{vtype}/{fn}", os.path.join(d, fn)))
    # ライセンススキル6種は knowledge 直下（既存配置）
    for fn in SKILL_FILES:
        out.append(("skill", f"../{fn}", os.path.join(ROOT, fn)))
    return out


def entity_meta(vtype, abspath):
    """同名JSONの entity から summary/freshness/reach/sourceUrl を拾う。"""
    json_path = re.sub(r"(-view)?\.html$", ".json", abspath)
    if not os.path.exists(json_path):
        return {}
    try:
        data = json.load(open(json_path, encoding="utf-8"))
    except Exception:
        return {}
    entity = data.get("entity") or {}
    meta = {}
    if entity.get("aliases"):
        meta["aliases"] = entity["aliases"]
    for key in ("summary", "freshness", "reach"):
        if entity.get(key):
            meta[key] = entity[key]
    for src in entity.get("sources") or []:
        if src.get("url"):
            meta["sourceUrl"] = src["url"]
            break
    return meta


def badge_meta(body):
    """バッジ表記から鮮度・実用度を正規化する。"""
    meta = {}
    for badge in re.findall(r'class="badge[^"]*">([^<]+)<', body):
        badge = badge.strip()
        m = re.match(r"鮮度：(現行|準現行|時期不明|旧情報)", badge)
        if m:
            meta["freshness"] = m.group(1)
        m = re.match(r"実用度：(主流層|最上位層|汎用)", badge)
        if m:
            meta["reach"] = m.group(1)
    return meta


def main():
    views = collect()
    id_by_rel = {rel: view_id(rel) for _, rel, _ in views}
    pages = []
    bodies = {}
    unresolved = 0
    for vtype, rel, abspath in views:
        raw = open(abspath, encoding="utf-8").read()
        title_m = re.search(r"<title>(.*?)</title>", raw, re.S)
        title = strip_tags(title_m.group(1)) if title_m else os.path.basename(rel)
        body_m = re.search(r"<body[^>]*>(.*)</body>", raw, re.S)
        body = body_m.group(1) if body_m else raw
        body = re.sub(r"<(style|script)\b.*?</\1>", "", body, flags=re.S | re.I)

        # ビュー間リンクを ?p=<kv-id> へ書き換える
        base_dir = os.path.dirname(rel)

        def rewrite(m):
            nonlocal unresolved
            href = m.group(1)
            if href.startswith(("http://", "https://", "#", "mailto:")):
                return m.group(0)
            from urllib.parse import unquote
            target = os.path.normpath(
                os.path.join(base_dir, unquote(href.split("#")[0]))
            )
            target = target.replace(os.sep, "/")
            if target in id_by_rel:
                return f'href="/talewiki/view/?p={id_by_rel[target]}"'
            unresolved += 1
            return m.group(0)

        body = re.sub(r'href="([^"]+)"', rewrite, body)

        headings = [strip_tags(h) for h in re.findall(r"<h[23][^>]*>(.*?)</h[23]>", body, re.S)]
        headings = [h for h in headings if h][:30]
        text = strip_tags(re.sub(r"<(style|script)\b.*?</\1>", "", body, flags=re.S | re.I))
        meta = entity_meta(vtype, abspath)
        badges = badge_meta(body)
        freshness = meta.get("freshness") or badges.get("freshness") or "時期不明"
        if freshness not in ("現行", "準現行", "時期不明", "旧情報"):
            freshness = "時期不明"
        reach = meta.get("reach") or badges.get("reach") or "汎用"
        if reach not in ("主流層", "最上位層", "汎用"):
            reach = "汎用"
        description = (meta.get("summary") or text[:160]).strip()
        vid = id_by_rel[rel]
        pages.append({
            "id": vid,
            "name": f"知識ビュー/{TYPE_KIND[vtype]}/{title}",
            "title": title,
            "description": description[:200],
            "category": "知識ビュー",
            "subcategory": TYPE_KIND[vtype],
            "region": None,
            "lvBand": None,
            "freshness": freshness,
            "reach": reach,
            "headings": headings,
            "excerpt": text[:400],
            "source": "knowledge",
            "kind": TYPE_KIND[vtype],
            **({"sourceUrl": meta["sourceUrl"]} if meta.get("sourceUrl") else {}),
            **({"aliases": meta["aliases"]} if meta.get("aliases") else {}),
        })
        # 関係は本文リンクから rag.ts が辿る。related は空でよい
        bodies[vid] = {
            "bodyHtml": body,
            "sourceUrl": meta.get("sourceUrl") or "",
            "related": [],
            "sectionNote": None,
            "mergeNote": None,
        }

    # バンドル分割（本番と同じ上限）
    os.makedirs(os.path.join(DST, "knowledge"), exist_ok=True)
    for fn in os.listdir(os.path.join(DST, "knowledge")):
        os.remove(os.path.join(DST, "knowledge", fn))
    bundles = []
    cur, cur_pages, cur_raw = {}, [], 0
    for page in pages:
        entry = bodies[page["id"]]
        raw_len = len(json.dumps(entry, ensure_ascii=False).encode()) + 40
        if cur and cur_raw + raw_len > 8_000_000:
            bundles.append((cur, cur_pages))
            cur, cur_pages, cur_raw = {}, [], 0
        cur[page["id"]] = entry
        cur_pages.append(page)
        cur_raw += raw_len
    if cur:
        bundles.append((cur, cur_pages))

    final, carry = [], []
    for cur, cur_pages in bundles:
        for cid, centry, cpage in carry:
            cur = {cid: centry, **cur}
            cur_pages = [cpage] + cur_pages
        carry = []
        txt = encode({"pages": cur})
        while len(txt) > BUNDLE_LIMIT and len(cur) > 1:
            move = max(1, len(cur) // 10)
            moved = []
            for _ in range(move):
                cid, centry = cur.popitem()
                moved.append((cid, centry, cur_pages.pop()))
            moved.reverse()
            carry = moved + carry
            txt = encode({"pages": cur})
        final.append((cur, cur_pages, txt))
    while carry:
        cur, cur_pages = {}, []
        for cid, centry, cpage in carry:
            cur[cid] = centry
            cur_pages.append(cpage)
        carry = []
        txt = encode({"pages": cur})
        while len(txt) > BUNDLE_LIMIT and len(cur) > 1:
            move = max(1, len(cur) // 10)
            moved = []
            for _ in range(move):
                cid, centry = cur.popitem()
                moved.append((cid, centry, cur_pages.pop()))
            moved.reverse()
            carry = moved + carry
            txt = encode({"pages": cur})
        final.append((cur, cur_pages, txt))

    for n, (cur, cur_pages, txt) in enumerate(final):
        assert len(txt) <= BUNDLE_LIMIT
        with open(os.path.join(DST, "knowledge", f"bundle-{n:03d}.txt"), "w") as f:
            f.write(txt)
        for page in cur_pages:
            page["bundle"] = n
        print(f"knowledge/bundle-{n:03d}.txt: {len(cur)} views, {len(txt)/1048576:.2f} MiB")

    index = {"snapshot": "2026-11-04", "count": len(pages), "pages": pages}
    txt = encode(index)
    with open(os.path.join(DST, "knowledge-index.txt"), "w") as f:
        f.write(txt)
    from collections import Counter
    print(f"knowledge-index.txt: {len(pages)} views, {len(txt)/1048576:.2f} MiB")
    print("by kind:", dict(Counter(p["kind"] for p in pages)))
    print("freshness:", dict(Counter(p["freshness"] for p in pages)))
    print("reach:", dict(Counter(p["reach"] for p in pages)))
    print(f"unresolved internal links kept as-is: {unresolved}")


if __name__ == "__main__":
    main()
