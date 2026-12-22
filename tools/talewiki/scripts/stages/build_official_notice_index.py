#!/usr/bin/env python3
"""公式告知索引 (official-notice-index.json) を構築する。

入力:
  - official-notice-fetched.json: 本文を取得した告知 (terms = 本文から抽出した実体候補名)
  - official-notice-crawled.json / official-notice-crawled.jsonl: 同上
    (crawl_official_notices.py の出力、または browser.open で取得して蓄積した正データ)
  - official-notice-lists.jsonl: 一覧ページのタイトル・日付
    ({"category","page","fetchedAt","items":[[title,date],...]} の行単位)
  - 本ファイル内の種データ: アップデート一覧 p1-p13 の日付 (2026-12-22 に一覧ページで確認)、
    お知らせ/イベント一覧 p1 のタイトル・日付、検索で発見した開発者ノート・主要告知
  - knowledge/*.md, research/*.md に記録済みの公式URL (調査記録経由)
  - views/*/*.json の既存公式出典

出力: official-notice-index.json (coverage / counts / notices[])
未取得範囲の全件取得は crawl_official_notices.py が担う。本スクリプトは
取得済み範囲だけを索引化し、URLや日付を推測で補わない。
"""
import collections
import json
import re
from pathlib import Path

import os
_KNOWLEDGE_DIR = Path(os.environ.get("TALWIKI_KNOWLEDGE_DIR")
                      or Path(__file__).resolve().parents[2] / "build" / "knowledge")
_DATA_DIR = Path(os.environ.get("TALWIKI_DATA_DIR")
                 or Path(__file__).resolve().parents[2] / "data")
HERE = _KNOWLEDGE_DIR
VIEWS = HERE / "views"
INDEX_VERSION = "2026-12-22.2"
CHECKED_AT = "2026-12-22"

UPDATE_PAGES = [
    "2026-12-16 2026-12-09 2026-12-02 2026-11-25 2026-11-18 2026-11-11 2026-11-04 2026-10-28 2026-10-21 2026-10-14 2026-10-07 2026-09-30 2026-09-16 2026-09-09 2026-09-02 2026-08-26 2026-08-19 2026-08-12 2026-08-05 2026-07-29",
    "2026-07-22 2026-07-15 2026-07-08 2026-07-02 2026-06-24 2026-06-17 2026-06-10 2026-06-04 2026-05-27 2026-05-20 2026-05-13 2026-05-07 2026-04-27 2026-04-22 2026-04-15 2026-04-08 2026-04-01 2026-03-25 2026-03-18 2026-03-11",
    "2026-03-04 2026-02-25 2026-02-12 2026-02-04 2026-01-28 2026-01-21 2026-01-14 2026-01-07 2025-12-31 2025-12-23 2025-12-17 2025-12-10 2025-12-03 2025-11-26 2025-11-19 2025-11-12 2025-11-05 2025-10-29 2025-10-22 2025-10-15",
    "2025-10-01 2025-09-24 2025-09-17 2025-09-10 2025-09-03 2025-08-27 2025-08-20 2025-08-13 2025-08-06 2025-07-30 2025-07-23 2025-07-16 2025-07-09 2025-07-02 2025-06-25 2025-06-18 2025-06-11 2025-06-04 2025-05-28 2025-05-21",
    "2025-05-14 2025-05-08 2025-04-30 2025-04-23 2025-04-16 2025-04-09 2025-04-02 2025-03-26 2025-03-19 2025-03-12 2025-03-05 2025-02-26 2025-02-19 2025-02-12 2025-02-05 2025-01-22 2025-01-15 2025-01-08 2024-12-24 2024-12-18",
    "2024-12-11 2024-12-04 2024-11-27 2024-11-20 2024-11-13 2024-11-06 2024-10-30 2024-10-23 2024-10-16 2024-10-10 2024-10-02 2024-09-25 2024-09-19 2024-09-11 2024-09-04 2024-08-28 2024-08-21 2024-08-14 2024-08-07 2024-07-31",
    "2024-07-24 2024-07-17 2024-07-10 2024-07-03 2024-06-26 2024-06-19 2024-06-12 2024-06-05 2024-05-29 2024-05-22 2024-05-16 2024-05-08 2024-04-30 2024-04-24 2024-04-17 2024-04-11 2024-04-03 2024-03-27 2024-03-21 2024-03-13",
    "2024-03-06 2024-02-28 2024-02-21 2024-02-14 2024-02-07 2024-01-31 2024-01-24 2024-01-17 2024-01-10 2023-12-27 2023-12-20 2023-12-13 2023-12-06 2023-11-29 2023-11-21 2023-11-15 2023-11-08 2023-11-01 2023-10-25 2023-10-18",
    "2023-10-11 2023-10-04 2023-09-27 2023-09-26 2023-09-13 2023-09-06 2023-08-30 2023-08-23 2023-08-17 2023-08-09 2023-08-02 2023-07-26 2023-07-19 2023-07-12 2023-07-05 2023-06-28 2023-06-21 2023-06-14 2023-06-07 2023-05-31",
    "2023-05-24 2023-05-17 2023-05-10 2023-04-26 2023-04-19 2023-04-12 2023-04-05 2023-03-29 2023-03-22 2023-03-15 2023-03-08 2023-02-28 2023-02-22 2023-02-15 2023-02-08 2023-02-01 2023-01-26 2023-01-18 2023-01-11 2022-12-28",
    "2022-12-21 2022-12-14 2022-12-07 2022-11-30 2022-11-24 2022-11-16 2022-11-09 2022-11-02 2022-10-26 2022-10-19 2022-10-12 2022-10-05 2022-09-28 2022-09-21 2022-09-14 2022-09-08 2022-08-31 2022-08-24 2022-08-17 2022-08-10",
    "2022-08-03 2022-07-27 2022-07-20 2022-07-13 2022-07-06 2022-06-29 2022-06-22 2022-06-15 2022-06-08 2022-06-02 2022-05-25 2022-05-18 2022-05-11 2022-04-27 2022-04-20 2022-04-13 2022-04-06 2022-03-30 2022-03-24 2022-03-16",
    "2022-03-10 2022-03-03 2022-02-24 2022-02-16 2022-02-09 2022-02-03 2022-01-26 2022-01-19 2022-01-12 2022-01-05 2021-12-22 2021-12-15 2021-12-08 2021-12-01 2021-11-25 2021-11-17 2021-11-10 2021-11-04 2021-10-27 2021-10-20",
]
UPDATE_TITLE_DATE = {"2023-09-26": "2023-09-21", "2022-09-08": "2022-09-07"}

NOTICE_P1 = [
    ("【開発者ノート】感情隔離室について", "2026-12-09"),
    ("ビットキャッシュ5％還元キャンペーン！", "2026-12-08"),
    ("「メイプルMデコボックス」販売開始！", "2026-12-02"),
    ("「メイプルストーリーM」コラボ記念 ペットのタマゴ登場！", "2026-12-02"),
    ("「ゼリーキングボックス Ver.Ⅰ」販売開始！", "2026-12-02"),
    ("テイルズパス 2026 Season8販売のお知らせ", "2026-12-02"),
    ("【開発者ノート】キャラクターバランス調整について", "2026-11-11"),
    ("テイルズパス 2026 Season7販売のお知らせ", "2026-10-28"),
    ("10月28日ビューティーショップヘア更新のお知らせ", "2026-10-28"),
    ("宝箱「紅葉帰路」を期間限定販売！", "2026-10-28"),
    ("TP増量パッケージ限定販売のお知らせ", "2026-10-28"),
    ("10月22日(木) ゲーム起動が不安定な現象について", "2026-10-22"),
    ("テイルズウィーバーポイント(TP)一括削除及びTPチャージカードの販…", "2026-10-20"),
    ("テイルズパス 2026 Season6販売のお知らせ", "2026-09-30"),
    ("宝箱「夜影物語」を期間限定販売！", "2026-09-30"),
    ("「テイルズダイアリー 1」UIでアイテムの使用期間および報酬獲得…", "2026-09-18"),
    ("アイテムショップで購入したアイテムがインベントリに反映されない問…", "2026-09-16"),
    ("期間限定新規販売アイテムについてのお知らせ", "2026-09-16"),
    ("TP増量パッケージ限定販売のお知らせ", "2026-09-16"),
    ("特別宝箱「ミネの財宝ボックス」期間限定販売！", "2026-09-16"),
]
EVENT_P1 = [
    ("テイルズウィーバー×メイプルストーリーMコラボイベント：次元を超…", "2026-12-02"),
    ("テイルズウィーバー×メイプルストーリーMコラボ事前イベント開催！…", "2026-11-18"),
    ("【更新】「ネニャフルフェスティバル」開催！！", "2026-10-28"),
    ("テイルズウィーバースペシャル出席イベント開催！", "2026-09-30"),
    ("「異空間の旅行日誌」開催！！", "2026-09-30"),
    ("2026シルバーウィークハッピーアワーのお知らせ", "2026-09-16"),
    ("Newバーニングラッシュイベントのお知らせ", "2026-09-02"),
    ("「ブルーコーラル大騒動Ⅱ - イルミネーション祭り」開催！", "2026-09-02"),
    ("「ブルーコーラル大騒動Ⅰ - 隠された宝物を探して」開催！", "2026-07-29"),
    ("「異空間の旅行日誌」開催！！", "2026-06-17"),
    ("「異空間の旅行日誌」開催！！", "2026-05-27"),
    ("【更新】GWハッピーアワー2026イベント開催！！", "2026-04-27"),
    ("【更新】「異空間の旅行日誌」開催！！", "2026-04-27"),
    ("テイルズウィーバースペシャル出席イベント開催！", "2026-04-01"),
    ("【更新】22周年アニバーサリー！星の欠片イベント★開催！", "2026-04-01"),
    ("バーニングラッシュイベントのお知らせ", "2026-04-01"),
    ("22周年記念：成長支援イベント", "2026-04-01"),
    ("「異空間の旅行日誌」開催！！", "2026-03-04"),
    ("Winter Festival ～ツインムーンの祝福2026～開催！", "2026-01-28"),
    ("【更新】年末イベントのお知らせ", "2025-12-23"),
]

DISCOVERED = [
    {"title": "チャプター外伝6 Part2および新規コンテンツについて", "date": None,
     "category": "newest", "url": "https://talesweaver.nexon.co.jp:443/notice/newest.aspx?no=154893",
     "terms": ["混乱した大地", "色を失った大地", "空虚の領域", "設計者の採掘場", "設計者の研究室",
               "喜びのレイティア", "設計者", "セイクリッド"],
     "notes": "2025-12-23実装予定。エタ上限80→100。"},
    {"title": "開発者ノート(2025/6月号) 今後のアップデート内容について", "date": None,
     "category": "newest", "url": "https://talesweaver.nexon.co.jp/notice/newest.aspx?no=154762",
     "terms": ["最後の決戦", "異界の峡谷防衛戦", "シーズンパス"], "notes": ""},
    {"title": "レリックの拡張と新規レリック強化システムについて", "date": "2025-08-13",
     "category": "newest", "url": "http://talesweaver.nexon.co.jp/notice/newest.aspx?no=154814&p=15",
     "terms": ["神鳥のレリック", "ルナリアレリック", "古代レリックの聖域"], "notes": ""},
    {"title": "「ルミナス」、「アビスボス戦」、「アフェティリア」に新規難易度の追加", "date": None,
     "category": "newest", "url": "http://talesweaver.nexon.co.jp/notice/newest.aspx?no=154813&p=16",
     "terms": ["ルミナス", "アビスボス戦", "アフェティリア"], "notes": "EXモード追加。"},
    {"title": "シエナのオーラ", "date": None, "category": "notice",
     "url": "http://talesweaver.nexon.co.jp/notice/notice.aspx?no=154810&p=5",
     "terms": ["シエナのオーラ"], "notes": ""},
    {"title": "ゼリッピガイドシステムと成長導線の改編について", "date": None, "category": "notice",
     "url": "http://talesweaver.nexon.co.jp/notice/notice.aspx?no=155064",
     "terms": ["ゼリッピガイド"], "notes": ""},
    {"title": "ルミナの回廊について", "date": None, "category": "notice",
     "url": "https://talesweaver.nexon.co.jp/notice/notice.aspx?no=155065",
     "terms": ["ルミナの回廊"], "notes": ""},
    {"title": "【開発者ノート】キャラクターバランス調整について", "date": "2026-11-11",
     "category": "notice", "url": "http://talesweaver.nexon.co.jp/notice/notice.aspx?no=155134",
     "terms": ["マキシミン", "ミストラルブレード", "ミラ", "クレージーヴァイパー", "マッドヴァイパー"],
     "notes": "2026-11-18実装目標。"},
    {"title": "2026年上半期の成長環境改善について", "date": None, "category": "newest",
     "url": "http://talesweaver.nexon.co.jp/notice/newest.aspx?no=155003",
     "terms": ["ソウルリンク"], "notes": "2026-06-17実装予定。"},
    {"title": "新成長システム「エタの意志」実装", "date": "2022-08-24", "category": "notice",
     "url": "https://talesweaver.nexon.co.jp/notice/notice.aspx?no=151785",
     "terms": ["エタの意志"], "notes": "2025-02-19追記あり。"},
    {"title": "2022年8月24日アップデートのお知らせ", "date": "2022-08-24", "category": "update",
     "url": "https://talesweaver.nexon.co.jp/notice/update.aspx?no=151775",
     "terms": ["喪失の島", "エクリプスダンジョン", "エタの意志", "クラウン"], "notes": ""},
    {"title": "新規マップ「喪失の島」、新規コンテンツ「エクリプスダンジョン」実装のお知らせ",
     "date": None, "category": "newest",
     "url": "https://talesweaver.nexon.co.jp/notice/newest.aspx?no=151781",
     "terms": ["喪失の島", "エクリプスダンジョン", "ロカゴス", "エートス", "ヘクトール"], "notes": ""},
    {"title": "2026年3月4日アップデートのお知らせ", "date": "2026-03-04", "category": "newest",
     "url": "https://talesweaver.nexon.co.jp/notice/newest.aspx?no=154940",
     "terms": ["継承の結晶体"], "notes": "64bitクライアント。"},
    {"title": "バーニングラッシュイベントのお知らせ", "date": "2025-12-23", "category": "event",
     "url": "https://talesweaver.nexon.co.jp:443/notice/event.aspx?no=154897",
     "terms": ["バーニングラッシュ"], "notes": ""},
    {"title": "バーニングラッシュイベントのお知らせ", "date": "2026-04-01", "category": "event",
     "url": "https://talesweaver.nexon.co.jp/notice/event.aspx?no=154954",
     "terms": ["バーニングラッシュ"], "notes": ""},
    {"title": "2025年12月23日アップデートのお知らせ", "date": "2025-12-23", "category": "newest",
     "url": "https://talesweaver.nexon.co.jp:443/notice/newest.aspx?no=154901",
     "terms": [], "notes": "本文未取得。既存公式出典の対象実体は existing-source として別途索引化。"},
    {"title": "2025年8月27日アップデートのお知らせ", "date": "2025-08-27", "category": "newest",
     "url": "https://talesweaver.nexon.co.jp/notice/newest.aspx?no=154820",
     "terms": [], "notes": "本文未取得。"},
    {"title": "2026年6月17日アップデートのお知らせ", "date": "2026-06-17", "category": "newest",
     "url": "https://talesweaver.nexon.co.jp/notice/newest.aspx?no=155031&p=6",
     "terms": [], "notes": "本文未取得。"},
]

HARD_STOP = {"合成", "要塞", "魂", "サイズ"}
URL_RE = re.compile(
    r"https?://talesweaver\.nexon\.co\.jp(?::443)?/notice/"
    r"(?:newest|notice|event|update|maintenance)\.aspx\?no=\d+(?:&p=\d+)?")


def norm(s):
    s = s.replace("†", "").replace("‡", "")
    s = "".join(chr(ord(c) - 0xFEE0) if "！" <= c <= "～" else c for c in s)
    return re.sub(r"\s+", "", s)


def load_entities():
    ents = []
    for f in sorted(VIEWS.glob("*/*.json")):
        if f.name in ("index.json", "quests.json", "archive.json", "recipes.json"):
            continue
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        e = d.get("entity")
        if isinstance(e, dict) and e.get("name"):
            ents.append({"id": e.get("id"), "name": e["name"], "type": e.get("type"),
                         "aliases": e.get("aliases") or [],
                         "sources": e.get("sources") or [],
                         "file": str(f.relative_to(HERE))})
    return ents


class Matcher:
    def __init__(self, entities):
        self.by_name = collections.defaultdict(list)
        self.by_alias = collections.defaultdict(list)
        for e in entities:
            self.by_name[norm(e["name"])].append(e)
            for a in e["aliases"]:
                if isinstance(a, str) and len(norm(a)) >= 3:
                    self.by_alias[norm(a)].append(e)
        self.names = sorted(self.by_name, key=len, reverse=True)
        self.aliases = {a: v for a, v in self.by_alias.items() if len(v) == 1}

    def match_text(self, text):
        t = norm(text)
        hits = []
        if t in self.by_name and t not in HARD_STOP and len(t) >= 2:
            hits.append((t, self.by_name[t], "name"))
        contained = [n for n in self.names
                     if len(n) >= 3 and n != t and n in t and n not in HARD_STOP]
        for n in contained:
            if any(n != m and n in m for m in contained):
                continue
            hits.append((n, self.by_name[n], "name"))
        if t in self.aliases:
            hits.append((t, self.aliases[t], "alias"))
        else:
            for a, v in self.aliases.items():
                if a != t and a in t and not any(a in m for m, _, _ in hits):
                    hits.append((a, v, "alias"))
        return hits

    def match_notice(self, notice):
        out = {}
        # title / alias を確認根拠にできるのは、タイトルが公式告知の実タイトルで
        # ある場合だけ。research-line のタイトルは調査記録の節見出し、
        # existing-source のタイトルは出典名であり、公式タイトルではない。
        # これらを title/alias 根拠にすると、見出しに実体名があるだけで
        # 無関係なURLへ confirmed が付くため、告知自体の basis に落とす。
        # existing-source は他実体への波及を避けるためタイトル照合自体を行わない
        # (出典を持つ実体は _existingEntities 側で付く)。
        real_title = notice["basis"] in ("body", "discovered-excerpt", "title")
        texts = [(term, notice["basis"]) for term in notice.get("terms") or []]
        if notice["basis"] != "existing-source":
            texts.append((notice["title"],
                          "title" if real_title else notice["basis"]))
        rank = {"body": 0, "discovered-excerpt": 1, "research-line": 2, "title": 3, "alias": 4,
                "existing-source": 5}
        for text, basis in texts:
            for matched, ents, via in self.match_text(text):
                for e in ents:
                    key = (e["id"], e["name"], e["type"])
                    rec = {"id": e["id"], "name": e["name"], "type": e["type"],
                           "basis": basis if (via == "name" or not real_title)
                           else "alias",
                           "matched": matched,
                           "ambiguousName": len(self.by_name[norm(e["name"])]) > 1}
                    prev = out.get(key)
                    if prev is None or rank[rec["basis"]] < rank[prev["basis"]]:
                        out[key] = rec
        return sorted(out.values(), key=lambda r: (r["type"] or "", r["name"]))


def workspace_recorded_notices(matcher):
    """調査記録の各行から、公式URLと同行に現れる実体名だけを候補化する。

    節全体を候補化すると、同じ節の複数URLへ無関係な実体まで付くため行単位に絞る。
    """
    notices = {}
    files = sorted(HERE.glob("*.md")) + sorted((HERE / "research").glob("*.md"))
    for f in files:
        if f.name.startswith("official-"):
            # 索引・クロール完了の記録ファイルは出力であり、調査記録として
            # 読み戻すと自己参照で候補が増えるため除外する
            continue
        heading = ""
        for line in f.read_text(encoding="utf-8", errors="ignore").splitlines():
            hm = re.match(r"#{1,4}\s+(.*)", line)
            if hm:
                heading = hm.group(1).strip()
            urls = URL_RE.findall(line)
            if not urls:
                continue
            nline = norm(line)
            terms = {name for name in matcher.by_name
                     if len(name) >= 3 and name not in HARD_STOP and name in nline}
            terms = sorted(t for t in terms
                           if not any(t != o and t in o for o in terms))
            for url in urls:
                no = re.search(r"no=(\d+)", url).group(1)
                rec = notices.setdefault(no, {
                    "title": heading or f"公式告知 no={no}", "date": None,
                    "category": re.search(r"/notice/(\w+)\.aspx", url).group(1),
                    "url": url, "basis": "research-line", "terms": set(),
                    "notes": f"調査記録 {f.name} の節「{heading}」でURLと同行に言及。本文未取得。"})
                rec["terms"] |= set(terms)
    for rec in notices.values():
        rec["terms"] = sorted(rec["terms"])
    return notices


def existing_source_notices(entities):
    notices = {}
    for e in entities:
        for s in e["sources"]:
            if not isinstance(s, dict):
                continue
            url = s.get("url") or ""
            if s.get("type") == "official" or "nexon.co.jp" in url:
                m = re.search(r"no=(\d+)", url)
                key = m.group(1) if m else url
                cat = re.search(r"/notice/(\w+)\.aspx", url)
                rec = notices.setdefault(key, {
                    "title": s.get("name") or "公式出典", "date": None,
                    "category": cat.group(1) if cat else None,
                    "url": url or None, "basis": "existing-source", "terms": [],
                    "notes": "既存公式出典の再確認。", "_entities": []})
                rec["_entities"].append(e)
    return notices


def main():
    entities = load_entities()
    matcher = Matcher(entities)
    notices = {}

    def key_of(n):
        if n.get("url"):
            m = re.search(r"no=(\d+)", n["url"])
            if m:
                return "no:" + m.group(1)
        return f"{n['category']}:{n.get('date')}:{n['title']}"

    def add(n):
        k = key_of(n)
        if k in notices:
            cur = notices[k]
            # research-line / existing-source の候補termsを本文取得済み告知へ
            # 混ぜると、調査記録の同行言及が body 根拠に格上げされてしまう。
            # 格上げになる組み合わせでは terms を統合しない。
            upgrade = (cur.get("basis") in ("body", "discovered-excerpt")
                       and n.get("basis") in ("research-line",
                                              "existing-source"))
            if not upgrade:
                cur["terms"] = sorted(set(cur.get("terms") or []) |
                                      set(n.get("terms") or []))
            if not cur.get("date") and n.get("date"):
                cur["date"] = n["date"]
            if not cur.get("url") and n.get("url"):
                cur["url"] = n["url"]
            if n.get("notes") and n["notes"] not in (cur.get("notes") or ""):
                cur["notes"] = ((cur.get("notes") or "") + " " + n["notes"]).strip()
            return cur
        notices[k] = dict(n)
        return notices[k]

    fetched = json.loads(
        (_DATA_DIR / "official" / "official-notice-fetched.json").read_text(encoding="utf-8"))
    crawled_path = _DATA_DIR / "official" / "official-notice-crawled.json"
    if crawled_path.exists():
        fetched = fetched + json.loads(
            crawled_path.read_text(encoding="utf-8"))
    crawled_jsonl = _DATA_DIR / "official" / "official-notice-crawled.jsonl"
    if crawled_jsonl.exists():
        for line in crawled_jsonl.read_text(encoding="utf-8").splitlines():
            if line.strip():
                fetched.append(json.loads(line))
    for n in fetched:
        add({**n, "basis": "body"})
    for n in DISCOVERED:
        add({**n, "basis": "discovered-excerpt"})
    for n in workspace_recorded_notices(matcher).values():
        add(n)
    for n in existing_source_notices(entities).values():
        ents = n.pop("_entities")
        rec = add(n)
        # research-line 告知のタイトルは調査記録の節見出しであり公式タイトル
        # ではない。existing-source マッチを付けると apply が見出しラベルで
        # 出典を再追加し、次周の誤出典除去と振動するため付けない。
        if rec.get("basis") != "research-line":
            rec.setdefault("_existingEntities", []).extend(ents)
    # 一覧取得データ (official-notice-lists.jsonl)。固定表示・重複が混じるため
    # (category, title, date) で一意化する。同一タイトル・同日で別告知のものは
    # URLなしタイトル根拠では区別できないため1件に畳む (confirmed根拠にはしない)。
    list_items = []          # (category, title, date, page)
    list_coverage = {}       # category -> {"pages": set, "items": int, "dates": []}
    lists_path = _DATA_DIR / "official" / "official-notice-lists.jsonl"
    if lists_path.exists():
        seen_items = set()
        for line in lists_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            cov = list_coverage.setdefault(
                row["category"], {"pages": set(), "items": 0, "dates": []})
            cov["pages"].add(row["page"])
            for title, date in row["items"]:
                cov["items"] += 1
                cov["dates"].append(date)
                key = (row["category"], title, date)
                if key in seen_items:
                    continue
                seen_items.add(key)
                list_items.append((row["category"], title, date, row["page"]))
    update_list_titles = {date: title for cat, title, date, _ in list_items
                          if cat == "update"}

    # タイトルのみの告知は、同じ告知のURL付きレコードが既にある場合は
    # 二重登録しない。update は同日1件が原則のため同日URL付きで判定し、
    # notice/event は同日かつタイトルが包含関係にある場合に同一とみなす
    # (一覧タイトルは末尾省略や【開発者ノート】等の接頭辞の有無で揺れる)。
    url_dated = {(n["category"], n.get("date"))
                 for n in notices.values() if n.get("url")}
    existing_titles = [(n["category"], n.get("date"), norm(n["title"]))
                       for n in notices.values()]

    def already_covered(category, title, date):
        if category == "update" and (category, date) in url_dated:
            return True
        nt = norm(title).rstrip("…").rstrip(".")
        for cat, d, et in existing_titles:
            if cat != category or d != date:
                continue
            et = et.rstrip("…").rstrip(".")
            if nt == et:
                return True
            short, long = (nt, et) if len(nt) <= len(et) else (et, nt)
            if len(short) >= 6 and short in long:
                return True
        return False

    def add_title(category, title, date, note):
        if already_covered(category, title, date):
            return
        rec = add({"title": title, "date": date, "category": category,
                   "url": None, "basis": "title", "terms": [], "notes": note})
        existing_titles.append((category, date, norm(rec["title"])))

    for page in UPDATE_PAGES:
        for date in page.split():
            if date in update_list_titles:
                title = update_list_titles[date]
            else:
                td = UPDATE_TITLE_DATE.get(date, date)
                y, m, d = (int(x) for x in td.split("-"))
                title = f"{y}年{m}月{d}日アップデートのお知らせ"
            add_title("update", title, date,
                      "一覧タイトルのみ取得。詳細URL・本文は未取得。")
    for title, date in NOTICE_P1:
        add_title("notice", title, date,
                  "一覧タイトルのみ取得。詳細URL・本文は未取得。")
    for title, date in EVENT_P1:
        add_title("event", title, date,
                  "一覧タイトルのみ取得。詳細URL・本文は未取得。")
    for category, title, date, page in list_items:
        if category == "update":
            continue  # update一覧は種データの日付で網羅済み (実タイトルは上で反映)
        add_title(category, title, date,
                  f"一覧 p{page} のタイトルのみ取得。詳細URL・本文は未取得。")

    out_notices = []
    for n in notices.values():
        matched = matcher.match_notice(n)
        seen = {(r["id"], r["name"], r["type"]) for r in matched}
        for e in n.pop("_existingEntities", []):
            if (e["id"], e["name"], e["type"]) not in seen:
                matched.append({
                    "id": e["id"], "name": e["name"], "type": e["type"],
                    "basis": "existing-source", "matched": e["name"],
                    "ambiguousName": len(matcher.by_name[norm(e["name"])]) > 1})
        matched.sort(key=lambda r: (r["type"] or "", r["name"]))
        n["matchedEntities"] = matched
        out_notices.append(n)
    out_notices.sort(key=lambda n: (n.get("date") or "0000", n["title"]),
                     reverse=True)

    index = {
        "indexVersion": INDEX_VERSION,
        "checkedAt": CHECKED_AT,
        "coverage": {
            "obtained": [
                "アップデート一覧 p1-p13 のタイトル・日付 260件 (2021-10-20〜2026-12-16)",
            ] + [
                f"{cat}一覧 p{min(cov['pages'])}-p{max(cov['pages'])} の"
                f"タイトル・日付 {cov['items']}件 (固定表示・重複を含む、"
                f"{min(cov['dates'])}〜{max(cov['dates'])})"
                for cat, cov in sorted(list_coverage.items())
            ] + [
                f"本文取得済み告知 {len(fetched)}件 (terms は本文から抽出した実体候補名)",
                "検索で発見した開発者ノート・主要告知 (terms は検索抜粋の範囲)",
                "knowledge 配下の調査記録に記録済みの公式URL (行内の実体名を候補化)",
                "実体JSONの既存公式出典",
            ],
            "notObtained": [
                {"range": "アップデート告知の詳細本文 (本文取得済みを除く大半)",
                 "reason": "browser.open 経由の手作業取得で優先範囲 (直近分) から取得したため。全件本文取得は crawl_official_notices.py のライブ実行が必要 (この環境では exec 経由のWebスクレイピングを行わないため未実行・未検証)。タイトル・日付のみ索引化し、URLは推測で補っていない。"},
                {"range": "お知らせ・イベント告知の詳細本文 (主要システム/コンテンツ告知を除く大半)",
                 "reason": "同上。一覧タイトル・日付は取得済みだが、宝箱販売・キャンペーン・修正パッチ等の本文は未取得。"},
                {"range": "メンテナンスカテゴリ",
                 "reason": "タスク範囲 (公式告知・開発者ノート・アップデート) 外として除外。"},
                {"range": "2022年より前の一覧・告知",
                 "reason": "鮮度の線引き (2022年以降) の外。一覧取得で混入した2021年12月分は範囲として含む。"},
            ],
        },
        "counts": {
            "notices": len(out_notices),
            "byBasis": dict(collections.Counter(n["basis"] for n in out_notices)),
            "byCategory": dict(collections.Counter(
                n["category"] for n in out_notices)),
            "withUrl": sum(1 for n in out_notices if n.get("url")),
            "entities": len(entities),
        },
        "notices": out_notices,
    }
    (_DATA_DIR / "official" / "official-notice-index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(index["counts"], ensure_ascii=False))


if __name__ == "__main__":
    main()
