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
  --external-manifest tools/talewiki/data/external-manifest.json \
  --dataset-version 0.1.2
```

段階は取得確認、初期生成、取り込み、関係付け、校正、描画、検証、
packed 生成、snapshot 生成、snapshot 検証の10段階です。実行結果は
JSON で出ます。取り込み件数が0の正データ、内部リンク切れ、空セクション、
期限切れ観測の残留、packed 生成の非決定性がある場合は失敗します。

クロール原文、移行用seed、大きい正データ9件はGCSから取得します。
版・サイズ・SHA-256は `data/external-manifest.json` で固定します。
seedは一時的な入力です。クロール原文と正データだけで初期生成が完走し、
出力の差分検証が通るまでは廃止しません。

packed データは `build/generated/packed/` へ生成します。
`apps/web/public/talewiki-data/` へ反映する場合は、生成結果の JSON を
PR 本文へ含めてください。

## 外部入力からの再生成

```sh
python3 tools/talewiki/scripts/pipeline.py \
  --external-manifest tools/talewiki/data/external-manifest.json \
  --dataset-version 0.1.2
```

入力マニフェストでクロール、移行用seed、大きい正データの版・サイズ・
SHA-256と鮮度判定の基準日を固定します。検証済みの入力を作業領域へ配置し、
Git内の正データは書き換えません。未取得・権限不足・ハッシュ不一致では停止します。
取得済みキャッシュも毎回照合します。取得には既存のGoogle Cloud認証を使い、
生成・snapshot検証にはGemini APIキーやNeon接続情報を使いません。

snapshotはJSONから直接生成します。`recipes.json`の550件、`quests.json`の58件、
knowledge直下のライセンススキル6件も取り込みます。既存のHTMLタイトルと
リンクはURL・関連リンクの互換性確認に用い、packedを生成入力にしません。
調査記録・因果情報・期限内の情勢情報・ボス防御は表示と検索チャンクへ含めます。

リリース時は対象コミットの生成コードと入力マニフェストで生成し、出力側へ
コミットと入力マニフェストのハッシュを記録します。版やハッシュを生成後に
Gitへ書き戻しません。packedとsnapshotは同じ生成元から別々に出力します。
公開前には既存URL、公開状態、出典URL、関連関係、代表質問の後退を検査します。
代表質問の検査はローカルの簡易候補評価で、Neon検索順位・LLM回答の実測とは別です。

データ更新を行う人が実行する移行・更新コマンドは次のとおりです。
生成処理や通常の取得からはアップロードしません。

```sh
# マニフェスト内の全オブジェクトがbuild/external/<sha256>にあることが前提
python3 tools/talewiki/external_inputs.py publish
# ローカルキャッシュを使わず、GCSから全件取得して照合
python3 tools/talewiki/external_inputs.py verify-remote
```

アップロードは新規作成のみです。同じキーが既に存在する場合は、既存実体を
取得して照合し、不一致では上書きせず停止します。大きい入力9件はGitから
撤去し、生成時に上記マニフェストから取得します。

## Web配信用packed

`data/packed-manifest.json` が配信する版・保存先・サイズ・SHA-256を固定します。
Webのfrontリリースでは、タグの検証後に専用の読み取りSAでGCSから取得し、
6ファイルを照合して従来の `apps/web/public/talewiki-data/` へ配置します。
ブラウザーは引き続きGitHub Pagesから読み取ります。

ローカルで静的モードを使う場合も、既存のGoogle Cloud認証で取得します。

```sh
python3 tools/talewiki/packed_artifact.py
```

認証情報を渡さないPRのWebビルドでは取得しません。本番配信用のビルドは
取得・照合が必須であり、欠落や不一致ではデプロイを停止します。
現在のマニフェストはGitにあった6ファイルの内容を維持した移行版です。

## 評価

```sh
TALWIKI_KNOWLEDGE_DIR=tools/talewiki/build/knowledge \
  python3 tools/talewiki/scripts/eval.py
```

ローカルの候補測定です。Neon 検索と LLM 回答の測定は実環境で別に行います。

## 投入する

GitHub Actionsでは、検証済みsnapshotリリースからのみ実行します。URLを指定する
直接の手動workflowは廃止しました。ローカルで
実行する場合は、シークレットを環境変数でのみ渡し、出力しません。

## テスト

```sh
python3 -m unittest discover -s tests/talewiki
```
