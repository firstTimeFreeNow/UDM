# UDM

Next.js、Go BFF、Google Apps Scriptを管理するpnpm workspaceです。

## 開発環境

Node.js 24、pnpm 12.18.0、Go 1.27.4を使用します。Pythonのツール・テストにはPython 3も必要です。バージョン指定は `package.json` と `apps/bff/go.mod` を参照してください。

## セットアップ・起動

リポジトリのルートで実行します。

```sh
pnpm install --frozen-lockfile
cp apps/web/.env.example apps/web/.env.local
```

`apps/web/.env.local` を設定してから `pnpm dev` で起動します。WebのURLは http://localhost:3000/UDM/ です。

BFFも起動する場合は、`apps/bff/.env.example` を `apps/bff/.env.local` にコピーし、設定値を入力します。BFFは環境ファイルを自動で読み込まないため、Bashでは次のように起動します。

```sh
(
  set -a
  . apps/bff/.env.local
  set +a
  pnpm dev:bff
)
```

WebからローカルBFFへ接続するには、Web側の `NEXT_PUBLIC_UDM_API_URL` を `http://127.0.0.1:8080` に設定します。設定項目は各 `.env.example` を参照してください。秘密情報は `NEXT_PUBLIC_*` やGitに含めません。

## 検証・ビルド

| コマンド | 内容 |
| --- | --- |
| `pnpm typecheck` | 型検査 |
| `pnpm test` | JavaScript系・Go・デプロイスクリプトのテスト |
| `python3 -m unittest discover -s tests/talewiki` | TaleWikiのPythonテスト |
| `pnpm build` | Webの静的ビルド（`apps/web/out/`） |
| `pnpm build:bff` | BFFのビルド（`apps/bff/dist/`） |
| `pnpm check:apps-script` | Apps Scriptの配布コードの検証 |

API契約の正本は `packages/contracts/openapi.json` です。`pnpm compile` でTypeScriptの通信モデル・配布コードを生成し、BFFの起動・テスト・ビルドではGoのルーティングも生成します。
