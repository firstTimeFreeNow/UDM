#!/usr/bin/env python3
"""欠損アイテム実体を網羅的に生成する（冪等・追加型）。

2026-12-22監査（missing-items-audit-2026-12-22.md）への対応。
PixelWatch指示：スコープを絞らず網羅的に取り込む。

母集団（選定で絞らない）:
- P0: 公式出典で確認できる現行バフ・配布・素材・入場系（下記 P0_FACTS）
- P1: 現行 recipe（550件）の出力・材料・進化元、現行 quest の必要アイテム、
      新規実体分類（new-entity-classification.json）の全件
- P2/P3: 記事索引のアイテム全件（武器・防具・アクセサリー等を含む。
      2026-12-22 PixelWatch指示でスコープ縮小を撤回）。本文シャードから
      性能・入手方法を抽出する。鮮度が旧情報のものはビューを作らず資料棚
      （views/archive-shelf.json）へ理由付きで落とす。
- P3: 記事索引「アイテム・装備」の残り全件（2026-12-22訂正指示。
      武器・防具・アクセサリー等の時期不明帯を含む6,886件が対象で、
      旧情報144件は資料棚、残りはクロール本文の基本情報・性能・
      入手方法等を構造抽出して実体化する）。

表示原則: ビューには現行情報のみ。旧情報・不足情報は HTML に出さず
JSON gaps へ。タイトルに Suffix は付けない。数値は出典にあるものだけを載せ、
推測で作らない。

冪等性: 本スクリプトが生成した実体は entity.missingItemRestored=True で
識別し、既存実体の判定と本文言及コーパスから除外する。再実行しても
候補集合・生成内容は変わらない。

プッシュ・packed 再生成はここではしない。
"""
import collections
import glob
import hashlib
import html
import json
import re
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
ITEM_DIR = VIEWS / "item"

FORBIDDEN = ["旧仕様", "削除されました", "廃止", "現行経路ではない",
             "不足情報", "未確認", "旧情報", "撤去済み", "現在作成不可能",
             "元データに記載がない", "記載がない", "要検証", "旧交換",
             "名誉あるアークロン勲章", "知識ビュー"]
# 集約表記・一般語は単体アイテム実体にしない（個別実体・概念側で扱う）
AGGREGATE_RE = re.compile(r"\(各種|（各種|同系統|各種武器|各種盾|各種鎧|各種防具")
GENERIC = {"レアドロップ", "イベント", "アイテム", "材料", "装備", "報酬",
           "その他", "消耗品", "ランダムボックス", "合成", "なし", "無し"}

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
a{color:#2456a6;text-decoration:none}a:hover{text-decoration:underline}"""

# ---- P0: 公式出典で確認した事実（2026-12-22調査。数値は公式告知の範囲のみ）----
# effect/acquisition/trade は表示文。gaps は表示しない不足情報。
OFFICIAL = "日本版公式告知"
P0_FACTS = {
    "イルミネーション祭りのドリンク": {
        "kind": "消耗品（バフ）",
        "effect": "使用すると2時間の間「経験値獲得率+15%」「レア獲得率+15%」「ダメージ+10%」「クリティカル確率+10%」「全ての能力値+30%」「全属性+15」「移動速度+15」のバフがかかる。ユキダルマン族の特製ポーション等のバフとは重複しない。",
        "acquisition": "イベント報酬・イベントコイン交換などで入手できる。",
        "trade": "取引不可、ルーン倉庫可",
        "sources": [{"name": "日本版公式イベント告知（イルミネーション祭りのドリンク）",
                     "url": "https://talesweaver.nexon.co.jp/notice/event.aspx?no=151614",
                     "type": "official"}]},
    "ユキダルマン族の特製ポーション": {
        "kind": "消耗品（バフ）",
        "effect": "1時間版は使用すると経験値+100%・攻撃力+20%・クリティカル+10%・全能力値+30%・全属性+15・移動速度+15のバフがかかる。30分版もあり効果は同じ。エオスの雫、バフ濃縮液、月光のポーション、充填の秘薬、迅速の秘薬、リノベーション成長支援ポーション、イルミネーション祭りのドリンクなどの効果と重複しない。",
        "acquisition": "1時間版はミネの財宝ボックス等のランダム型宝箱から入手でき、イザベルの第二使い魔で28,000,000SEED分のSEED袋と交換できる。30分版はエルティボのNPCユキダルマン族の長が販売する。",
        "trade": "1時間版は交換取引不可・TOM取引不可、ルーン倉庫可",
        "sources": [{"name": "日本版公式告知（ミネの財宝ボックス）",
                     "url": "https://talesweaver.nexon.co.jp/notice/newest.aspx?no=154961&p=9",
                     "type": "official"}]},
    "エオスの雫": {
        "kind": "消耗品（バフ）",
        "effect": "使用すると60分間、モンスター討伐時の獲得経験値が2倍になる。ユキダルマン族の特製ポーション等のバフとは重複しない。",
        "acquisition": "イベントコイン交換・出席報酬などで入手できる。",
        "sources": [{"name": "日本版公式イベント告知（エオスの雫）",
                     "url": "https://talesweaver.nexon.co.jp/notice/event.aspx?no=149750",
                     "type": "official"}],
        "gaps": ["取引・ルーン倉庫可否は配布版により表記が異なる"]},
    "バフ濃縮液": {
        "kind": "消耗品（バフ）",
        "effect": "使用すると2時間、攻撃力+10%・クリティカル確率+10%・全能力値+10%のバフがかかる。ユキダルマン族の特製ポーション等のバフとは重複しない。",
        "acquisition": "イベント交換・出席報酬などで入手できる。",
        "sources": [{"name": "日本版公式イベント告知（バフ濃縮液）",
                     "url": "https://talesweaver.nexon.co.jp/notice/event.aspx?no=150129",
                     "type": "official"}],
        "gaps": ["取引・ルーン倉庫可否は配布版により表記が異なる"]},
    "月光のポーション": {
        "kind": "消耗品（バフ）",
        "effect": "使用すると30分間、物理・魔法攻撃ダメージ+10%のバフがかかる。ユキダルマン族の特製ポーション等のバフとは重複しない。",
        "acquisition": "秘薬の箱・イベント報酬などで入手できる。",
        "trade": "取引不可、ルーン倉庫可",
        "sources": [{"name": "日本版公式イベント告知（月光のポーション）",
                     "url": "https://talesweaver.nexon.co.jp/notice/event.aspx?no=150069",
                     "type": "official"}]},
    "充填の秘薬": {
        "kind": "消耗品（バフ）",
        "effect": "使用すると1時間、全ステータス+20%のバフがかかる。ユキダルマン族の特製ポーション等のバフとは重複しない。",
        "acquisition": "秘薬の箱・イベント交換などで入手できる。",
        "trade": "取引不可、ルーン倉庫可",
        "sources": [{"name": "日本版公式イベント告知（充填の秘薬）",
                     "url": "https://talesweaver.nexon.co.jp/notice/event.aspx?no=150069",
                     "type": "official"}]},
    "迅速の秘薬": {
        "kind": "消耗品（バフ）",
        "effect": "使用すると2時間、全属性+15・移動速度+15のバフがかかる。ユキダルマン族の特製ポーション等のバフとは重複しない。",
        "acquisition": "秘薬の箱・イベント交換などで入手できる。",
        "trade": "取引不可、ルーン倉庫可",
        "sources": [{"name": "日本版公式イベント告知（迅速の秘薬）",
                     "url": "https://talesweaver.nexon.co.jp/notice/event.aspx?no=150069",
                     "type": "official"}]},
    "リノベーション成長支援ポーション": {
        "kind": "消耗品（バフ）",
        "effect": "使用すると様々なバフ効果が適用される。バフ濃縮液、エオスの雫、バフスクロール、退魔師の恵み、月光のポーション、祝福のポーション、充填の秘薬、迅速の秘薬、幸運の秘薬、イルミネーション祭りのドリンクとは同時使用できない。",
        "acquisition": "リノベーション記念育成支援イベントの毎日報酬・レベル達成報酬で、キャラクター名付きで支給される。",
        "trade": "取引不可、ルーン倉庫不可",
        "sources": [{"name": "日本版公式イベント告知（リノベーション成長支援ポーション）",
                     "url": "http://talesweaver.nexon.co.jp/notice/event.aspx?no=151485&p=8",
                     "type": "official"}],
        "gaps": ["効果数値・持続時間は公式告知で確認できず"]},
    "守護者のためのポーション": {
        "kind": "消耗品（バフ）",
        "effect": "使用すると1時間、攻撃力・全能力値+10%のバフがかかる。",
        "acquisition": "水曜日の異変「敏捷な武士ハゼ」クリア報酬で5個入手できる。",
        "sources": [{"name": "日本版公式告知（水曜日の異変）",
                     "url": "https://talesweaver.nexon.co.jp/notice/notice.aspx?no=148833",
                     "type": "official"}],
        "gaps": ["取引・ルーン倉庫可否は公式告知で確認できず"]},
    "迅速なライフポーション": {
        "kind": "消耗品",
        "acquisition": "水曜日の異変「忙しいハニービー」クリア報酬で50個入手できる。",
        "sources": [{"name": "日本版公式告知（水曜日の異変）",
                     "url": "https://talesweaver.nexon.co.jp/notice/notice.aspx?no=148833",
                     "type": "official"}],
        "gaps": ["効果は公式告知で確認できず（名称と個数のみ）"]},
    "祝福のポーション": {
        "kind": "消耗品（バフ）",
        "effect": "使用すると一定時間、全能力値+20のバフがかかる。",
        "acquisition": "出席・イベント報酬などで入手できる。",
        "trade": "取引不可、ルーン倉庫可",
        "sources": [{"name": "日本版公式告知（祝福のポーション）",
                     "url": "https://talesweaver.nexon.co.jp:443/notice/newest.aspx?no=148340",
                     "type": "official"}],
        "gaps": ["持続時間は公式告知で確認できず"]},
    "アビリティマジックルーレット": {
        "kind": "消耗品",
        "effect": "カテゴリー4アビリティアイテムの追加アビリティを、定められた複数種からランダムに再設定する消費アイテム。",
        "acquisition": "ランダム型宝箱の一般アイテム（3/5/10個）や出席報酬で入手できる。",
        "sources": [{"name": "日本版公式ランダム型宝箱ページ",
                     "url": "https://talesweaver.nexon.co.jp/itemshop/random02.aspx",
                     "type": "official"}],
        "gaps": ["取引・ルーン倉庫可否は公式で確認できず"]},
    "イザベルの秘法チケット": {
        "kind": "消耗品",
        "acquisition": "ランダム型宝箱の一般アイテム（3/5/10個）として入手できる。",
        "sources": [{"name": "日本版公式ランダム型宝箱ページ",
                     "url": "https://talesweaver.nexon.co.jp/itemshop/random02.aspx",
                     "type": "official"}],
        "gaps": ["用途・効果は公式で確認できず（一般アイテムリストに名称のみ）"]},
    "融合された気運": {
        "kind": "素材",
        "effect": "4次覚醒に必要な材料。",
        "acquisition": "宝箱クーポン交換やランダム型宝箱で入手できる。",
        "sources": [{"name": "日本版公式告知（融合された気運）",
                     "url": "https://talesweaver.nexon.co.jp/notice/notice.aspx?no=152184",
                     "type": "official"}]},
    "守護者の霊魂石": {
        "kind": "素材",
        "effect": "5次覚醒の材料。融合された守護者の霊魂石の合成材料にも使う。",
        "acquisition": "スフォルツェンドからのドロップや宝箱クーポン交換で入手できる。",
        "sources": [{"name": "日本版公式告知（守護者の霊魂石）",
                      "url": "https://talesweaver.nexon.co.jp/notice/notice.aspx?no=152184",
                      "type": "official"},
                     {"name": "守護者の霊魂石", "snapshot": "2026-11-04",
                      "type": "talewiki"}]},
    "スペシャルチェックポーション": {
        "kind": "消耗品",
        "effect": "使用するとHP/MP/SPが70%回復し、状態異常が回復してバフが付与される。",
        "acquisition": "スペシャル出席イベント報酬やイベント交換で入手できる。",
        "trade": "取引不可、ルーン倉庫可",
        "sources": [{"name": "日本版公式イベント告知（スペシャル出席）",
                     "url": "https://talesweaver.nexon.co.jp/notice/event.aspx?no=155107",
                     "type": "official"}],
        "gaps": ["付与バフの内容・持続時間は公式で確認できず"]},
    "青龍の如意宝珠": {
        "kind": "消耗品",
        "effect": "使用すると経験値100億を獲得できる。Lv310以上のみ使用でき、所持経験値が50億を超えていると使用できない。",
        "acquisition": "スペシャル出席報酬やイベント交換・参加報酬で入手できる。",
        "trade": "取引不可、ルーン倉庫可",
        "sources": [{"name": "日本版公式イベント告知（青龍の如意宝珠）",
                     "url": "https://talesweaver.nexon.co.jp/notice/event.aspx?no=155107",
                     "type": "official"}]},
    "迅速ポーション": {
        "kind": "消耗品（バフ）",
        "effect": "使用すると2時間、全属性+15・移動速度+15のバフがかかる。",
        "acquisition": "イベント交換・出席報酬で入手できる。",
        "trade": "取引不可、ルーン倉庫可",
        "sources": [{"name": "日本版公式イベント告知（迅速ポーション）",
                     "url": "https://talesweaver.nexon.co.jp/notice/event.aspx?no=154684",
                     "type": "official"}]},
    "救援の秘薬": {
        "kind": "消耗品",
        "effect": "使用すると、同じマップ内のチームメンバー全員をHP100%で復活させる。",
        "acquisition": "イベント交換・出席報酬で入手できる。",
        "trade": "取引不可、ルーン倉庫可",
        "sources": [{"name": "日本版公式イベント告知（救援の秘薬）",
                     "url": "https://talesweaver.nexon.co.jp/notice/event.aspx?no=154684",
                     "type": "official"}]},
    "保護の秘薬": {
        "kind": "消耗品（バフ）",
        "effect": "使用すると30分間、ダメージ減少(秘薬)+10%・移動速度+5のバフがかかる。",
        "acquisition": "イベント交換・出席報酬で入手できる。",
        "trade": "取引不可、ルーン倉庫可",
        "sources": [{"name": "日本版公式イベント告知（保護の秘薬）",
                     "url": "https://talesweaver.nexon.co.jp/notice/event.aspx?no=154684",
                     "type": "official"}]},
    "ELSOの包み": {
        "kind": "消耗品",
        "effect": "100,000ポイント版は、使用するとELSO 100,000ポイントを獲得できる。",
        "acquisition": "スペシャル出席報酬や記念プレゼントで入手できる。",
        "trade": "取引不可、ルーン倉庫可",
        "sources": [{"name": "日本版公式イベント告知（ELSOの包み）",
                     "url": "https://talesweaver.nexon.co.jp/notice/event.aspx?no=155107",
                     "type": "official"}]},
    "エクリプスコア材料箱": {
        "kind": "消耗品（ボックス）",
        "effect": "使用するとコアの粉2,000個と結晶50個を獲得できる。",
        "acquisition": "スペシャル出席報酬やイベント交換・参加報酬で入手できる。",
        "trade": "取引不可、ルーン倉庫不可",
        "sources": [{"name": "日本版公式イベント告知（エクリプスコア材料箱）",
                     "url": "https://talesweaver.nexon.co.jp/notice/event.aspx?no=155107",
                     "type": "official"}]},
}
# 現行コンテンツ素材・入場系（P0残り）。事実は後段の調査結果で上書き・追加する。
P0_NAMES = [
    "感情のコアの欠片", "感情のコアの結晶", "コアの粉", "コアの結晶",
    "輝く強化の石", "デモニック装備強化の石", "真・デモニック装備強化の石",
    "ゴルモダフの欠片", "精霊の神殿入場券", "エタの意志レベルアップボックス",
    "月の鉱物の原石", "月光の粉", "プシーキーの破片 - 破壊",
    "プシーキーの破片 - 導き", "セイクリッドコイン(武器)",
    "エタインクリ呪文書", "エンチャント強化呪文書", "祝福の粉",
    "ペット復活スクロール", "マスタークラウンシーズン券",
    "インペリアルクラウンシーズン券", "挑戦課題スタンプボックス",
    "エターナルケーブ報酬ボックス", "異空間のコイン",
    "凝縮された異空間のコイン", "絶対君主の宝箱", "自然の結晶",
    "浄化のポーション", "喪失の欠片", "怨嗟の魂の欠片", "聖なる欠片",
    "二の丸への再入場券", "遠隔マジックルーレット利用券",
    "スペシャル出席チェックバフ", "出席チャージスクロール",
    "高級師匠の紋章", "レアと経験の心臓", "神秘の採掘地追加入場券",
    "ネニャフル学院鎧ボックス",
]



# P0現行コンテンツ素材・入場系（2026-12-22調査。公式・既存知識の範囲のみ）
def _src(name, url=None):
    d = {"name": name, "type": "official" if url else "talewiki"}
    if url:
        d["url"] = url
    else:
        d["snapshot"] = "2026-11-04"
    return d

P0_FACTS.update({
    "感情のコアの欠片": {"kind": "素材",
        "effect": "ゆがんだ村「ユキダルマン族の長」で、感情のコアの結晶（感情ごとに4個、合計20個）、セイクリッドコイン袋8個、錬金術師の試験管114個（累積2回まで）、錬金術師のエーテル注射器204個（累積2回まで）と交換できる。",
        "acquisition": "感情隔離室の隔離室をクリアするごとに、その感情の欠片1個を獲得できる（隔離室ごとに週3回まで）。完走できなくてもクリア分は残る。",
        "trade": "取引不可、ルーン倉庫不可",
        "sources": [_src("公式「感情隔離室」実装のお知らせ（2026-12-22）", "http://talesweaver.nexon.co.jp/notice/newest.aspx?no=155162&p=1")]},
    "感情のコアの結晶": {"kind": "素材",
        "effect": "ユキダルマン族の長で、継承の結晶体（武器、盾）27個、継承の結晶体（防具）23個、ギャラクシーストーン21個（4週間に1回）、エオニス・ラピス13個、エーテルオーブ21個（累積1回まで）、設計者の指輪70個（累積1回まで）と交換できる。交換品はテイルズID帰属。",
        "acquisition": "感情のコアの欠片を感情ごとに4個、合計20個と交換する。",
        "trade": "取引不可、ルーン倉庫不可",
        "sources": [_src("公式「感情隔離室」実装のお知らせ（2026-12-22）", "http://talesweaver.nexon.co.jp/notice/newest.aspx?no=155162&p=1")]},
    "コアの粉": {"kind": "素材",
        "effect": "各コアの強化・進化素材の総称。実際はアビスコアの粉、エクリプスコアの粉、ルビコナコアの粉、テシスコアの粉など接頭辞付きで存在する。ソウルリンクのコア転移増加にも消費する。",
        "acquisition": "テシスコアダンジョン報酬などで入手できる（マーキュリアル／アビスはTP未使用4,000・TP使用40,000、エクリプスはTP未使用1,200・TP使用12,000）。",
        "sources": [_src("日本版公式2026年6月17日アップデート", "https://talesweaver.nexon.co.jp/notice/newest.aspx?no=155031")]},
    "コアの結晶": {"kind": "素材",
        "effect": "コア強化・進化、ソウルリンク転移増加の上位素材の総称。実際は接頭辞付きで存在する。",
        "acquisition": "テシスコアダンジョン報酬などで入手できる（マーキュリアル／アビスはTP未使用200・TP使用2,000、エクリプスはTP未使用60・TP使用600）。",
        "sources": [_src("日本版公式2026年6月17日アップデート", "https://talesweaver.nexon.co.jp/notice/newest.aspx?no=155031")]},
    "輝く強化の石": {"kind": "素材",
        "effect": "+12以上の装備強化に使う。+12以降は失敗しても強化値が下がらない。継承には使えない。",
        "acquisition": "ELSO商店（ルーンの庭園「トードー」）で1,125ELSOで購入できる。神鳥の塒ボス報酬でも入手できる。",
        "sources": [_src("日本版公式2025年12月23日アップデート", "http://talesweaver.nexon.co.jp/notice/update.aspx?no=154901&p=3")]},
    "デモニック装備強化の石": {"kind": "素材",
        "effect": "デモニック装備の補正強化に使う唯一の強化手段。失敗しても装備は破損しない。",
        "acquisition": "プラバ前哨基地NPC「ジェリ」購入の「ビアヌの痕跡」でデモニック装備を分解して獲得できる。",
        "sources": [_src("プラバ前哨基地")]},
    "真・デモニック装備強化の石": {"kind": "素材",
        "effect": "デモニック装備の強化に使う。無印より成功確率が高い。",
        "acquisition": "ベリネンルミの共通レアドロップで入手できる。",
        "sources": [_src("プラバ前哨基地")]},
    "ゴルモダフの欠片": {"kind": "素材",
        "effect": "プラバ前哨基地NPC「エイレル」でインファーナル素材と交換できる。",
        "acquisition": "ベリネンルミのボス「ゴルモダフ」のレアドロップで入手できる。",
        "sources": [_src("プラバ前哨基地")],
        "gaps": ["交換に必要な欠片数は確認できず"]},
    "精霊の神殿入場券": {"kind": "消耗品",
        "effect": "チャプター外伝3と通過儀礼をスキップして精霊の神殿へ侵入できる。",
        "acquisition": "ELSO商店で10ELSOで購入できる（キャラクターごとに1個）。",
        "sources": [_src("ELSO商店")]},
    "エタの意志レベルアップボックス": {"kind": "消耗品（ボックス）",
        "effect": "開封すると経験の聖水1個とルイナ・ジェネロノーマルボックス1個を獲得できる。",
        "acquisition": "挑戦課題・毎日課題のダンジョンカテゴリ報酬で入手できる。",
        "sources": [_src("挑戦課題")]},
    "月の鉱物の原石": {"kind": "素材",
        "effect": "クエスト「[エクリプス装備素材] 加工された月の鉱物」で鑑定し、加工された月の鉱物にする材料。",
        "acquisition": "エクリプスコアマスターダンジョン（ライコス／ティロロス）報酬で1個入手できる。異界の峡谷防衛戦の確率報酬にも含まれる。",
        "sources": [_src("日本版公式2024年8月28日アップデート", "http://talesweaver.nexon.co.jp/notice/newest.aspx?no=153528")]},
    "月光の粉": {"kind": "素材",
        "effect": "加工された月の鉱物の鑑定クエストで200個消費する。",
        "acquisition": "エクリプスコアマスターダンジョン報酬で300〜600個入手できる。マティア「祈願の箱」でも入手できる。",
        "sources": [_src("日本版公式2024年8月28日アップデート", "http://talesweaver.nexon.co.jp/notice/newest.aspx?no=153528")]},
    "プシーキーの破片 - 破壊": {"kind": "素材",
        "effect": "アクィルス武器への進化素材（例：双剣メイン2個、片手武器系4個）。",
        "acquisition": "マーキュリアル洞窟「古代種族の宝箱」や、ビスムト2個との交換（NPCキキ、リンゴの島）で入手できる。",
        "sources": [_src("プシーキーの破片")]},
    "プシーキーの破片 - 導き": {"kind": "素材",
        "effect": "アクィルス盾（Sub武器）への進化素材（例：双剣Sub2個、クリスタル4個）。",
        "acquisition": "マーキュリアル洞窟「古代種族の宝箱」や、ビスムト2個との交換（NPCキキ、リンゴの島）で入手できる。",
        "sources": [_src("プシーキーの破片")]},
    "セイクリッドコイン(武器)": {"kind": "素材",
        "effect": "セイクリッド武器への交換素材（例：†セイクリッドアックスに50個）。",
        "acquisition": "クリムゾントローブの抽選対象。セイクリッドコイン袋からも入手できる。",
        "sources": [_src("セイクリッドコイン")]},
    "エタインクリ呪文書": {"kind": "素材",
        "effect": "エタレベル条件付き装備のエタインクリ材料。1回1個消費し、成功率1%。失敗しても装備は破壊されないが材料は消費する。",
        "acquisition": "フォレスト（ルーンの庭園）で2億SEED、トードーで3万ELSO、ルイノの「エタインクリ袋」46,800TPで100個入手できる。",
        "sources": [_src("日本版公式2025年12月23日アップデート", "http://talesweaver.nexon.co.jp/notice/update.aspx?no=154901&p=3")]},
    "エンチャント強化呪文書": {"kind": "素材",
        "sources": [_src("装備強化")],
        "gaps": ["現行入手経路・用途は確認できず（過去のランダム型宝箱構成品）"]},
    "祝福の粉": {"kind": "素材",
        "effect": "エンチャント祝福値を98%に設定できる。祝福値100%で次回エンチャントが確定成功する。",
        "sources": [_src("装備強化")],
        "gaps": ["現行入手経路は確認できず（過去のランダム型宝箱構成品）"]},
    "ペット復活スクロール": {"kind": "消耗品",
        "effect": "瀕死状態のペットを復活させる。",
        "acquisition": "課金アイテムとして購入できる。",
        "sources": [_src("ペット")],
        "gaps": ["現行ショップ価格は公式で未確認"]},
    "マスタークラウンシーズン券": {"kind": "消耗品",
        "effect": "クラウンシーズン中の1週間、マーキュリアル洞窟・ルミナス・アビスダンジョンの入場回数が追加で1回増加する。",
        "acquisition": "クラウンシステムで評価「マスタークラウン」到達時の基本報酬。",
        "sources": [_src("クラウン")]},
    "インペリアルクラウンシーズン券": {"kind": "消耗品",
        "effect": "クラウンシーズン中の1週間、マーキュリアル洞窟・ルミナス・アビスに加え、エクリプスダンジョンの入場回数も追加で1回増加する。",
        "acquisition": "クラウンシステムで評価「インペリアルクラウン」到達時の基本報酬。",
        "sources": [_src("クラウン")]},
    "挑戦課題スタンプボックス": {"kind": "消耗品（ボックス）",
        "effect": "開封すると「たいへんよくできましたッピ」1個と挑戦課題完了スタンプ10個を獲得できる。",
        "acquisition": "挑戦課題報酬で入手できる。",
        "sources": [_src("挑戦課題")]},
    "エターナルケーブ報酬ボックス": {"kind": "消耗品（ボックス）",
        "effect": "開封するとアクィルス装備素材各種、共通スキル(オーグメント)、融合された気運、プシーキーの残骸、謎の鉱物などを獲得できる。",
        "acquisition": "エターナルケーブでボスを退治して入手できる。",
        "sources": [_src("エターナルケーブ")]},
    "異空間のコイン": {"kind": "素材",
        "effect": "期間限定イベント「異空間の旅行日誌」のイベントショップで各種アイテムと交換できる（例：輝く強化の石500個）。",
        "acquisition": "イベントの毎日／週間ミッション報酬で入手できる。",
        "sources": [_src("日本版公式イベント告知「異空間の旅行日誌」", "http://talesweaver.nexon.co.jp/notice/event.aspx?no=155102")],
        "gaps": ["現在開催中かは確認できず"]},
    "凝縮された異空間のコイン": {"kind": "素材",
        "effect": "凝縮コイン専用イベントショップで上位報酬と交換できる。",
        "acquisition": "異空間のコイン交換で入手するボックスから獲得できる。",
        "sources": [_src("日本版公式イベント告知「異空間の旅行日誌」", "http://talesweaver.nexon.co.jp/notice/event.aspx?no=155102")]},
    "絶対君主の宝箱": {"kind": "消耗品（ボックス）",
        "acquisition": "アークロン要塞フィールドボス「アーカン」討伐報酬。与ダメージで開封数が変わる。",
        "sources": [_src("アークロン要塞")],
        "gaps": ["開封報酬の中身は確認できず"]},
    "自然の結晶": {"kind": "その他",
        "effect": "プシーキー迷宮（シルバンマップ）の進行オブジェクト。破壊すると塞がれた通路が開放され先へ進める。",
        "sources": [_src("プシーキー迷宮")]},
    "浄化のポーション": {"kind": "消耗品",
        "effect": "ティルカルラグ「アザグ救出」区間でアザグに使用して浄化度を60%以上にし、味方NPC化して誘導する。",
        "acquisition": "区間のスタート地点に落ちているものを拾う。",
        "sources": [_src("ティルカルラグ")]},
    "喪失の欠片": {"kind": "素材",
        "effect": "エタの意志活性化の必須条件の一つで、所持が必要。",
        "acquisition": "喪失の島の侵入クエストで取得できる。",
        "sources": [_src("エタの意志")]},
    "怨嗟の魂の欠片": {"kind": "素材",
        "effect": "鬼哭の城二の丸装備専用の強化剤。通常の強化剤は使用できない。",
        "acquisition": "鬼哭の城二の丸の葛篭から出現する（開封に葛篭の鍵が必要）。",
        "sources": [_src("鬼哭の城")]},
    "聖なる欠片": {"kind": "素材",
        "effect": "女神の涙とともに、ボスモンスターから受ける異常効果を防ぐ。",
        "acquisition": "プラバ前哨基地NPC「ジェリ」から購入できる。",
        "sources": [_src("プラバ前哨基地")],
        "gaps": ["価格は確認できず"]},
    "二の丸への再入場券": {"kind": "消耗品",
        "effect": "1日1回の鬼哭の城二の丸挑戦制限を受けずに入場できる。公式名は「鬼哭の城 二の丸への再入場券」。",
        "acquisition": "鬼哭の城二の丸の葛篭から一定確率で入手できる。",
        "sources": [_src("鬼哭の城")]},
    "遠隔マジックルーレット利用券": {"kind": "消耗品",
        "effect": "どこでも旧形式マジックルーレットを利用できる券。",
        "sources": [_src("装備強化")],
        "gaps": ["現行入手経路は確認できず"]},
})



P0_FACTS.update({
    "スペシャル出席チェックバフ": {"kind": "消耗品（バフ）",
        "acquisition": "スペシャル出席チェックイベントの報酬として入手できる。",
        "sources": [_src("スペシャル出席チェック")],
        "gaps": ["効果数値・持続時間は公式で確認できず"]},
    "出席チャージスクロール": {"kind": "消耗品",
        "acquisition": "スペシャル出席チェックイベントの報酬として入手できる。",
        "sources": [_src("スペシャル出席チェック")],
        "gaps": ["効果は公式で確認できず"]},
    "レアと経験の心臓": {"kind": "消耗品",
        "acquisition": "スペシャル出席チェックイベントの報酬（7日目以降）として入手できる。",
        "sources": [_src("スペシャル出席チェック")],
        "gaps": ["効果は公式で確認できず"]},
    "神秘の採掘地追加入場券": {"kind": "消耗品",
        "effect": "神秘の採掘地へ追加で入場できる。",
        "acquisition": "スペシャル出席チェックイベントの報酬（7日目以降）として入手できる。",
        "sources": [_src("スペシャル出席チェック")]},
    "ネニャフル学院鎧ボックス": {"kind": "消耗品（ボックス）",
        "acquisition": "スペシャル出席チェックイベントの報酬（7日目以降）として入手できる。",
        "sources": [_src("スペシャル出席チェック")],
        "gaps": ["中身は公式で確認できず"]},
    "高級師匠の紋章": {"kind": "素材",
        "acquisition": "スペシャル出席チェックイベントの報酬（4日目偶数週）として入手できる。",
        "sources": [_src("スペシャル出席チェック")],
        "gaps": ["用途は公式で確認できず"]},
})


# gaps51調査（2026-12-22、gaps51-research-2026-12-22.md）で確定した事実。
# ○10件はgaps解消、△7件は一部確定、×6件は調べた範囲と理由をgapsに明示。
P0_FACTS.update({
    "アビリティマジックルーレット": {"kind": "消耗品",
        "effect": "カテゴリー4アビリティアイテムの追加アビリティを、定められた複数種からランダムに再設定する消費アイテム。",
        "acquisition": "ランダム型宝箱の一般アイテム（3/5/10個）や出席報酬で入手できる。",
        "trade": "宝箱版は交換取引可・ルーン倉庫可・TOM取引可（配布版には取引不可の例あり）",
        "sources": [_src("日本版公式告知（宝箱「月冴蒼穹」）", "https://talesweaver.nexon.co.jp:443/notice/newest.aspx?no=154592&p=1")]},
    "エオスの雫": {"kind": "消耗品（バフ）",
        "effect": "使用すると60分間、モンスター討伐時の獲得経験値が2倍になる。ユキダルマン族の特製ポーション等のバフとは重複しない。",
        "acquisition": "イベントコイン交換・出席報酬などで入手できる。",
        "trade": "イベント配布版は取引不可・ルーン倉庫不可（期限は配布ごとに異なる）",
        "sources": [_src("日本版公式イベント告知（エオスの雫）", "https://talesweaver.nexon.co.jp/notice/event.aspx?no=149237")]},
    "バフ濃縮液": {"kind": "消耗品（バフ）",
        "effect": "使用すると2時間、攻撃力+10%・クリティカル確率+10%・全能力値+10%のバフがかかる。ユキダルマン族の特製ポーション等のバフとは重複しない。",
        "acquisition": "イベント交換・出席報酬などで入手できる。",
        "trade": "取引不可（ルーン倉庫可否は配布版により異なる）",
        "sources": [_src("日本版公式イベント告知（バフ濃縮液）", "https://talesweaver.nexon.co.jp/notice/event.aspx?no=149607")]},
    "ゴルモダフの欠片": {"kind": "素材",
        "effect": "プラバ前哨基地NPC「エイレル」で対象アイテムと1:1で交換できる。欠片を所持していないと交換メニューは出ない。",
        "acquisition": "ベリネンルミのボス「ゴルモダフ」から一定確率で入手できる。",
        "sources": [_src("日本版公式告知（プラバ前哨基地）", "http://talesweaver.nexon.co.jp/notice/notice.aspx?no=149519&p=37")],
        "gaps": ["交換対象アイテム一覧は公式告知では画像のため対象名は未読"]},
    "スペシャル出席チェックバフ": {"kind": "消耗品（バフ）",
        "effect": "使用すると1時間、攻撃ダメージ(一般)+10%・ダメージ減少(一般)+10%・経験値獲得量+100%のバフがかかる。",
        "acquisition": "スペシャル出席チェックイベントの報酬として入手できる。",
        "sources": [_src("日本版公式告知（スペシャル出席）", "http://talesweaver.nexon.co.jp/notice/newest.aspx?no=155107&p=2")]},
    "ネニャフル学院鎧ボックス": {"kind": "消耗品（ボックス）",
        "effect": "使用するとメイル／スーツ／ローブ／ライトアーマーから1つ、続いて突き／斬り／魔法攻撃力から能力値1つを選択できる。選択能力値にエンチャント(+90まで)可、強化(+10)付与、属性付与・インクリ・転移可。装備は無期限・Lv310以上。",
        "acquisition": "スペシャル出席チェックイベントの報酬（84日目・119日目）として入手できる。",
        "trade": "ボックスは取引不可・クラブ倉庫不可・ルーン倉庫可",
        "sources": [_src("日本版公式イベント告知（スペシャル出席）", "https://talesweaver.nexon.co.jp/notice/event.aspx?no=155107")]},
    "レアと経験の心臓": {"kind": "消耗品",
        "effect": "使用すると経験の心臓1個と幸運の心臓1個を獲得できる（テイルズID帰属）。",
        "acquisition": "スペシャル出席チェックイベントの報酬（7日目以降）として入手できる。",
        "trade": "取引不可・ルーン倉庫不可（出席報酬版）",
        "sources": [_src("日本版公式告知（スペシャル出席）", "http://talesweaver.nexon.co.jp/notice/newest.aspx?no=155107&p=3")]},
    "出席チャージスクロール": {"kind": "消耗品",
        "effect": "スペシャル出席イベントで出席できなかった日を1回分チャージして報酬を受け取れる。チャージできる日がない場合はスペシャルチェックポーション100個と交換できる。",
        "acquisition": "スペシャル出席チェックイベントで入手できる（現行版は合計17個）。",
        "trade": "取引不可、ルーン倉庫可",
        "sources": [_src("日本版公式イベント告知（スペシャル出席）", "http://talesweaver.nexon.co.jp/notice/event.aspx?no=155107&p=1")]},
    "異空間のコイン": {"kind": "素材",
        "effect": "期間限定イベント「異空間の旅行日誌」のイベントショップで各種アイテムと交換できた（例：輝く強化の石500個）。直近の開催は2026-10-28に終了し、使用期限は2026-11-04までだった。",
        "acquisition": "イベントの毎日／週間ミッション報酬で入手できた。",
        "sources": [_src("日本版公式告知（異空間の旅行日誌終了）", "http://talesweaver.nexon.co.jp/notice/newest.aspx?no=155127&p=2")]},
    "高級師匠の紋章": {"kind": "消耗品（バフ）",
        "effect": "使用すると216分間、獲得経験値とレアドロップ率が1.8倍になる。",
        "acquisition": "スペシャル出席チェックイベントの報酬（4日目偶数週）として入手できる。",
        "trade": "取引不可、ルーン倉庫不可",
        "sources": [_src("日本版公式イベント告知（高級師匠の紋章）", "https://talesweaver.nexon.co.jp/notice/event.aspx?no=154656")]},
    "エンチャント強化呪文書": {"kind": "素材",
        "effect": "エンチャント成功時に上昇する能力値の確率を補正し、高い数値が出やすくなる。複数使用で効果が増える。成功確率自体は上げない。",
        "trade": "交換取引不可、ルーン倉庫可、TOM取引不可",
        "sources": [_src("日本版公式告知（エンチャント強化呪文書）", "https://talesweaver.nexon.co.jp:443/notice/notice.aspx?no=148884")],
        "gaps": ["現行入手経路は2025〜2026年の宝箱構成に記載がなく未確認（公式検索済み）"]},
    "祝福の粉": {"kind": "素材",
        "effect": "エンチャント可能な装備に使用するとエンチャント祝福値を98%にする。祝福値100%で次回エンチャントが確定成功する。",
        "trade": "交換取引可、ルーン倉庫可",
        "sources": [_src("日本版公式告知（祝福の粉）", "https://talesweaver.nexon.co.jp/notice/notice.aspx?no=149330&p=49")],
        "gaps": ["現行入手経路は2026年の宝箱構成で確認できず未確認（公式検索済み）"]},
    "遠隔マジックルーレット利用券": {"kind": "消耗品",
        "effect": "どこでもマジックルーレットを利用できる券。通常より利用料金が安い。",
        "sources": [_src("日本版公式告知（遠隔マジックルーレット利用券）", "https://talesweaver.nexon.co.jp:443/notice/notice.aspx?no=148884")],
        "gaps": ["現行入手経路は2017年以降の公式記載がなく未確認（公式検索済み）"]},
    "イザベルの秘法チケット": {"kind": "消耗品",
        "acquisition": "ランダム型宝箱の一般アイテム（3/5/10個）として入手できる。",
        "sources": [_src("日本版公式ランダム型宝箱ページ", "https://talesweaver.nexon.co.jp/itemshop/random02.aspx")],
        "gaps": ["用途・効果は公式説明がなく未確認（公式・ウェブ検索済み。ゲーム内アイテム説明の実測が必要）"]},
    "ペット復活スクロール": {"kind": "消耗品",
        "effect": "瀕死状態のペットを復活させる。",
        "acquisition": "課金アイテムとして購入できる。",
        "sources": [_src("ペット")],
        "gaps": ["現行ショップ価格は公式で未確認（旧400NPのみ。ゲーム内ショップ実測が必要）"]},
    "守護者のためのポーション": {"kind": "消耗品（バフ）",
        "effect": "使用すると1時間、攻撃力・全能力値+10%のバフがかかる。",
        "acquisition": "水曜日の異変「敏捷な武士ハゼ」クリア報酬で5個入手できる。",
        "sources": [_src("日本版公式告知（水曜日の異変）", "https://talesweaver.nexon.co.jp/notice/notice.aspx?no=148833")],
        "gaps": ["取引・ルーン倉庫可否は公式記載がなく未確認（公式検索済み。ゲーム内実測が必要）"]},
    "絶対君主の宝箱": {"kind": "消耗品（ボックス）",
        "acquisition": "アークロン要塞フィールドボス「アーカン」討伐報酬。与ダメージで開封数が変わる。",
        "sources": [_src("アークロン要塞")],
        "gaps": ["開封報酬の中身は公式・ウェブとも該当記載がなく未確認（検索済み。表記ゆれの再確認が必要）"]},
    "聖なる欠片": {"kind": "素材",
        "effect": "女神の涙とともに、ボスモンスターから受ける異常効果を防ぐ。2024年以降はトードーでSEED売却可能になった。",
        "acquisition": "プラバ前哨基地NPC「ジェリ」から購入できる。",
        "sources": [_src("日本版公式告知（聖なる欠片）", "http://talesweaver.nexon.co.jp/notice/notice.aspx?no=149519&p=37")],
        "gaps": ["販売価格・売却額は公式テキストに数値がなく未確認（公式検索済み。ゲーム内実測が必要）"]},
    "迅速なライフポーション": {"kind": "消耗品",
        "acquisition": "水曜日の異変「忙しいハニービー」クリア報酬で50個入手できる。",
        "sources": [_src("日本版公式告知（水曜日の異変）", "https://talesweaver.nexon.co.jp/notice/notice.aspx?no=148833")],
        "gaps": ["効果は公式説明がなく未確認（公式検索済み。ゲーム内実測が必要）"]},
})

P0_FACTS.update({
    "絶対君主の宝箱": {"kind": "消耗品（ボックス）",
        "effect": "基本報酬はELSOスクロール（50ポイント）15個とアビスコアボックス10個。確率報酬にELSOスクロール（10ポイント）8〜15個、経験の心臓、幸運の心臓、名誉の証（アークロン要塞守護者）、深淵のアビリティ、共通スキル（オーグメント）等が含まれる。",
        "acquisition": "アークロン要塞フィールドボス「アーカン」討伐報酬。与ダメージ量で開封数が1〜4個に変わる。",
        "sources": [_src("Monster/アーカン")],
        "gaps": ["各確率報酬の確率はクロール本文に記載がなく未確認"]},
    "スペシャルチェックポーション": {"kind": "消耗品",
        "effect": "使用するとHP/MP/SPが70%回復し、状態異常が回復してバフが付与される。",
        "acquisition": "スペシャル出席イベント報酬やイベント交換で入手できる。",
        "trade": "取引不可、ルーン倉庫可",
        "sources": [_src("日本版公式イベント告知（スペシャル出席）",
                         "https://talesweaver.nexon.co.jp/notice/event.aspx?no=155107")]},
})

# エオニス・ラピス精査（2026-12-22）: 破片交換だけの記述だと「帰属品のため
# 相場は存在しない」という誤答になる。取引可能なコンテンツ報酬由来と、
# 破片交換・課金箱由来のテイルズID帰属品を分けて持つ。相場は公式OMの
# NP建てとゲーム内SEED観測のみ（外部取引価格は使わない）。
P0_FACTS.update({
    "エオニス・ラピス": {
        "kind": "エタ成長素材",
        "reach": "主流層",
        "aliases": ["エオニス"],
        "summary": "エタの意志の突破に必要なレアアイテム（20→21で1個、40→41・60→61・80→81で各3個、90→91で5個）。アフェティリア等のコンテンツでのごく低確率の入手、課金箱、エオニス・ラピスの破片10,000個との交換などの経路がある。相場は約12万NP／約4,500億SEED（2026-12-10観測）。",
        "effect": [
            "エタの意志の突破素材。エタ20→21で1個、40→41・60→61・80→81で各3個、90→91で5個（設計者の指輪1個も必要）を使う。主流層の大半がエタ20〜40で止まる最大の金銭的関門で、突破自体に代替素材はない。",
            "相場は約12万NP／約4,500億SEED（2026-12-10観測、変動あり）。価格の物差しは1NP＝1円、10,000NP＝500億SEEDのため、円換算では約12万円、SEED換算の物差しでは約6,000億SEED相当になり、観測値と換算値には差がある。週間SEED上限は基本60億、ルミナの回廊で最大66億、個別枠28億のため、SEED観測値の約4,500億は基本上限の75週間分に相当する。入手経路の代替である破片交換・課金箱はテイルズID帰属品で市場へ回らず、取引可能な供給は低確率のコンテンツ報酬等に限られるため、高い部類のアイテムである。オープンマーケットの表示価格には販売希望価格の10%＋100NPの手数料が上乗せされ、売り手手取りと買い手支払額は約1割ずれる。2026年4〜5月の公式OM観測では115,600〜165,100NPの範囲で推移していたため、約12万NPはその範囲の下寄りと見られる。",
            "取引・帰属は入手経路で異なる。コンテンツ報酬ボックス由来には取引可能なものがあり（喜びの残像「喜びのレイティア報酬ボックス」由来は公式に取引可・ルーン倉庫可）、オープンマーケットのNP建てやSEED取引の相場が存在する。一方、エオニス・ラピスの破片10,000個との交換で獲得する分と、課金箱由来の分はテイルズID帰属で交換取引・TOM取引ができない。2026年12月2日以降、テイルズIDに帰属したエオニス・ラピスには「テイルズID帰属解除呪文書」を使用できず、破片交換で獲得した帰属品も解除できない。"],
        "acquisition": [
            "アフェティリアの報酬抽選対象としてごく低確率で入手できる（ノーマルの各ボスの持ち物袋、ハード報酬ボックス、EX宝箱）。",
            "エクリプスボス討伐戦の報酬で、わずかな確率で手に入る可能性がある。",
            "マティアの秘密空間の「祈願の箱」、最後の決戦の「偽・月の女王の軍の宝箱」、ルビコナ(Dungeon)・八色鳥の夢の報酬、ゆがんだ村ボス戦のレイティア／設計者報酬ボックス、喜びの残像の「喜びのレイティア報酬ボックス」など、現行コンテンツの報酬ボックスの抽選対象としてごく低確率で入手できる。",
            "エオニス・ラピスの破片10,000個との交換で1個入手できる。交換で獲得する分はテイルズID帰属で、帰属解除はできない。",
            "ランダム型宝箱（課金箱）のレア枠に入ることがある。例として「ゼリーキングボックス Ver.Ⅰ」（2026年12月2日〜12月22日販売）にはエオニス・ラピスや、エオニス・ラピス1個を獲得できるゼリーキングエオニス・ラピスボックスが入っていた。課金箱由来の分は交換取引・TOM取引不可で帰属解除もできない。確率は日本版では開示されていない。",
            "取引可能な分はオープンマーケット（NP建て）やSEED取引で購入できる。相場は約12万NP／約4,500億SEED（2026-12-10観測、変動あり）。"],
        "trade": "入手経路で異なる。コンテンツ報酬由来には取引可能なものがあり相場が存在する。破片交換・課金箱由来はテイルズID帰属で交換取引・TOM取引不可、2026-12-02以降は帰属解除も不可",
        "sources": [
            _src("日本版公式告知（喜びの残像・取引可の明記）", "http://talesweaver.nexon.co.jp/notice/notice.aspx?no=154957&p=3"),
            _src("日本版公式告知（2026年12月2日アップデート・帰属解除不可）", "http://talesweaver.nexon.co.jp/notice/newest.aspx?no=155147"),
            _src("日本版公式告知（ゼリーキングボックス Ver.Ⅰ）", "http://talesweaver.nexon.co.jp/notice/newest.aspx?no=155144"),
            _src("ミニゲーム/エクリプスダンジョン"),
            _src("エタの意志"),
            {"name": "PixelWatch提供の相場観測（2026-12-10、約12万NP／約4,500億SEED）",
             "type": "observation", "observed": "2026-12-10"}],
        "gaps": ["コンテンツ別のドロップ確率の公式数値は確認できず（ごく低確率まで）",
                 "相場は変動するため観測日付きの参考値として保持する"]},
    "エオニス・ラピスの破片": {
        "kind": "エタ成長素材",
        "reach": "主流層",
        "summary": "10,000個でテイルズID帰属のエオニス・ラピス1個と交換できる素材。ゆがんだ村ボス戦ハードのクリア報酬などで入手できる。",
        "effect": "10,000個集めるとエオニス・ラピス1個と交換できる。交換で獲得するエオニス・ラピスはテイルズID帰属で、2026年12月2日以降は帰属解除もできない。コンテンツ報酬等で入手する取引可能なエオニス・ラピスとは扱いが異なる。",
        "acquisition": [
            "ゆがんだ村ボス戦ハードのクリア報酬で入手できる（追従する喜び側で1〜10個、見つめる悲しみ側で5〜20個）。",
            "ルミナの回廊の回廊の印章商店で購入できる（1個500ポイントで10回まで、100個1,000印章で1回まで。取引不可・ルーン倉庫不可）。"],
        "trade": "回廊の印章商店で購入する分は取引不可・ルーン倉庫不可",
        "sources": [
            _src("エタの意志"),
            _src("日本版公式告知（2026年9月2日アップデート・回廊の印章商店）", "http://talesweaver.nexon.co.jp/notice/update.aspx?no=155082"),
            _src("日本版公式告知（2026年12月2日アップデート・帰属解除不可）", "http://talesweaver.nexon.co.jp/notice/newest.aspx?no=155147")]},
})

# gaps51精査（2026-12-22）: 誤抽出・重複・集約は実体にしない。
# 個別アイテムは索引P3側で実体化されるため、集約を消しても欠けない。
EXCLUDE_NAMES = {
    "(料理素材)ワイン", "(調合材料)ヒールP(小)",
    "000SEED ｢薬草採取場所(クリック)｣", "000Seed", "000seed ワイン",
    "†[スティンガー／スラッシャー／マジカ／ディヴァイン／アタッカー／マジックスラッシャー／アカド／オールラウンド]・オブ - [リストア／ディフェンシオ／スピーディー]",
    "†[スティンガー／スラッシャー／マジカ／ディヴァイン／アタッカー／マジックスラッシャー／アカド／オールラウンド]・オブ・アカド",
    "†プシーキーの〇〇",
    "†輝く隕石かけらx1変質したコアx10※素材はデリンセヒル/シオカンヘイム要塞のレアドロップにて取得※素材の一部は勲章交換でも取得可能",
    "のどあめ", "夜光草10個", "生命草10個", "～の結晶",
}
RENAME = {
    "エリドゥの破片の欠片": "エリドゥ合金の欠片",
    "スカルウォーリアーの角": "スカルウォーリアの角",
}
# 鮮度・入手が裏取れたものは現行として確定し、資料判定gapsを外す。
GAP_FACTS = {
    "かわいい魚": ("現行", "ハゼ・武士ハゼから漁獲できる。クエスト「あわてないあわてない」の必要アイテム。"),
    "イウェリドの預言書": ("現行", "デリンセヒル／シオカンヘイム要塞のレアドロップや勲章交換で入手できる。覚醒クエストの必要アイテムで、クラウンの名声ポイント交換リストにも載る。"),
    "カルセドニー": ("現行", "マーキュリアル洞窟の報酬などで入手できる。†プシーキーのAF作成材料。"),
    "ピンクダイアモンド": ("現行", "マーキュリアル洞窟の報酬などで入手できる。†プシーキーのAFアップグレード材料。"),
    "怠惰の石": ("現行", "レイジストーンゴーレムJrから入手できる。2次覚醒の必要アイテムで、クラウンの名声ポイント交換リストにも載る。"),
    "河童のくちばし": ("現行", "山麓の竹薮の河童から入手できる。クエスト「瀬のおつかい」の必要アイテム。"),
    "洞窟苔": ("現行", "デリンセヒル（一般フィールド）で採集できる（採集Lv5）。採集スキルクエストの必要アイテム。"),
    "混沌の酒": ("現行", "エマージェンシーアレネから入手できる。2次覚醒の必要アイテムで、クラウンの名声ポイント交換リストにも載る。"),
    "猛魚": ("現行", "イジワルから漁獲できる（餌は派手な魚）。クエスト「あわてないあわてない」の必要アイテム。"),
    "エリドゥ合金の欠片": ("現行", "アカドラト251階以上クリアボーナスなどで入手できる。正式名はエリドゥ合金の欠片。"),
    "スカルウォーリアの角": ("現行", "スカルウォーリアから入手できる。†粗悪な文様の材料。"),
}
# 裏が取れず残すgapsは、調べた範囲と理由を明示する。
GAP_REASONS = {
    "チョコボール": "現行入手経路は公式・VIP Wiki・クロール本文で確認できず（言及は料理材料と旧バレンタイン報酬のみ。検索済み）",
    "チョコレートケーキ": "現行入手経路は公式・VIP Wiki・クロール本文で確認できず（言及は料理材料・旧バレンタイン報酬・好感度リストのみ。検索済み）",
    "板チョコレート": "現行入手経路は公式・VIP Wiki・クロール本文で確認できず（言及は料理材料と旧バレンタイン報酬のみ。検索済み）",
    "泥玉": "入手経路は公式・VIP Wiki・クロール本文で確認できず（言及は料理材料1件のみ。検索済み）",
    "スペシャルチェックポーション": "付与バフの公式明記は「バフ付与」までで内容・持続は未確認（公式検索済み。クロール本文では20秒間・2秒ごとに最大HP10%回復とされる）",
    "リノベーション成長支援ポーション": "効果数値・持続時間は公式告知に明記がなく未確認（公式検索済み。クロール本文では素ステータス割合+50%枠とされる）",
    "祝福のポーション": "持続時間の公式明記は「一定時間」までで未確認（公式検索済み。クロール本文では30分とされる）",
    
}

def norm(s):
    s = (s or "").replace("Ｐ", "P").replace("ｐ", "p")
    s = re.sub(r"[\s　]+", "", s)
    return s.lstrip("†")


def canonical(name):
    n = (name or "").strip()
    n = re.sub(r"[×x]\d+$", "", n).strip()
    n = n.replace("Ｐ", "P")
    return n


def esc(t):
    return html.escape(str(t), quote=True)


def clean_sentence(t):
    t = html.unescape(t or "")
    t = re.sub(r"\s+", " ", t).strip(" ・")
    if not t:
        return ""
    parts = [p.strip() for p in re.split(r"(?<=。)", t)
             if p.strip() and not any(f in p for f in FORBIDDEN)]
    t = "".join(parts).strip()
    if any(f in t for f in FORBIDDEN):
        return ""
    return t[:400]


def load_json(path, default=None):
    p = Path(path)
    if not p.exists():
        return default
    return json.loads(p.read_text(encoding="utf-8"))


def existing_items():
    """既存item実体（本スクリプト生成分を除く）の norm名 -> 実体名。"""
    out = {}
    for f in sorted(ITEM_DIR.glob("*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        e = d.get("entity") or {}
        if not e.get("name") or e.get("missingItemRestored"):
            continue
        out[norm(e["name"])] = e["name"]
        for a in e.get("aliases") or []:
            out.setdefault(norm(a), e["name"])
    return out


def own_files():
    out = set()
    for f in ITEM_DIR.glob("*.json"):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if (d.get("entity") or {}).get("missingItemRestored"):
            out.add(f.with_suffix(".html").name)
    return out


def view_corpus():
    """既存知識ビュー本文（本スクリプト生成分と一覧を除く）。言及判定用。"""
    own = own_files()
    parts = []
    for f in sorted(VIEWS.rglob("*.html")):
        if f.name == "index.html":
            continue
        if f.parent == ITEM_DIR and f.name in own:
            continue
        parts.append(f.read_text(encoding="utf-8", errors="ignore"))
    return "\n".join(parts)


def _text_of(fragment):
    fragment = re.sub(r"<br\s*/?>", "、", fragment or "", flags=re.I)
    fragment = re.sub(r"</(p|li|tr|div|h\d)>", "\n", fragment, flags=re.I)
    fragment = re.sub(r"</t[dh]>", " | ", fragment, flags=re.I)
    fragment = re.sub(r"<[^>]+>", "", fragment)
    fragment = html.unescape(fragment)
    lines = [re.sub(r"\s+", " ", ln).strip(" |") for ln in fragment.split("\n")]
    return [ln for ln in lines if ln]


def _clean_line(line, limit=300):
    line = re.sub(r"\s+", " ", html.unescape(line or "")).strip()
    if not line or any(f in line for f in FORBIDDEN):
        return ""
    return line[:limit]


def extract_body(body_html):
    """クロール本文（再構成済み記事HTML）から構造抽出する。

    戻り値: (summary, basic_rows, performance_rows, acquisitions,
             extra_sections[(見出し, [行...])])
    旧情報・不足情報の注記を含む行は表示対象から外す（内部保持は
    元シャード側に残る）。数値は本文にあるものだけを使う。
    """
    body_html = body_html or ""
    summary = ""
    m = re.search(r'<p class="tw-editorial-summary">(.*?)</p>',
                  body_html, re.S)
    if m:
        summary = _clean_line(" ".join(_text_of(m.group(1))), 400)
    basic_rows, performance_rows, acquisitions, extra = [], [], [], []
    # h2 セクション分割
    parts = re.split(r"<h2[^>]*>(.*?)</h2>", body_html, flags=re.S)
    # parts[0] は冒頭、以降 [見出し, 本文, 見出し, 本文, ...]
    for i in range(1, len(parts) - 1, 2):
        heading = _clean_line(" ".join(_text_of(parts[i])), 80)
        frag = parts[i + 1]
        if not heading:
            continue
        rows = []
        for dt, dd in re.findall(
                r"<dt[^>]*>(.*?)</dt>\s*<dd[^>]*>(.*?)</dd>", frag, re.S):
            k = _clean_line(" ".join(_text_of(dt)), 60)
            v = _clean_line("、".join(_text_of(dd)), 300)
            if k and v and [k, v] not in rows:
                rows.append([k, v])
        items = []
        for li in re.findall(r"<li[^>]*>(.*?)</li>", frag, re.S):
            t = _clean_line(" ".join(_text_of(li)), 300)
            if t and t not in items:
                items.append(t)
        paras = []
        if not rows and not items:
            for p in re.findall(r"<p[^>]*>(.*?)</p>", frag, re.S):
                t = _clean_line(" ".join(_text_of(p)), 400)
                if t and t != summary and t not in paras:
                    paras.append(t)
            # 表形式（旧一覧ページ等）は行テキストを上限付きで保持
            if not paras:
                for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", frag, re.S):
                    cells = [_clean_line(" ".join(_text_of(c)), 120)
                             for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>",
                                                 tr, re.S)]
                    cells = [c for c in cells if c]
                    if cells:
                        line = " | ".join(cells)[:300]
                        if line not in paras:
                            paras.append(line)
        if heading == "基本情報":
            basic_rows.extend(r for r in rows if r not in basic_rows)
            extra_lines = items + paras
            if extra_lines:
                extra.append((heading, extra_lines[:12]))
        elif heading == "性能":
            performance_rows.extend(
                r for r in rows if r not in performance_rows)
            if items or paras:
                extra.append((heading, (items + paras)[:12]))
        elif heading == "入手方法":
            lines = items + [f"{k}: {v}" for k, v in rows] + paras
            for ln in lines:
                if ln not in acquisitions:
                    acquisitions.append(ln)
        elif heading in ("関連", "コメント"):
            continue
        else:
            lines = items + [f"{k}: {v}" for k, v in rows] + paras
            if lines:
                extra.append((heading, lines[:20]))
    if not basic_rows and not performance_rows and not acquisitions \
            and not extra:
        lines = []
        for ln in _text_of(body_html):
            t = _clean_line(ln, 300)
            if t and t != summary and t not in lines:
                lines.append(t)
        if lines:
            extra.append(("項目情報", lines[:30]))
    return (summary, basic_rows[:16], performance_rows[:40],
            acquisitions[:16], extra[:6])


def load_shard_pages():
    pages = {}
    for f in sorted((ROOT / "generated/shards").glob("*.json")):
        pages.update(load_json(f, {"pages": {}})["pages"])
    return pages



_SHARDS = {}
def _body_text(page):
    shard = page.get("shard")
    if shard is None:
        return ""
    if shard not in _SHARDS:
        _SHARDS[shard] = load_json(
            ROOT / f"generated/shards/shard-{shard:03d}.json",
            {"pages": {}})["pages"]
    rec = _SHARDS[shard].get(page["id"]) or {}
    h = rec.get("bodyHtml") or ""
    h = re.sub(r"<script.*?</script>", "", h, flags=re.S)
    h = re.sub(r"</(td|th)>", "：", h)
    h = re.sub(r"</(tr|p|li|h[1-6]|div)>", "\n", h)
    h = re.sub(r"<[^>]+>", " ", h)
    h = html.unescape(h)
    lines = [re.sub(r"[ \t　]+", " ", ln).strip(" ：") for ln in h.split("\n")]
    return "\n".join(ln for ln in lines if ln)

def _section(text, *heads):
    lines = text.split("\n")
    out, on = [], False
    stop = {"基本情報", "性能", "入手方法", "関連", "出典・鮮度",
            "掲載別の項目情報", "現行の実情"}
    for ln in lines:
        if ln in stop:
            on = ln in heads
            continue
        if on:
            out.append(ln)
    t = " ".join(out)
    t = re.sub(r"\s+", " ", t).strip()
    # 禁止パターンを含む文を除く
    parts = [x.strip() for x in re.split(r"(?<=。)", t)
             if x.strip() and not any(f in x for f in FORBIDDEN)]
    return "".join(parts)[:700]

def collect_candidates():
    existing = existing_items()
    index_pages = load_json(ROOT / "generated/index.json", {"pages": []})["pages"]
    by_norm = {}
    for p in index_pages:
        by_norm.setdefault(norm(p["title"]), p)
        by_norm.setdefault(norm(p["name"]), p)

    cand = {}

    def add(name, priority, kind=None, freshness=None, source=None,
            effect=None, acquisition=None, usage=None, gaps=None, key=None,
            force=False):
        name = canonical(name)
        name = RENAME.get(name, name)
        if name in EXCLUDE_NAMES:
            return
        if not force and (not name or name in GENERIC
                          or AGGREGATE_RE.search(name)):
            return
        if not name:
            return
        if not force and (len(name) < 2
                          or re.fullmatch(r"[\d\s×x/・\-ー]+", name)):
            return
        if key is None and norm(name) in existing:
            return
        c = cand.setdefault(key or norm(name), {
            "name": name, "priority": priority, "kind": kind,
            "freshness": freshness, "sources": [], "effects": [],
            "acquisitions": [], "usages": [], "gaps": [],
            "aliases": set(), "basic_rows": [], "performance_rows": [],
            "extra_sections": []})
        if name != c["name"]:
            c["aliases"].add(name)
        c["priority"] = min(c["priority"], priority)
        if kind and (not c["kind"] or c["kind"] == "素材"):
            c["kind"] = kind
        if freshness:
            order = {"現行": 0, "準現行": 1, "時期不明": 2, "旧情報": 3,
                     "資料（精度：高）": 2, "資料（精度：中）": 2,
                     "資料（精度：低）": 2}
            if c["freshness"] is None or order.get(freshness, 2) < order.get(c["freshness"], 2):
                c["freshness"] = freshness
        for key, val in (("sources", source), ("effects", effect),
                         ("acquisitions", acquisition), ("usages", usage),
                         ("gaps", gaps)):
            if val:
                vals = val if isinstance(val, list) else [val]
                for v in vals:
                    if v and v not in c[key]:
                        c[key].append(v)
        return c

    # P0
    for name, fact in P0_FACTS.items():
        add(name, 0, kind=fact.get("kind"), freshness="現行",
            source=fact.get("sources"), effect=fact.get("effect"),
            acquisition=fact.get("acquisition"), gaps=fact.get("gaps"))
        c = cand.get(norm(name))
        if c:
            if fact.get("trade"):
                c["trade"] = fact["trade"]
            if fact.get("summary"):
                c["summary"] = fact["summary"]
            if fact.get("reach"):
                c["reach"] = fact["reach"]
            for a in fact.get("aliases") or []:
                c["aliases"].add(a)
    for name in P0_NAMES:
        add(name, 0, freshness="現行")

    # P1: recipe 出力・材料・進化元
    recipes = load_json(VIEWS / "recipe/recipes.json", {"recipes": []})["recipes"]
    for r in recipes:
        src = {"name": r.get("sourcePage") or r["name"], "snapshot": "2026-11-04",
               "type": "talewiki"}
        if r.get("sourceUrl"):
            src["url"] = r["sourceUrl"]
        mats = r.get("materials") or []
        mat_text = "、".join(
            f"{m['name']}×{m['quantity']}" if m.get("quantity") else m["name"]
            for m in mats)
        outputs = [o["name"] for o in r.get("outputs") or []] or [r["name"]]
        for out_name in outputs:
            acq = f"{r['method']}で作成する。"
            if mat_text:
                acq += f"材料：{mat_text}。"
            if r.get("skillLevel"):
                acq += f"必要スキルレベル{r['skillLevel']}。"
            add(out_name, 1, freshness="現行", source=src,
                effect=clean_sentence(r.get("effect") or "") or None,
                acquisition=acq)
        for m in mats:
            add(m["name"], 1, kind="素材", freshness="現行", source=src,
                usage=f"{r['method']}「{r['name']}」の材料")
        for alt in r.get("alternatives") or []:
            if alt.get("before"):
                add(alt["before"], 1, freshness="現行", source=src,
                    usage=f"{r['method']}「{r['name']}」の進化元")
            for m in alt.get("materials") or []:
                add(m["name"], 1, kind="素材", freshness="現行", source=src,
                    usage=f"{r['method']}「{r['name']}」の材料")

    # P1: quest 必要アイテム
    quests = load_json(VIEWS / "quest/quests.json", {"quests": []})["quests"]
    for q in quests:
        for item in q.get("requiredItems") or []:
            add(item["name"], 1, freshness=q.get("pageFreshness") or "現行",
                source={"name": q.get("sourcePage") or q["name"],
                        "snapshot": "2026-11-04", "type": "talewiki"},
                usage=f"クエスト「{q['name']}」の必要アイテム")

    # P1: 新規実体分類の全件
    cls = load_json(ITEM_DIR / "new-entity-classification.json", {"entities": []})
    for e in cls.get("entities") or []:
        acqs = [a.get("method") for a in e.get("acquisition") or [] if a.get("method")]
        srcs = [{"name": s.get("page"), "url": s.get("url"),
                 "snapshot": "2026-11-04", "type": "talewiki"}
                for s in e.get("sources") or [] if s.get("page")]
        add(e["name"], 1, kind=e.get("category"), freshness="現行",
            source=srcs or None, acquisition=acqs or None,
            gaps=e.get("gaps") or None)

    # P2: 記事索引（言及ありの消耗品・その他・ランダムボックス・合成、
    #     および鮮度が現行・準現行のアイテム全件）。残りはP3で全件扱う。
    corpus = view_corpus()
    archive = []
    _title_counts = collections.Counter(
        norm(q["title"]) for q in index_pages
        if q.get("category") == "アイテム・装備")
    for p in index_pages:
        if p.get("category") != "アイテム・装備":
            continue
        title = p["title"]
        if p.get("subcategory") == "装備システム":
            continue  # system実体側で扱う（重複させない）
        if _title_counts[norm(title)] > 1:
            continue  # 同名ページはP3でページ名付きに区別して実体化する
        if norm(title) in existing or AGGREGATE_RE.search(title):
            continue
        fresh = p.get("freshness") or "時期不明"
        sub = p.get("subcategory")
        mentioned = title in corpus
        in_scope = (sub in ("消耗品", "その他", "ランダムボックス", "合成")
                    and mentioned) or fresh in ("現行", "準現行")
        if not in_scope:
            continue
        if fresh == "旧情報":
            archive.append({"name": title, "subcategory": sub,
                            "freshness": fresh,
                            "reason": "鮮度が旧情報のため資料棚（ビュー生成しない）",
                            "source": p["name"], "snapshot": "2026-11-04"})
            continue
        desc = clean_sentence(p.get("description") or "")
        add(title, 2, kind=sub, freshness=fresh,
            source={"name": p["name"], "snapshot": "2026-11-04",
                    "type": "talewiki"},
            effect=desc or None)
        c = cand.get(norm(title))
        if c and desc and not c.get("summary"):
            c["summary"] = desc

    # P3: 記事索引「アイテム・装備」の残り全件（スコープを絞らない）。
    # 旧情報は資料棚へ落とし、それ以外はクロール本文から構造抽出する。
    shard_pages = load_shard_pages()
    index_items = [p for p in index_pages
                   if p.get("category") == "アイテム・装備"]
    title_counts = collections.Counter(norm(p["title"]) for p in index_items)
    for p in index_items:
        title = p["title"]
        if p.get("subcategory") == "装備システム":
            continue  # system実体側で扱う（重複させない）
        if title_counts[norm(title)] <= 1 and (
                norm(title) in existing or norm(title) in cand):
            continue
        fresh = p.get("freshness") or "時期不明"
        sub = p.get("subcategory")
        if fresh == "旧情報":
            archive.append({"name": title, "subcategory": sub,
                            "freshness": fresh,
                            "reason": "鮮度が旧情報のため資料棚（ビュー生成しない）",
                            "source": p["name"], "snapshot": "2026-11-04"})
            continue
        # 同名タイトル（武器一覧ページと個別アイテム等）はページ名で区別する
        name = title
        key = norm(title)
        if title_counts[norm(title)] > 1:
            name = f"{title}（{p['name']}）"
            key = norm(name)
            if key in cand:
                continue
        shard = shard_pages.get(p["id"]) or {}
        summary, basic_rows, perf_rows, acqs, extra = extract_body(
            shard.get("bodyHtml") or "")
        desc = clean_sentence(p.get("description") or "")
        src = {"name": p["name"], "snapshot": "2026-11-04",
               "type": "talewiki"}
        if shard.get("sourceUrl"):
            src["url"] = shard["sourceUrl"]
        gaps = []
        if not acqs and "廃止" in (shard.get("bodyHtml") or ""):
            gaps.append("現行入手経路は確認できず（クロール本文では取得場所が廃止と記載）")
        elif not perf_rows and not acqs and not desc and not summary \
                and not extra and not basic_rows:
            gaps.append("性能・入手方法はクロール本文から抽出できず")
        c = add(name, 3, kind=sub, freshness=fresh, source=src,
                effect=desc or None, acquisition=acqs or None,
                gaps=gaps or None, key=key, force=True)
        if c is None:
            continue
        if summary and not c.get("summary"):
            c["summary"] = summary
        elif desc and not c.get("summary"):
            c["summary"] = desc
        c["basic_rows"] = basic_rows
        c["performance_rows"] = perf_rows
        c["extra_sections"] = extra
        c["index_name"] = p["name"]
        c["reach"] = p.get("reach") or "汎用"

    # 索引ページがある候補は説明・区分・鮮度を補う
    for key, c in cand.items():
        p = by_norm.get(key)
        if not p:
            continue
        if (not c["kind"] or c["kind"] == "素材") and p.get("subcategory"):
            c["kind"] = p["subcategory"]
        desc = clean_sentence(p.get("description") or "")
        if desc and not c.get("summary"):
            c["summary"] = desc
        if not any(s.get("name") == p["name"] for s in c["sources"]):
            c["sources"].append({"name": p["name"], "snapshot": "2026-11-04",
                                 "type": "talewiki"})
    # エオニス・ラピス／破片はP0側に詳細な入手経路があるため、
    # recipe・分類由来の重複記述を落とす
    for _name, _drop in (("エオニス・ラピス", "交換で作成"),
                         ("エオニス・ラピスの破片",
                          "ゆがんだ村ボス戦ハードのクリア報酬（")):
        _c = cand.get(norm(_name))
        if _c:
            _c["acquisitions"] = [a for a in _c["acquisitions"]
                                  if not a.startswith(_drop)]
    for c in cand.values():
        fact = GAP_FACTS.get(c["name"])
        if fact:
            c["freshness"] = fact[0]
            if fact[1] not in c["acquisitions"]:
                c["acquisitions"].append(fact[1])
            c["gaps"] = [g for g in c["gaps"]
                         if not g.startswith("鮮度判定は資料")
                         and "現行の入手経路は裏が取れない" not in g]
        if c["name"] in GAP_REASONS:
            c["gaps"] = [GAP_REASONS[c["name"]]]
        if (c["freshness"] or "").startswith("資料"):
            c["gaps"].append(f"鮮度判定は{c['freshness']}（表示は時期不明）")
            c["freshness"] = "時期不明"
    seen_archive = set()
    archive = [a for a in archive
               if not ((a["name"], a["source"]) in seen_archive
                       or seen_archive.add((a["name"], a["source"])))]
    return cand, archive


def summary_of(c):
    if c.get("summary"):
        return c["summary"]
    if c["effects"]:
        return c["effects"][0]
    if c["acquisitions"]:
        return c["acquisitions"][0]
    if c["usages"]:
        return f"{c['usages'][0]}として使うアイテム。"
    kind = c["kind"] or "アイテム"
    return f"{kind}のアイテム。"


def file_name(name):
    safe = re.sub(r"[/\\:*?\"<>|]", "／", name).strip()
    if len(safe) > 80:
        safe = safe[:60] + "-" + hashlib.sha1(name.encode()).hexdigest()[:8]
    return safe + ".html"


def render(c):
    name = c["name"]
    kind = c["kind"] or "アイテム"
    fresh = c["freshness"] or "時期不明"
    summary = summary_of(c)
    sections = collections.OrderedDict()
    basic = [["区分", kind], ["鮮度", fresh]]
    if c.get("trade"):
        basic.append(["取引・ルーン倉庫", c["trade"]])
    for u in c["usages"]:
        if u.startswith("基本情報："):
            basic.append(["掲載・条件等", u[len("基本情報："):]])
    for row in c.get("basic_rows") or []:
        if row not in basic:
            basic.append(row)
    sections["基本情報"] = [{"table": [["項目", "内容"]] + basic}]
    if c.get("performance_rows"):
        sections["性能"] = [{"table": [["項目", "内容"]]
                             + c["performance_rows"]}]
    if c["effects"]:
        sections["効果・用途"] = [{"text": t} for t in c["effects"][:4]]
    if c["acquisitions"]:
        sections["入手方法"] = [{"text": t} for t in c["acquisitions"][:16]]
    for heading, lines in c.get("extra_sections") or []:
        if heading not in sections and lines:
            sections[heading] = [{"list": lines}]
    real_uses = [u for u in c["usages"] if not u.startswith("基本情報：")]
    if real_uses:
        uses = sorted(set(real_uses))[:20]
        sections["用途"] = [{"list": uses}]
    sources = c["sources"][:8] or [{"name": "現行ビューの言及（2026-11-04クロール）",
                                   "snapshot": "2026-11-04", "type": "talewiki"}]
    badges = ["アイテム", kind, f"鮮度：{fresh}"]
    parts = ['<!DOCTYPE html>\n<html lang="ja">\n<head>\n<meta charset="utf-8">\n'
             '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
             f"<title>{esc(name)}</title>\n<style>\n{CSS}\n</style>\n</head>\n"
             '<body>\n<div class="wrap">']
    parts.append("<div>" + "".join(
        f'<span class="badge{" now" if b.startswith(("鮮度：現行", "鮮度：準現行")) else " unknown" if b.startswith("鮮度：") else ""}">{esc(b)}</span>'
        for b in badges) + "</div>")
    parts.append(f"<h1>{esc(name)}</h1>")
    parts.append(f"<p>{esc(summary)}</p>")
    for sec, items in sections.items():
        body = []
        for item in items:
            if "table" in item:
                trs = []
                for ri, row in enumerate(item["table"]):
                    tag = "th" if ri == 0 else "td"
                    trs.append("<tr>" + "".join(f"<{tag}>{esc(x)}</{tag}>"
                                                for x in row) + "</tr>")
                body.append("<table>" + "".join(trs) + "</table>")
            elif "list" in item:
                body.append("<ul>" + "".join(f"<li>{esc(x)}</li>"
                                             for x in item["list"]) + "</ul>")
            elif item.get("text"):
                body.append(f"<p>{esc(item['text'])}</p>")
        if body:
            parts.append(f"<h2>{esc(sec)}</h2>")
            parts.append('<div class="card">' + "".join(body) + "</div>")
    src_lines = []
    for s in sources:
        if s.get("url"):
            src_lines.append(f'<li><a href="{esc(s["url"])}">{esc(s["name"])}</a></li>')
        else:
            src_lines.append(f"<li>{esc(s['name'])}</li>")
    parts.append("<h2>出典・鮮度</h2>")
    parts.append('<div class="card"><ul>' + "".join(src_lines) + "</ul>"
                 f'<p class="src">鮮度：{esc(fresh)}</p></div>')
    parts.append("</div>\n</body>\n</html>\n")
    out_html = "\n".join(parts)
    bad = [p for p in FORBIDDEN if p in out_html]
    assert not bad, f"forbidden pattern in {name}: {bad}"
    entity = {
        "id": "item:missing:" + hashlib.sha1(name.encode()).hexdigest()[:16],
        "type": "item", "name": name,
        "aliases": sorted(a for a in c["aliases"] if a != name),
        "subcategory": kind, "summary": summary,
        "attributes": {"kind": kind},
        "freshness": fresh, "reach": c.get("reach") or "汎用",
        "sources": sources, "missingItemRestored": True,
        "restoredBasis": "2026-12-22欠損アイテム監査（PixelWatch指示: スコープを絞らず網羅的に）",
        "priority": c["priority"],
    }
    if c.get("trade"):
        entity["attributes"]["取引・ルーン倉庫"] = c["trade"]
    if c.get("performance_rows"):
        entity["attributes"]["性能"] = dict(c["performance_rows"])
    if c.get("index_name"):
        entity["attributes"]["索引ページ"] = c["index_name"]
    doc = {"entity": entity,
           "acquisition": [{"method": t, "freshness": fresh}
                           for t in c["acquisitions"][:16]],
           "usedAsMaterialFor": sorted(set(c["usages"]))[:20],
           "sections": {k: v for k, v in sections.items()},
           "relations": [], "gaps": c["gaps"]}
    return out_html, doc


def main():
    cand, archive = collect_candidates()
    generated = []
    used_files = {}
    for c in sorted(cand.values(), key=lambda x: (x["priority"], x["name"])):
        fname = file_name(c["name"])
        if fname in used_files and used_files[fname] != c["name"]:
            fname = fname[:-5] + "-" + hashlib.sha1(
                c["name"].encode()).hexdigest()[:8] + ".html"
        used_files[fname] = c["name"]
        out_html, doc = render(c)
        (ITEM_DIR / fname).write_text(out_html, encoding="utf-8")
        (ITEM_DIR / (fname[:-5] + ".json")).write_text(
            json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        generated.append((c, fname))

    # 生成対象から外れた復帰ファイル（重複実体等）を掃除する
    gen_files = {f for _, f in generated}
    for f in ITEM_DIR.glob("*.json"):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if (d.get("entity") or {}).get("missingItemRestored") \
                and f.with_suffix(".html").name not in gen_files:
            f.unlink()
            hp = f.with_suffix(".html")
            if hp.exists():
                hp.unlink()

    # item index へ追記・更新（materials 側。装備帯は equipment のまま）
    index_path = ITEM_DIR / "index.json"
    index = load_json(index_path, {"equipment": [], "materials": []})
    mats = {m["name"]: m for m in index.get("materials") or []}
    for c, fname in generated:
        mats[c["name"]] = {"name": c["name"], "kind": c["kind"] or "アイテム",
                           "reverseCount": len(set(c["usages"])),
                           "html": fname, "json": fname[:-5] + ".json",
                           "missingItemRestored": True,
                           "priority": c["priority"]}
    index["materials"] = list(mats.values())
    index_path.write_text(json.dumps(index, ensure_ascii=False, indent=1),
                          encoding="utf-8")

    # 資料棚（旧情報P2）へ追記・更新
    shelf_path = VIEWS / "archive-shelf.json"
    shelf = load_json(shelf_path, {"items": []})
    if isinstance(shelf, dict):
        items = shelf.get("items") or shelf.get("archived") or []
        by_name = {i.get("name"): i for i in items if isinstance(i, dict)}
        gen_names = {c["name"] for c, _ in generated}
        for a in archive:
            if a["name"] not in gen_names:
                by_name[a["name"]] = a
        for n in gen_names:
            by_name.pop(n, None)
        shelf["items"] = list(by_name.values())
        shelf["count"] = len(shelf["items"])
        shelf_path.write_text(json.dumps(shelf, ensure_ascii=False, indent=1),
                              encoding="utf-8")

    # 正データ（候補一覧）を残す
    registry = {
        "generatedAt": "2026-12-22",
        "note": "欠損アイテム実体化の候補と生成結果。apply_missing_items.py が正。",
        "count": len(generated),
        "byPriority": dict(collections.Counter(
            f"P{c['priority']}" for c, _ in generated)),
        "byKind": dict(collections.Counter(
            c["kind"] or "アイテム" for c, _ in generated).most_common()),
        "byFreshness": dict(collections.Counter(
            c["freshness"] or "時期不明" for c, _ in generated)),
        "archivedOld": len(archive),
        "entities": [{"name": c["name"], "priority": c["priority"],
                      "kind": c["kind"], "freshness": c["freshness"],
                      "file": f, "gaps": c["gaps"]}
                     for c, f in generated],
    }
    (_DATA_DIR / "entities" / "missing-items-entities.json").write_text(
        json.dumps(registry, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: registry[k] for k in
                      ("count", "byPriority", "byKind", "byFreshness",
                       "archivedOld")}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
