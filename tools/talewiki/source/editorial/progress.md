# 全記事精査 進捗記録（2026-12-11）

方針: editorial/guidelines.md（主流層定義訂正反映済み: Lv310は前提、エクリプス複数部位保有も主流実情）
試作: editorial/sample-equipment.md（承認済み）

## バッチ
- 装備一覧・装備システム／システム・仕組み／スキル・育成: overrides 60件 (batches/equipment-system.json)
- モンスター／NPC・好感度: overrides 40件 (batches/monster-npc.json)
- 場所／クエスト・ストーリー: overrides 50件 (batches/place-quest.json)
- イベント／旧情報（資料）: overrides 40件 (batches/event-old.json)
- 合計 overrides 190件（重複ページを含む適用191件）、冒頭要約191件

## 自動精査（全11,205件、editorial.py）
- 打ち消し線削除 961箇所
- 編集UI残骸削除 2,090箇所
- data-mtime属性削除 44,035箇所
- 重複段落削除 690件
- 編集者向け指示削除 97件
- jumpmenu削除 6,799件
- 空ブロック削除 11,974件
- オーバーライド旧記述ブロック削除 187件（未一致223件は大半が自動精査で既に除去済みの打ち消し・編集指示）

## 変更経緯レコード
- generated/history/change-history.json に876件（内部保持、表示しない）

## 検証
- 索引11,205件 = 本文11,205件、欠落0件
- 内部リンク220,307件すべて解決
- <del> / plugin=areaedit / data-mtime 残存0件
- typecheck成功、build確認中
- build成功（/talewiki、/talewiki/view 静的生成、データ出力確認）
- プッシュ4回完了: e6f4d3d0a6 feat(talewiki): apply editorial cleanup to all articles / f372a59c42 bundle 000 / 618354e1bd bundle 001 / cf95344edd bundle 002
