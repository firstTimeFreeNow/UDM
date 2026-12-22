# 正データ（data/）

知識ビュー生成の入力となる正データを置く。生成処理はここを読むだけで、書き換えない。配置と役割は `../docs/pipeline-design.md` の4章と5章で決める。

## 直下のファイル

- `classification.json`: クロールした全ページ（3,438件）の分類判定。要素は `name`、`url`、`status`、`newCategory`、`newSubcategory`、`rule`、`relations`、`tags`、`freshnessSignals`。初期生成が実体の初期状態とカテゴリを決めるために読む。
- `freshness.json`: 現行対象ページ（2,826件）の鮮度と実用度の判定。要素は `name`、`category`、`freshness`、`reach`、`confidence`、`reason`。鮮度と実用度の基準は `../docs/taxonomy-freshness-editorial.md` にある。

## 出典と更新方法

出典はTale Wikiクロール原文（版とハッシュは `../docs/pipeline-design.md` の付録）に対する判定結果である。更新は判定を見直したときにJSONを直接編集し、根拠を `rule` や `reason` に残す。旧版の判定ファイルは置かない。最新版だけを正とする。

サブディレクトリの形式はそれぞれのREADMEに書く。
