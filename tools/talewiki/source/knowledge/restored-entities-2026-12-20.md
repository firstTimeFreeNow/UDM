# 欠損復帰 約90件全部の知識ビュー生成（2026-12-20）

PixelWatch決定「欠損復帰は約90件全部とし、投入は12月22日の感情隔離室と合わせて1回」に基づく作業記録。
監査は `missing-entities-audit-2026-12-20.md` である。**スナップショット再生成・Cloud Storageアップロード・GitHub Actions投入はしていない。プッシュ・マージ・リリースもしていない。**

## 結果

- 復帰生成 **96件**（ビュー新設）＋ **alias 14件** ＝ 110件分の検索導線である。
  監査§8の区分合計は概数で約100件（P0 11／P1約10／次点約13／system・skill約20／NPC 7+alias1／item約20／quest・place約14）で、
  これに保留分（トゥタトゥール、巨人族殲滅戦、設計者の研究室）と alias 追加分（改・共通スキル2、凶暴なライコス、使命の継承者ニックス、boss-defense行名3）が加わる。
- 種別内訳（生成）: monster 27／content 7／system 11／skill 11／npc 7／item 21／quest 5／place 7。
  勲章交換・武器作成は quest 集約ではなく system として実体化した（交換・作成の集約表の出典であり、個別クエストではないため）。
- 総ビュー数 **1,400件**（1,304＋96）: skill 17（ライセンス6＋共通11）／character 19／content 51／system 51／
  item 327／recipe 550／quest 58／monster 81／npc 130／place 116。
- alias 14件: 追従する喜び・喜びの残像→レイティア、見つめる悲しみ→設計者、アビスヘル→アビス、
  異界の峡谷→異界の峡谷防衛戦、ユキダルマン族長→ユキダルマン族の長、セイクリッドコイン袋→セイクリッドコイン、
  凶暴なライコス→ライコス、改・アイアンハート→アイアンハート、改・プロテクトアーマー→プロテクトアーマー、
  使命の継承者ニックス→ニックス、アビスコアマスター→コアマスターダンジョン、
  シオカンボス→シオカンヘイムボス討伐戦、リンゴボス→リンゴの島。
  アビスコアマスター／リンゴボスの対応はPixelWatch確認済み（2026-12-21）。
  シオカンボスはLv245〜260帯の元のシオカンヘイム要塞ボスではなく、
  エタの意志育成向け拡張コンテンツ（ボス討伐戦）側のボスを指す（同確認）。
  alias対応先とboss-defense数値の置き先は、シオカンヘイムボス討伐戦ビューへ
  付け替えた（2026-12-21。ビュー自体も同日に新規実体化、総ビュー数1,401件）。
  alias対応の正となるデータは `views/aliases-restored.json` である。対象実体の JSON `entity.aliases` にも反映済みである。

## 選定条件の修正（監査§9.1）

選定の正となるデータは `restored-entities.json` である（96件＋alias14件、鮮度・実用度・概要・gaps付き）。
再生成で復帰分が消えないよう、既存生成スクリプトの選定側も同ファイルを読むようにした。

- `build_cross_views.py`: monster選定を「索引reach=主流層」だけに依存させず、明示リストの索引ページ分
  （P0・次点ボス等）を対象へ追加。systemへ装備システム系・勲章交換・武器作成、contentへ現行イベント4件・
  巨人族殲滅戦（資料棚からも除外）、placeへ月の島・リンゴの島・ネニャフルを追加。
  NPC機能抽出の役割語に鑑定・分解・受け取れるを追加し、復帰NPC7件は明示リストでも対象に含める。
- `build_item_views.py`: 報酬ボックス・通貨・2段目素材・持ち物袋等の明示リストを素材対象へ追加
  （逆引き閾値だけに依存しない）。
- `build_quest_recipe_views.py`: 前提クエスト5件を明示リストで保持。
  「[外伝6] 旧友の遺品」は名前に「旧」を含むが現行前提であり、名前に「旧」を含むことだけを理由に除外しない。
- 共通スキル11件は `views/skill/` に生成（ライセンススキル6件は従来どおり knowledge 直下）。
  `pack_knowledge_rag.py` は `views/skill/` も収集し、kind表記を「ライセンススキル」から「スキル」へ変更した。
  スナップショット生成側が kind 文字列で種別判定している場合は確認が必要である（下記残手順）。

生成本体は追加型の `build_restored_views.py` である（冪等）。既存ビューは後段加工が入っているため書き換えず、
復帰分だけを生成して `views/manifest.json`（429件）・`views/item/index.json`（素材51件）・
`views/quest/quests.json`／`index.json`（58件）へ追記する。
単独ページが無い実体（レイティア・設計者・破滅の祈願・共通スキル・モルベウス等）は、
現行スナップショットのチャンク言及と監査の根拠から実体化した。
出典ページがある実体は本文の現行ブロックを抽出するが、表は列対応が確定できるものだけをそのまま載せ、
旧情報・変更経緯・補完（外部要約）セクションは表示せず JSON gaps へ記録する。
抽出は文字数予算（原則7,000字）で打ち切り、打ち切り自体も gaps に記録する（全文は出典ページを正とする）。

再生成順序: 各 build_* → 各種 apply_* → `build_restored_views.py` → `apply_boss_defense.py` →
`build_cross_links_and_tags.py` → `build_single_file_viewer.py`（polish内包）→ `verify_all_views.py`。

## boss-defense・cross-links・再パック

- `apply_boss_defense.py` の TARGETS に復帰ボスを追加し、貼り付けた。対象は次のとおりである。
  キシニク(H)/(EX)、クラモール、レイティアN/H、設計者N/H、オーディン／オーディン(ランク)、キマイラ、
  トゥタトゥール、ロカゴス（エクリプス1・最後の決戦1）、エートス（エクリプス1）、ライコス・マティア（エクリプス2）、
  召喚の石像（最後の決戦3）、アフェティリア、エクリプスボス討伐戦、喪失の森。
  先鋒隊部隊長は「異界の峡谷 部隊長」行との対応が未確定のため貼っていない（gapsに記録）。
- cross-links 再構築済み: 関係 **6,688件**（従来5,451件）、レジストリは content51／system51／monster81／
  place116／npc130／item327／skill11／quest58／recipe550。
  既存ビュー→復帰実体は monster/content/npc/place/quest への言及に絞った
  （アビリティ等の system/skill や素材 item への汎用言及まで張ると全ページに同型リンクが増えるため）。
  索引タグ付け直し案（`views/index-tag-realignment.json`）も再生成済み（139件）。
- `pack_knowledge_rag.py` 再パック可否: **可**。実行済みで 1,400件（bundle 1件 1.21MiB、索引 0.29MiB、
  内部リンク未解決0）。`generated/packed/` はローカル更新のみで、投入はしていない。
  alias は索引メタの `aliases` フィールドへも入るようにした。

## 一覧（views/index.html）

- 直接DOM描画・iframeなしの単体ファイル形式を維持し、**978,163バイト（1MB未満）**。
- 復帰96件追加で上限を超えたため、分割はせず次の対処を入れた（元ファイル側は変更なし）。
  内部リンクを `#<ビュー番号>` へ短縮、省略可能な終了タグ（td/th/tr/li/p）の除去、メタの簡略化、
  10,000字を超える本文23件は一覧埋め込み時のみセクション境界で打ち切り（「一覧プレビューでは一部省略」と明示。
  個別ビューは全文）。
- 種別ごとの `index.html` も再生成済み（skill一覧を含む）。

## 検証（verify_all_views.py）

- ビュー総数 1,400件＝一覧表記 1,400件。種別内訳は上記のとおり。
- 内部リンク切れ **0**（10,597件検査）、空セクション **0**、タイトルSuffix **0**、
  cross-links端点欠損 **0**、JSON不正 **0**（802件）、slug重複 **0**。
- 旧注記パターン混入は既存分1件のみ（既存 system ビューの勲章一覧表にある
  「名誉あるアークロン勲章」の行。今回の復帰分では同パターンを生成側で除外済みで、復帰分への混入は0）。
- verify 側も character／skill を対象に含め、タイトルSuffix検査を追加した。

## 未確定・保留として残したもの（捏造せず gaps に記録）

- オーディン／キマイラ／トゥタトゥール／巨人族殲滅戦／設計者の研究室:
  現行性が本文で確定できないため、鮮度「時期不明」・実用度「汎用」のまま出典範囲で生成。
  トゥタトゥールは本文言及が「訓練用トゥタトゥール」1件のみで、boss-defense行と同一か未確定。
- 破滅の祈願: 公式2026-12-09のフィールドボスと同一対象か名称対応の確認が要る。
- 先鋒隊部隊長: boss-defense「異界の峡谷 部隊長」行との対応が未確定のため、防御表は貼り付けていない。
- アビスコアマスター／リンゴボス: 対応はPixelWatch確認済み（2026-12-21）で確定として残す。
  シオカンボス: エタの意志育成向け拡張コンテンツ（ボス討伐戦）側のボス
  （PixelWatch確認 2026-12-21）。alias対応先とboss-defense数値は
  シオカンヘイムボス討伐戦ビューへ付け替え、元の要塞ビューからは外した。
- アフェティリア: content実体として切り出し、全体reachは主流層、EXは難易度別reachで最上位層
  （`entity.difficulties` と基本情報表に保持）。
- 白獅子の勲章交換・回廊ポイント交換・異空間の旅行日誌の交換: 現行数値・条件が元データに無いため
  数値・交換表は表示していない（従来の資料棚判断を維持）。
- ランケン: 設計者の研究室のNPCとしての役割は公式情報由来で本文に無いため、手紙クエスト中心にとどめた。
- 属性強化・ルーンマスター等、言及が少ないものは索引タグ（現行／主流層）を根拠に生成した。

## 残手順（2026-12-22以降、感情隔離室と合わせて1回）

1. 感情隔離室の補完記事を追加する（2026-12-22の日本版実装告知と突き合わせ。
   韓国版先行の参考値は日本版仕様として採用しない）。
   追加時は `restored-entities.json` へ1件足して `build_restored_views.py` を再実行するか、
   同形式で content ビューを1件生成して manifest へ追記する。
2. `apply_boss_defense.py` → `build_cross_links_and_tags.py` → `build_single_file_viewer.py` →
   `verify_all_views.py` を再実行し、件数・リンク切れ・1MB未満を確認する。
3. `pack_knowledge_rag.py` を再実行する（シオカンヘイムボス討伐戦の実体化で
   現在1,401件、感情隔離室を足して1,402件見込み）。
   あわせて kind「スキル」表記変更がスナップショット生成側の種別判定に影響しないか確認する。
4. スナップショット再生成: entities/views/chunks/relations/aliases/categories/sources と
   manifest（件数・sha256・dataset_version更新）。
   - `views/aliases-restored.json` の alias 14件を aliases.jsonl へマージすること
     （旧confidence=lowの3件は2026-12-21にPixelWatch確認済みで、全件含める。
     シオカンボスの対応先はシオカンヘイムボス討伐戦）。
   - relations は cross-links（6,688件）から新実体への辺を含めて再生成すること。
   - embedding は全実体分（約1,400件）の再生成になる（キャッシュなし）。
5. tar.gz 作成と Cloud Storage（`gs://udm-talewiki-snapshots/snapshots/<dataset_version>/`）へアップロード。
6. GitHub Actions の手動投入ワークフローを実行し、検証成功時の active 切替まで確認する。
7. 確認クエリ10件で検索・質問の両方に実体が出ることを確認する。クエリは次のとおりである。
   「エートス」「キシニクの防御」「レイティア」「アフェティリア ハード 入場条件」「モルベウス」
   「ユキダルマン族長」「オーバースキル 取得」「アビリティ」「レイティア報酬ボックス」「†エクリプスのAF」。
   あわせて感情隔離室の検索・質問も確認する。

## 変更ファイル

- 新規: `restored-entities.json`、`build_restored_views.py`、`restored-entities-2026-12-20.md`（本書）、
  `views/aliases-restored.json`、復帰ビュー96件の HTML＋JSON 188ファイル
  （quest 5件は HTMLのみで JSON は quests.json へ統合）。
- 変更（スクリプト）: `build_cross_views.py`、`build_item_views.py`、`build_quest_recipe_views.py`、
  `apply_boss_defense.py`、`build_cross_links_and_tags.py`、`pack_knowledge_rag.py`、
  `build_single_file_viewer.py`、`verify_all_views.py`。
- 変更（生成物）: `views/manifest.json`、`views/index.html`、種別一覧、`views/cross-links.json`、
  `views/index-tag-realignment.json`、`views/difficulty-reach.json`、item/quest の index 群、
  相互リンク・校正が入った既存ビュー約220ファイル、`generated/packed/`（ローカルのみ）。

## 追記（2026-12-21 略語・情勢情報）
- 略語alias 26件（views/aliases-abbreviations.json）と検索語彙34件・保留24件
  （views/search-vocabulary.json）を追加。スナップショット再生成時は
  aliases-restored.json と合わせて aliases.jsonl へマージし、語彙は検索・質問の
  語抽出展開に使うこと。正となるデータは abbreviations-context-data.json であり、
  反映は apply_abbreviations_context.py（冪等、build_single_file_viewer.py から自動実行）。
- 情勢情報13件を対象ビューへ「現行の情勢」として反映済み（観測日・期限付き、
  期限切れは表示しない）。

## 追記（2026-12-21 今投入）
- PixelWatchの決定により、明日まで待たず今投入した。感情隔離室を開発者ノートの範囲で追加し
  （韓国版参考値は不採用、日本版告知で更新前提を gaps に記録）、
  継承の結晶体・ギャラクシーストーン・セイクリッドコインへ交換経路を波及。
  総ビュー数1,402件、内部リンク切れ0件、空セクション0件。
- スナップショット dataset_version 2026-12-21.1 を生成済み
  （aliases 204件＝復帰14＋略語26マージ済み、validate ok）。
  手順と残作業は ingestion-2026-12-21.md。Cloud Storageアップロードと
  GitHub Actions手動投入はPixelWatch側操作（こちらにgcloudなし）。
