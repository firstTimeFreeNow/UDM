# TaleWiki 生成元データとドキュメント

知識ビューの生成元データ（JSON）と、設計・監査・判断の記録（Markdown）を置く場所です。生成パイプラインがこの配置を参照する配線はまだありません。packedデータの再生成は従来どおりローカルの生成元から行います。

ドキュメントは2026-12-22に、作業メモ67件をテーマ別に統合して整理しました。各ドキュメントの冒頭に統合元を列挙しています。件数や状態は、統合元が書かれた時点の記録です。

## ドキュメント（docs/）

- [redesign.md](docs/redesign.md)：再設計。GitHub Pages、BFF、Neon、検索・質問API、取り込みと公開の構成と判断
- [knowledge-schema.md](docs/knowledge-schema.md)：知識スキーマ設計。実体・関係・出典付き事実の持ち方と、知識ビューの定義
- [taxonomy-freshness-editorial.md](docs/taxonomy-freshness-editorial.md)：分類・鮮度・編集方針。カテゴリ、タグ、鮮度と実用度の基準、記事の書き方
- [reality-research.md](docs/reality-research.md)：実情調査と到達範囲。外部情報源の境界と、主流層・最上位層の線引き
- [cross-brushup-quest.md](docs/cross-brushup-quest.md)：横断ブラッシュアップとクエスト実態（2026-12-18）
- [missing-and-restored.md](docs/missing-and-restored.md)：欠損監査と復帰。実体の欠損、復帰済みと未復帰の区別
- [accuracy-and-remaining.md](docs/accuracy-and-remaining.md)：精度監査と残作業。誤り・欠落の修正と、未解決事項
- [decisions-and-applied.md](docs/decisions-and-applied.md)：確認事項と反映結果。確定した仕様・判断と、知識ビューへの反映
- [sources-ingestion-proofreading.md](docs/sources-ingestion-proofreading.md)：外部情報源の取り込みと校正。公式告知、talesdb、投入手順、yomiyasu校正
- [view-type-notes.md](docs/view-type-notes.md)：知識ビュー種別メモ。種別ごとの注意点、タグと相互リンク

## データ

- `knowledge/`：知識ビューへ入る正規データJSON。packedデータの再生成手順は [knowledge/PACKED-REGENERATION.md](knowledge/PACKED-REGENERATION.md) にあります
- `supplements/`：ボス防御、計算式、実情観測の補完データ。各ディレクトリのREADMEが内容を説明します

クロール原文、公式告知の原文と索引、中間判定記録、旧生成物、旧スナップショット、資料棚、知識ビュー生成物は入れていません。
