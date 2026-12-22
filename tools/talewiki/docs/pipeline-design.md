# TaleWiki 知識データ生成パイプライン設計書

作成日: 2026-12-22
状態: 承認済み（2026-12-22）。
読み手: 開発者（PixelWatch）

## 1. 本書の目的と決めること

本書は知識ビューの生成元、正データ、生成スクリプト、packedデータ、snapshot、RAGの関係を1つの設計に固定するためのものである。決めることは次の6点である。

1. 何を正データとし、どこに置くか。
2. 生成スクリプトをどこに置き、どの順序で何を読むか。
3. 知識ビューへ情報が入る経路を何種類に絞るか。
4. packedデータとsnapshotを、どの入力からどう作るか。
5. 1コマンド再生成の手順と、再生成できたことの検証方法。
6. 現在のファイルのうち、残すものと外すものの全件。

本書で決めないことは、知識の内容そのもの（実体の追加、数値の修正、分類の変更）と、公開範囲、質問上限、モデル選定である。これらは既存の決定をそのまま使う。

## 2. 現状の確認結果

以下は2026-12-22にローカルとリポジトリ側コピーを実地に確認した結果である。推測は含めない。

### 2.1 置き場所の現状

| 対象 | 現在の置き場所 | リポジトリ内か |
|---|---|---|
| Tale Wikiクロール原文 | `~/workspace/talewiki/crawl/`（約855MB）、zip約157MB | 外 |
| 旧生成物 | `~/workspace/talewiki/generated/`（約133MB、`index.json`と`shards/shard-*.json`） | 外 |
| 知識ビュー本体 | `~/workspace/talewiki/knowledge/views/{type}/*.html`と同名JSON（HTML 11,730件、JSON 11,130件） | 外 |
| 知識ビュー生成スクリプト | `~/workspace/talewiki/knowledge/*.py`（49件） | 外 |
| 旧記事生成スクリプト | `~/workspace/talewiki/*.py`（`generate_data.py`、`supplements.py`、`editorial.py`、`restructure.py`、`entities.py`等） | 外 |
| 正データJSON | `~/workspace/talewiki/knowledge/*.json`（31件）と`~/workspace/talewiki/supplements/`配下 | 一部のみ（PR #58で調査記録1件） |
| packedデータ | `apps/web/public/talewiki-data/`（`knowledge-index.txt`、`knowledge/bundle-*.txt`、`search-vocabulary.json`） | 内 |
| packed再生成スクリプト | `tools/talewiki/regenerate_packed.py` | 内 |
| snapshot変換・検証・投入 | `tools/talewiki/convert_packed.py`、`validate_snapshot.py`、`talewiki_snapshot.py`、`ingest.py`、`migrations/` | 内 |
| snapshot実体 | ローカル`~/workspace/talewiki/snapshots/`と、リリース時に生成してNeonへ投入 | 外（生成物） |
| RAG検索・質問 | Go BFF（Cloud Run）とNeon PostgreSQL | 内（コード） |

`tools/talewiki/regenerate_packed.py`は、`--knowledge-dir ~/workspace/talewiki/knowledge`を必須引数として受け取る。つまり、リポジトリ内のスクリプトがリポジトリ外のディレクトリを入力として要求する形になっている。リポジトリだけをcloneしても再生成はできない。これが「生成スクリプトをローカルに置いている」状態の実体である。

### 2.2 生成の順序の現状

知識ビューの再生成は`knowledge/build_single_file_viewer.py`が入口である。このスクリプトは名前のとおり単体HTMLビューアを作る処理と、知識ビューへのパッチ適用を兼ねている。実行すると、次の26件の`apply_*`と`build_official_notice_index`、`polish_views`を順に呼ぶ。

`apply_kanjo_wave`、`apply_encrypt_probability`、`apply_talesdb_context`、`apply_talesdb_tables`、`apply_talesdb_simulators`、`apply_talesdb_pages`、`apply_talesdb_ability`、`apply_talesdb_equipment`、`apply_talesdb_bonus`、`apply_talesdb_skill`、`apply_missing_items`、`apply_missing_other_types`、`apply_abbreviations_context`、`apply_context_reinforcement`、`apply_causal_events`、`apply_accuracy_audit`、`apply_knowledge_depth_audit`、`apply_pixelwatch_answers`、`build_official_notice_index`、`apply_official_index`、`apply_proofreading_acquisition`、`apply_balance_and_entities`、`apply_elso_kanjo_buff_final`、`apply_formulas_to_views`、`apply_boss_defense`、`apply_research_notes`、`apply_yomiyasu_proofreading`、`polish_views`。

一方、次の初期生成スクリプトはこの入口から呼ばれない。手動で実行した結果が`views/`に残っているだけである。

- `build_item_views.py`、`build_quest_recipe_views.py`、`build_cross_views.py`、`build_restored_views.py`、`build_character_views.py`、`build_license_views.py`、`build_cross_links_and_tags.py`、`build_new_entity_classification.py`
- `apply_cross_brushup.py`、`apply_title_and_quest_fixes.py`、`remaining_brushup.py`
- `derive_acquisition_257.py`、`derive_acquisition_691.py`、`extract-quest-recipe-sample.py`（一回限りの抽出）
- `crawl_official_notices.py`（公式告知の取得）
- `verify_all_views.py`、`verify_cross_views.py`、`verify_cross_links_and_tags.py`（検証）
- `pack_knowledge_rag.py`、`regenerate_packed.py`（packed生成）

初期生成は`generated/index.json`と`generated/shards/shard-*.json`を読む。`generated/`は旧生成`generate_data.py`が`crawl/archive/originals/`と`supplements.py`から作る。したがって、知識ビューの初期状態は「クロール原文 → 旧生成 → 初期生成 → パッチ適用」という4段を経ている。入口スクリプトが実行するのは最後の1段だけである。

### 2.3 知識ビューへ情報が入る経路の現状

経路は次の4種類が混在している。

1. 直接描画。正データJSONを読み、対象実体のHTMLへセクションを描画する。例: `apply_formulas_to_views.py`（計算式）、`apply_boss_defense.py`（ボス防御）、`apply_research_notes.py`（調査記録）。
2. 間接継承。旧生成`generate_data.py`が`supplements.py`経由で旧記事本文へ描画し、その本文を初期生成が引き継ぐ。例: ボス攻略補完（`supplements/boss/*.json`、25件）、実情観測（`supplements/reality/observations.json`、137件）。この経路では観測日、確度、期限、価格の鮮度といった構造化情報が本文へ平坦化され、期限切れ観測を除く仕組みも知識ビュー側に無い。
3. スクリプト内蔵。talesdb取り込み系の`apply_talesdb_*.py` 8件と`apply_encrypt_probability.py`は、取り込んだ内容をHTML文字列としてスクリプト本体に持つ。正データがコードの中にあるため、内容の確認と更新がコードの読み書きになる。
4. JSON残留。ビューJSONの構造化フィールド（`gaps`、`contextNotes`、`causalEvents`、`officialCheck`、`researchNotes`等）に書かれるが、HTMLへ描画されないもの。`pack_knowledge_rag.py`はHTML本文と、JSONの`entity`から`summary`、`freshness`、`reach`、`aliases`、出典URLだけを拾う。残りの構造化フィールドはpack段階で落ち、LLMへ届かない。

### 2.4 packed、snapshot、RAGの現状

`pack_knowledge_rag.py`は知識ビューHTMLを読み、gzipとbase64で符号化した索引とバンドルを出す。形式は旧記事データと同じであり、本文はHTMLである。

`convert_packed.py`はpackedデータを読み、HTMLを解析してsnapshot（`manifest.json`とJSONL群）へ変換する。entities、views、chunks、relations、aliases、categories、sourcesを出力する。factsとvariantsは、packed側のHTMLに構造化データが無いため空で出力する。relationsはビュー内の内部リンクから抽出した汎用の`related`だけである。

snapshotはリリース時に生成され、`ingest.py`が検証、embedding生成、staging投入、検証、active切り替えを行う。BFFはNeonのactiveデータセットに対して検索と質問処理を行う。LLMが読むのは、知識ビューHTML本文由来のチャンク、実体summary、鮮度、実用度、alias、検索語彙、関係である。

つまり、構造化された知識は一度HTMLへ平坦化され、snapshot変換でHTMLを解析して構造へ戻す往復をしている。この往復で、事実の出典、確度、観測日、期限、関係の種類が落ちる。

### 2.5 現状の問題の整理

問題は次の7点に集約できる。いずれも手順の省略ではなく、置き場所と配線の設計が無いことから生じている。

1. 入力がリポジトリ外にある。再生成に必要なスクリプト、正データ、旧生成物、クロール原文がローカルにしか無い。
2. 初期生成が入口から呼ばれない。再生成しても初期状態は作り直されず、手動実行の痕跡に依存する。
3. パッチが`views/`を直接書き換える。入力と出力が同じ場所にあるため、どの状態から生成したかが残らない。冪等性は各`apply_*`のマーカー処理に個別に依存する。
4. 正データの置き場所が3種類ある。JSONファイル、スクリプト内蔵のHTML文字列、旧生成を経由する間接継承である。
5. 構造化情報がpack段階で落ちる。JSONに書いてもLLMへ届く保証が無い。
6. HTMLの往復で情報が落ちる。facts、variants、関係の種類、確度、期限がsnapshotへ入らない。
7. 生成物の判定ができない。packedデータが現在の正データとスクリプトから作られたものか、リポジトリ上で検証する手段が無い。

## 3. 設計の原則

本設計は次の原則で固定する。原則に反する実装は理由と代替案を本書へ追記して承認を受けてから行う。

1. 正データは1か所に置く。同じ内容をJSONとスクリプトと本文の複数箇所に持たない。
2. 入力は読み取り専用とする。生成は入力を書き換えず、出力は別の場所へ書く。
3. 生成の順序は宣言で決める。スクリプトが別のスクリプトを暗黙に呼ぶ形にしない。各段階の入力と出力を一覧で示す。
4. 構造化データを正とし、HTMLは表示用の描画とする。HTMLを解析して構造へ戻す処理を作らない。
5. リポジトリだけで再生成できる状態を正とする。例外はクロール原文だけとし、その例外は取得方法と検証方法を明記する。
6. 生成物は検証を通らなければ次へ進めない。件数、リンク、空セクション、鮮度、期限の検査を生成の一部とする。
7. 監査記録、調査経緯、作業記録はリポジトリへ入れない。入れるのは設計書と、システムが使うものだけとする。

## 4. 置き場所の設計

### 4.1 リポジトリ内の配置

生成に関わるものはすべて`tools/talewiki/`配下に置く。既存のsnapshot変換、検証、投入、マイグレーション、評価質問も同じ配下にあるため、配置の作法を変えない。

```text
tools/talewiki/
  README.md                  入口。1コマンド再生成の手順だけを書く
  docs/
    pipeline-design.md       本書
    knowledge-schema.md      知識スキーマ設計
    redesign.md              再設計（BFF、Neon、snapshot、RAG）
    taxonomy-freshness-editorial.md  分類、鮮度、編集方針
  data/                      正データ。システムが読むものだけ
    entities/                実体ごとの正データ（種別別）
    supplements/             ボス攻略補完、計算式、ボス防御、実情観測
    context/                 略語、情勢、因果、調査記録
    official/                公式告知の索引と取得結果
    vocabulary/              alias、検索語彙
  scripts/                   生成スクリプト
    pipeline.py              段階の宣言と実行
    stages/                  段階ごとの処理
    verify.py                検証
  snapshot-format.md         snapshot形式定義（既存）
  talewiki_snapshot.py       snapshot共通処理（既存）
  convert_packed.py          移行期間のみ残す（6.3参照）
  validate_snapshot.py       snapshot検証（既存）
  ingest.py                  Neon投入（既存）
  migrations/                DBマイグレーション（既存）
  eval/questions.json        検索評価の質問（既存）
  fixtures/                  テスト用fixture（既存）
```

`data/`配下の各ディレクトリにはそのデータの形式、出典、更新方法を書いたREADMEを1件置く。形式の説明が無いJSONは追加しない。

### 4.2 リポジトリ外に置くものと、その扱い

リポジトリ外に置くのは次の3種類だけとする。それ以外をローカルに置いて生成の入力にしない。

| 対象 | 理由 | 扱い |
|---|---|---|
| Tale Wikiクロール原文（約855MB） | 大きく、再取得できない時点の記録である | 版を固定し、ハッシュをリポジトリへ記録する。取得先はGoogle Driveの既存zipとし、`data/official/`とは別に、クロール版とハッシュを`docs/pipeline-design.md`の付録へ記録する。再生成時は取得してハッシュを照合し、不一致なら失敗させる |
| 生成の中間物 | 入力から作り直せる | `tools/talewiki/build/`へ出力し、Gitへ入れない。`.gitignore`へ追加する |
| snapshot実体 | リリース時に生成するデータである | Gitへ入れない。既存どおりリリース時に生成し、Neonへ投入する |

クロール原文をリポジトリへ入れる案は採らない。855MBはcloneとレビューの負担が大きく、内容も更新の対象ではない。ただし、版とハッシュを記録しない現状は改める。どのクロールから生成したかが分からない状態を残さない。

### 4.3 生成物の配置

| 生成物 | 置き場所 | Gitへ入れるか |
|---|---|---|
| 知識ビューHTMLとJSON | `tools/talewiki/build/views/` | 入れない |
| packedデータ | `apps/web/public/talewiki-data/` | 入れる。GitHub Pagesが静的配信するため |
| 検索語彙 | `apps/web/public/talewiki-data/search-vocabulary.json` | 入れる。正データから生成する |
| snapshot | リリース時の作業領域 | 入れない |
| 評価結果 | 実行時の出力 | 入れない。質問だけを`eval/questions.json`へ置く |

packedデータをGitへ入れる理由は、表示がGitHub Pagesの静的配信であり、packedデータが配信物そのものだからである。生成物であることは、生成手順と検証で担保する。packedデータを手で編集しない。

## 5. データの設計

### 5.1 実体ドキュメントを正とする

知識の正は実体ごとの構造化ドキュメント（JSON）とする。現在のビューJSONをこの形へ寄せる。1実体につき1ドキュメントとし、次を持つ。

- 識別: 安定キー、種別、正式名、alias
- 分類: カテゴリ、鮮度、実用度
- 要約: summary
- 本文: セクションの列。各セクションは見出しと、段落、箇条書き、表のいずれかを持つ
- 事実: 出典、確度、観測日、期限を持つ事実の列
- 関係: 相手の安定キーと関係の種類
- 出典: 出典名とURLの列

HTMLはこのドキュメントから描画する。packedデータの本文も、snapshotのchunksとfactsも、同じドキュメントから作る。HTMLを解析して構造へ戻す処理は廃止する。

この変更により、現在pack段階で落ちている構造化フィールドは、事実としてsnapshotへ入る。LLMへ届くかどうかがHTMLへ描画したかどうかで決まらなくなる。

### 5.2 正データの種類と入り方

知識ビューへ情報が入る経路は、次の2種類だけに絞る。

1. 実体ドキュメントへの取り込み。正データJSONを読み、対象実体のドキュメントへセクションまたは事実として加える。ボス攻略補完、計算式、ボス防御、実情観測、略語、情勢、因果、調査記録、talesdb取り込みはすべてこの経路にする。
2. 初期生成。クロール原文と分類データから実体ドキュメントの初期状態を作る。

間接継承（旧生成の本文を引き継ぐ経路）と、スクリプト内蔵のHTML文字列は廃止する。talesdb取り込み系8件と`apply_encrypt_probability.py`が持つ内容は、`data/`配下のJSONへ移す。移行時に内容を変えない。移したJSONと、移行前の描画結果が一致することを検証する。

実情観測は観測日、確度、期限、価格を構造化したまま取り込む。期限を過ぎた観測は生成時に除き、除いた件数を生成結果へ出す。価格観測には観測日を本文へ併記する。外部取引価格は使わない。

### 5.3 Knowledge、Supplements、Formula、Realityの位置づけ

現在の呼称は移行後に次のとおり対応させる。呼称そのものは設計の単位にしない。

| 現在の呼称 | 中身 | 移行後の置き場所 | 用途 |
|---|---|---|---|
| Knowledge | 知識ビュー本体、生成スクリプト、正データJSON、公式告知索引、評価 | `data/entities/`、`data/context/`、`data/official/`、`scripts/`、`eval/` | 実体ドキュメントの正データと生成処理 |
| Supplements | ボス攻略補完25件、ボス防御、計算式、実情観測 | `data/supplements/` | 実体ドキュメントへの取り込み入力 |
| Formula | 計算式32式（`formulas.json`）と説明文書、検証結果 | `data/supplements/formulas/` | 対象実体へのセクション描画と、事実としての保持 |
| Reality | 実情観測137件と、その部品4件、説明記録 | `data/supplements/reality/` | 対象実体への事実としての取り込み。期限と確度を保持する |

Supplementsを残す理由は、ボス攻略、計算式、ボス防御、実情観測がクロール原文にも公式告知にも無い補完情報であり、実体ドキュメントの入力として必要だからである。ただし、現在の間接継承のままでは使われていると言えない。直接取り込みへ配線し、生成結果に取り込み件数を出すことで、使われていることを確認できる形にする。

Knowledgeの正データJSONについても同じである。生成段階の入力として宣言されていないJSONは、残さないか、宣言して使うかのどちらかにする。宣言の無いJSONを`data/`へ置かない。

## 6. 生成の設計

### 6.1 段階の宣言

生成は次の段階に分ける。各段階は`scripts/pipeline.py`に、入力、出力、処理の3点で宣言する。段階の順序は宣言の順序で決まる。スクリプト同士が互いを呼ぶ形にしない。

| 段階 | 入力 | 出力 | 処理 |
|---|---|---|---|
| 1. 取得確認 | クロール版とハッシュの記録 | 作業領域のクロール原文 | 取得し、ハッシュを照合する。不一致は失敗 |
| 2. 初期生成 | クロール原文、分類データ | `build/entities/`の実体ドキュメント | 実体の初期状態、分類、鮮度、実用度を作る |
| 3. 取り込み | 実体ドキュメント、`data/`配下の正データ | `build/entities/`の更新 | セクションと事実を加える。期限切れ観測を除く |
| 4. 関係付け | 実体ドキュメント | `build/entities/`の更新 | 内部リンクと関係を確定する。相手が無い関係は失敗 |
| 5. 校正 | 実体ドキュメント | `build/entities/`の更新 | yomiyasuの観点による定型修正を適用する |
| 6. 描画 | 実体ドキュメント | `build/views/`のHTML | 表示用HTMLを作る |
| 7. 検証 | 実体ドキュメント、HTML | 検証結果 | 7章の検査を行う。失敗したら次へ進まない |
| 8. packed生成 | 実体ドキュメント、HTML | `apps/web/public/talewiki-data/` | 索引、バンドル、検索語彙を作る |
| 9. snapshot生成 | 実体ドキュメント | 作業領域のsnapshot | entities、views、chunks、facts、relations、aliases、categories、sources、vocabularyを作る |
| 10. snapshot検証 | snapshot | 検証結果 | 既存の`validate_snapshot.py`で検証する |

段階2から5までは入力を書き換えず、段階ごとに別の出力先へ書くか、同じ作業領域でも段階の前後でハッシュを記録する。どの段階で何が変わったかを追える形にする。

現在の`apply_*`26件は、段階3と段階5へ振り分ける。振り分けは移行手順（9章）で1件ずつ決め、表として本書へ追記する。振り分けが決まらないものは移行しない。

### 6.2 1コマンド再生成

再生成は次の1コマンドで行う。引数でリポジトリ外のディレクトリを指定する形は廃止する。

```sh
python3 tools/talewiki/scripts/pipeline.py
```

必要な場合は段階の指定と、クロール原文の取得先だけを引数で渡す。既定値はリポジトリ内の配置とする。

実行結果はJSONで出す。含める項目は次のとおりである。

- クロール版とハッシュの照合結果
- 実体の件数（種別別）
- 取り込みの件数（正データの種類別。ボス攻略補完、計算式、ボス防御、実情観測、略語、情勢、因果、調査記録、talesdb取り込み）
- 期限切れで除いた観測の件数
- 検証結果（7章の各検査の件数）
- packedデータのファイルとバイト数
- snapshotのentities、views、chunks、facts、relations、aliases、vocabularyの件数と検証結果

取り込み件数が0の正データがある場合は失敗させる。配線されていない正データが残る状態を、生成の成功として扱わない。

### 6.3 packedとsnapshotの関係

移行後は、packedデータとsnapshotを、どちらも実体ドキュメントから作る。packedデータからsnapshotを作る経路は廃止する。

`convert_packed.py`は移行期間だけ残す。移行が終わり、実体ドキュメントから作ったsnapshotが現行snapshotと同等であることを確認した時点で削除する。削除の判断は、9章の移行手順の最後に置く。

factsとvariantsは空で出さない。事実は実体ドキュメントの事実から作る。variantsは、同一実体の別形態（取引可能と帰属など）を表す場合にだけ使う。使う条件を決められない間は、空である理由をsnapshot形式定義へ明記する。

relationsは、内部リンクから抽出した汎用の`related`だけにしない。関係の種類を持つものはその種類で出し、種類が分からないものだけを`related`とする。

### 6.4 決定性

同じ入力からは同じ出力が出る形にする。

- 実体、セクション、関係、aliasの並び順を固定する。
- 生成日時を出力へ含めない。含める必要がある場合は、入力の版から決まる値を使う。
- gzipの圧縮は、ヘッダの時刻を固定する。
- 2回続けて生成し、packedデータとsnapshotのハッシュが一致することを検証に含める。

現在のpackedデータは、生成のたびに差分が出るかどうかが確認できていない。決定性が無いと、packedデータの差分が内容の変更なのか生成の揺れなのかを判別できない。

## 7. 検証の設計

検証は生成の一部とし、次の検査を行う。1件でも失敗したら生成を失敗させる。

| 検査 | 内容 | 現在の状態 |
|---|---|---|
| 件数 | 実体の件数が種別別に前回から説明できる範囲で変わること | 件数は出るが、増減の理由は記録されない |
| 内部リンク | リンク先の実体が存在すること | 実施済み（20,945件検査、切れ0件） |
| 空セクション | 見出しだけで本文が無いセクションが無いこと | 実施済み（0件） |
| 取り込み件数 | 正データの種類別に、取り込んだ件数が0でないこと | 無い |
| 期限 | 期限切れ観測が本文へ残っていないこと | 無い |
| 出典 | 事実に出典と確度があること。観測には観測日があること | 無い |
| 決定性 | 2回生成してハッシュが一致すること | 無い |
| snapshot | 既存の`validate_snapshot.py`がvalidであること | 実施済み |
| 評価 | `eval/questions.json`の質問で候補が当たること | ローカル測定のみ。Neon検索とLLM回答の測定は未実施 |

評価は、生成の検証とは分ける。候補の当たりはローカルで測れるが、Neon検索とLLM回答は実環境でしか測れない。精度が上がったとは、評価セットの測定結果がある場合にだけ言う。

CIでは、クロール原文を必要としない範囲の検証を行う。正データJSONの形式、スクリプトの単体テスト、fixtureを使った生成、packedデータと正データの整合である。クロール原文を必要とする全件生成は、ローカルとリリース時の手順とする。CIで全件生成を行わない理由は、クロール原文の取得と生成時間が、通常のPR確認の範囲を超えるためである。この線引きは、packedデータの差分をCIで完全には検証できないことを意味する。代わりに、packedデータを変更するPRでは、生成結果のJSONをPR本文へ含めることを必須とする。

## 8. 残すものと外すもの

判定の基準は1つだけとする。設計書であるか、システムが生成、表示、検索、質問のいずれかで使うかである。どちらでもないものはリポジトリへ入れない。ローカルに残すかどうかは本書の対象外とする。リポジトリへ入れないことは、削除することではない。

### 8.1 PR #57の78ファイルの判定

PR #57は閉じる。78ファイルのうち、残すもの64件と外すもの14件は次のとおりである。残す64件も、現在の置き場所`tools/talewiki/source/`のままでは入れない。4.1の配置へ移してから入れる。

残すもの64件:

- `tools/talewiki/source/README.md`
- `tools/talewiki/source/docs/knowledge-schema.md`
- `tools/talewiki/source/docs/redesign.md`
- `tools/talewiki/source/docs/taxonomy-freshness-editorial.md`
- `tools/talewiki/source/knowledge/abbreviations-context-data.json`
- `tools/talewiki/source/knowledge/af-seizo-skill.json`
- `tools/talewiki/source/knowledge/balance-entities-officialcheck-data.json`
- `tools/talewiki/source/knowledge/causal-events-data.json`
- `tools/talewiki/source/knowledge/character-views-summary.json`
- `tools/talewiki/source/knowledge/chogo-skill.json`
- `tools/talewiki/source/knowledge/content-abyss.json`
- `tools/talewiki/source/knowledge/content-afetiria.json`
- `tools/talewiki/source/knowledge/context-reinforcement-data.json`
- `tools/talewiki/source/knowledge/elso-kanjo-buff-final-data.json`
- `tools/talewiki/source/knowledge/gyokaku-skill.json`
- `tools/talewiki/source/knowledge/item-abyss-helm.json`
- `tools/talewiki/source/knowledge/item-rune-stone.json`
- `tools/talewiki/source/knowledge/missing-items-entities.json`
- `tools/talewiki/source/knowledge/missing-other-types-entities.json`
- `tools/talewiki/source/knowledge/monster-tiroros.json`
- `tools/talewiki/source/knowledge/npc-rila.json`
- `tools/talewiki/source/knowledge/place-arkron-fortress.json`
- `tools/talewiki/source/knowledge/proofreading-acquisition-data.json`
- `tools/talewiki/source/knowledge/restored-entities.json`
- `tools/talewiki/source/knowledge/ryori-skill.json`
- `tools/talewiki/source/knowledge/saishu-skill.json`
- `tools/talewiki/source/knowledge/system-eta.json`
- `tools/talewiki/source/knowledge/system-soul-link.json`
- `tools/talewiki/source/knowledge/talesdb-context-data.json`
- `tools/talewiki/source/knowledge/tsuri-skill.json`
- `tools/talewiki/source/supplements/boss-defense.json`
- `tools/talewiki/source/supplements/boss/README.md`
- `tools/talewiki/source/supplements/boss/aakan.json`
- `tools/talewiki/source/supplements/boss/aguni.json`
- `tools/talewiki/source/supplements/boss/alekuto.json`
- `tools/talewiki/source/supplements/boss/chikara-no-kongen.json`
- `tools/talewiki/source/supplements/boss/emesu.json`
- `tools/talewiki/source/supplements/boss/hekate.json`
- `tools/talewiki/source/supplements/boss/kuramoru.json`
- `tools/talewiki/source/supplements/boss/kyouaku-flame-gordon.json`
- `tools/talewiki/source/supplements/boss/morosu.json`
- `tools/talewiki/source/supplements/boss/nikkusu.json`
- `tools/talewiki/source/supplements/boss/reitia.json`
- `tools/talewiki/source/supplements/boss/relic-kishiniku.json`
- `tools/talewiki/source/supplements/boss/relic-shinchou.json`
- `tools/talewiki/source/supplements/boss/ruminasu.json`
- `tools/talewiki/source/supplements/boss/sekkeisha.json`
- `tools/talewiki/source/supplements/boss/sereana.json`
- `tools/talewiki/source/supplements/boss/serion.json`
- `tools/talewiki/source/supplements/boss/shikkeinin-anku.json`
- `tools/talewiki/source/supplements/boss/shinchou.json`
- `tools/talewiki/source/supplements/boss/shirairon.json`
- `tools/talewiki/source/supplements/boss/shiruban.json`
- `tools/talewiki/source/supplements/boss/shuujin-barbarol.json`
- `tools/talewiki/source/supplements/boss/suforutsendo.json`
- `tools/talewiki/source/supplements/boss/varuna.json`
- `tools/talewiki/source/supplements/boss/yorokobi-no-reitia.json`
- `tools/talewiki/source/supplements/formulas/formulas.json`
- `tools/talewiki/source/supplements/formulas/formulas.md`
- `tools/talewiki/source/supplements/reality/observations.json`
- `tools/talewiki/source/supplements/reality/parts/note-blog.json`
- `tools/talewiki/source/supplements/reality/parts/shitaraba.json`
- `tools/talewiki/source/supplements/reality/parts/vip-official.json`
- `tools/talewiki/source/supplements/reality/parts/x-sns.json`

外すもの14件:

- `tools/talewiki/source/docs/accuracy-and-remaining.md`（監査と残作業の記録）
- `tools/talewiki/source/docs/cross-brushup-quest.md`（調査記録）
- `tools/talewiki/source/docs/decisions-and-applied.md`（確認事項と反映の記録）
- `tools/talewiki/source/docs/missing-and-restored.md`（欠損監査の記録）
- `tools/talewiki/source/docs/reality-research.md`（実情調査の記録）
- `tools/talewiki/source/docs/sources-ingestion-proofreading.md`（取り込みと校正の記録）
- `tools/talewiki/source/docs/view-type-notes.md`（作業メモ）
- `tools/talewiki/source/knowledge/PACKED-REGENERATION.md`（`tools/talewiki/README.md`と重複）
- `tools/talewiki/source/knowledge/eval/last-result.json`（評価結果。生成物）
- `tools/talewiki/source/knowledge/eval/questions.json`（`tools/talewiki/eval/questions.json`と重複）
- `tools/talewiki/source/knowledge/quests-sample.json`（試作の抽出）
- `tools/talewiki/source/knowledge/recipes-sample.json`（試作の抽出）
- `tools/talewiki/source/supplements/formulas/verification-results.json`（検証結果。生成物）
- `tools/talewiki/source/supplements/reality/README.md`（観測の説明記録。形式の説明は`data/supplements/reality/README.md`として書き直す）

### 8.2 生成スクリプトの判定

`knowledge/*.py`49件と、旧記事生成の`*.py`は、次のとおり振り分ける。移行先は`tools/talewiki/scripts/stages/`である。1ファイルに複数の段階が混ざるものは、段階ごとに分ける。

段階3（取り込み）と段階5（校正）へ移すもの26件:

`apply_kanjo_wave.py`、`apply_encrypt_probability.py`、`apply_talesdb_context.py`、`apply_talesdb_tables.py`、`apply_talesdb_simulators.py`、`apply_talesdb_pages.py`、`apply_talesdb_ability.py`、`apply_talesdb_equipment.py`、`apply_talesdb_bonus.py`、`apply_talesdb_skill.py`、`apply_missing_items.py`、`apply_missing_other_types.py`、`apply_abbreviations_context.py`、`apply_context_reinforcement.py`、`apply_causal_events.py`、`apply_accuracy_audit.py`、`apply_knowledge_depth_audit.py`、`apply_pixelwatch_answers.py`、`apply_official_index.py`、`apply_proofreading_acquisition.py`、`apply_balance_and_entities.py`、`apply_elso_kanjo_buff_final.py`、`apply_formulas_to_views.py`、`apply_boss_defense.py`、`apply_research_notes.py`、`apply_yomiyasu_proofreading.py`。

このうち`apply_encrypt_probability.py`と`apply_talesdb_*.py`8件は、内容をJSONへ移したうえで、JSONを読む処理だけを残す。`apply_accuracy_audit.py`、`apply_knowledge_depth_audit.py`、`apply_pixelwatch_answers.py`は、監査と回答の反映を名前と処理に含む。内容を正データJSONへ移し、処理は汎用の取り込みへ寄せる。監査の経緯をコードに残さない。

段階2（初期生成）と段階4（関係付け）へ移すもの8件:

`build_item_views.py`、`build_quest_recipe_views.py`、`build_cross_views.py`、`build_restored_views.py`、`build_character_views.py`、`build_license_views.py`、`build_cross_links_and_tags.py`、`build_new_entity_classification.py`。

段階6（描画）へ移すもの:

`polish_views.py`の描画部分。`build_single_file_viewer.py`は、単体HTMLビューアの生成とパッチ適用の入口を兼ねているため、そのままでは移さない。入口の役割は`scripts/pipeline.py`へ、描画の役割は段階6へ分ける。単体HTMLビューア自体は、確認用の生成物として必要かどうかを移行時に決める。必要でなければ外す。

段階1（取得確認）と公式告知の取得へ移すもの2件:

`crawl_official_notices.py`、`build_official_notice_index.py`。

検証へ移すもの3件:

`verify_all_views.py`、`verify_cross_views.py`、`verify_cross_links_and_tags.py`。7章の検査として1つにまとめる。

packed生成へ移すもの2件:

`pack_knowledge_rag.py`、`regenerate_packed.py`。入力を実体ドキュメントへ変える。

外すもの:

- `apply_cross_brushup.py`、`apply_title_and_quest_fixes.py`、`remaining_brushup.py`。入口から呼ばれておらず、反映済みの修正である。反映内容が実体ドキュメントに残っていることを移行時に確認し、残っていなければ正データへ移してから外す。
- `derive_acquisition_257.py`、`derive_acquisition_691.py`、`extract-quest-recipe-sample.py`。一回限りの抽出である。抽出結果は正データ側に残す。
- 旧記事生成の`generate_data.py`、`supplements.py`、`editorial.py`、`restructure.py`、`entities.py`、`article_restructure.py`、`article_prototype.py`、`summary.py`、`titles.py`、`extract_body.py`、`pack_bundles.py`。初期生成が旧生成物を必要としなくなった時点で外す。それまでは移行期間の入力として扱い、リポジトリへは入れない。

### 8.3 ドキュメントの判定

リポジトリへ入れるドキュメントは、次の4件だけとする。

- 本書（`tools/talewiki/docs/pipeline-design.md`）
- 知識スキーマ設計（現在の`knowledge/schema-design.md`と`knowledge/view-definitions-and-rollout.md`を統合）
- 再設計（現在の`redesign-architecture-2026-12-18.md`、`redesign-db-schema-2026-12-18.md`、`redesign-api-2026-12-18.md`、`redesign-implementation-plan-2026-12-18.md`、`rag-prompt-mock-2026-12-18.md`を統合）
- 分類、鮮度、編集方針（現在の`taxonomy-draft.md`、`editorial/guidelines.md`、分類と鮮度の決定を統合）

外すドキュメントは次のとおりである。いずれも監査、調査、作業の記録であり、結論は実体ドキュメントか正データへ反映済みである。反映されていない結論が見つかった場合は、ドキュメントを残すのではなく、正データへ移す。

`knowledge/`配下37件のうち、設計2件（`schema-design.md`、`view-definitions-and-rollout.md`）を除く35件:

`PACKED-REGENERATION.md`、`accuracy-audit-2026-12-22.md`、`acquisition-257-resolution-2026-12-22.md`、`answers-1-7-10-research-2026-12-22.md`、`answers-13-16-research-2026-12-22.md`、`answers-8-9-11-12-research-2026-12-22.md`、`answers-applied-2026-12-22.md`、`balance-entities-officialcheck-2026-12-22.md`、`buff-stacking-research-2026-12-22.md`、`cross-brushup-audit-2026-12-18.md`、`cross-brushup-notes-2026-12-18.md`、`cross-brushup-official-2026-12-18.md`、`cross-brushup-reality-2026-12-18.md`、`elso-kanjo-buff-final-2026-12-22.md`、`elso-kanjo-buff-recheck-2026-12-22.md`、`gaps51-research-2026-12-22.md`、`ingestion-2026-12-21.md`、`knowledge-depth-audit-2026-12-22.md`、`missing-entities-audit-2026-12-20.md`、`missing-items-audit-2026-12-22.md`、`missing-other-types-audit-2026-12-22.md`、`official-crawl-completion-2026-12-22.md`、`official-index-2026-12-22.md`、`polish-notes-2026-12-18.md`、`proofreading-acquisition-2026-12-22.md`、`quest-archive-inventory-2026-12-18.md`、`quest-nonfunctioning-2026-12-18.md`、`quest-reality-research-2026-12-18.md`、`quest-recipe-extraction.md`、`questions-for-pixelwatch-2026-12-22.md`、`remaining-work-completion-2026-12-22.md`、`restored-entities-2026-12-20.md`、`talesdb-inventory-2026-12-21.md`、`top-tier-audit-2026-12-22.md`、`yomiyasu-proofreading-2026-12-22.md`。

直下とその他の記録:

`classification-v1-summary.md`、`freshness-pilot-100.md`、`freshness-v1-summary.md`、`damage-formula-inventory.md`、`decision-sheet-2026-12-12.md`、`description-audit-2026-12-11.md`、`merge-candidates-audit-2026-12-13.md`、`next-regeneration-queue.md`、`undecided-65-decisions.md`、`editorial/progress.md`、`editorial/sample-equipment.md`、`research/external-reality-sources-2026-12-11.md`、`research/reach-reassessment-2026-12-15.md`、`knowledge/views/`配下のメモ7件（`content-system-notes.md`、`cross-links-and-tags-notes.md`、`index-tag-realignment-decision.md`、`item-notes.md`、`monster-npc-place-notes.md`、`quest-recipe-notes.md`、`remaining-items-notes.md`）。

調査記録については、結論、根拠、観測日、確度を`data/context/`の調査記録データとして保持し、実体ドキュメントへ取り込む。調査の経緯そのものは入れない。

### 8.4 その他のデータの判定

| 対象 | 判定 | 理由 |
|---|---|---|
| `crawl/`（約855MB） | リポジトリ外。版とハッシュを記録 | 4.2のとおり |
| `generated/`（約133MB） | 外す。移行期間のみ入力 | 初期生成が直接クロール原文を読む形へ変える |
| `knowledge/views/`（HTMLとJSON） | 生成物として扱う。Gitへ入れない | 実体ドキュメントから描画する |
| `knowledge/views/`直下のJSON 9件 | 正データとして移す | alias、検索語彙、資料棚、関係、難易度と実用度は生成の入力である。`manifest.json`と`verification.json`は生成物として外す |
| `classification-v1.json`、`classification-v2.json`、`classification-v3.json` | 最新版だけを正データとして移す | 分類の入力である。旧版は入れない |
| `freshness-v1.json`、`freshness_batches/`、`freshness-pilot-100.json` | 最新の判定だけを正データとして移す | 鮮度の入力である。試行と作業単位の分割は入れない |
| `tag-overrides.json`、`reach-overrides.json`、`name-stem-index.json`、`classification-v1-undecided-excerpts.json` | 入力として使われているものだけ移す | 使われていないものは外す。移行時に参照を確認する |
| `official-notice-*.json`、`official-notice-*.jsonl` | `data/official/`へ移す | 公式告知の索引と取得結果は生成の入力である |
| `knowledge/eval/questions.json` | `tools/talewiki/eval/questions.json`へ一本化 | 評価の入力である |
| `knowledge/eval/last-result.json`、`knowledge/eval/run_eval.py` | 結果は外す。実行処理は検証へ移す | 結果は生成物である |
| `snapshots/`、`preview/`、`editorial/batches/` | 外す | 生成物と作業単位の記録である |
| `talewiki-crawl-2026-11-04.zip` | リポジトリ外。取得先として記録 | クロール原文の版である |

## 9. 移行手順

移行は次の順序で行う。各段階で、移行前と移行後の出力が一致することを確認してから次へ進む。一致しない場合は、差分の理由を特定するまで進まない。内容の変更を移行と同時に行わない。

1. 本書の承認。配置、段階、残すものと外すものについて承認を受ける。
2. 配置の作成。`tools/talewiki/docs/`、`data/`、`scripts/`を作り、設計書4件と正データを移す。この時点では生成処理を変えない。
3. スクリプトの移設。`knowledge/*.py`を`scripts/stages/`へ移し、入力と出力のパスをリポジトリ内の配置へ変える。処理の内容は変えない。旧生成物`generated/`は、この時点では移行期間の入力として残す。
4. 段階の宣言。`scripts/pipeline.py`を作り、6.1の段階を宣言する。初期生成8件を段階2と段階4へ組み込む。入口から呼ばれていなかった処理が、宣言に含まれる状態にする。
5. 正データの外部化。talesdb取り込み系8件と`apply_encrypt_probability.py`の内蔵内容をJSONへ移す。移行前後の描画結果が一致することを確認する。
6. 直接取り込みへの配線。ボス攻略補完と実情観測を、旧生成経由ではなく実体ドキュメントへ直接取り込む。期限、確度、観測日の保持と、期限切れ観測の除去をこの段階で入れる。取り込み件数を生成結果へ出す。
7. 初期生成の直接化。初期生成が`generated/`ではなくクロール原文と分類データを読む形へ変える。旧記事生成のスクリプトはここで不要になる。
8. 実体ドキュメントの正規化。ビューJSONを5.1の形へ寄せ、HTML描画、packed生成、snapshot生成を実体ドキュメントから行う。HTML解析によるsnapshot変換を廃止し、`convert_packed.py`を削除する。
9. 検証の追加。7章の検査を生成へ組み込む。決定性の検査と、取り込み件数が0の場合の失敗を含める。
10. PR #57のクローズと、残す64件の移設。8.1の判定どおりに配置する。
11. 実環境確認。snapshotリリース後、公開検索、知識ビュー表示、質問で代表語を確認する。確認する語は、アフェH、エオニス・ラピスの価格、イェフネンの金策、感情隔離室、インクリプト確率、シエナのオーラ追加オプション、イルミ、地下労働、懲役、ルビコナの難易度、アークロン勲章、コラボ装備、経験値バフの重複とする。

各段階はPRを分ける。分ける理由は、差分の理由を特定できる単位にするためである。1つのPRに配置変更と内容変更を混ぜない。

## 10. 未確定事項と、承認時に決めること

次の事項は本書では決めていない。承認時に決めるか、決めない理由を記録する。

1. クロール原文の取得先と版の記録方法。Google Driveの既存zipを使うか、別の保管先へ移すか。ハッシュの記録先は本書の付録とする案である。
2. 単体HTMLビューアを残すかどうか。確認用の生成物として必要か、packedデータと公開画面で足りるか。
3. variantsを使う条件。同一実体の別形態をどこまで分けるか。
4. CIで全件生成を行わない線引き。packedデータの差分をCIで検証できないことを受け入れるか、クロール原文をCIから取得できる形にするか。
5. 実体ドキュメントの形式の詳細。セクションと事実の項目は、移行手順8の前に形式定義として別に定める。
6. 評価の測定範囲。ローカルの候補測定までとするか、Neon検索とLLM回答までActionsで測るか。

## 11. 本書の位置づけ

本書は2026-12-22に承認済みである。9章の順序で進め、各段階の結果を報告する。設計と異なる実装が必要になった場合は、実装の前に本書へ理由と代替案を追記し、承認を受ける。

## 付録: クロール版の記録

4.2のとおり、Tale Wikiクロール原文はリポジトリへ入れず、版とハッシュをここへ記録する。再生成時は取得したzipのハッシュを照合し、不一致なら失敗させる。

| 項目 | 値 |
|---|---|
| ファイル名 | `talewiki-crawl-2026-11-04.zip` |
| クロール版 | 2026-11-04 |
| サイズ | 164,127,340 バイト（約156.5 MiB） |
| SHA-256 | `44b7ae115c52295a941005df53d4abfd1c6741e03203efebfa2ddd8c004da191` |
| 取得先 | Google Driveの既存zip |
