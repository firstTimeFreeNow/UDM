# TaleWiki BFF API契約案

作成: 2026-12-18
前提: 既存Go BFFとOpenAPI契約へ追加する。個人公開規模に合わせ、エンドポイントは最小限にする。

## 1. エンドポイント

公開するものは次のとおり。

- `GET /v1/talewiki/search?q=&type=&limit=`
- `GET /v1/talewiki/views/{type}/{slug}`

Googleログインが必須なものは次のとおり。

- `POST /v1/talewiki/ask`
- `GET /v1/talewiki/me/usage`
- `POST /v1/talewiki/feedback`

関係一覧やカテゴリツリー専用APIは初期は作らない。検索結果へカテゴリ集計を含め、知識ビューへ関連実体を含める。

## 2. 検索

### リクエスト

- `q`: 必須、最大200文字
- `type`: 任意。実体種別で絞る
- `limit`: 任意、既定20、最大50

### レスポンス

```json
{
  "datasetVersion": "2026-12-18.1",
  "query": "調合スキル",
  "results": [
    {
      "id": "skill:chogo",
      "type": "skill",
      "slug": "chogo",
      "title": "調合スキル",
      "summary": "取得方法からMAXレベルまでの上げ方",
      "freshness": "current",
      "reach": "general",
      "categories": ["skill/license"],
      "matchedBy": ["exact_name"]
    }
  ],
  "categories": [
    { "path": "skill/license", "count": 6 }
  ]
}
```

- 公開検索ではembedding APIを呼ばない。
- `matchedBy` はデバッグと検索改善用。表示名へ内部区分を出さない。
- ETagと短時間キャッシュを付ける。データセット版が変わればETagも変わる。
- IP単位で分単位の上限を付ける。

## 3. 知識ビュー

### レスポンス

```json
{
  "datasetVersion": "2026-12-18.1",
  "entity": {
    "id": "skill:chogo",
    "type": "skill",
    "slug": "chogo",
    "title": "調合スキル",
    "summary": "...",
    "freshness": "current",
    "reach": "general"
  },
  "document": {
    "schemaVersion": 1,
    "sections": []
  },
  "related": [],
  "sources": []
}
```

- `document` は構造化JSONとし、HTML文字列を返さない。
- セクションは見出し、段落、箇条書き、表、実体参照、出典参照のブロックで構成する。
- 空セクション、不足情報、旧仕様への注記は含めない。
- 関連実体と出典は、BFFが表示に必要な最小情報へ解決して返す。
- ETagと短時間キャッシュを付ける。

## 4. 質問

### リクエスト

```json
{
  "question": "ルシアンでSTAB1700なら討伐戦でどれくらい出ますか",
  "history": [
    { "role": "user", "text": "..." },
    { "role": "assistant", "text": "..." }
  ],
  "inputs": {
    "character": "ルシアン",
    "stab": 1700
  }
}
```

- Firebase IDトークン必須。
- 質問は最大1,000文字。履歴は直近3往復まで。入力値は不足入力フォームから渡す。
- 質問履歴はサーバーへ保存しない。
- 一般利用者は1分3回、1日20回、同時実行1件まで。
- モデル、最大コンテキスト、最大出力はサーバー側で固定し、クライアントから指定させない。

### レスポンス

Server-Sent Eventsで返す。

- `status`: 検索中、候補選定中、生成中
- `sources`: 出典実体の一覧
- `answer_delta`: 回答本文の差分
- `missing_inputs`: 計算に不足する項目。項目ID、表示名、型、単位、選択肢
- `done`: データセット版、モデル、残り回数
- `error`: エラーコードと表示用メッセージ

不足入力がある場合は、可能な範囲で部分回答を返してから `missing_inputs` を送る。入力後に同じ質問APIへ再送する。

### 候補選定

1. 実体名・別名の完全一致
2. 部分一致・表記ゆれ
3. 見出し・本文の全文検索
4. 関係の1〜2段展開
5. 実体サマリembedding

LLMへは候補チャンクだけでなく、実体種別、鮮度、実用度、見出し、関係、出典を構造化して渡す。旧情報は通常候補から外し、変更経緯や旧名称を聞かれた場合だけ過去情報として区別して渡す。

## 5. 利用状況とフィードバック

`GET /v1/talewiki/me/usage` は、役割、今日の利用回数、上限、残り回数を返す。メールアドレス等の個人情報は返さない。

`POST /v1/talewiki/feedback` は、評価、問題分類、任意コメント、候補実体ID、データセット版を受け取る。質問・回答本文は、利用者が明示的に添付した場合だけ送る。

## 6. エラー

エラーコードは機械判定用に固定し、表示文はフロントで決める。

- `AUTH_REQUIRED`
- `RATE_LIMITED`
- `DAILY_LIMIT_EXCEEDED`
- `GLOBAL_LIMIT_EXCEEDED`
- `QUESTION_DISABLED`
- `NOT_FOUND`
- `INVALID_REQUEST`
- `UPSTREAM_UNAVAILABLE`

Geminiやembeddingが失敗した場合は、質問APIをエラーで終わらせず、候補実体と出典だけを返して知識ビューへ誘導できる形にする。

## 7. セキュリティとキャッシュ

- CORSはGitHub Pagesとローカル開発オリジンだけ許可する。
- 質問APIはFirebase IDトークンの署名、発行者、対象プロジェクト、有効期限を検証する。
- 公開APIはIP単位、質問APIは利用者単位と全体で制限する。
- ログへ質問文、回答本文、IDトークン、APIキーを残さない。
- 検索とビューはETagで再検証し、BFF内でも短時間キャッシュする。
