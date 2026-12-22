# 実体データ（entities/）

個別に整備した実体の正データを置く。生成の取り込み段階で実体ドキュメントへ加える。実体ドキュメントの形式は `../../docs/knowledge-schema.md` にある。

## ファイルの種類

- ライセンススキル6件: `af-seizo-skill.json`、`chogo-skill.json`、`gyokaku-skill.json`、`ryori-skill.json`、`saishu-skill.json`、`tsuri-skill.json`。`entity`、`currentUses`、`roadmap`（取得から上限までの上げ方）、`gaps` 等を持つ。
- 個別実体: `content-abyss.json`、`content-afetiria.json`、`item-abyss-helm.json`、`item-rune-stone.json`、`monster-tiroros.json`、`npc-rila.json`、`place-arkron-fortress.json`、`system-eta.json`、`system-soul-link.json`。`entity` と種別ごとの項目、`relations`、`gaps` を持つ。
- `character-views-summary.json`: キャラクター19件の要約。キャラクター名をキーとする。
- 復帰実体: `restored-entities.json`、`missing-items-entities.json`、`missing-other-types-entities.json`。`entities` の列と、判断日や件数の内訳を持つ。欠損していた実体を戻すための入力であり、資料棚へ落としたものは `archived` 側に分ける。

## 出典と更新方法

出典は各ファイルの `entity` と項目内に記録する。不足している情報は `gaps` に残し、推測で埋めない。更新はJSONを直接編集する。新しい実体を加える場合は、種別が分かるファイル名にし、出典を付ける。
