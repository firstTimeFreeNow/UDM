# 投入手順 2026-12-21（感情隔離室＋欠損復帰＋略語・情勢）

PixelWatch決定（2026-12-21）：明日まで待たず今投入。感情隔離室は開発者ノートの範囲で含める。
韓国版参考値は日本版仕様として採用していない。日本版実装告知が出たら突き合わせて更新する。

## 用意済み

- 総ビュー数 1,402件（content 53＝感情隔離室＋シオカンヘイムボス討伐戦を含む）。
  内訳: skill17／character19／content53／system51／item327／recipe550／quest58／
  monster81／npc130／place116。
- 検証: 内部リンク切れ0件（10,630件検査）、空セクション0件、タイトルSuffix0件、
  cross-links端点欠損0件。一覧 984,638バイト（1MB未満）。
- スナップショット: dataset_version `2026-12-21.1`
  - ローカル: `~/workspace/talewiki/snapshots/2026-12-21.1/talewiki-snapshot.tar.gz`
    （3,682,913バイト、sha256 8922306bbb118f1916a4ad297dd2aeea9e87f91196e8834335cab848763bafca）
  - counts: entities/views/categories 1,402、aliases 204（復帰14＋略語26をマージ済み）、
    relations 8,899、chunks 8,668、sources 385。validate_snapshot ok。
  - 検索語彙34件はスナップショット形式に受け皿が無いため未投入（語抽出展開はBFF側実装が前提）。
  - kind表記「スキル」は変換側（convert_packed.py）が未対応だったため、ローカル変換時のみ
    「スキル」→skill を追加して生成した。リポジトリ側への反映は未実施（プッシュしていない）。

## 残手順（PixelWatch側操作）

こちら側には gcloud が無く、Cloud Storage へ直接アップロードできない。
GitHub Actions の手動実行もこちら側からは実行できない。

1. Cloud Storage へアップロードする（Google Cloud プロジェクト udm-2319d）。
   - アップロード先: `gs://udm-talewiki-snapshots/snapshots/2026-12-21.1/talewiki-snapshot.tar.gz`
   - ローカルの tar.gz（上記パス）をその場所へ置く。
2. GitHub Actions「Ingest TaleWiki snapshot」を workflow_dispatch で手動実行する。入力値は次のとおり。
   - snapshot_url: `gs://udm-talewiki-snapshots/snapshots/2026-12-21.1/talewiki-snapshot.tar.gz`
   - dataset_version: `2026-12-21.1`
   - allow_missing_embeddings: false
   - embedding は全1,402件の再生成になる（キャッシュなし）。課金枠の Gemini API キーで実行される。
3. 実行後、検証成功時の active 切替を確認する。

## 投入後の確認クエリ（検索・質問の両方）

1. エートス
2. キシニクの防御
3. レイティア
4. アフェティリア ハード 入場条件
5. モルベウス
6. ユキダルマン族長
7. オーバースキル 取得
8. アビリティ
9. レイティア報酬ボックス
10. †エクリプスのAF
11. 感情隔離室（報酬・交換も）
12. アフェ（略語alias）
13. シオカンボス（ボス討伐戦へ着くこと）

実環境での確認は投入後に行う。現時点では未確認。
