#!/usr/bin/env python3
"""日本版公式告知の全件クローラー (恒久運用形)。

一覧 (newest/notice/event/update) を p=1 から空ページまで辿り、
各告知の詳細本文を取得して official-notice-crawled.json へ保存する。
その後 build_official_notice_index.py が同ファイルを取り込めるよう、
出力形式は official-notice-fetched.json と同じ
[{title, date, category, url, terms, notes}] とする。
terms は実体名辞書 (views/*/*.json) との最長一致で本文から抽出する。

注意: このスクリプトは未実行・未検証。作成した環境では exec 経由の
Webスクレイピングを行わないため、ライブ実行していない。
オフライン自己テスト: python3 crawl_official_notices.py --self-test

実行例 (PixelWatch / Codex のローカル環境):
  python3 crawl_official_notices.py --since 2022-01-01 --sleep 1.0
"""
import argparse
import json
import re
import sys
import time
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

import os
_KNOWLEDGE_DIR = Path(os.environ.get("TALWIKI_KNOWLEDGE_DIR")
                      or Path(__file__).resolve().parents[2] / "build" / "knowledge")
_DATA_DIR = Path(os.environ.get("TALWIKI_DATA_DIR")
                 or Path(__file__).resolve().parents[2] / "data")
HERE = _KNOWLEDGE_DIR
BASE = "https://talesweaver.nexon.co.jp/notice/{cat}.aspx"
CATEGORIES = ["newest", "notice", "event", "update"]  # maintenance は範囲外
UA = "Mozilla/5.0 (compatible; talewiki-knowledge-indexer/1.0)"


class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.links = []  # (href, text)
        self._href = None
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1
        if tag == "a":
            self._href = dict(attrs).get("href")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1
        if tag == "a":
            self._href = None

    def handle_data(self, data):
        if self._skip:
            return
        text = data.strip()
        if text:
            self.parts.append(text)
            if self._href:
                self.links.append((self._href, text))


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read()
    for enc in ("utf-8", "cp932", "euc_jp"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def parse_list_page(html, category):
    """一覧ページから [{title, date, url}] を返す。日付は行内の YYYY-MM-DD。"""
    ex = TextExtractor()
    ex.feed(html)
    items = []
    # リンクテキストがタイトル、直後の日付文字列と対応付ける
    text = "\n".join(ex.parts)
    for href, title in ex.links:
        m = re.search(r"no=(\d+)", href or "")
        if not m or len(title) < 4:
            continue
        url = href if href.startswith("http") else (
            "https://talesweaver.nexon.co.jp" +
            (href if href.startswith("/") else "/notice/" + href))
        pos = text.find(title)
        date = None
        if pos >= 0:
            dm = re.search(r"(20\d\d-\d\d-\d\d)", text[pos:pos + 200])
            if dm:
                date = dm.group(1)
        items.append({"title": title, "date": date, "category": category,
                      "url": url})
    # 同一 no の重複除去 (詳細ページ下部の一覧等)
    seen, out = set(), []
    for it in items:
        no = re.search(r"no=(\d+)", it["url"]).group(1)
        if no not in seen:
            seen.add(no)
            out.append(it)
    return out


def extract_terms(body_text, names):
    """本文に現れる実体名を最長一致優先で返す (3文字以上)。"""
    hits = {n for n in names if len(n) >= 3 and n in body_text}
    return sorted(n for n in hits
                  if not any(n != o and n in o for o in hits))


def load_entity_names():
    names = set()
    for f in (HERE / "views").glob("*/*.json"):
        if f.name in ("index.json", "quests.json", "archive.json",
                      "recipes.json"):
            continue
        try:
            e = json.loads(f.read_text(encoding="utf-8")).get("entity") or {}
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        if e.get("name"):
            names.add(e["name"].replace("†", "").replace("‡", ""))
    return names


def crawl(since, sleep, max_pages):
    names = load_entity_names()
    results = {}
    for cat in CATEGORIES:
        for p in range(1, max_pages + 1):
            url = BASE.format(cat=cat) + (f"?p={p}" if p > 1 else "")
            items = parse_list_page(fetch(url), cat)
            if not items:
                break
            fresh = [i for i in items
                     if not i["date"] or i["date"] >= since]
            for it in fresh:
                no = re.search(r"no=(\d+)", it["url"]).group(1)
                if no in results:
                    continue
                time.sleep(sleep)
                ex = TextExtractor()
                ex.feed(fetch(it["url"]))
                it["terms"] = extract_terms("\n".join(ex.parts), names)
                it["notes"] = "crawl_official_notices.py で本文取得。"
                results[no] = it
            if items and all(i["date"] and i["date"] < since
                             for i in items):
                break
            time.sleep(sleep)
    return sorted(results.values(),
                  key=lambda i: i["date"] or "", reverse=True)


def self_test():
    html = """
    <html><body><table>
    <tr><td>【アップデート】</td>
    <td><a href="update.aspx?no=155153&p=1">2026年12月16日アップデートのお知らせ</a></td>
    <td>2026-12-16</td><td>2484</td></tr>
    <tr><td>【お知らせ】</td>
    <td><a href="/notice/notice.aspx?no=155152&p=1">【開発者ノート】感情隔離室について</a></td>
    <td>2026-12-09</td><td>2952</td></tr>
    </table><script>var x="感情隔離室";</script></body></html>"""
    items = parse_list_page(html, "update")
    assert len(items) == 2, items
    assert items[0]["date"] == "2026-12-16", items
    assert items[0]["url"].endswith("no=155153&p=1"), items
    assert items[1]["date"] == "2026-12-09", items
    terms = extract_terms("ルミナの回廊と回廊ポイント、感情隔離室",
                          {"ルミナの回廊", "回廊", "感情隔離室", "魂"})
    assert terms == ["ルミナの回廊", "感情隔離室"], terms
    print("self-test ok")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="2022-01-01")
    ap.add_argument("--sleep", type=float, default=1.0)
    ap.add_argument("--max-pages", type=int, default=200)
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        self_test()
        return
    out = crawl(args.since, args.sleep, args.max_pages)
    (_DATA_DIR / "official" / "official-notice-crawled.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"crawled {len(out)} notices -> official-notice-crawled.json",
          file=sys.stderr)


if __name__ == "__main__":
    main()
