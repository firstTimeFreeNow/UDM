# TaleWiki ツール

TaleWiki のスナップショット変換・検証と、Neon への投入を行うための
ツール群です。設計の背景は `docs/talewiki-redesign.md` を参照してください。
いずれも Python 3 の標準ライブラリだけで動作します。

| パス | 役割 |
|---|---|
| `snapshot-format.md` | スナップショット（manifest と JSONL）の形式定義 |
| `talewiki_snapshot.py` | 形式まわりの共通処理（正規化・slug 化、書き出し・読み込み、検証） |
| `regenerate_packed.py` | 知識ビューから packed データを再生成する。ビューの検証とスナップショット検証まで含む |
| `convert_packed.py` | Git に同梱した packed 知識データを、スナップショットのディレクトリ／アーカイブへ変換する |
| `validate_snapshot.py` | スナップショットのディレクトリを検証し、結果を JSON で出力する |
| `ingest.py` | 取得 → 検証 → embedding 生成 → staging へ投入 → 検証 → active へ切り替え |
| `migrations/` | `0001` は拡張と永続的な `app` スキーマ、`0002` は知識スキーマのテンプレート関数 |
| `fixtures/mini-snapshot/` | テストで使う、小さな正常系スナップショット |
| `eval/questions.json` | 検索評価用の質問と、期待する安定キー |

## packed データを再生成する

知識ビューの生成元はこのリポジトリの外にあります（Tale Wiki の
クロールから生成します）。次の 1 コマンドで、知識ビューの再生成、
ビューの検証（内部リンク切れ・空セクションがあれば失敗します）、
`apps/web/public/talewiki-data/` への packed 生成、スナップショットへの
変換と検証までを実行します。

```sh
python3 tools/talewiki/regenerate_packed.py \
  --knowledge-dir ~/workspace/talewiki/knowledge
# --skip-build     知識ビューの再生成を省略する（生成済みの場合）
# --skip-snapshot  packed ファイルだけを生成し、スナップショット検証を省略する
```

実行結果は JSON で出力されます。ビュー件数、検索語彙の件数、
スナップショットの entity・alias・relation・chunk の件数、検証結果を
含みます。生成されたバンドル数を超えて残った古いバンドルは、
空ページのバンドルで上書きします。変換時に古い本文が復活しないように
するためです。

再生成した packed ファイルはコミットしてください。マージと
スナップショットリリースは、それぞれ別の手順です。

## 現在の packed データを変換する

リポジトリのルートから実行し、スナップショットは Git の外へ
書き出してください。

```sh
python3 tools/talewiki/convert_packed.py \
  --out /tmp/talewiki-snapshot --archive /tmp/talewiki-snapshot.tar.gz
# 任意: --vocabulary <search-vocabulary.json>  検索語彙を取り込む
#       --dataset-version 2026-11-04.1         （既定値: <packed の日付>.1）
python3 tools/talewiki/validate_snapshot.py /tmp/talewiki-snapshot
```

変換では知識ビューから entities・views・chunks・relations・
aliases・categories・sources を出力します。vocabulary は
`--vocabulary` を指定した場合だけ取り込み、指定がなければ空です。

facts と variants は空で出力します。packed 側の HTML にはまだ
構造化された fact／variant のデータが無いためです。relations はビュー内の内部リンクから抽出した汎用の `related` リンクです。

## 投入する

通常は GitHub Actions の `talewiki-ingest` ワークフロー
（`workflow_dispatch`）から実行します。ローカルで実行する場合は
次のとおりです。

```sh
# 取得と検証だけを行う。DB や API へは接続しない
python3 tools/talewiki/ingest.py --snapshot-url /tmp/talewiki-snapshot.tar.gz --dry-run

# 実際に投入する（シークレットは環境変数でのみ渡し、出力しない）
NEON_DATABASE_URL_DIRECT=... GEMINI_API_KEY=... \
  python3 tools/talewiki/ingest.py \
    --snapshot-url https://example.invalid/talewiki-snapshot.tar.gz \
    --dataset-version 2026-11-04.1
```

`--snapshot-url` には `https://` のアーカイブ URL、`gs://` の
アーカイブ URL（gcloud が入っていれば `gcloud storage cp` で
ダウンロードします）、ローカルのスナップショット
ディレクトリ／アーカイブのいずれかを指定できます。

`GEMINI_API_KEY` が無い場合、投入は失敗します。
`--allow-missing-embeddings` を付けた場合だけ例外で、これは
フィクスチャ用です。embedding のモデルは環境変数
`GEMINI_EMBEDDING_MODEL` か `--embedding-model` で指定します
（既定値は `gemini-embedding-001`、768 次元）。

最後のスキーマ切り替え前に失敗した場合、`talewiki_active` は変更されません。失敗した `talewiki_staging` は調査用に残し、
次回の実行で削除します。

## テスト

```sh
python3 -m unittest discover -s tests/talewiki
```
