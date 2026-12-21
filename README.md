# UDM

テイルズウィーバー向けのWebツールです。Next.jsのフロントエンド、GoのBFF、Google Apps Script、TaleWikiスナップショットの生成・投入処理をpnpm workspaceで管理します。

## 主な機能

- **装備条件・強化計画**：現在装備とコンテンツの入場条件を比較し、インクリ・エンチャントの強化案、費用、収入に応じたロードマップを計算します。
- **TaleWiki**：知識データの検索・閲覧と、関連する情報を参照した質問回答を提供します。BFFモードではNeon PostgreSQLとGeminiを使用します。
- **アフェティリアの予定管理**：Firebase認証、スプレッドシート連携、参加回答・履歴・通知を扱います。

フロントエンドはGitHub Pages、BFFはCloud Run、スプレッドシート連携はApps Scriptで動作します。

## 構成

| パス | 内容 |
| --- | --- |
| `apps/web` | Next.js App Routerの静的サイト。UIはshadcn/ui |
| `apps/web/app` | ページ・レイアウトなどのルーティング |
| `apps/web/components` / `apps/web/lib` | UIと機能ごとの処理 |
| `apps/bff` | Go HTTPサーバー。domain / application / adapterで構成 |
| `apps/apps-script` | スプレッドシート連携。TypeScriptからApps Scriptへ変換 |
| `packages/contracts/openapi.json` | API契約の正本。Go・TypeScriptの通信モデルを生成 |
| `tools/talewiki` | スナップショットの変換・検証・投入、DBマイグレーション |
| `tools/cloud-run` / `tools/apps-script` | デプロイ用スクリプト |
| `.github/workflows` / `.github/scripts` | CIとサービス別のリリース管理 |
| `tests` | 計算処理・APIクライアント・契約・自動化処理のテスト |

## ローカル開発

Node.js 24、pnpm 12.18.0、Go 1.27.4を使用します。TaleWikiのツール・テストにはPython 3も必要です。バージョン指定はルートの `package.json` と `apps/bff/go.mod` を参照してください。

リポジトリのルートで実行します。

```sh
pnpm install --frozen-lockfile
cp apps/web/.env.example apps/web/.env.local
```

`apps/web/.env.local` に必要な設定を入力してから起動します。

```sh
pnpm dev
```

WebのURLは http://localhost:3000/UDM/ です。`basePath` は `/UDM`、静的出力先は `apps/web/out/` です。

### BFFの起動

```sh
cp apps/bff/.env.example apps/bff/.env.local
```

`apps/bff/.env.local` のFirebaseプロジェクト、Apps Scriptの `/exec` URL、共有Secret、許可するオリジンを設定します。BFFは `.env.local` を自動では読み込まないため、Bashでは次のように環境変数へ読み込んで起動します。

```sh
(
  set -a
  . apps/bff/.env.local
  set +a
  pnpm dev:bff
)
```

WebからローカルBFFを利用する場合は、`apps/web/.env.local` の `NEXT_PUBLIC_UDM_API_URL` を `http://127.0.0.1:8080` に設定します。HTTPのloopback接続は開発時のみ許可されます。

### 環境設定

| 対象 | 設定 |
| --- | --- |
| Webの認証・通知 | `apps/web/.env.example` のFirebase設定 |
| WebのBFF接続先 | `NEXT_PUBLIC_UDM_API_URL`。設定時はBFFを使用し、失敗時にApps Scriptへフォールバックしません |
| TaleWikiのWeb側切り替え | `NEXT_PUBLIC_TALEWIKI_BFF_ENABLED=true` でBFFモード。無効時は同梱データを使う既存モード |
| TaleWikiのBFF側有効化 | `UDM_TALEWIKI_ENABLED=true` と `UDM_TALEWIKI_DATABASE_URL`。質問機能には `UDM_TALEWIKI_GEMINI_API_KEY` も必要 |
| TaleWikiのモデル・利用上限 | `apps/bff/.env.example` の `UDM_TALEWIKI_*` |

`NEXT_PUBLIC_*` はブラウザーのビルドへ含まれます。DB接続文字列、Gemini APIキー、共有Secret、認証トークンは入れません。設定ファイル・認証情報はGitに追加しません。

### 検証・ビルド

```sh
pnpm typecheck
pnpm test
pnpm build
pnpm build:bff
pnpm check:apps-script
python3 -m unittest discover -s tests/talewiki
```

`pnpm test` はリリース処理・装備計算・Apps Script・BFF・APIクライアント・CI選択・契約のテストを実行します。PythonのTaleWikiテストは別途実行します。

`pnpm compile` はAPIのTypeScript型、テスト用JavaScript、Apps Scriptの配布コードなどを生成します。BFFのコマンドはGoのルーティングも生成します。Webの静的出力先は `apps/web/out/`、BFFのバイナリ出力先は `apps/bff/dist/`、Apps Scriptの配布コードは `apps/apps-script/dist/` です。

## サービス別リリース

通常のPRやmainへのpushではCI検証を行い、公開・デプロイはサービス別のリリースを通して行います。バージョンは次の `RELEASE` ファイルで独立して管理します。

| サービス | バージョンファイル | タグ | 公開先・処理 |
| --- | --- | --- | --- |
| Front | `apps/web/RELEASE` | `front/v<version>` | GitHub Pages |
| Backend | `apps/bff/RELEASE` | `backend/v<version>` | Cloud Run |
| Apps Script | `apps/apps-script/RELEASE` | `apps-script/v<version>` | 既存のApps Scriptデプロイ |
| Snapshot | `tools/talewiki/RELEASE` | `snapshot/v<version>` | Cloud Storageへの生成物保存とNeonへの投入 |

1. GitHubの **Actions → Create release PR → Run workflow** を開き、ブランチに `main` を選びます。
2. `front` / `backend` / `apps_script` / `snapshot` のうち対象にチェックを入れ、共通の `release_type` を選択します。
3. 選択したサービスごとに作成される `release/<service>/v<version>` のPRを確認します。変更は各サービスの `RELEASE` ファイルだけです。
4. 対象PRをmainへマージすると、`release-merged.yml` が内容を検証し、GitHub Releaseを公開して対応するワークフローを起動します。

更新種別は `major` / `minor` / `patch` / `hotfix` です。hotfixは `1.2.3-hotfix.1` のように接尾辞を増やします。FrontとBackendを選択した場合もPRは2件に分かれ、それぞれのマージで独立してリリースされます。

| ワークフロー | 役割 |
| --- | --- |
| `prepare-release.yml` | 選択したサービスのリリースPRを作成 |
| `release-merged.yml` | マージされたリリースPRを検証し、Release公開とデプロイをdispatch |
| `deploy.yml` | 公開済みの `front/v*` タグを検証してPagesへデプロイ |
| `bff.yml` | PR・mainではテスト、vet、ビルド、コンテナビルド。公開済みBackendリリースの指定時にCloud Runへデプロイ |
| `apps-script.yml` | PR・mainでは検証。公開済みApps Scriptリリースの指定時に配布 |
| `talewiki-snapshot.yml` | 公開済みSnapshotリリースの生成・アップロード・投入 |
| `talewiki-ingest.yml` | Snapshotリリースから再利用する投入処理。既存archiveの手動投入にも対応 |

BackendとApps Scriptのデプロイには、それぞれRepository variableの `UDM_BFF_ENABLED=true`、`AF_APPS_SCRIPT_ENABLED=true` が必要です。Backend・Apps Script・Snapshotの手動再実行では、main上のワークフローに公開済みの `release_tag` と一致する `release_sha` を指定します。Pagesの手動実行は公開済みのFrontタグを選択します。

GitHub Pagesの公開元はGitHub Actionsを使用し、`github-pages` 環境の保護ルールでは `front/v*` タグからのデプロイを許可します。Webの公開設定はビルド時に取り込まれるため、Web向け変数の変更を反映するにはFrontの再ビルド・デプロイが必要です。

## TaleWikiのスナップショット

Snapshotリリースは、リリースタグのコミットにある `apps/web/public/talewiki-data` のpackedデータから生成します。同ディレクトリに `search-vocabulary.json` があれば検索語彙も取り込みます。生成したJSONL・archiveはGitに追加しません。

`snapshot/v<version>` のバージョンを `dataset_version` として使用し、非公開のCloud Storageへ次を保存します。

```text
gs://udm-talewiki-snapshots/snapshots/<version>/talewiki-snapshot.tar.gz
gs://udm-talewiki-snapshots/snapshots/<version>/release.json
```

生成・検証・アップロード後、共通の `ingest.py` でembeddingを生成し、Neonのstagingへロードして検証します。検証成功時だけ `talewiki_active` を切り替えます。成功記録の `release.json` にはタグ・SHA・投入結果・activeの版を保存します。

リリース経由では、activeのarchiveと内容・embeddingモデルなどを照合し、変更がなければembedding生成とDB更新をスキップします。その場合はactiveの版を維持し、リリース記録に `unchanged` を残します。変更がある場合はembeddingを全件再生成するため、Geminiの利用量・実行時間が発生します。`vocabulary.jsonl` がない旧形式のスナップショットも投入できます。

### Google Cloud・Secretの設定

Google Cloud認証はWorkload Identity Federationを使用し、Repository variablesの `GCP_WORKLOAD_IDENTITY_PROVIDER`、`GCP_DEPLOY_SERVICE_ACCOUNT`、`NEXT_PUBLIC_FIREBASE_PROJECT_ID` を参照します。BFF実行用サービスアカウントは `UDM_BFF_RUNTIME_SERVICE_ACCOUNT` で指定します。

| 保存先 | 設定名 | 用途 |
| --- | --- | --- |
| GitHub Actions Secrets | `NEON_DATABASE_URL_DIRECT` / `GEMINI_API_KEY` | スナップショット投入・embedding生成 |
| Google Cloud Secret Manager | `udm-talewiki-database-url` / `udm-talewiki-gemini-api-key` | Cloud Run上のBFFが実行時に参照 |

投入用の直接接続URLとBFF用の接続設定は用途が異なります。BFF用にはpooledの接続URLを使用し、知識データの読み取りと `app` スキーマの利用状態更新に必要な権限を付与します。

デプロイ用サービスアカウントにはバケット限定の `roles/storage.objectViewer` と `roles/storage.objectCreator`、BFF実行用サービスアカウントには上記2つのSecretに対する `roles/secretmanager.secretAccessor` が必要です。

スナップショット形式は [snapshot-format.md](tools/talewiki/snapshot-format.md)、各処理の引数は `tools/talewiki/` のPythonスクリプトの `--help` を参照してください。

## 障害調査

TaleWikiのBFFモードでは、ブラウザーの診断ログに発生元（frontend / bff / database / network）、requestId、HTTPステータス、JavaScriptのスタックを記録します。Cloud Loggingで同じ `jsonPayload.requestId` を検索すると、BFF・DBのログを追跡できます。DB処理の失敗は503の `DATABASE_ERROR`、記事が存在しない場合は404の `NOT_FOUND` です。

サーバーの診断ログでは `component`、`operation`、`sqlState`、`stack` を確認します。Gemini側のHTTPステータス・エラーコードは上流APIの情報として記録し、記事未存在の404とは区別します。診断ログへSQL本文、接続情報、APIキー、トークン、質問・回答本文は出力しません。
