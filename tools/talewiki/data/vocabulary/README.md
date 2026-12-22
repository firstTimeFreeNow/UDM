# 語彙と関係（vocabulary/）

alias、検索語彙、資料棚、関係、実用度の判定を置く。検索と質問の当たりを決める入力であり、生成の関係付け段階でも読む。

## ファイル

- `aliases-abbreviations.json`: 略語由来のalias。`aliases` と出典（`sources`）を持つ。
- `aliases-restored.json`: 復帰実体に付けたalias。`aliases` を持つ。
- `search-vocabulary.json`: 検索語彙。`vocabulary` と保留分（`held`）、出典を持つ。公開用の検索語彙はここから生成し、手で編集しない。
- `archive-shelf.json`: 資料棚。現行でないもの（`content_old`、`system_old`、`monster_old`、`npc_old` 等）と、集約または除外の判定を持つ。資料棚のものはビューを生成しない。
- `cross-links.json`: 実体間の関係。`links` と、件数の内訳（`registryCounts`、`byKind`、`byTypePair`）を持つ。関係の相手が存在しない場合は生成を失敗させる。
- `difficulty-reach.json`: コンテンツの難易度と実用度。`criteria` と `contents` を持つ。
- `index-tag-realignment.json`: 索引タグの付け直し。`proposals` と、変更なしと判定したもの（`reviewedNoChange`）を持つ。

## 出典と更新方法

出典は各ファイルの `sources` と `note` に記録する。aliasと検索語彙は、実体と正式表記を確認してから登録する。同じ文字でも文脈で意味が違うものは混同しない。意味が割れるものは `held` に残す。更新はJSONを直接編集し、`generatedAt` を更新する。
