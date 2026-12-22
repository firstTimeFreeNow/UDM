# 計算式（formulas/）

ダメージ等の計算式を置く。対象実体へのセクション描画と、事実としての保持に使う。

## ファイル

- `formulas.json`: 正データ。`title`、`snapshot`、`generated`、`method`、`summary`、`formulas` を持つ。式ごとに、対象、式、変数の意味、出典、確度を持つ。
- `formulas.md`: 人が読むための説明文書。JSONから作る想定であり、内容が食い違う場合はJSONを正とする。

## 出典と更新方法

出典は各式の出典欄に書く。式を追加または修正する場合は、出典を確認して `formulas.json` を編集し、`formulas.md` へ同じ内容を反映する。検証結果のファイルは生成物なので置かない。
