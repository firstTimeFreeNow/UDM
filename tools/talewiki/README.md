# TaleWiki ツール

知識データの生成、packed データと snapshot の生成、検証、Neon への
投入を行うツール群です。設計は `docs/pipeline-design.md` にあります。

| パス | 役割 |
|---|---|
| `docs/` | 設計書4件（パイプライン、知識スキーマ、再設計、分類・鮮度・編集方針） |
| `data/` | 正データ。システムが生成・表示・検索・質問で使うものだけ |
| `scripts/pipeline.py` | 生成の段階宣言と実行。1コマンド再生成の入口 |
| `scripts/stages/` | 段階ごとの処理（初期生成、取り込み、校正、packed生成、snapshot生成） |
| `scripts/verify.py` | 生成検証（件数、内部リンク、空セクション、取り込み件数、期限、出典） |
| `scripts/eval.py` | 代表質問のローカル候補測定 |
| `snapshot-format.md` | snapshot（manifest と JSONL）の形式定義 |
| `talewiki_snapshot.py` | snapshot 形式まわりの共通処理 |
| `validate_snapshot.py` | snapshot ディレクトリの検証 |
| `ingest.py` | 取得、検証、embedding 生成、staging 投入、検証、active 切り替え |
| `migrations/` | DB マイグレーション |
| `fixtures/` | テスト用 fixture |
| `eval/questions.json` | 検索評価の質問 |
| `build/` | 生成の作業領域。Git へ入れない |

## 1コマンド再生成

```sh
python3 tools/talewiki/scripts/pipeline.py \
  --seed-knowledge <既存の知識ビュー作業領域> \
  --crawl-zip <talewiki-crawl-2026-11-04.zip>
```

段階は取得確認、初期生成、取り込み、関係付け、校正、描画、検証、
packed 生成、snapshot 生成、snapshot 検証の10段階です。実行結果は
JSON で出ます。取り込み件数が0の正データ、内部リンク切れ、空セクション、
期限切れ観測の残留、packed 生成の非決定性がある場合は失敗します。

クロール原文だけはリポジトリ外の入力です。版と SHA-256 は
`docs/pipeline-design.md` の付録に記録し、`--crawl-zip` で渡すと照合します。
初期状態が無い場合は `--seed-knowledge` か `--initial` が必要です。
どちらも無い場合は失敗します。手動実行の痕跡には依存しません。

packed データは `build/generated/packed/` へ生成します。
`apps/web/public/talewiki-data/` へ反映する場合は、生成結果の JSON を
PR 本文へ含めてください。

## 評価

```sh
TALWIKI_KNOWLEDGE_DIR=tools/talewiki/build/knowledge \
  python3 tools/talewiki/scripts/eval.py
```

ローカルの候補測定です。Neon 検索と LLM 回答の測定は実環境で別に行います。

## 投入する

通常は GitHub Actions の snapshot リリースから実行します。ローカルで
実行する場合は、シークレットを環境変数でのみ渡し、出力しません。

## テスト

```sh
python3 -m unittest discover -s tests/talewiki
```
