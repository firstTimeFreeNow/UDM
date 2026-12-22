# TaleWiki DBスキーマ・索引設計

作成: 2026-12-18
前提: Neon Free PostgreSQL、GitHub Actions手動実行で取り込み、閲覧・検索は公開、質問はGoogleログイン必須。

## 1. 基本方針

- 知識データの公開用スキーマは `talewiki_active` とする。
- 取り込み時だけ `talewiki_staging` を作り、検証後にスキーマ名を入れ替えて公開する。
- 切替後に旧世代は削除する。ロールバックはオブジェクトストレージに残した前スナップショットをGitHub Actionsで再投入して行う。
- 利用者・利用上限・フィードバックは知識データと分けて `app` スキーマに置き、知識データの版切替で消えないようにする。
- 全テーブルへ `dataset_version_id` を持たせて毎回絞り込む方式は採らない。索引とクエリを単純にし、Neon Freeの容量とコンピュートを節約する。
- 取り込み中は新旧2世代が一時的に並ぶため、1世代の目標容量は索引込み350MB以下とし、Neon Freeの1GBに収める。

## 2. 知識スキーマ

### dataset_meta

データセットの単一行メタデータ。

- `version`: スナップショットID
- `source_snapshot_uri`: オブジェクトストレージ上の場所
- `manifest_hash`: マニフェストのハッシュ
- `generated_at`, `imported_at`
- `entity_count`, `relation_count`, `fact_count`, `chunk_count`
- `embedding_model`, `embedding_dimensions`

### sources

出典。TaleWikiページ、公式告知、コミュニティ資料、観測記録を区別する。

- `id`: bigint主キー
- `source_key`: 安定キー、unique
- `source_type`: `talewiki` / `official` / `community` / `observation` / `generated`
- `title`, `url`
- `retrieved_at`, `published_at`
- `content_hash`
- `snapshot_uri`
- `metadata`: jsonb

### entities

実体を保持するテーブルである。種別は `item` / `monster` / `npc` / `place` / `content` / `system` / `skill` / `quest` / `recipe` / `character`。

- `id`: bigint主キー
- `stable_key`: 種別を含む安定キー、unique。URLと取り込み差分判定に使う
- `type`: 実体種別
- `name`: 表示名
- `normalized_name`: NFKC、正規化、空白・記号除去済みの検索用名称
- `slug`: URL用。`type + slug` でunique
- `summary`: 検索結果とembedding生成に使う要約
- `description`: 知識ビュー冒頭の説明
- `freshness`: `current` / `near_current` / `unknown` / `old` / `archive`
- `reach`: `mainstream` / `top` / `general` / `archive`
- `visibility`: `public` / `search_only` / `archive`
- `attributes`: 種別固有属性のjsonb。性能、入場条件、最大Lv等
- `primary_source_id`: sourcesへの外部キー
- `content_hash`: 差分判定用
- `updated_at`

種別固有属性をすべて列にしない。検索・絞り込み・並び替えに使う値だけを列または事実として持ち、表示専用の細部は `attributes` とビューJSONへ入れる。

### entity_aliases

別名、旧名称、略称、表記ゆれ。

- `entity_id`
- `alias`, `normalized_alias`
- `alias_type`: `alias` / `old_name` / `abbreviation` / `reading` / `variant`
- 主キー: `entity_id + normalized_alias + alias_type`

### entity_categories

探索用カテゴリ。表示タイトルへPrefixを付けず、カテゴリは別に持つ。

- `entity_id`
- `category_path`: 例 `item/weapon/rapier`
- `sort_order`
- 主キー: `entity_id + category_path`

### entity_variants

難易度などで実用度や条件が割れる実体の子要素。主にcontentで使う。

- `id`
- `entity_id`
- `variant_key`: 例 `normal` / `hard` / `hell` / `ex`
- `name`
- `reach`, `freshness`
- `attributes`: 入場条件、回数制限、報酬要約等
- unique: `entity_id + variant_key`

### relations

実体同士の関係。ドロップ、出現、製作、進化、交換、要求、報酬、販売等。

- `id`
- `from_entity_id`, `to_entity_id`
- `kind`
- `quantity`: numeric、nullable
- `quantity_text`: 「1〜3個」等の表示用
- `conditions`: jsonb。確率区分、必要Lv、好感度、難易度等
- `freshness`
- `valid_from`, `valid_until`
- `source_id`
- `natural_key_hash`: 重複排除用、unique
- `content_hash`

関係は向きを固定し、逆引きは索引で処理する。同じ意味の逆向き行を二重に作らない。

### facts

数値・条件・手順など、出典付きの事実。

- `id`
- `entity_id`
- `variant_id`: nullable
- `predicate`: 例 `hp`, `defense`, `entry_eta_level`, `max_level`, `formula`
- `value`: jsonb
- `value_text`: 表示・検索用
- `value_number`: numeric、nullable。比較・並び替え用
- `unit`
- `freshness`
- `valid_from`, `valid_until`
- `observed_at`, `expires_at`: 観測情報の期限管理用
- `source_id`
- `natural_key_hash`: unique
- `content_hash`

出典のない事実は取り込み検証で落とす。旧仕様は `valid_until` 付きで保持し、通常検索・表示から除外する。

### chunks

RAGと全文検索に使う本文断片。知識ビューのセクション、表の要約、手順等を単位にする。

- `id`
- `entity_id`
- `variant_id`: nullable
- `section_path`: 例 `入手方法/進化`
- `kind`: `summary` / `procedure` / `table` / `formula` / `note` / `history`
- `title`
- `body`
- `search_text`: 正規化済み検索用テキスト
- `freshness`, `reach`
- `source_id`
- `content_hash`
- `sort_order`

初期はチャンク単位embeddingを持たない。代表質問で候補漏れが確認できた場合だけ、別テーブルで追加する。

### entity_embeddings

実体サマリのembedding。

- `entity_id`: 主キー
- `model`
- `dimensions`
- `embedding`: `vector(768)` を初期案とする
- `content_hash`: 要約が変わったら再生成する判定用
- `generated_at`

モデルを変える場合は次元と互換性を確認し、全件再生成する。異なるモデルのembeddingを同じ索引へ混ぜない。

### view_projections

知識ビューの表示用構造化JSON。HTMLは保存しない。

- `entity_id`: 主キー
- `schema_version`
- `document`: jsonb。セクション、表、箇条書き、実体参照、出典参照
- `content_hash`
- `generated_at`

`document` 内の実体参照と出典参照は、取り込み時に存在検証する。表示時に必要な実体名やリンク先は、BFFがまとめて解決する。

## 3. appスキーマ

### users

- `firebase_uid`: 主キー
- `role`: `user` / `trusted` / `admin`
- `status`: `active` / `disabled`
- `daily_limit`: nullable。nullなら役割の既定値
- `created_at`, `last_seen_at`

メールアドレス、表示名、プロフィール画像は保存しない。

### usage_daily

- `firebase_uid`
- `usage_date`: Asia/Tokyoの日付
- `ask_count`
- `input_tokens`, `output_tokens`: 概算
- `rejected_count`
- 主キー: `firebase_uid + usage_date`

質問開始時に条件付き更新で回数を確保し、上限超過を防ぐ。全体上限も同じトランザクションで数える。

### usage_global_daily

- `usage_date`: 主キー
- `ask_count`
- `input_tokens`, `output_tokens`

### ask_feedback

- `id`
- `firebase_uid`
- `rating`: `good` / `bad`
- `category`: `missing` / `wrong` / `old` / `citation` / `other`
- `comment`: nullable
- `candidate_entity_ids`: bigint配列
- `dataset_version`, `model`
- `included_question`, `included_answer`: 利用者が明示的に添付した場合だけ
- `created_at`

### app_config

- `key`: 主キー
- `value`: jsonb
- `updated_at`

質問キルスイッチ、全体上限、モデルID等を置く。シークレットは置かない。

## 4. 索引

### entities

- unique: `stable_key`
- unique: `type + slug`
- btree: `normalized_name`
- GIN trigram: `normalized_name`
- btree: `type + visibility + reach + freshness`
- 部分索引: `visibility = 'public'` の実体だけを対象に、種別・実用度・鮮度で引く

### entity_aliases

- btree: `normalized_alias`
- GIN trigram: `normalized_alias`
- btree: `entity_id`

### relations

- btree: `from_entity_id + kind + freshness`
- btree: `to_entity_id + kind + freshness`
- 部分索引: 現行関係だけを対象に、接続元・接続先・種別で引く
- btree: `source_id`

### facts

- btree: `entity_id + predicate + freshness`
- btree: `variant_id + predicate`
- 部分索引: 現行かつ期限内の事実だけを対象にする
- btree: `source_id`

### chunks

- btree: `entity_id + sort_order`
- btree: `kind + freshness + reach`
- GIN trigram: `search_text`
- btree: `source_id`

日本語の全文検索はまず正規化テキストへのtrigram索引で部分一致を拾う。容量や速度に問題が出たら、n-gram専用列や検索語テーブルへ切り替える。

### entity_embeddings

- HNSW: `embedding vector_cosine_ops`
- btree: `model + dimensions`

実体数が数千件程度なら、HNSWなしの全件距離計算でも足りる可能性がある。取り込み後に実測し、索引容量と応答時間を見て有効化する。

### view_projections / entity_categories

- `view_projections(entity_id)` は主キーで引く
- btree: `entity_categories(category_path + sort_order)`
- btree: `entity_categories(entity_id)`

### app

- `users(status + role)`
- `usage_daily(usage_date)`
- `ask_feedback(created_at)`, `ask_feedback(category + created_at)`

## 5. 取り込み検証

GitHub Actionsの手動実行ジョブで、公開切替前に次を検証する。

- マニフェストの件数と実投入件数が一致する
- 外部キー違反、孤立した関係・事実・チャンクがない
- 出典のない事実・関係がない
- ビューJSON内の実体参照・出典参照が解決できる
- 公開実体に空の要約や空セクションがない
- 旧情報・資料棚の実体が通常検索候補へ混入しない
- 代表質問で正解実体が上位8件に入る
- DB容量が上限内にある
- embeddingのモデル・次元・件数が一致する

検証に失敗したら `talewiki_active` は変更しない。

## 6. 容量の目安

- 実体サマリembeddingは1,304件、768次元で生データ約4MB、索引込みでも10MB前後。
- 関係約53,000件は、条件JSONを小さく保てば索引込みでも数十MB程度に収まる見込み。
- 容量を圧迫するのは本文チャンク、ビューJSON、trigram索引の重複である。ビューJSONとチャンクで同じ本文を二重に持たないよう、生成時に役割を分ける。
- 取り込みごとにテーブル・索引別容量を記録し、1世代350MBを超えたら索引や本文の重複を見直す。
