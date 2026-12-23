# 計算機能の用語・実体対応（calc/）

`registry/entries.json` は計算機能の登録簿であり、実体データや実行可能な計算規則ではない。計算機10件、シミュレータ11件、関連用語を登録する。アバター試着・関連DBは保留、累積確率ページの全利用者集計は除外する。一般式の累積確率計算は別の用語として登録する。

## 生産者・消費者

名称と対応を確認した編集者がJSONを更新する。韓国語は既存の収集記録にある原文を保持し、今回の登録のためにTalesDBへアクセスしない。未確認の原名・日本版正式名称・実体対応は推測で埋めない。出典URLは参照情報であり、生成処理が取得する入力ではない。

`scripts/calc_registry.py` がスキーマと参照を検証する。既存の `talewiki_snapshot.FILES` と同様に、必須項目・型・列挙値をPythonの宣言と標準ライブラリで検査し、依存ライブラリは追加しない。

`pipeline.py` の取り込み段階の先頭で `validate_calc_registry` を実行する。知識ビューへの既存補足処理より先に全件を読み、登録0件・種別0件・不正参照で停止する。実体参照はsnapshot生成と同じ `load_input` / `assign_stable_keys` で照合する。`verify.py` では全取り込み・校正の後に再検証し、登録件数・照合件数・正式名称未確定件数を生成結果へ報告する。`--skip-apply` でも検証は省略しない。

登録簿はこの検証と禁止表記検査の入力であり、画面・RAGへそのまま配布しない。packed・snapshotのファイル構成、API、実体属性、UIはこの段階では変更しない。

## スキーマ

ルートは `generatedAt`（更新日）と `entries`（登録配列）。各登録の必須項目と型は `scripts/calc_registry.py` の `REGISTRY_FIELDS`、列挙値は同ファイルを正とする。未知の項目もエラーにする。

| 項目 | 用途 |
|---|---|
| `stable_key` | 登録を識別する固定キー。機能は `calculator:` / `simulator:`、実体でない用語は `term:`。名称変更では変えない。concept実体を作るキーではない |
| `kind` | `calculator` / `simulator` / `term` |
| `label` | 登録対象を識別する作業用日本語ラベル。正式名称や公開用文言として使わない |
| `status` | `pending`（登録済み・計算未実装）、`deferred`（保留）、`excluded`（除外） |
| `entity_ref` | 関連する既存実体のstable_key。機能の文脈の参照先であり、韓国版アイテムとの同一性の保証ではない。未確認・該当なしは `null` |
| `kr_name` | 記録で確認できた韓国語原文。未確認は `null` |
| `jp_name` | 対応が確認された日本版正式名称。未確定は `null`。labelや韓国語を代わりの主表示にしない |
| `confidence` | 確定した名称対応の出典の確度。既存検索語彙の `single` / `multi` を使う。対応未確定は `null`（新しい確度区分は設けない） |
| `forbidden_names` | 生成物・製品文言に使えない表記。aliasや検索語彙には登録しない |
| `vocabulary_refs` | `vocabulary/search-vocabulary.json` の `term` への参照。別名・展開先・確度を複製しない。曖昧語は既存の文脈区別を維持する |
| `source` | `{type, ref}` の配列。`external` は既収集記録の出典URL、`talewiki` は既存実体キー、`existing` はdata配下の既存資料の相対パス |
| `simulator_id` | 登録済みシミュレータのID。該当なしは `null`。保留・除外の登録は利用可能な案内先を意味しない |
| `calc_rule_ids` | 将来の計算規則参照。段階1は空配列のみ許可する |
| `formula_refs` | `supplements/formulas/formulas.json` の既存 `id`。式本体・変数・数値は複製しない。参照は韓国版と式が同じであることの保証ではない |
| `note` | 名称対応の根拠・未確定点・文脈の区別 |

継承書という検索語は既存語彙の「継承呪文書」を参照するが、韓国版の個別アイテムとの対応は未確定のまま分ける。韓国版クラウン段階制と日本版の評価・ランクも別登録とする。個別バフの名称・倍率・重複可否、材料・費用・確率などの日本版正データはここに転記しない。

## 禁止表記の検査

全登録の `forbidden_names` を集め、生成した知識ビューのHTML・JSON、WebのTaleWiki用画面・部品・ライブラリ、BFFのTaleWiki応答・プロンプトのソースを `verify.py` から検査する。JSONのUnicodeエスケープ、HTML文字参照も復号して検査し、検出時は生成を失敗させる。禁止語を定義するこの正データ・README・テストは検査対象にしない。

```sh
python3 -m unittest discover -s tests/talewiki -v
python3 tools/talewiki/scripts/pipeline.py \
  --external-manifest tools/talewiki/data/external-manifest.json \
  --build-dir /tmp/talewiki-calc-registry
```

実体や検索語彙を追加するときは既存の `entities/`・`vocabulary/` の作法で先に登録し、この登録簿から参照する。既存の式は `supplements/formulas/` だけで管理する。
