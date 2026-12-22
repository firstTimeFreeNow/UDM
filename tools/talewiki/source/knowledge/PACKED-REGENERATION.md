# packedデータ再生成手順

統合元:

- `PACKED-REGENERATION.md`

知識ビュー再生成からpacked生成、検証までを1つのスクリプトで実行する。
スクリプト本体はリポジトリの `tools/talewiki/regenerate_packed.py`
（このディレクトリの `regenerate_packed.py` は同一コピー）。

```sh
# リポジトリルートで実行
python3 tools/talewiki/regenerate_packed.py \
  --knowledge-dir ~/workspace/talewiki/knowledge
```

実行内容は次のとおり。

1. `build_single_file_viewer.py` で知識ビューを再生成（apply_* 一式が内部で走る）
2. `verify_all_views.py` で検証。内部リンク切れ・空セクション等があれば失敗する
3. `pack_knowledge_rag.py` で packed 化し、`apps/web/public/talewiki-data/` へ
   `knowledge-index.txt`、`knowledge/bundle-*.txt`、`search-vocabulary.json` を配置
   （生成数を超える旧バンドルは空バンドルで上書きし、旧本文の復活を防ぐ）
4. `convert_packed.py` + `validate_snapshot.py` でsnapshot変換と検証

最後に件数サマリ（ビュー数・検索語彙・snapshotのentities/aliases等）をJSONで出す。
`--skip-build` はビュー再生成済みの場合、`--skip-snapshot` はpackedのみの場合に使う。

プッシュは約4MB以下に分割し、マージとsnapshotリリースはPixelWatchが行う。
