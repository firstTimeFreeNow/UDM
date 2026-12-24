# 計算機能の正データ（calc/）

## 登録簿（段階1）

`registry/entries.json` は計算機能の登録簿であり、実体データや実行可能な計算規則ではない。計算機10件、シミュレータ11件、関連用語を登録する。アバター試着・関連DBは保留、累積確率ページの全利用者集計は除外する。一般式の累積確率計算は別の用語として登録する。

## 生産者・消費者

名称と対応を確認した編集者がJSONを更新する。韓国語は既存の収集記録にある原文を保持し、今回の登録のためにTalesDBへアクセスしない。未確認の原名・日本版正式名称・実体対応は推測で埋めない。出典URLは参照情報であり、生成処理が取得する入力ではない。

`scripts/calc_registry.py` がスキーマと参照を検証する。既存の `talewiki_snapshot.FILES` と同様に、必須項目・型・列挙値をPythonの宣言と標準ライブラリで検査し、依存ライブラリは追加しない。

`pipeline.py` の取り込み段階の先頭で `validate_calc_registry` を実行する。知識ビューへの既存補足処理より先に全件を読み、登録0件・種別0件・不正参照で停止する。実体参照はsnapshot生成と同じ `load_input` / `assign_stable_keys` で照合する。`verify.py` では全取り込み・校正の後に再検証し、登録件数・照合件数・正式名称未確定件数を生成結果へ報告する。`--skip-apply` でも検証は省略しない。

登録簿はこの検証と禁止表記検査の入力であり、画面・RAGへそのまま配布しない。packed・snapshotのファイル構成、API、実体属性、UIはこの段階では変更しない。

## スキーマ

ルートは `generatedAt`（更新日）と `entries`（登録配列）。各登録の必須項目と型は `scripts/calc_registry.py` の `REGISTRY_FIELDS`、列挙値は同ファイルを正とする。未知の項目もエラーにする。

| 項目 | 用途 |
|---|---|
| `stable_key` | 登録を識別する固定キー。機能は `calculator:` / `simulator:`、実体でない用語は `term:`。名称変更では変えない。concept実体を作るキーではない |
| `kind` | `calculator` / `simulator` / `term` |
| `label` | 登録対象を識別する作業用日本語ラベル。正式名称や公開用文言として使わない |
| `status` | `pending`（登録済み・計算未実装）、`deferred`（保留）、`excluded`（除外） |
| `entity_ref` | 関連する既存実体のstable_key。機能の文脈の参照先であり、韓国版アイテムとの同一性の保証ではない。未確認・該当なしは `null` |
| `kr_name` | 記録で確認できた韓国語原文。未確認は `null` |
| `jp_name` | 対応が確認された日本版正式名称。未確定は `null`。labelや韓国語を代わりの主表示にしない |
| `confidence` | 確定した名称対応の出典の確度。既存検索語彙の `single` / `multi` を使う。対応未確定は `null`（新しい確度区分は設けない） |
| `forbidden_names` | 生成物・製品文言に使えない表記。aliasや検索語彙には登録しない |
| `vocabulary_refs` | `vocabulary/search-vocabulary.json` の `term` への参照。別名・展開先・確度を複製しない。曖昧語は既存の文脈区別を維持する |
| `source` | `{type, ref}` の配列。`external` は既収集記録の出典URL、`talewiki` は既存実体キー、`existing` はdata配下の既存資料の相対パス |
| `simulator_id` | 登録済みシミュレータのID。該当なしは `null`。保留・除外の登録は利用可能な案内先を意味しない |
| `calc_rule_ids` | `rules/entries.json` の規則ID参照。段階3で双方向照合する。保留・除外対象は空配列 |
| `formula_refs` | `supplements/formulas/formulas.json` の既存 `id`。式本体・変数・数値は複製しない。参照は韓国版と式が同じであることの保証ではない |
| `note` | 名称対応の根拠・未確定点・文脈の区別 |

継承書という検索語は既存語彙の「継承呪文書」を参照するが、韓国版の個別アイテムとの対応は未確定のまま分ける。韓国版クラウン段階制と日本版の評価・ランクも別登録とする。個別バフの名称・倍率・重複可否、材料・費用・確率などの日本版正データはここに転記しない。

## 禁止表記の検査

全登録の `forbidden_names` を集め、生成した知識ビューのHTML・JSON、WebのTaleWiki用画面・部品・ライブラリ、BFFのTaleWiki応答・プロンプトのソースを `verify.py` から検査する。JSONのUnicodeエスケープ、HTML文字参照も復号して検査し、検出時は生成を失敗させる。禁止語を定義するこの正データ・README・テストは検査対象にしない。

```sh
python3 -m unittest discover -s tests/talewiki -v
python3 tools/talewiki/scripts/pipeline.py \
  --external-manifest tools/talewiki/data/external-manifest.json \
  --build-dir /tmp/talewiki-calc-registry
```

実体や検索語彙を追加するときは既存の `entities/`・`vocabulary/` の作法で先に登録し、この登録簿から参照する。既存の式は `supplements/formulas/` だけで管理する。

## 日本版パラメータ（段階2）

`parameters/sets.json` に優先6対象と主流装備・スキルの初期付与分を置く。現在は日本版8セット、韓国参考値3セット。日本版はシエナのオーラ追加オプション27範囲（9種類）、発現・増幅10遷移、攻撃系テシスコア24段階、Lv310装備の+12→+15、週間SEED上限の内訳、エタ1→100の99遷移、アビスヘルムの能力値範囲、ルシアンの極・ヴォーテックスの性能である。

原文から抽出した各セルをレビューする小さなパラメータ集（約48KB）のためGitで管理する。大量の装備・スキル全件を機械収集したデータではない。大規模な個別データの展開は既存の外部マニフェストへ入れる基準に従い、今回新しい外部オブジェクトやマニフェスト項目は追加しない。

### パラメータスキーマ

ルートは `generatedAt` と `parameter_sets`。必須項目・型の正本は `scripts/calc_parameters.py` の `PARAMETER_FIELDS`。数値の正データであり、計算規則は下記の段階3へ分離する。

| 項目 | 用途 |
|---|---|
| `id` | `jp:` / `kr_reference:` を先頭にしたパラメータセットの固定ID |
| `rule_id` | 対象の登録簿stable_key。段階3で定義する規則の参照先として確保し、現段階では実行可能な規則の存在を意味しない |
| `entity_refs` | 付与対象の既存実体stable_key。独立したスキル実体がない性能は既存キャラクター内でスキル名を持つ |
| `region` | `jp` / `kr_reference`。原文の言語と、適用する地域は別に扱う |
| `values` | 種類を表す `type`、数値・確率・材料数・範囲・通貨・失敗時挙動などの型付きデータ。確率は0〜1の十進文字列、個数・SEED・経験値は整数。能力値の割合範囲とスキル威力は単位を明示して保持し、確率と混同しない |
| `source` | 出典の種別・URL、既存入力内のパス・SHA-256、表位置など。クロール原文や既存正データを参照し、本文は複製しない |
| `observed_at` | 元データの観測日。名称対応の確認日や作業日で上書きしない |
| `confidence` | 既存の調査ノート区分 `confirmed` / `observed` / `inferred`。今回のパラメータは観測値 `observed` とし、公式確定情報へ格上げしない |
| `field_confidence` | 成功率・費用・材料・失敗時挙動などの個別確度。未確認は `null`。装備強化の成功率と費用も別々に持つ |
| `status` / `blocked_reasons` | `ready` / `blocked`。未確認の前提を残す場合は理由を必須にする |

既存Wiki原文のシエナ表とエタ表には韓国公式由来の情報が含まれるが、日本版と同一というユーザー確認を受けて日本版として採用した。根拠は出典の `jp_equivalence` に適用範囲と確認日を持たせる。これはTalesDB側の別の増幅表・コア表・韓国版費用への一括適用ではない。原文には引き続き `original_region: kr` を残す。

数値の出典があることと、計算に必要な前提が揃っていることは分ける。日本版シエナ増幅・コア強化はこの表に失敗時挙動の記載がないため `unknown` / `blocked` とする。補助系コアの材料半量や丸めは今回定義しない。`ready` は数値セットとしての状態であり、計算機能の公開・利用可能を意味しない。

### 生成への接続と検証

`validate_calc_registry` の後に `validate_calc_parameters` を置き、既存の全補足処理の後に `apply_calc_parameters` を実行する。いずれも既存の `TALWIKI_DATA_DIR` / `TALWIKI_ROOT_DIR` / `TALWIKI_KNOWLEDGE_DIR` を使う。追加の環境変数・APIキーは不要。

生成時に出典のSHA-256を照合し、既存の表パーサーで結合セルを展開して、パラメータと出典の数値が一致することを検査する。エタはレベル別表と区間合計表も突き合わせ、100→101の参考行は採用しない。出典や値の片方だけを書き換えた場合、黙って通さない。

日本版・韓国参考値の各セット件数、優先6対象、付与開始したsystem・item・characterの件数、出典、日付、確度、失敗時挙動を検査する。排他抽選の確率和は十進数で厳密に1と照合し、範囲の逆転・重複、段階遷移の欠落、未確認前提の既定値採用も失敗させる。

日本版のセットだけを既存実体の `attributes.calc_parameters` へ付与する。古い付与は置換・削除し、再実行でも重複させない。付与値には出典・地域・保留理由と、検証から導出する `eligible_for_default` を含める。日本版かつ確認済み相当の確度・前提が揃うセットだけがtrueとなり、韓国参考値・未確認の失敗時挙動は必ずfalseとなる。`verify.py` は付与値を正データと再照合し、韓国値の混入・改変・付与漏れで停止する。

snapshotの既存attributes・facts経路で保持するが、新しいテーブルやAPIは追加しない。packedの7ファイル目、計算規則、計算処理、HTML節の置き換え、シミュレータ案内・画面は後段で扱う。段階2ではそれらを実装しない。

## 計算規則（段階3）

`rules/entries.json` に宣言的な規則20件を置く。計算機10件、アバター・全利用者集計を除くシミュレータ9件、一般式の累積確率1件である。`simulator:avatar` は保留、`simulator:simstats` は除外を維持し、後者を再有効化せず `term:cumulative-probability` を使う。concept実体・別の検索語彙は作らない。

`calc_rule_ids` と規則の `registry_key` は双方向で照合する。規則名は日本版正式名称が確認済みならその名称、それ以外は登録簿のstable_keyにする。韓国語原文は登録簿だけで保持し、主表示へ代用しない。参照元の出典・実体キーも照合する。

### 規則スキーマ

ルートは `generatedAt` と `rules`。必須項目・型の正本は `scripts/calc_rules.py` の `RULE_FIELDS` / `INPUT_FIELDS` / `OUTPUT_FIELDS` / `METHOD_FIELDS`。未知の項目、重複ID、参照切れ、対象欠落、0件をエラーとする。

| 項目 | 用途 |
|---|---|
| `id` / `registry_key` | 今回は対象登録簿と同じ固定キー。韓国語や作業ラベルから生成しない |
| `name` / `entity_refs` | 確認済み正式名称またはstable_keyと、既存実体への文脈参照。名称対応の保証を増やさない |
| `inputs` | `name`、`type`、`unit`、`range`（min/max）、`required`、`default`、`repeated`。未確認範囲はnull。既定値は今回すべてnull、所持品・装備・バフ等の繰り返し入力は明示する |
| `outputs` | `name`、`type`、`unit`、`rounding`。計算途中は丸めず、表示時だけhalf_upとdigitsを使う。未確定はunresolved/nullで、readyにはできない |
| `methods` | 方式の種類、`parameter_refs`、既存 `formula_refs`、入力・出力・表列を結ぶ `bindings`。式本体・パラメータ数値を複製しない |
| `prerequisites` | ID、required/unknown、説明、宣言的なcondition。現在は入力同士のless_than_or_equalとindependent_constant_probability。unknownを含む規則はblockedにする |
| `status` / `blocked_reasons` | 定義が揃うready、未確定事項を持つblocked。blockedには具体的な理由を必須にし、結果を出さない |
| `confidence` | 既存confirmed/observed/inferredまたはnull。readyは参照パラメータの最も弱い確度を引き継ぐ。一般式はconfirmed。未解決の規則はnullで保持する |
| `assumption` / `scope` | 規則自体が仮定か、適用範囲・対象外の機能。神鳥レリックは仮定と明示し、公式結果として計算しない |
| `source` | 登録簿の既存出典参照。数値の原文・観測日・確度はパラメータ側を参照し、再転記しない |
| `chat` | blockedまたはeligible_after_engine。後者もエンジン実装前は利用不可 |
| `simulator_id` / `guidance` | 既存IDと案内の方針。神鳥レリックはassumption_notice、箱はkorean_reference_notice。ルート・案内UIはまだ作らない |
| `random_trials` | 試行モードの対象かと上限参照。今回limit_refはnull、対象モードはpending_engineとし、乱数試行できない。次段階で合意済みの上限定数へ接続する |

`bindings` の `input:<name>` は入力参照、`<parameter_id>#/values/...` はローカルJSON Pointerである。任意の式文字列やPython/Go/TypeScriptコードを評価しない。既存の式は `supplements/formulas/formulas.json` のIDで参照し、未確定の変数対応・丸めを推測しない。インクリプトは日本版と同一の確率仕様という既存判断を維持するが、既存HTML内の式から型付き規則への接続がないためblockedにする。別の式正データを作って二重管理しない。

### 今回定義が揃っている範囲

- `calculator:eta`: 日本版1→100の表を、現在段階以上・目標段階未満の区間で選び、経験値・SEED・材料別個数を合計する。現在＝目標なら0。所持素材からの不足計算と100→101は含めない。
- `simulator:enhance`: Lv310の武器・鎧+12→+15の無割引期待値。失敗時維持、失敗時も材料・SEEDを消費する。各段階で確率一定の独立試行を仮定した幾何分布の期待回数と、その回数×1回の消費量を区間合計する。予算からの成功確率・乱数試行は対象外。
- `term:cumulative-probability`: 入力p、整数nについて独立・確率一定の一般式 `1-(1-p)^n` と幾何分布の期待回数 `1/p`。pは0〜1、nは0以上。n=0は累積確率0（p=1も含む）、p=0は累積確率0・期待回数は無限大、p=1は期待回数1。無限大は将来のエンジンで専用結果として返し、JSONの非有限数値にはしない。天井・段階変動・利用者集計は含めない。

累積確率・期待値は有限個の方式そのものの定義であり、既存ダメージ等の式を複製する場所ではない。今回のスクリプトは定義を検証するだけで計算しない。

残り17件は明示的なblockedである。例えばシエナ増幅・コア強化は失敗時挙動、追加オプションは既存種類除外後の再正規化・値の刻み・複数枠条件、ダメージは既存式の未確定事項や入力対応が残る。日本版パラメータがreadyでも、全機能の前提が揃ったとは扱わない。韓国参考パラメータは日本版規則の計算入力・既定値に使わない。

### 生成への接続

`validate_calc_parameters` の後、既存の補足処理の前に `validate_calc_rules` を実行する。パラメータは既存の原文ハッシュ・セル照合も経て読み、入力範囲が表の収録範囲内であること、失敗時挙動、費用列、出力参照、確度を検査する。取り込み件数は計算機・シミュレータ・一般式に分け、0件を許さない。`verify.py` は校正後にも同じ定義を再検証し、ready定義とblocked理由を報告する。禁止表記検査には配布前の規則JSONも含める。

packed・snapshotテーブルへの規則配布、Go/TypeScriptエンジン、API、乱数上限定数、セッション、画面、案内の描画は段階4以降で扱う。この段階では既存のpacked6件・snapshot10件の契約を変えない。

## 計算エンジンと配布（段階4）

`apps/bff/internal/domain/talewiki/calculation.go` と `apps/web/lib/talewiki/calc/engine.ts` が同じ宣言を解釈する。機能IDごとの式・確率・費用はコードに置かず、方式ごとの解釈だけを持つ。対象はreadyの3件で、17件のblockedは結果を返さない。段階4のエンジン実装時点ではチャット・セッション・API応答拡張・画面は分離し、チャットへの接続は後述する追加実装で扱う。

装備強化は数値入力とは別に、呼び出し元が実体から確認した部位・装備レベルをGo/TypeScript両エンジンへ渡す。武器または鎧であり、参照パラメータの `equipment_level` と一致する場合だけ計算する。対象情報の省略・対象外部位・未対応レベルでは数値を返さない。エンジン内にLv310や費用を固定しない。共通の数値ベクタはLv310武器を前提として実行し、対象可否は別の回帰ケースで検査する。

入力は規則で定義した名前・型・範囲だけを受け、余分な項目・必須欠落・文字列で渡された数値・非有限数・逆向き区間を拒否する。JSON数値はGo/JavaScriptで共通に正確な整数範囲（±9,007,199,254,740,991）までとする。数値は共通の最短十進表現を有理数として解釈し、費用・材料・期待回数は表示時にだけhalf_upで十進文字列へ変換する。累積確率も浮動小数点近似を丸めの根拠にせず、整数による上限・下限の両方が同じ表示値になるまで精度を上げる。境界と完全一致し得る小さい指数は有理数で厳密に計算する。確率0・1と試行0回は明示的に扱う。無限大の期待回数は `{ "kind": "infinity" }` とし、JSONの非有限数値を出さない。

エンジンは入力を変更せず、同じ定義・入力に同じ結果を返す。結果はstatus、rule_id、version、sha256、outputs、reasonsを持つ。入力不足・不正はinvalid_input、保留はblocked、旧データや未登録規則はunavailableである。これらは計算ユースケースの通常分岐であり、HTTPエラーや質問回数の消費には接続しない。

### 共通の配布文書

`tools/talewiki/calc_definitions.py` が検証済み正データから一つの文書を作り、packedの7ファイル目 `calc-definitions.json` と、snapshotの `calc_definitions.jsonl`（1行）のdocumentへ同じ内容を出力する。公開用登録簿は正式名称・stable_key・既存参照だけに絞り、作業ラベル・禁止語定義は配布しない。パラメータは日本版8セットだけを含め、韓国参考値を既定計算に入れない。既存式は正本から参照対象を投影するだけで、別の正データにしない。

文書はschema_version（現在1）、version（正データのgeneratedAt）、sha256、payloadを持つ。payloadはcanonical_jsonで直列化したJSON文字列であり、そのUTF-8バイト列をSHA-256で照合する。JSONBが外側のキー順や空白を変えても、文字列内部のバイト列とハッシュを維持する。versionが同日でも更新はsha256で区別し、版比較では両方を照合する。

snapshot行はdefinition_key（default）、document、content_hash。manifestのcalculationsへversion・sha256を載せる。投入先も `calc_definitions` 1テーブルとし、`0003_calculation_definitions.sql` が次のstagingだけへ作成する。既存activeを書き換えず、既存の件数・容量検証と原子的切り替えに乗る。投入検証で件数・版・ハッシュの不一致を拒否する。

BFFはapplicationのCalculationStoreポートをPostgreSQL adapterで実装し、main.goで組み立てる。読み取りは現在のtalewiki_activeだけから行い、定義を検証して純粋エンジンへ渡す。旧snapshotのテーブル未存在・空データはunavailableとし、他のDB障害は既存のエラー経路へ返す。Webは既存の `/UDM/talewiki-data/` から取得し、SHA-256と必要なら期待する版・ハッシュを照合する。新規ルート・認証・環境変数は追加しない。

新しい生成は7ファイル・11 JSONLだが、配信済みの6ファイルpackedと計算定義なしのsnapshotは読み取り互換を維持する。旧配布物に計算定義がない場合、別版やコード内定数へフォールバックして計算しない。現在Gitに固定されているpacked-manifestは公開済みの版を維持し、今回アップロード・本番データ切り替えは行わない。計算機能を公開するリリースでは、新しい生成packedの保存・マニフェスト固定とsnapshotリリースを両方行い、版・ハッシュを照合する。

`verify.py` の生成後検査は、両配布物の定義件数が0でないことと、文書・版・ハッシュが完全一致することを検証する。packed-manifestに任意のcalculations（version・sha256）を指定した場合は7件を必須とし、その版・ハッシュも照合する。アーカイブ取得では従来6件または追加JSONを持つ7件だけを許可し、新しいJSONも検証し終えてから配信先を置換する。

### 共通ベクタと実行

`vectors/engine.json` は両エンジンで使う共通ケース。期待値は正データと独立したDecimal/Fraction計算から作り、確率の端点、微小確率、大きい試行数、表示丸め、段階区間、材料の種類の切り替え、全blocked規則、誤入力を含める。`tests/talewiki/calculation_fixture.py` はGit内の入力からテスト文書を投影し、原文や外部サービスへアクセスしない。原文のハッシュ・表セル照合は通常生成とパラメータ検証で別途行う。

```sh
python3 -m unittest discover -s tests/talewiki -v
pnpm run test:api-client
go -C apps/bff test ./...
pnpm --filter @udm/web typecheck
```

## 検証データ（段階5のエンジン検証範囲）

共通ケースは137件。初期54件に、half_upの境界4種類×指数5種類×隣接数値3点の60件、原文表との照合16件、完全一致の丸め境界・最小非ゼロ確率・最大試行数など7件を加える。境界検査にも最大試行数9,007,199,254,740,991を含め、精度の追加が必要な入力を検査する。例えばp=0.06376098137281204、n=2は `0.123456` となり、浮動小数点近似による `0.123457` を許さない。

`scripts/calc_vectors.py` はランタイムの計算定義ではなく、検証専用の独立した期待値生成・照合処理である。確率の期待値は小さい指数をFractionで、それ以外を80桁・160桁のDecimalで計算し、両精度の表示結果も照合する。エンジンの結果を期待値へ転記しない。境界入力は再生成して欠落・変更を検出する。

原文照合は保存済み日本版側入力だけを読み、既存の出典ハッシュを検証する。エタは正データのレベル別表とは別の区間合計表11行と全区間合計を使う。未確定の100→101行は含めない。装備強化は原文の3行の百分率・SEED・材料から期待値と全区間合計を計算する。正規化済みparameter.valuesやパラメータ抽出関数から期待値を作らず、韓国参考値も使わない。エタの原文が韓国公式由来であることと、日本版同等との既存のユーザー確認は出典情報のまま維持する。ライブサイト・TalesDBへの取得は行わない。

`validate_calc_rules` の直後に `validate_calc_vectors` を実行し、取り込み件数 `calc_vectors` の0件を拒否する。`verify.py` も数値・原文表との照合を再実行する。全規則のready/blockedケース、ID重複、失敗時の数値混入、期待値の改変、原文の改変、境界ケースの欠落は生成を停止させる。テストケースは検証専用としてGitに保持し、配布文書・packed・snapshotへは追加しない。

GoとTypeScriptは同じ137件に加え、確率と試行回数に対する累積確率の単調性・0〜1の範囲、0〜12桁それぞれの丸め、エタの材料切替点をまたぐ加法性を検査する。blockedは数値を返さず既存の具体的な保留理由を維持する。排他確率和1・地域分離・出典セル照合は既存パラメータ検証も継続する。

```sh
# 出典入力を取得・ハッシュ照合する既存の10段階生成
python3 tools/talewiki/scripts/pipeline.py --external-manifest tools/talewiki/data/external-manifest.json --build-dir /tmp/udm-calculation-validation
# 通信・DBを含まないGo累積確率処理単体の参考計測
go -C apps/bff test ./internal/domain/talewiki -run '^$' -bench BenchmarkCumulativeProbability -benchmem
```

計算処理単体の参考計測は、API・DB・通信や実ユーザーの負荷を含む実測の代わりにはならない。段階5全体の合格条件は未達であり、後述のチャット接続後も実LLM・実利用の評価を追加する。

## チャット計算・継続セッション

チャット計算は既存の `POST /v1/talewiki/ask` に接続する。OpenAPIへ追加するのは任意の `continuationToken`（リクエスト・応答）と `calculation`（応答）だけで、フォーム値は既存 `inputs`、不足項目は既存 `missingInputs` を再利用する。イベント種別・必須項目・認証は増やさない。done.datasetVersionは従来の知識データセット版のままとし、計算定義の版・ハッシュはcalculation.version / sha256に分ける。TypeScriptの追加項目の型はcontracts生成物を参照する。

対象は現在のready 3規則であり、数値入力の定義・範囲を維持する。一般確率はpとnを必須にして両出力を返す規則なので、期待回数だけを尋ねた場合も、現段階ではnをフォームで確認する。nを推測して埋めない。既存の語彙参照・実体キー・検索候補と計算意図で候補を絞り、候補がある場合だけGeminiにIDと入力をJSON抽出させる。既存の生成通信を使い、未知のJSON項目・複数JSON・コードフェンスを拒否する。入力ごとの根拠リテラルを質問文と照合し、部分的な数字の切り出し・不正な割合変換・未記載値・範囲外を棄却する。抽出失敗で数値を推測しない。

装備強化の対象は、既存の検索語分割で得た語と、active snapshotの正式名称・既存aliasを照合して一意に解決する。検索順位・類似名・LLMの判断だけでは確定しない。実体の既存 `attributes.slot` と `requiredLevel` / `条件` を読み、部位・レベルの欠落や矛盾も計算不可とする。新しい正データの複製、公開API項目、DB列は追加しない。対象外・未対応レベルは数値抽出前にも拒否する。継続フォームと自由文でも照合し直し、単独の段階入力では元の対象を維持する。装備を変更した継続質問で抽出に失敗しても、元の装備の費用を返さない。

不足項目は規則からまとめて生成し、既存の入力フォームへ渡す。区間の逆転などは同じセッションのフォームで訂正できる。フォーム継続では抽出を呼ばず、自由文の継続だけ再抽出する。最終回答の数値はエンジン結果から直接描画し、LLMの補足説明はバッファ後に数値・漢数字の混入を検査する。違反時は補足を捨てて定型回答を維持する。参照パラメータの出典・観測区分を添え、韓国公式由来で日本版同等性を確認した表も由来を維持する。抽出と最終補足はそれぞれ15秒、計算の準備から配信までは全体40秒で打ち切り、既存のHTTP書き込み期限に余裕を残す。通常の知識質問は既存RAGへ戻す。

`0004_calculation_sessions.sql` を既存ingestのmigration列へ追加する。`app.calculation_sessions` はsession_id、firebase_uid、rule_id、definition_version、definition_sha256、token_sha256、continuation_count、created_at、expires_atを持つ。質問・回答・収集中の入力値は保存しない。既存 `talewiki_reader` が存在するときだけこの表のSELECT / INSERT / UPDATE / DELETEを付与する。DB・ロール・Secretを新規作成しない。

入力状態はランダム値を含む不透明な継続トークンでブラウザへ渡し、DBに保存したトークン全体のSHA-256と照合する。単にJSONが読めても信用しない。利用者・規則・定義の版とハッシュを束縛し、DBトランザクションで単回使用を確保する。受理時にトークンを更新し、複数Cloud Runインスタンスからの同時再利用も拒否する。画面ではマウント中のチャットのメモリだけに保持し、アカウント変更で破棄する。会話履歴・LocalStorage・フィードバックへ保存しない。

初回だけ既存ReserveAskで通常ユーザー・全体枠を消費し、継続ではUsageを参照する。10回ちょうどまで継続でき、次回または60分ちょうどの期限到達時には、検証済みの状態から新セッションとして1回を消費する。別の計算・知識質問へ変わった場合も新規質問として数える。ユーザー無効化・app_configのask_enabledは継続にも適用する。計算定義が切り替わったら継続を終了して新規質問を求める。完了時は行を削除し、期限切れ行は次のセッション作成時に整理する。整理済み・改変済み・再利用済みのトークンは拒否し、LLM呼び出しを行わない。通信切断後の古いトークンも再利用できないため、新規質問が必要になる場合がある。

### 設定と反映順序

追加設定はすべて任意で、既存値の引き継ぎは不要。未設定時は以下の定数を使う。設定は `config.LoadTaleWiki` に集め、既存の検証方式で不正値を拒否する。

| 新しい環境変数 | 未設定時 | 用途 |
|---|---|---|
| `UDM_TALEWIKI_CALCULATION_ENABLED` | `false` | チャット計算の有効化 |
| `UDM_TALEWIKI_CALCULATION_MAX_CONTINUATIONS` | `10` | 一セッションの継続送信上限 |
| `UDM_TALEWIKI_CALCULATION_TTL_MINUTES` | `60` | 開始からの有効期限（分） |
| `UDM_TALEWIKI_CALCULATION_MAX_RANDOM_TRIALS` | `10000` | 将来のチャット乱数試行の上限。現時点の乱数モードは未実装で、設定しても利用可能にはならない |

Actionsから設定する場合は、UDMリポジトリの Settings → Secrets and variables → Actions → Variables → Repository variables に、上表と同名の4キーを任意で指定する。未登録でも既定値を使う。Secretではなく通常の設定値であり、既存のキーや値を改名・削除しない。このPRではVariablesの登録・変更を行わない。

反映時は、既存snapshotリリースでmigration 0004と計算定義を投入し、その後にBFF・Webをリリースして有効化する。この変更だけで本番のDB・環境変数・Secretを操作しない。既存の接続情報・Geminiキーを使い、新しい秘密値を要求しない。

### 評価と残っている範囲

`tests/talewiki/calculation_questions.json` は期待回数、累積確率、材料・費用、不足入力、blocked、韓国参考値、存在しない対象、知識との混在、未実装乱数、未記載値、全利用者集計の除外、入力区間訂正の14ケース。Goアプリ検査でスタブ抽出器の出力を注入し、規則・入力検証、エンジン数値との一致、フォーム継続を検査する。これは実LLMの言い換え抽出精度を測ったデータではない。Gemini adapterは偽HTTPサーバーで厳密なJSON受信と失敗分岐を別に検査する。

セッションは再利用・改変・他利用者・複数インスタンスの同時送信、上限・期限、話題変更、定義切り替えを検査する。既存の任意 `UDM_TALEWIKI_TEST_DATABASE_URL` を使う実DBテストも追加し、並行claim・回数・期限・ユーザー無効化・質問停止・トークン更新を実行する。テスト用の破棄可能なDBだけを指定する。

ログには抽出検証の成否、継続結果、開始からの経過秒、フォーム項目数・訂正項目数だけを出す。質問・回答・入力値・トークン・利用者IDを出さない。実際の入力時間・訂正頻度・抽出精度の実測を始めるための観測点であり、既定無効の状態では実利用データは集まらない。実LLM、ブラウザ実機、Neon本番、実利用時間・費用・抽出精度は未検証である。複合計算・乱数モード・シミュレータ画面と案内・未対応名称の候補精度も後続で扱い、段階5全体の合格とは扱わない。
