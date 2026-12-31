# 画像レジストリ

Tale Wikiクロール原文（2026-11-04）の添付画像参照から生成する正データ。
`registry.json` は `tools/talewiki/scripts/image_registry.py` が生成し、
装備マスタ・スキル・モンスターへの対応付け（対応方法付き）と未対応一覧、
全添付参照（出典ページ・ファイル名・配布パス）を持つ。

画像本体はGitに入れない。同スクリプトの `--fetch` で間隔を空けて取得し、
packedと同じくGoogle Cloud Storageに版・マニフェスト固定で置いて
talewiki-data配下（`images/...`）へ配布する。表示側は実体の
`attributes.image`（配布パス）を読む。対応できないものはアイコンなし。
アバター・ヘア・拡張衣装・拡張武器はマスタ整備まで対象外（2026-12-31決定）。
