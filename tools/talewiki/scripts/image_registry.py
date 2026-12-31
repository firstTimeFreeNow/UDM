#!/usr/bin/env python3
"""Build the item/skill/monster image registry from the Tale Wiki crawl.

The crawl contains only PukiWiki attachment references, not image files.
This script extracts those references, maps them to the equipment master,
skill stats, and monster AGI masters, and writes the registry canonical
data. Image bodies are fetched separately with --fetch (rate limited,
resumable, written outside the repository); they are distributed through
the same versioned asset route as packed data, not committed to Git.
Avatar / hair / extended costume / extended weapon images are out of
scope until their masters exist (2026-12-31 decision).
"""
import argparse, hashlib, html, json, re, sys, time, unicodedata
from pathlib import Path
from urllib.parse import unquote_to_bytes
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "tools/talewiki/data"
REGISTRY = DATA / "images/registry.json"
IMG_RE = re.compile(r'<img[^>]*src="[^"]*plugin=ref&amp;page=([^"&]+)&amp;src=([^"&]+)"[^>]*>', re.I)
ATTR_RE = re.compile(r'(\w+)="([^"]*)"')
ROW_RE = re.compile(r'<tr[^>]*>(.*?)</tr>', re.S | re.I)
CELL_RE = re.compile(r'<t[dh][^>]*>(.*?)</t[dh]>', re.S | re.I)
TAG_RE = re.compile(r'<[^>]+>')
EXCLUDE_PAGE = ("ビューティーショップ", "アバター", "ヘア", "衣装", "拡張武器")

def decode(value):
    return unquote_to_bytes(value).decode("euc_jp", "replace")

def normalize(name):
    s = unicodedata.normalize("NFKC", name or "")
    s = s.replace("†", "").replace("・", "").replace(" ", "").replace("　", "")
    s = re.sub(r"[（(].*?[)）]", "", s)
    return s.strip().lower()

def series_base(name):
    s = normalize(name)
    for token in ("セイクリッド", "改"):
        s = s.replace(token, "")
    return s

def image_path(page, src):
    digest = hashlib.sha256(f"{page}\0{src}".encode()).hexdigest()[:16]
    ext = Path(src).suffix.lower() or ".png"
    kind = page.split("/")[0].lower() if "/" in page else "misc"
    kind = re.sub(r"[^a-z0-9_-]", "", kind) or "misc"
    return f"images/{kind}/{digest}{ext}"

def extract_refs(crawl):
    refs, rows = {}, []
    for path in sorted(Path(crawl).glob("*.utf8.html")):
        text = path.read_text(encoding="utf-8", errors="replace")
        for m in IMG_RE.finditer(text):
            page, src = decode(m.group(1)), decode(m.group(2))
            if any(x in page for x in EXCLUDE_PAGE):
                continue
            attrs = dict(ATTR_RE.findall(m.group(0)))
            key = (page, src)
            entry = refs.setdefault(key, {
                "page": page, "src": src,
                "page_encoded": m.group(1), "src_encoded": m.group(2),
                "path": image_path(page, src),
                "width": int(attrs["width"]) if attrs.get("width", "").isdigit() else None,
                "height": int(attrs["height"]) if attrs.get("height", "").isdigit() else None,
            })
            # Prefer the smallest declared display size (icon over large art).
            w = entry["width"]
            nw = int(attrs["width"]) if attrs.get("width", "").isdigit() else None
            if nw and (w is None or nw < w):
                entry["width"] = nw
                entry["height"] = int(attrs["height"]) if attrs.get("height", "").isdigit() else None
        for row in ROW_RE.finditer(text):
            imgs = [(decode(a), decode(b)) for a, b in IMG_RE.findall(row.group(1))]
            imgs = [(p, s) for p, s in imgs if not any(x in p for x in EXCLUDE_PAGE)]
            if not imgs:
                continue
            cells = [html.unescape(TAG_RE.sub("", c)).strip() for c in CELL_RE.findall(row.group(1))]
            cells = [re.sub(r"\s+", " ", c) for c in cells if c]
            if cells:
                rows.append({"cells": cells, "images": imgs})
    return refs, rows

def pick(candidates):
    # Icon-sized first, then smallest width, then stable order.
    def score(ref):
        w = ref["width"] or 9999
        return (0 if w <= 32 else 1, w, ref["page"], ref["src"])
    return sorted(candidates, key=score)[0] if candidates else None

def map_targets(targets, refs, rows):
    by_stem, by_norm_stem = {}, {}
    for ref in refs.values():
        stem = Path(ref["src"]).stem
        by_stem.setdefault(stem, []).append(ref)
        by_norm_stem.setdefault(normalize(stem), []).append(ref)
        by_norm_stem.setdefault(series_base(stem), []).append(ref)
    row_by_cell = {}
    for row in rows:
        row_refs = [refs[k] for k in row["images"] if k in refs]
        for cell in row["cells"]:
            row_by_cell.setdefault(cell, []).extend(row_refs)
            row_by_cell.setdefault(normalize(cell), []).extend(row_refs)
    mapped, unmapped = [], []
    for target in targets:
        name = target["name"]
        method, ref = None, None
        if name in by_stem:
            method, ref = "filename", pick(by_stem[name])
        if ref is None and name in row_by_cell:
            method, ref = "table_row", pick(row_by_cell[name])
        if ref is None and normalize(name) in by_norm_stem:
            method, ref = "filename_normalized", pick(by_norm_stem[normalize(name)])
        if ref is None and normalize(name) in row_by_cell:
            method, ref = "table_row_normalized", pick(row_by_cell[normalize(name)])
        if ref is None and series_base(name) != normalize(name):
            base = series_base(name)
            cands = by_norm_stem.get(base) or row_by_cell.get(base)
            if cands:
                method, ref = "series_shared", pick(cands)
        if ref is None:
            unmapped.append({**target, "reason": "no filename or table-row match"})
        else:
            mapped.append({**target, "method": method, "image": ref["path"],
                           "source_page": ref["page"], "source_file": ref["src"]})
    return mapped, unmapped

def load_targets():
    eq = json.loads((DATA / "calc/parameters/equipment-master.json").read_text())["equipment"]
    sk = json.loads((DATA / "calc/parameters/skill-stats.json").read_text())["skills"]
    mo = json.loads((DATA / "calc/parameters/monster-agi.json").read_text())["monsters"]
    return {
        "equipment": [{"key": e["id"], "name": e["name"], "slot": e.get("slot")} for e in eq],
        "skill": [{"key": f"{s['character']}:{s['name']}", "name": s["name"], "character": s["character"]} for s in sk],
        "monster": [{"key": m["name"] + (f":{m['context']}" if m.get("context") else ""),
                     "name": m["name"], "context": m.get("context")} for m in mo],
    }

def build(crawl):
    refs, rows = extract_refs(crawl)
    result = {"source": "Tale Wiki crawl 2026-11-04 attachment references",
              "scope": "equipment master, skill stats, monster AGI; avatar/hair/extended costume/extended weapon deferred",
              "distribution": "image bodies fetched separately and distributed as versioned assets under talewiki-data; not in Git",
              "references": sorted(refs.values(), key=lambda r: (r["page"], r["src"])),
              "mapped": {}, "unmapped": {}, "coverage": {}}
    for kind, targets in load_targets().items():
        mapped, unmapped = map_targets(targets, refs, rows)
        result["mapped"][kind] = mapped
        result["unmapped"][kind] = unmapped
        methods = {}
        for m in mapped:
            methods[m["method"]] = methods.get(m["method"], 0) + 1
        result["coverage"][kind] = {"total": len(targets), "mapped": len(mapped),
                                    "unmapped": len(unmapped), "methods": methods}
    return result

def fetch(registry, out_dir, limit, interval):
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    manifest_path = out / "fetch-manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    done = 0
    for ref in registry["references"]:
        if done >= limit:
            break
        dest = out / ref["path"]
        if dest.exists() and ref["path"] in manifest:
            continue
        url = f"https://talewiki.com/?plugin=ref&page={ref['page_encoded']}&src={ref['src_encoded']}"
        req = Request(url, headers={"User-Agent": "UDM-talewiki-image-fetch/1.0"})
        with urlopen(req, timeout=30) as resp:
            body = resp.read()
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(body)
        manifest[ref["path"]] = {"bytes": len(body),
                                 "sha256": hashlib.sha256(body).hexdigest(),
                                 "source_page": ref["page"], "source_file": ref["src"]}
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1))
        done += 1
        print(f"fetched {ref['path']} {len(body)} bytes")
        time.sleep(interval)
    print(f"fetched {done} images into {out}")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--crawl", default=str(Path.home() / "workspace/talewiki/crawl/archive/originals"))
    ap.add_argument("--out", default=str(REGISTRY))
    ap.add_argument("--fetch", action="store_true")
    ap.add_argument("--fetch-dir", default="/tmp/talewiki-images")
    ap.add_argument("--limit", type=int, default=5)
    ap.add_argument("--interval", type=float, default=1.0)
    args = ap.parse_args()
    registry = build(args.crawl)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(registry, ensure_ascii=False, indent=1) + "\n")
    print(json.dumps(registry["coverage"], ensure_ascii=False))
    print(f"references {len(registry['references'])} -> {args.out}")
    if args.fetch:
        fetch(registry, args.fetch_dir, args.limit, args.interval)

if __name__ == "__main__":
    main()
