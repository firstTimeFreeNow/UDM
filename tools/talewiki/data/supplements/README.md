# 補完データ（supplements/）

クロール原文にも公式告知にも無い補完情報を置く。生成の取り込み段階で、対象実体のドキュメントへセクションまたは事実として加える。取り込み件数が0の種類がある場合は生成を失敗させる。

## 中身

- `boss/`: ボス攻略の外部補完。ボスごとに1ファイル。形式は `boss/README.md` にある。
- `boss-defense.json`: ボスの防御データ。`source`、`sourceNote`、`columns`、`rows`、`correspondence`、`differencesFromFirstTable` を持つ。出典はPixelWatch提供の表であり、対象ボス実体へ貼り付ける対応は `correspondence` にある。
- `formulas/`: 計算式。形式は `formulas/README.md` にある。
- `reality/`: 実情観測。形式は `reality/README.md` にある。

## 更新方法

出典を確認してからJSONを直接編集する。数値を変えた場合は、出典と確認日をデータ内に残す。推定値は入れない。情報が無い項目は、無いことを明示する。
