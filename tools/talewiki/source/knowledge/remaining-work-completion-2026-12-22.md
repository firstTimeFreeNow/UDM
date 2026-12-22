# 残作業完了記録（2026-12-22）

PixelWatch指示「終わりまで報告不要」で進めた残作業6件の最終状態である。プッシュとpacked再生成はしていない。

## 終わったもの

1. 公式告知クロールと全実体照合：索引402件→1,040件（URL付き102→164件、indexVersion 2026-12-22.2）。一覧はnotice p1–p28 560件、event p1–p9 180件、update実タイトル100件。詳細本文は新規89件取得し計99件。confirmed 444→840件、公式出典1,084件追加、誤出典25件除去。詳細は official-crawl-completion-2026-12-22.md。
2. バランス調整転記：2026-11-18対象11キャラ全員へ公式告知（no=155137）から調整後数値を転記。性能一覧表5行差し替え（総攻撃力再計算）。詳細は balance-entities-officialcheck-2026-12-22.md。
3. 未実体化3件：ネニャフル記念コイン（旧情報・削除済み明記）、継承の結晶体（集約実体、個別2実体へrelations＋リンク）、おすすめインファーナル選択ボックス（現行）を実体化。全ビュー11,723→11,726件。
4. recipe・quest officialCheck拡張：recipe 550件（confirmed 4／talewiki-basis 546）、quest 58件（confirmed 11／talewiki-basis 47）。
5. 入手経路257件：231件解消（filled 96、classification 84、notation 12、stage 18、unavailable 21）、26件は理由具体化して残置。一般語86件はclassification 78／filled 5／notation 2／unresolved 1と判定し、資料棚へ落とさず実体として残した。詳細は acquisition-257-resolution-2026-12-22.md。
6. ELSO額4項目・感情隔離室・バフ重複：2026-12-22 03:05 JST再確認。感情隔離室の日本版実装告知は未掲載（メンテナンス2026-12-22 08:30〜14:00後掲載予定）。ELSO額4項目は個別額未提示のまま実測待ち。バフ単体同士10組・イルミ×単体5組は公式未確認。推測で埋めずgap明示を更新。詳細は elso-kanjo-buff-final-2026-12-22.md。

## 生成への組み込み

- apply_balance_and_entities.py と apply_elso_kanjo_buff_final.py を build_single_file_viewer.py へ組み込み（apply_proofreading_acquisition の後、polish_views の前）。
- build_single_file_viewer.py 実行：全ビュー11,726件、index 999,069バイト、内部リンク切れ0件。
- 両applyスクリプト再実行で changed=0（冪等）。

## 検証結果

- verify_all_views.py：全ビュー11,726件、内部リンク切れ0件（20,945件検査）、空セクション0件、cross-links端点欠損0件、indexViewerOk true。

## 残ったものと理由

- 公式告知詳細本文の全件取得：update p4以降（2025-10-01以前）の大半、notice詳細の大半、event詳細の大半（取得2件のみ）は未取得。browser.open経由の手作業抽出では1件ずつしか取得できず、execスクレイピング禁止のため全件本文取得は crawl_official_notices.py のライブ実行が必要（未実行・未検証）。一覧タイトル・日付は索引化済みだが、URLなしタイトル一致はconfirmed根拠にしていない。
- 入手経路26件：取得場所・価格空欄10件、過去イベント宝箱・配布記録のみ7件、材料用途のみ8件、羽ペン1件。ゲーム内確認か新規出典が必要。
- ELSO額4項目、バフ重複15組：公式未提示のためゲーム内実測待ち。
- 感情隔離室：2026-12-22メンテナンス後の日本版実装告知が出たら、入場条件・制限時間・週間回数・交換レート・報酬を韓国版参考値と突き合わせて更新する。
- 資料棚と実体の同名重複11件（収集品、装備ボックス、クライデン平原、セルバス平原、ネオテシス、パレンシア海岸、ペナイン森、囁きの海岸、夜明けの塔、封印された宮殿、試験の塔）：同名で種別・性格が異なる可能性があるため、盲目的な削除はせず要確認として残す。
- バランス調整の残gap：ナヤトレイ側への「苗族」反映、シベリン魅力発散のチーム効果量、クロエ フォーカスのマスタリー段階対応、調整対象外の性能表行は2026/1/28時点のまま。
- packed再生成、snapshot投入、プッシュは行っていない。PixelWatchの許可待ち。
