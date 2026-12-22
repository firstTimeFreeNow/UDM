# 公式告知（official/）

公式告知の索引と取得結果を置く。実体の事実へ公式出典を付けるための入力である。

## ファイル

- `official-notice-index.json`: 告知の索引。`indexVersion`、`checkedAt`、`coverage`（対象期間と範囲）、`counts`、`notices` を持つ。各告知は題名、日付、分類、URL、関係する用語を持つ。
- `official-notice-fetched.json`: 本文まで取得した告知の列。各要素は `title`、`date`、`category`、`url`、`terms`、`notes` を持つ。

## 出典と更新方法

出典は公式サイトの告知そのものであり、URLを各告知に残す。更新は公式告知を取得し直し、索引へ追加して `checkedAt` と `counts` を更新する。本文を取得したものは `official-notice-fetched.json` へ加える。韓国版の告知は日本版仕様として採用しない。参考として使う場合は、その旨を `notes` に書く。
