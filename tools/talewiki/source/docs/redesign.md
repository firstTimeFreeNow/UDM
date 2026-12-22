# TaleWiki 再設計（BFF・Neon・API）

## 統合元

- `redesign-architecture-2026-12-18.md`（再設計アーキテクチャ案、作成: 2026-12-18）
- `redesign-db-schema-2026-12-18.md`（DBスキーマ・索引設計、作成: 2026-12-18）
- `redesign-api-2026-12-18.md`（BFF API契約案、作成: 2026-12-18）
- `redesign-implementation-plan-2026-12-18.md`（実装手順と前提作業、作成: 2026-12-18）
- `rag-prompt-mock-2026-12-18.md`（RAGプロンプト モック検証記録、2026-12-18）

統合元はいずれも2026-12-18作成の設計文書である。アーキテクチャ案の状態は「設計検討中。実装・デプロイ・課金設定は未実施」とされている。一方、実装手順書ではNeonプロジェクトは作成済みとされている（後述）。文書間で案が異なる箇所は、より具体的な文書（DBスキーマ設計、API契約案）の内容を現行の判断とし、旧案は「経緯」として短く残す。

## 1. 決定事項

- GitHub Pagesはフロント表示専用とし、知識データの索引・本文バンドル・LLM APIキーを持たない。
- BFFはCloud Runに置き、検索、知識ビュー取得、関係展開、RAG候補選定、プロンプト構築、Gemini呼び出しを担当する。
- 閲覧・検索は公開する。LLMへの質問はGoogleログイン必須とする。
- 認証はFirebase AuthenticationのGoogleプロバイダを使う。
- できる限り無料で運用する。
- DBはNeon FreeのPostgreSQLを使う。Firestoreは主DBにしない。
- 知識ビューはGitHubへコミットせず、DBとオブジェクトストレージ側で管理する。
- SQLで実体・関係・事実・出典・チャンクを索引し、BFFが必要な範囲だけ取得する。
- 質問履歴はサーバーへ保存しない。一般利用者の質問上限は1日20回とする。
- embeddingは初期から実体サマリ単位で入れ、質問時の補助候補として使う。本文チャンク単位のembeddingは初期は入れず、検索評価後に判断する。

再設計は現行版PR・リリースとは分け、現行版を壊さず、機能フラグで段階的に切り替える。API契約は個人公開規模に合わせ、エンドポイントは最小限にする。

## 2. 既存資産の再利用と構成

UDMには既に次の基盤があるため、新規BFFを別に作らず、既存Go BFFへTaleWikiモジュールを追加する案を第一候補とする。

- `apps/web`: Next.js、GitHub Pages向け静的サイト、Firebase設定あり
- `apps/bff`: Go HTTPサーバー、Cloud Runデプロイ、Firebase IDトークン検証実装あり
- `packages/contracts`: OpenAPI契約と生成コード
- `.github/workflows/bff.yml`: GitHub ActionsからCloud Runへデプロイ
- Cloud Run設定は最小0、最大1インスタンス、1 CPU、256MiB、同時実行40が既定

既存BFFの既定リージョンは `us-central1` である。無料枠と既存運用を優先して当面は既存BFFに置き、検索は原則1回のSQLで完結させてDB往復を減らす。日本からの検索遅延が問題になった場合だけ、TaleWiki専用BFFを東京リージョンへ分離する。

```text
GitHub Pages (Next.js static)
  ├─ 公開: 検索 / 知識ビュー閲覧
  └─ Googleログイン後: LLM質問
          │ HTTPS + Firebase ID token (質問時のみ必須)
          ▼
Cloud Run BFF (Go, 既存apps/bffへ追加)
  ├─ 認証・認可・レート制限・利用上限
  ├─ 検索クエリ正規化、候補選定、関係展開、再順位付け
  ├─ RAGコンテキスト構築、出典付与、不足入力フォーム生成
  ├─ Gemini API呼び出し
  └─ レスポンスキャッシュ
          │
          ├─ Neon Free PostgreSQL (AWS US East 2 / Ohio、project: tw-projects、database: neondb)
          │    entities / aliases / relations / facts / sources / chunks / users / usage
          ├─ Secret Manager
          │    Gemini APIキー、Neon接続文字列
          └─ Cloud Storage または Neon Object Storage
               クロール・生成スナップショット、取り込みマニフェスト、バックアップ

取り込みジョブ (GitHub Actions、workflow_dispatchで手動実行)
  生成JSONL → 検証 → ステージング投入 → 索引構築 → 代表質問評価 → 有効バージョン切替
```

Neonプロジェクトの詳細は、project: tw-projects、branch: production、database: neondb、AWS US East 2 (Ohio)、Freeプラン、コンピュート0.25〜0.5 CUである。

## 3. 責務分担

### GitHubに置くもの

- フロント、BFF、取り込み・索引生成コード
- DBマイグレーション
- OpenAPI契約
- プロンプト、検索重み、評価用質問と期待結果
- 小さなフィクスチャ

### GitHubに置かないもの

- 知識ビュー本文、検索索引、embedding、生成バンドル
- クロール元データ
- APIキー、DB接続文字列、その他シークレット

### Neon PostgreSQLに置くもの

- 実体、別名、関係、出典付き事実
- 検索用チャンクと索引
- 表示用に整えた知識ビューのプロジェクション、またはその生成材料
- 利用者、権限、利用上限、質問回数
- データセットバージョンと公開状態

### オブジェクトストレージに置くもの

- クロール・抽出・生成の不変スナップショット
- 取り込みマニフェスト（件数、ハッシュ、生成日時、元データ識別子）
- DBダンプ、利用者データのバックアップ

知識ビューのHTMLは正となるデータにしない。実体・関係・事実から生成した構造化JSONを表示用プロジェクションとし、フロントが表・箇条書き・カードとして描画する。

## 4. DBスキーマ

前提はNeon Free PostgreSQL、GitHub Actions手動実行で取り込み、閲覧・検索は公開、質問はGoogleログイン必須である。

### 4.1 基本方針

- 知識データの公開用スキーマは `talewiki_active` とする。
- 取り込み時だけ `talewiki_staging` を作り、検証後にスキーマ名を入れ替えて公開する。
- 切替後に旧世代は削除する。ロールバックはオブジェクトストレージに残した前スナップショットをGitHub Actionsで再投入して行う。
- 利用者・利用上限・フィードバックは知識データと分けて `app` スキーマに置き、知識データの版切替で消えないようにする。
- 全テーブルへ `dataset_version_id` を持たせて毎回絞り込む方式は採らない。索引とクエリを単純にし、Neon Freeの容量とコンピュートを節約する。
- 取り込み中は新旧2世代が一時的に並ぶため、1世代の目標容量は索引込み350MB以下とし、Neon Freeの1GBに収める。

経緯: アーキテクチャ案では `dataset_versions` テーブルでバージョンを管理し、DB全体の初期目標を800MB以下としていた。DBスキーマ設計で、スキーマ入替方式と1世代350MB以下へ具体化された。

### 4.2 知識スキーマ（`talewiki_active` / `talewiki_staging`）

#### dataset_meta

データセットの単一行メタデータ。

- `version`: スナップショットID
- `source_snapshot_uri`: オブジェクトストレージ上の場所
- `manifest_hash`: マニフェストのハッシュ
- `generated_at`, `imported_at`
- `entity_count`, `relation_count`, `fact_count`, `chunk_count`
- `embedding_model`, `embedding_dimensions`

#### sources

出典。TaleWikiページ、公式告知、コミュニティ資料、観測記録を区別する。

- `id`: bigint主キー
- `source_key`: 安定キー、unique
- `source_type`: `talewiki` / `official` / `community` / `observation` / `generated`
- `title`, `url`
- `retrieved_at`, `published_at`
- `content_hash`
- `snapshot_uri`
- `metadata`: jsonb

#### entities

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

#### entity_aliases

別名、旧名称、略称、表記ゆれ。

- `entity_id`
- `alias`, `normalized_alias`
- `alias_type`: `alias` / `old_name` / `abbreviation` / `reading` / `variant`
- 主キー: `entity_id + normalized_alias + alias_type`

#### entity_categories

探索用カテゴリ。表示タイトルへPrefixを付けず、カテゴリは別に持つ。

- `entity_id`
- `category_path`: 例 `item/weapon/rapier`
- `sort_order`
- 主キー: `entity_id + category_path`

#### entity_variants

難易度などで実用度や条件が割れる実体の子要素。主にcontentで使う。

- `id`
- `entity_id`
- `variant_key`: 例 `normal` / `hard` / `hell` / `ex`
- `name`
- `reach`, `freshness`
- `attributes`: 入場条件、回数制限、報酬要約等
- unique: `entity_id + variant_key`

#### relations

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

#### facts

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

#### chunks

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

#### entity_embeddings

実体サマリのembedding。

- `entity_id`: 主キー
- `model`
- `dimensions`
- `embedding`: `vector(768)` を初期案とする
- `content_hash`: 要約が変わったら再生成する判定用
- `generated_at`

モデルを変える場合は次元と互換性を確認し、全件再生成する。異なるモデルのembeddingを同じ索引へ混ぜない。

経緯: アーキテクチャ案では `chunks` にembedding列を持たせる形も示されていたが、DBスキーマ設計では実体サマリ単位の `entity_embeddings` に分離され、チャンク単位embeddingは初期は持たないことになった。

#### view_projections

知識ビューの表示用構造化JSON。HTMLは保存しない。

- `entity_id`: 主キー
- `schema_version`
- `document`: jsonb。セクション、表、箇条書き、実体参照、出典参照
- `content_hash`
- `generated_at`

`document` 内の実体参照と出典参照は、取り込み時に存在検証する。表示時に必要な実体名やリンク先は、BFFがまとめて解決する。

### 4.3 appスキーマ

利用者・利用上限・フィードバックは知識データと分けて `app` スキーマに置く。

#### users

- `firebase_uid`: 主キー
- `role`: `user` / `trusted` / `admin`
- `status`: `active` / `disabled`
- `daily_limit`: nullable。nullなら役割の既定値
- `created_at`, `last_seen_at`

メールアドレス、表示名、プロフィール画像は保存しない。

#### usage_daily

- `firebase_uid`
- `usage_date`: Asia/Tokyoの日付
- `ask_count`
- `input_tokens`, `output_tokens`: 概算
- `rejected_count`
- 主キー: `firebase_uid + usage_date`

質問開始時に条件付き更新で回数を確保し、上限超過を防ぐ。全体上限も同じトランザクションで数える。

#### usage_global_daily

- `usage_date`: 主キー
- `ask_count`
- `input_tokens`, `output_tokens`

#### ask_feedback

- `id`
- `firebase_uid`
- `rating`: `good` / `bad`
- `category`: `missing` / `wrong` / `old` / `citation` / `other`
- `comment`: nullable
- `candidate_entity_ids`: bigint配列
- `dataset_version`, `model`
- `included_question`, `included_answer`: 利用者が明示的に添付した場合だけ
- `created_at`

#### app_config

- `key`: 主キー
- `value`: jsonb
- `updated_at`

質問キルスイッチ、全体上限、モデルID等を置く。シークレットは置かない。

### 4.4 索引

#### entities

- unique: `stable_key`
- unique: `type + slug`
- btree: `normalized_name`
- GIN trigram: `normalized_name`
- btree: `type + visibility + reach + freshness`
- 部分索引: `visibility = 'public'` の実体だけを対象に、種別・実用度・鮮度で引く

#### entity_aliases

- btree: `normalized_alias`
- GIN trigram: `normalized_alias`
- btree: `entity_id`

#### relations

- btree: `from_entity_id + kind + freshness`
- btree: `to_entity_id + kind + freshness`
- 部分索引: 現行関係だけを対象に、接続元・接続先・種別で引く
- btree: `source_id`

#### facts

- btree: `entity_id + predicate + freshness`
- btree: `variant_id + predicate`
- 部分索引: 現行かつ期限内の事実だけを対象にする
- btree: `source_id`

#### chunks

- btree: `entity_id + sort_order`
- btree: `kind + freshness + reach`
- GIN trigram: `search_text`
- btree: `source_id`

日本語の全文検索はまず正規化テキストへのtrigram索引で部分一致を拾う。容量や速度に問題が出たら、n-gram専用列や検索語テーブルへ切り替える。

経緯: アーキテクチャ案ではチャンク本文への全文検索索引に「日本語向けに正規化テキストとn-gramを併用する」とされていたが、DBスキーマ設計ではまずtrigram索引とし、n-gram専用列等は問題が出た場合の切替先とされた。

#### entity_embeddings

- HNSW: `embedding vector_cosine_ops`
- btree: `model + dimensions`

実体数が数千件程度なら、HNSWなしの全件距離計算でも足りる可能性がある。取り込み後に実測し、索引容量と応答時間を見て有効化する。embeddingを入れる場合はモデル名、次元、内容ハッシュを併せて保持し、差分再生成できるようにする。

#### view_projections / entity_categories

- `view_projections(entity_id)` は主キーで引く
- btree: `entity_categories(category_path + sort_order)`
- btree: `entity_categories(entity_id)`

#### app

- `users(status + role)`
- `usage_daily(usage_date)`
- `ask_feedback(created_at)`, `ask_feedback(category + created_at)`

### 4.5 容量の目安

Neon Freeの1GB上限に収めるため、本文、表示用プロジェクション、全文索引、embeddingの重複の量を管理する。取り込み時にテーブル・索引別容量を検証する。

- 実体サマリembeddingは1,304件、768次元で生データ約4MB、索引込みでも10MB前後。
- 関係約53,000件は、条件JSONを小さく保てば索引込みでも数十MB程度に収まる見込み。
- 容量を圧迫するのは本文チャンク、ビューJSON、trigram索引の重複である。ビューJSONとチャンクで同じ本文を二重に持たないよう、生成時に役割を分ける。
- 取り込みごとにテーブル・索引別容量を記録し、1世代350MBを超えたら索引や本文の重複を見直す。

## 5. 検索・候補選定・評価

### 5.1 検索手順

1. クエリを正規化し、実体名・別名の完全一致を探す。
2. 部分一致、表記ゆれ、全文検索で候補を集める。
3. LLM質問では質問文のembeddingで実体サマリを検索し、補助候補として混ぜる。公開検索ではembedding APIを呼ばず、キーワード・関係検索で処理する。
4. 候補実体から関係を1〜2段展開する。素材→入手先、進化元→進化先、クエスト→必要アイテム等。
5. 鮮度、実用度、種別、質問意図、出典の強さで再順位付けする。
6. RAGでは上位チャンクだけでなく、関係で辿った事実と出典を構造化してLLMへ渡す。

検索・質問のDBアクセスは可能な限りCTEを使った1クエリにまとめ、Cloud RunとNeon間の往復を減らす。

### 5.2 検索順位

候補生成は次の順序で重み付けし、単一スコアへ統合する。

1. 実体名・別名の完全一致
2. 実体名・別名の部分一致と表記ゆれ
3. 見出し・本文の全文検索
4. 関係を1〜2段辿って得た実体・事実
5. 実体サマリembeddingによる意味的近さ

鮮度と実用度は候補生成後の調整に使う。旧情報は通常検索とRAG候補から除外し、変更経緯や旧名称を明示的に聞かれた場合だけ内部データから取得する。

### 5.3 評価

評価用質問は調合・素材・進化・クエスト・ボス防御・計算式・キャラクター依存ステータス・曖昧な自然文質問に分けて用意する。少なくとも次を測る。

- 正解実体が上位8件に入る割合
- 出典が回答根拠と一致するか
- 旧情報や削除済み経路が混入しないか
- 検索・質問の応答時間
- DB容量、NeonのCU-hours、転送量
- embedding候補がキーワード・関係検索の候補漏れを実際に補うか

## 6. API契約

前提は既存Go BFFとOpenAPI契約へ追加することであり、個人公開規模に合わせ、エンドポイントは最小限にする。

### 6.1 エンドポイント

公開するものは次のとおり。

- `GET /v1/talewiki/search?q=&type=&limit=`
- `GET /v1/talewiki/views/{type}/{slug}`

Googleログインが必須なものは次のとおり。

- `POST /v1/talewiki/ask`
- `GET /v1/talewiki/me/usage`
- `POST /v1/talewiki/feedback`

関係一覧やカテゴリツリー専用APIは初期は作らない。検索結果へカテゴリ集計を含め、知識ビューへ関連実体を含める。

経緯: アーキテクチャ案では `GET /api/talewiki/search`、`GET /api/talewiki/views/{type}/{slug}`、`GET /api/talewiki/entities/{id}/relations?kind=&depth=`、`GET /api/talewiki/tree`、`GET /healthz`、`POST /api/talewiki/ask`、`POST /api/talewiki/ask/feedback`、`GET /api/talewiki/me/usage` が案として挙げられていた。API契約案でパスは `/v1/talewiki/...` となり、関係一覧・カテゴリツリー専用APIは初期は作らないことになった。

公開APIにはIP単位のレート制限、ETag、短時間キャッシュを付ける。質問APIはFirebase IDトークンを検証し、利用者・全体の日次上限をDBで原子的に数える。

### 6.2 検索

リクエスト:

- `q`: 必須、最大200文字
- `type`: 任意。実体種別で絞る
- `limit`: 任意、既定20、最大50

レスポンス例:

```json
{
  "datasetVersion": "2026-12-18.1",
  "query": "調合スキル",
  "results": [
    {
      "id": "skill:chogo",
      "type": "skill",
      "slug": "chogo",
      "title": "調合スキル",
      "summary": "取得方法からMAXレベルまでの上げ方",
      "freshness": "current",
      "reach": "general",
      "categories": ["skill/license"],
      "matchedBy": ["exact_name"]
    }
  ],
  "categories": [
    { "path": "skill/license", "count": 6 }
  ]
}
```

- 公開検索ではembedding APIを呼ばない。
- `matchedBy` はデバッグと検索改善用。表示名へ内部区分を出さない。
- ETagと短時間キャッシュを付ける。データセット版が変わればETagも変わる。
- IP単位で分単位の上限を付ける。

### 6.3 知識ビュー

レスポンス例:

```json
{
  "datasetVersion": "2026-12-18.1",
  "entity": {
    "id": "skill:chogo",
    "type": "skill",
    "slug": "chogo",
    "title": "調合スキル",
    "summary": "...",
    "freshness": "current",
    "reach": "general"
  },
  "document": {
    "schemaVersion": 1,
    "sections": []
  },
  "related": [],
  "sources": []
}
```

- `document` は構造化JSONとし、HTML文字列を返さない。
- セクションは見出し、段落、箇条書き、表、実体参照、出典参照のブロックで構成する。
- 空セクション、不足情報、旧仕様への注記は含めない。
- 関連実体と出典は、BFFが表示に必要な最小情報へ解決して返す。
- ETagと短時間キャッシュを付ける。

### 6.4 質問

リクエスト例:

```json
{
  "question": "ルシアンでSTAB1700なら討伐戦でどれくらい出ますか",
  "history": [
    { "role": "user", "text": "..." },
    { "role": "assistant", "text": "..." }
  ],
  "inputs": {
    "character": "ルシアン",
    "stab": 1700
  }
}
```

- Firebase IDトークン必須。
- 質問は最大1,000文字。履歴は直近3往復まで。入力値は不足入力フォームから渡す。
- 質問履歴はサーバーへ保存しない。
- 一般利用者は1分3回、1日20回、同時実行1件まで。
- モデル、最大コンテキスト、最大出力はサーバー側で固定し、クライアントから指定させない。

レスポンスはServer-Sent Eventsで返す。

- `status`: 検索中、候補選定中、生成中
- `sources`: 出典実体の一覧
- `answer_delta`: 回答本文の差分
- `missing_inputs`: 計算に不足する項目。項目ID、表示名、型、単位、選択肢
- `done`: データセット版、モデル、残り回数
- `error`: エラーコードと表示用メッセージ

不足入力がある場合は、可能な範囲で部分回答を返してから `missing_inputs` を送る。入力後に同じ質問APIへ再送する。

候補選定の順序は5.2のとおりである。LLMへは候補チャンクだけでなく、実体種別、鮮度、実用度、見出し、関係、出典を構造化して渡す。旧情報は通常候補から外し、変更経緯や旧名称を聞かれた場合だけ過去情報として区別して渡す。

### 6.5 利用状況とフィードバック

`GET /v1/talewiki/me/usage` は、役割、今日の利用回数、上限、残り回数を返す。メールアドレス等の個人情報は返さない。

`POST /v1/talewiki/feedback` は、評価、問題分類、任意コメント、候補実体ID、データセット版を受け取る。質問・回答本文は、利用者が明示的に添付した場合だけ送る。

### 6.6 エラー

エラーコードは機械判定用に固定し、表示文はフロントで決める。

- `AUTH_REQUIRED`
- `RATE_LIMITED`
- `DAILY_LIMIT_EXCEEDED`
- `GLOBAL_LIMIT_EXCEEDED`
- `QUESTION_DISABLED`
- `NOT_FOUND`
- `INVALID_REQUEST`
- `UPSTREAM_UNAVAILABLE`

Geminiやembeddingが失敗した場合は、質問APIをエラーで終わらせず、候補実体と出典だけを返して知識ビューへ誘導できる形にする。

### 6.7 セキュリティとキャッシュ

- CORSはGitHub Pagesとローカル開発オリジンだけ許可する。
- 質問APIはFirebase IDトークンの署名、発行者、対象プロジェクト、有効期限を検証する。
- 公開APIはIP単位、質問APIは利用者単位と全体で制限する。
- ログへ質問文、回答本文、IDトークン、APIキーを残さない。
- 検索とビューはETagで再検証し、BFF内でも短時間キャッシュする。

## 7. 質問APIの運用方針

- 一般利用者は1分3回、1日20回、同時実行1件まで。
- 信頼済み利用者は1日100回まで。管理者は個別上限を緩めるが、全体上限は適用する。
- 全体上限はGemini無料枠の実クォータを確認した上で、その60%程度から開始する。例えば500回/日なら300回/日を上限にする。
- 質問文、会話履歴、回答本文は原則としてサーバーへ保存しない。会話継続に必要な直近履歴はブラウザ側で保持し、質問時に送る。
- サーバーへ保存するのは利用者ID、日次回数、トークン概算、成否、モデル、データセット版、候補実体ID程度に限る。
- フィードバックでは評価と問題分類を受け取る。質問・回答本文を添付する場合は、利用者が明示的に選んだときだけ保存する。
- 利用者単位の無効化と、質問機能全体のキルスイッチを用意する。
- embedding取得やGemini呼び出しが失敗した場合は、キーワード・関係検索だけの候補表示に切り替え、閲覧・検索は止めない。

経緯: アーキテクチャ案の未決定事項に「管理者・信頼済み利用者の上限」が挙げられていたが、同文書の運用方針で信頼済み利用者は1日100回まで、管理者は個別上限を緩めるが全体上限は適用する、と定められた。

## 8. RAGプロンプト設計とモック検証

### 8.1 システム指示の要点

モック検証で使われたシステム指示は次の内容である。

- 役割はオンラインゲーム「テイルズウィーバー」の攻略情報サイトのアシスタントであり、与えられた出典ページだけを根拠に日本語で答える。出典にない知識（一般論、他ゲームの知識、記憶）で補わない。
- 前提: 掲載情報は2026-11-04時点のスナップショットであり、それ以降のアップデートは反映されていない。鮮度が問われる回答ではこの時点を一言添える。
- 主流層＝Lv310到達が前提、エタの意志40以下、装備はアビス帯〜エクリプス複数部位程度。最上位層＝エタ41以降を要するコンテンツ・装備。質問に指定がなければ主流層を前提に答え、最上位層の情報を使う場合は前提（エタ41以降など）を明記して主流層向けと混同しない。

出典の読み方と優先順位:

- 各出典には種別・鮮度・実用度が付く。鮮度の優先順位は「現行」＞「準現行」＞「時期不明」＞「資料」＞「旧情報」である。
- 「時期不明」は現行である保証ではない。数値・条件を断定せず、出典の表記どおりに提示する。
- 出典同士で数値・条件が食い違う場合は、鮮度の良い出典を採用し、食い違いがあること自体を一言添える。古い値を現在の仕様として書かない。
- 鮮度「旧情報」の出典と「変更経緯（過去情報）」は、旧名称・旧仕様・由来を聞かれた場合にだけ使い、「以前は〜でした」と過去として区別する。
- 「要約」は一覧用の短い要約であり、本文と食い違う場合は本文を優先する。
- 本文が「抜粋」の出典は一部が省略されている。省略部分（「…」の前後）の内容を推測で補わない。
- 表は「セル | セル」形式である。見出し行との対応が読み取れない行は、対応を推測して断定しない。

回答の組み立て:

- 複数の出典を組み合わせて答える。1つの出典に答えが完結していなくても、出典の「関係」（進化元／進化先、必要素材、入手元、ドロップ、出現場所、交換など）をたどって手順や全体像を組み立てる。
- 回答は「結論 → 手順・詳細 → 注意点」の順に整理し、手順・素材・条件は箇条書きにする。
- 主張の根拠には出典番号を [1] の形式で、段落ごと・箇条書き項目ごとに付ける。出典番号は与えられた番号だけを使い、存在しない番号を作らない。
- 出典から分かる範囲では必ず答える。不足がある場合は全体を「分かりません」で終わらせず、分かる部分を答えたうえで、最後に「出典で確認できない点」として不足だけを具体的に挙げる。

数値と計算:

- 数値・素材名・条件・割合は出典の表記どおりに書き、丸めたり言い換えたりしない。範囲表記（例: 92-102）は範囲のまま提示する。
- ダメージ等の計算・概算では、出典の計算式に質問の数値を代入し、代入式と結果を示す。切り捨て位置など式の注記がある場合はそれに従う。
- 依存ステータスはキャラごとに異なる（HACK／STAB／INT／MR／複合）。キャラが特定できない場合はMR前提で計算せず、依存ステータスごとの式を示すか、キャラ名を確認する形で不足として挙げる。
- 入力が足りない場合は、代入できる部分まで計算し、概算に必要な残りの入力（スキル倍率・段数、対象ボスの防御力・カット率、各ダメージカテゴリの合計値など）を具体的に挙げる。不足した入力を仮定で埋めて断定しない。仮定を置く場合は「仮に〜とすると」と明示し、仮定であることを分かる形にする。

プロンプトの構成は「質問」「出典ページ一覧（番号 | タイトル | 種別 | 鮮度 | 実用度）」「出典本文」「回答指示」であり、回答指示ではシステム指示のルール（鮮度の優先順位、数値は表記どおり、計算は代入できる部分まで、不足は最後に具体的に明示、主張ごとに出典番号）に従うよう求める。

### 8.2 モック検証の記録

実キーでの検証はできないため、候補選定・二段探索・プロンプト構築を本番データ（索引11202件、スナップショット2026-11-04）で実行し、プロンプト全文を記録したものである。検証した質問は次の3件である。

| 質問 | 候補数 | 出典数 | プロンプト文字数 |
|---|---|---|---|
| アビス装備をそろえるには？ | 12件 | 17件（[13]〜[17]は二段探索） | 45003 |
| 装備MR2000だが、討伐戦でだいたいどれくらいのダメージが出そう？ | 12件 | 17件（[13]〜[17]は二段探索） | 57068 |
| 調合スキルをMAXレベルまで上げるにはどうすればいい？ | 12件 | 16件（[13]〜[16]は二段探索） | 59138 |

二段探索は、候補の入手元・取得場所、および候補の関係リンクから出典を追加する方式である。

チャット継続・不足入力フォームのモックでは次が確認された。

- LLM回答末尾の missing-inputs ブロックを解析し、フォーム項目3件（使用キャラ:select、INT（装備能力値）:number、使うスキル:text）を取り出し、表示テキストからブロックを除去できること。JSONが壊れている場合は、ブロックの除去だけを行い、不足入力はなしになること。
- フォーム入力後の再送信プロンプトには「これまでの会話」と「入力済みの値」が入ること。「これまでの会話」は前提として扱い、同じ説明を繰り返さないよう指示する。「入力済みの値」は確定として計算・回答に使い、再度聞かないよう指示する。
- 続きの質問「それで計算して」だけでは候補が引けないが、直近の質問と入力値を候補選定に含めると計算式ページが候補に入ること。

モックの再送信例では、入力済みの値として使用キャラ: ティチエル、INT（装備能力値）: 1700、使うスキル: 極・ホーリーボルトが使われている。

## 9. 無料枠を守る設計

- Cloud Runは最小0、最大1インスタンスから開始し、同時実行数とタイムアウトを固定する。
- Neonはコンピュート上限を0.25〜0.5 CUに抑え、接続プールを使う。無料枠超過時は停止する前提で、利用量を監視する。
- Geminiは課金を有効化していない無料枠プロジェクトのキーを使い、モデルIDを設定で差し替え可能にする。
- アプリ側の質問上限をGemini無料枠より低く設定する。
- Secret Managerの有効バージョン数を最小化する。デプロイのたびに不要なバージョンを増やさない。
- Artifact Registryの古いイメージを自動削除し、無料枠内に収める。
- ログは構造化しつつ、質問本文やトークンを残さない。保持期間と除外設定を確認する。
- Google Cloudの予算アラートを設定する。ただしアラートは課金の自動停止ではないため、最大インスタンス数とアプリ側上限を主な対策とする。

## 10. 取り込みと公開

取り込みは最初からGitHub Actionsの `workflow_dispatch` ジョブとして登録し、手動実行する。ローカルや外部環境から直接DBへ投入しない。

1. 知識生成処理から、実体・関係・事実・出典・チャンクのJSONLスナップショットとマニフェストを作り、オブジェクトストレージへ保存する。
2. GitHub ActionsをスナップショットID指定で手動実行する。
3. Actionsがスナップショットを取得し、新しいデータセットとしてNeonへステージング投入する（`talewiki_staging`）。
4. 件数、外部キー、リンク切れ、旧情報混入、容量、代表質問の検索結果を検証する。
5. 索引を構築し、検索レイテンシと候補品質を測る。
6. 検証を通ったら有効バージョンを切り替える（スキーマ名の入替）。失敗した場合は旧バージョンのままにする。切替後に旧世代は削除する。

生成処理をリポジトリ内のコードとして再現可能にできれば、生成自体も同じActionsジョブへ含める。元データと生成スナップショットはGitへコミットせず、オブジェクトストレージから取得する。

利用者・利用上限は知識データセットとは分けて保持し、知識データの再投入で消えないようにする。

ロールバックはオブジェクトストレージに残した前スナップショットをGitHub Actionsで再投入して行う。

### 10.1 取り込み検証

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

## 11. 前提作業

外部サービスの作成、シークレット登録、課金に関わる設定は実施前に範囲を示して許可を得る。外部サービスのプロジェクト作成、シークレット登録、課金設定は実装開始時に範囲と費用条件を示してから行う。

| 項目 | 内容 | 実施者 | 費用・注意 |
|---|---|---|---|
| Neonプロジェクト | 作成済み。project: tw-projects、branch: production、database: neondb、AWS US East 2 (Ohio)、Freeプラン、コンピュート0.25〜0.5 CU | PixelWatchが作成 | 無料枠。超過時は停止 |
| DBユーザー | 取り込み用とBFF実行用を分ける。BFFは知識データ読み取りとapp更新だけ | 実装時 | 接続文字列はシークレット管理 |
| オブジェクトストレージ | スナップショットとマニフェスト置き場。Cloud Storage無料枠対象リージョンを第一候補 | PixelWatchの許可後に作成 | 米国リージョン限定の無料枠を確認 |
| Gemini APIキー | 課金を有効化していない無料枠プロジェクトのキー | PixelWatchが発行し、シークレットへ登録 | 無料枠超過時は拒否される構成にする |
| Secret Manager | Neon接続文字列、Gemini APIキーを登録 | 実装時 | 有効バージョン数を最小化 |
| GitHub Secrets | Actions取り込み用のNeon接続文字列、embedding用Gemini APIキー | PixelWatchまたは許可後に登録 | リポジトリへ平文で置かない |
| GitHub Variables | スナップショット置き場、BFF URL、機能フラグ | 実装時 | 秘密情報は入れない |
| 予算アラート | Google Cloudの月額アラートを設定 | PixelWatchの許可後に設定 | アラートは自動停止ではない |
| Firebase Auth | 既存プロジェクトでGoogleプロバイダと承認済みドメインを確認 | 実装時に確認 | 既存設定を再利用 |

オブジェクトストレージの候補として、アーキテクチャ案ではCloud StorageまたはNeon Object Storageが挙げられ、実装手順書ではCloud Storage無料枠対象リージョンが第一候補とされている。

## 12. 実装手順

PRは分けず、再設計用ブランチで1つのPRにまとめる。以下はPRではなく、実装と検証の順序である。コミットは作業単位で分ける。

### 手順1: 契約・スキーマ・スナップショット形式

目的: 外部サービスなしで、後続実装の基礎を固定する。

- OpenAPIへTaleWikiの検索・ビュー・質問・利用状況・フィードバックを追加
- DBマイグレーションSQLを追加
- スナップショットJSONLとマニフェストの形式を定義
- 小さなフィクスチャで取り込み検証をテスト
- 代表質問の評価セットを追加

完了条件: 契約生成、Goテスト、TypeScript型検査が通る。既存画面の挙動は変わらない。

### 手順2: GitHub Actions取り込み

目的: スナップショットをNeonへ安全に投入できるようにする。

- `workflow_dispatch` の取り込みジョブを追加
- オブジェクトストレージからスナップショットを取得
- stagingスキーマへ投入し、索引と実体サマリembeddingを生成
- 件数、参照、出典、旧情報混入、代表質問、容量を検証
- 成功時だけactiveへ切り替え、旧世代を削除

完了条件: テスト用スナップショットで取り込み、検証失敗時にactiveが変わらないことを確認する。

### 手順3: BFF検索・知識ビューとフロント切替

目的: Git同梱データなしで閲覧・検索できるようにする。

- 既存Go BFFへ検索APIと知識ビューAPIを追加
- Neon接続プール、ETag、短時間キャッシュ、IP制限を追加
- フロントを機能フラグでBFF APIへ切り替え可能にする
- 既存のGit同梱データ表示はフォールバックとして残す

完了条件: 検索とビュー表示がBFF経由で動き、代表クエリの応答時間と候補品質を測れる。

### 手順4: Googleログイン必須の質問API

目的: BYOKを廃止し、BFF側のキーで質問できるようにする。

- Firebase IDトークン検証を質問APIへ適用
- 利用者・全体の上限、同時実行制限、キルスイッチを追加
- embedding補助候補、関係展開、出典付きプロンプト、SSEを追加
- 不足入力フォームと会話継続をフロントへ接続
- フィードバックと利用状況APIを追加

完了条件: ログインなしでは質問できず、一般利用者は1日20回で止まり、質問履歴がサーバーへ保存されない。

### 手順5: Git同梱データとBYOKの削除

目的: 再設計を本番の正とし、旧経路を残さない。

- Git同梱の知識データ、索引、バンドルを削除
- APIキー入力欄とブラウザ保存を削除
- 機能フラグを外し、BFF APIを既定にする
- 運用手順とロールバック手順をREADMEへ残す

完了条件: GitHub Pagesが表示専用になり、知識データとLLM APIキーを保持しない。

### 12.1 ブランチとリリース

- 現行版PRとは別に、再設計用ブランチで進める。
- 再設計は1つのPRにまとめ、完成するまでmainへ入れない。
- BFFデプロイとWebリリースは分けて確認する。
- mainへの直接プッシュはしない。
- コミットメッセージは英語のConventional Commitsにする。

### 12.2 移行手順（アーキテクチャ案）

アーキテクチャ案の移行手順案は次のとおりであり、上記の実装手順と対応する。

1. 既存知識ビュー1,304件と関係データをJSONL化し、DB容量と検索品質をローカルPostgreSQLで測る。
2. Neon Freeへスキーマとサンプルデータを投入し、Cloud Run BFFから検索・ビュー取得だけを実装する。
3. フロントの検索・閲覧をBFF APIへ切り替え、Git同梱データと並行比較する。
4. Googleログイン必須の質問API、利用上限、不足入力フォームを実装する。
5. GitHub Actionsの手動実行で取り込み・検証・版切替を行う。
6. Git同梱の知識データとBYOK入力を削除する。

アーキテクチャ案の実装の切り分け案も同じ順序である: OpenAPI契約・DBスキーマ・マイグレーション・取り込み形式の定義、GitHub Actions手動実行ジョブ（スナップショット投入・embedding生成・検証・版切替）、既存Go BFFへの検索・知識ビュー取得API追加とフロント切替、Googleログイン必須の質問API・利用上限・SSE・不足入力フォームの追加、Git同梱の知識データとBYOK入力の削除。

## 13. 最初に確認すること

1. 既存FirebaseプロジェクトでGoogleログインが有効か
2. 既存Cloud Run BFFのリージョン、最大インスタンス、メモリ
3. Gemini無料枠の実クォータと利用可能モデル
4. Neon Freeのリージョンと接続遅延
5. スナップショット置き場の無料枠条件
6. 現行知識データをJSONLスナップショットへ変換したときの容量

## 14. 未解決事項

- 本文チャンク単位のembeddingを追加するか。代表質問で候補漏れを測ってから判断する。代表質問で候補漏れが確認できた場合だけ、別テーブルで追加する。
- 知識データの更新頻度。投入・検証・版切替は自動化し、PixelWatchの手作業にはしない。
- 既存BFF同居のままにするか、遅延実測後に東京リージョンへ分離するか。日本からの検索遅延が問題になった場合だけ、TaleWiki専用BFFを東京リージョンへ分離する。
- entity_embeddingsのHNSW索引を有効化するか。実体数が数千件程度ならHNSWなしの全件距離計算でも足りる可能性があり、取り込み後に実測し、索引容量と応答時間を見て有効化する。
- 日本語全文検索の方式。まず正規化テキストへのtrigram索引で部分一致を拾い、容量や速度に問題が出たら、n-gram専用列や検索語テーブルへ切り替える。
- 全体上限の具体値。Gemini無料枠の実クォータを確認した上で、その60%程度から開始する（例えば500回/日なら300回/日）。
- オブジェクトストレージの選定。Cloud Storage無料枠対象リージョンが第一候補であり、米国リージョン限定の無料枠を確認する。Neon Object Storageも候補として挙げられている。
- 生成処理をGitHub Actionsジョブへ含めるか。生成処理をリポジトリ内のコードとして再現可能にできれば、生成自体も同じActionsジョブへ含める。
- RAGプロンプトの実キーでの検証は未実施である。モック検証は候補選定・二段探索・プロンプト構築を本番データ（索引11202件、スナップショット2026-11-04）で実行した記録にとどまる。
