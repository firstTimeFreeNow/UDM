# 実情観測（reality/）

相場、強さ、詰まりどころ等の実情観測を置く。対象実体へ、観測日、確度、期限を保持した事実として取り込む。期限を過ぎた観測は生成時に除き、除いた件数を生成結果へ出す。

## ファイル

- `observations.json`: 統合済みの観測。`generated_date`、`observation_window`、`rules`、`counts`、`observations` を持つ。各観測は対象、内容、観測日、確度、期限を持つ。
- `parts/*.json`: 出典グループごとの収集結果（`note-blog`、`shitaraba`、`vip-official`、`x-sns`）。`source_group`、`documents_fetched`、`observations`、`excluded` 等を持つ。`observations.json` の材料であり、統合前の形を残す。

## 出典と更新方法

出典は各観測に記録する。価格は公式OMのNP建てとゲーム内SEEDだけを使い、外部取引価格は使わない。主観による観測は直近1年以内のものだけを参考にする。更新は `parts/` へ収集結果を加え、確度と期限を付けて `observations.json` へ統合する。個人への悪口や誹謗中傷は入れない。理由のあるコンテンツ批判は参考として残してよい。
