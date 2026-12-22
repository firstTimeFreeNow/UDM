# 公式告知クロール・全実体照合 完了記録（2026-12-22）

テイルズウィーバー日本版公式告知の取得と全実体照合の結果。索引は
`official-notice-index.json`（indexVersion 2026-12-22.2、checkedAt 2026-12-22）。
取得は browser.open 経由の手作業抽出のみ。exec 経由のWebスクレイピングは
行っていない。`crawl_official_notices.py` はライブ未実行・未検証のまま。

## 取得件数

### 一覧（タイトル・日付） `official-notice-lists.jsonl`

| カテゴリ | ページ | 件数（固定表示・重複を含む） | 日付範囲 |
|---|---|---|---|
| notice | p1–p28（28ページ） | 560 | 2021-12-22〜2026-12-09 |
| event | p1–p9（9ページ） | 180 | 2021-12-13〜2026-12-02 |
| update | p1, p2, p3, p7, p13（5ページ） | 100 | 2021-10-20〜2026-12-16 |

- notice / event は2022年以降分を全ページ取得済み（2021年12月分が末尾に混入）。
- update 一覧 p1–p13 の日付260件は既存種データにあり、他ページは未記録。
種データのタイトルは等の接頭辞を落として生成しているため、
実タイトル取得済みの日付は実タイトルに差し替えた。

### 詳細本文（terms抽出済み）

| カテゴリ | 既存 fetched | 今回 crawled | 合計 |
|---|---|---|---|
| update | 9 | 51 | 60 |
| notice | 1 | 36 | 37 |
| event | 0 | 2 | 2 |
| 合計 | 10 | 89 | 99 |

- update 詳細は p1・p2・p3（2025-10-15〜2026-12-16）が揃った。
- notice 詳細は開発者ノート・主要システム／コンテンツ告知を優先取得
（エタの意志、喪失の島／エクリプスダンジョン、クラウンシステム、
アフェティリアハード、八色鳥の丘、チャプター外伝6／ルビコナ、
システム・キャラクターバランシング、TP商店プレオープン、
アバンドンロード改変等）。
- terms は本文に現れた実体候補名を手作業抽出。詳細ページ下部の一覧
タイトル、画像内だけの文字は含めていない。本文の表記誤り
（「エプリクスコアボックス」等）はそのまま記録し、訂正して照合を
通していない。一部告知は末尾の修正欄・交換表後半が未確認範囲として
notes に明記してある。

### 索引

- notices 1,040件（開始時点402件）、URL付き164件（開始時点102件）。
- basis別：body 99、title 876、discovered-excerpt 5、existing-source 9、
research-line 51。
- カテゴリ別：update 262、notice 560、event 193、newest 24、不明1。

## 照合結果

全実体11,112件（開始時点11,109件。並行作業で3件増加）へ
`apply_official_index.py` を反映した実測値。

- confirmed：444件 → **840件**（newlyConfirmed 394件。
444+394=838 との差2件は並行作業による実体・既存出典の増加分）。
- talewiki-basis：10,272件。candidateOnly（未確定候補のみ）44件。
- 公式出典追加：1,084件。
- 種別別 confirmed：item 571、monster 86、content 47、npc 42、place 39、
system 21、character 19、skill 12、quest 3。
- 冪等性：索引再生成＋apply を繰り返し、最終周 changedFiles=0、
sourcesAdded=0、bogusSourcesRemoved=0 を確認。

### 誤出典の除去

過去の実行で調査記録の節見出しを公式タイトルと誤認して付けた出典
（ラベル `公式 <番号>. …` 形式）を除去した。初回applyで22件、
振動修正後の周で3件、計25件。「公式 公式 …」二重接頭辞ラベル2件を修正。

- ペット復活スクロール：唯一の公式出典が節見出し由来の誤出典
（no=3723）だったため talewiki-basis へ正しく戻った。
- 感情隔離室：「公式 2. 感情隔離室の日本版実装告知」という事実誤認の
出典を除去。日本版実装告知は未掲載であり、残る出典は開発者ノートのみ。
- ソウルリンク：挑戦課題告知（no=152213）への誤出典を除去。
同告知本文に「ソウルリンク」は含まれていないことを本文取得で確認済み。

## 誤照合経路の修正

1. research-line（調査記録の節見出し）と existing-source（出典名）の
タイトルは公式タイトルではないため、title/alias 根拠にしない。
alias 根拠は実タイトルを持つ告知（body / discovered-excerpt / title）
のみに限定。existing-source は他実体への波及を避けるためタイトル
照合自体を行わない。
2. research-line / existing-source の候補termsを body /
discovered-excerpt 告知へ統合しない（調査記録の同行言及が body
根拠に格上げされるため）。実際に八色鳥の丘告知（no=153511）へ
「喜びの残像」が混入しモンスター「レイティア」が alias 照合されて
いた事例を確認し、再生成後に解消を確認した。
3. `official-*.md` 記録ファイルを調査記録として読み戻さない
（出力の自己参照で候補が増えるため）。
4. research-line 告知へ existing-source マッチを付けない（build側）、
付いていても confirmed 根拠にしない（apply側）。付けると apply が
節見出しラベルで出典を再追加し、次周の誤出典除去と振動して
冪等性が崩れることを実測で確認して修正した。

## 残課題・性質

- existing-source 読み戻し：一度 confirmed になると公式出典が
entity.sources に残り、次回索引生成で existing-source として
読み戻されるため、索引側の根拠が消えても confirmed は下がりにくい。
誤出典除去は apply 側のラベル判定で対応しているが、ラベル形式で
判定できない誤出典は残り得る。
- 汎用 alias の誤照合が残る。例：エクリプスボス討伐戦が alias
「討伐戦」でシオカンヘイム拡張告知に照合、インクリが alias
「ビアヌ」でコンテンツクリアSEED報酬告知に照合。実体データ側の
alias の問題であり、本タスクの担当範囲外として記録する。
- 同名実体の曖昧照合は apply 側で除外している（包含一致のみ10件、
character同名npc 11件、他種別同名quest 127件を候補止まりにした）。

## 取得できなかった範囲と理由

- update 詳細 p4以降（2025-10-01以前）の大半：260件中 body 化は60件。
- notice 詳細の大半（宝箱販売、TP、修正パッチ、キャンペーン等）と
event 詳細の大半（取得2件のみ）。
- newest カテゴリ単独の一覧・詳細。同じ告知が notice/event/update
側にも現れるものが多いが newest 固有分は未取得である。
- 理由：browser.open 経由の手作業抽出で1件ずつしか取得できず、
exec 経由のWebスクレイピングは禁止のため、全件本文取得は
`crawl_official_notices.py` のライブ実行が必要（未実行・未検証）。
優先順位は主流層のシステム／コンテンツ告知と直近の update 詳細に
置いた。一覧タイトル・日付は索引化済みだが、URLは推測で補って
いないため、URLなしタイトル一致は confirmed 根拠にしていない。
- maintenance カテゴリはタスク範囲外。2022年より前は鮮度の線引き外
（一覧取得で混入した2021年12月分は範囲として含む）。

## 変更ファイル

- `official-notice-lists.jsonl`（新規、42行）
- `official-notice-crawled.jsonl`（新規、89行）
- `official-notice-index.json`（再生成、indexVersion 2026-12-22.2）
- `build_official_notice_index.py`（crawled/lists 入力追加、coverage
実データ化、誤照合経路の遮断）
- `apply_official_index.py`（誤出典除去、ラベル修正、research-line
告知の confirmed 除外）
- `official-crawl-completion-2026-12-22.md`（本記録、新規）
- views 配下全実体JSON（officialCheck 更新・公式出典追加。
indexVersion 変更のため初回applyで全11,112ファイルが書き換わった）

`official-notice-fetched.json` は未変更。`build_single_file_viewer.py`
は編集も実行もしていない（viewer生成は親が行う）。プッシュしていない。
