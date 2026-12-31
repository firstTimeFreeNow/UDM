# 文脈データ（context/）

略語、情勢、因果、調査の結論を置く。生成の取り込み段階で、対象実体のドキュメントへ事実または注記として加える。調査の経緯は置かず、結論、根拠、観測日、確度だけを残す。

## ファイル

- `abbreviations-context-data.json`: 略語の確定分（`aliases`、`vocabulary`）と保留分（`held`）、文脈注記（`contextNotes`）、出典（`sources`）。
- `causal-events-data.json`: 事象と影響先の因果。`confidenceLevels` と `events` を持つ。確度は confirmed、inferred、planned で分ける。
- `context-reinforcement-data.json`: 情勢の補強注記。`notes`、`priceYardstick`（相場の物差し）、`conflicts`、`held` を持つ。
- `talesdb-context-data.json`: talesdb.xyz取り込みの記録。`source`、`incorporated`、`conflicts`、`held` を持つ。
- `entity-sections.json`: 旧HTML取り込み節の構造化正データ。`entries`（対象stem・見出し・構造化ブロック・出典・gaps）と `characterSkill` を持ち、`apply_entity_sections` が実体文書の `sections` へ冪等に書く。死に節は含めない。
- `research-notes-data.json`: 調査の結論。`confidenceLabels` と `notes` を持つ。
- `elso-kanjo-buff-final-data.json`: ELSO額、感情隔離室、バフ重複の確認結果。`checkedAt`、`entries`、`findings`、`questEntries` を持つ。
- `balance-entities-officialcheck-data.json`: バランス調整の公式確認。`balanceSource`、`characters`、`newEntities`、`questOfficial`、`recipeOfficial` を持つ。
- `proofreading-acquisition-data.json`: 校正と入手経路の反映データ。`targets` と `entries` を持つ。

## 出典と更新方法

出典と確度は各ファイル内に記録する。略語は実体、正式表記、出典、文脈を確認してから確定分へ入れ、意味が割れるものは `held` に残す。価格の観測には観測日を付ける。更新はJSONを直接編集し、`generatedAt` または `checkedAt` を更新する。

- `kanjo-entities-data.json`：感情隔離室の確定仕様（2026-12-22公式実装告知）と新規実体5件。`apply_kanjo_entities` が実体を作成・更新する。
