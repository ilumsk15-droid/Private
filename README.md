# Threads アフィリエイト自動投稿（美容アカウント用）

`data/posts.csv` に書いた投稿を、Threads公式APIで1件ずつ自動投稿します。
GitHub Actions が日本時間 8:13 / 12:13 / 19:13 / 21:13 に動き、1回につき1件、前回から2時間以上空けて投稿します。

自動フォロー・自動いいね・自動コメントは、Threadsの規約違反でアカウント凍結
（＝Amazonアソシエイトの停止）につながるため入れていません。

## 投稿時に自動でやること・チェックすること

| 項目 | 内容 |
|---|---|
| 広告表記 | `【PR】` がなければ先頭に付ける（ステマ規制・アソシエイト規約） |
| 価格の手書き | `1,980円` `¥2980` などがあれば**投稿しない**（アソシエイト規約で禁止） |
| 美容NG表現 | 「シミが消える」「ニキビが治る」「アンチエイジング」「肌の奥まで」「No.1」「医師推奨」などを**注意表示**（薬機法・景表法） |
| 文字数・リンク | 500文字以内・リンク5個まで（Threadsの制限） |
| サンプルURL | `amzn.to/XXXXXXX` のままなら投稿しない |

## 準備（最初の1回だけ）

1. **Metaの開発者アプリを作る**
   [developers.facebook.com](https://developers.facebook.com/apps/) →「アプリを作成」→ ユースケースで「Threads APIにアクセス」を選ぶ。
2. **権限を追加**: `threads_basic` と `threads_content_publish`。
3. **美容アカウントをテスターにする**
   アプリの「アプリの役割 → 役割」で Threads テスターに美容アカウントを追加 →
   Threadsアプリの「設定 → アカウント → ウェブサイトのアクセス許可 → 招待」で承認。
   （自分のアカウントに投稿するだけなら、アプリ審査は不要です）
4. **長期アクセストークン（60日）を取得**
   開発者画面の「Threads API → ユーザートークン生成ツール」で美容アカウントのトークンを発行。
5. **GitHubに登録**
   リポジトリの Settings → Secrets and variables → Actions →
   Secret `THREADS_ACCESS_TOKEN` にトークンを貼る。**チャットやファイルには貼らないでください。**
6. **Amazonアソシエイト側**
   Threadsアカウントを「Webサイト/モバイルアプリ」リストに登録し、プロフィールに
   「Amazonのアソシエイトとして、[アカウント名]は適格販売により収入を得ています。」と記載。

## 使い方

`data/posts.csv` に1行1投稿で追加します（Excel・Googleスプレッドシートで編集してCSV保存でOK）。

| 列 | 必須 | 内容 |
|---|---|---|
| id | ○ | 重複しない名前（例: `cream-001`） |
| text | ○ | 本文。【PR】とリンクは自動で付く |
| url |  | アソシエイトリンク（SiteStripeの `amzn.to/…`） |
| image_url |  | 画像付きにする場合、公開されている画像のURL |
| not_before |  | この日時より前は投稿しない（例: `2026-12-20 20:00`、日本時間） |

投稿済みのものは `data/posted.json` に記録され、二度と投稿されません。

```bash
python -m threads_poster check            # 全件チェック
python -m threads_poster post --dry-run   # 次の投稿内容を確認
python -m threads_poster post             # 手動で1件投稿
python -m threads_poster limit            # 24時間の投稿枠（250件）の使用状況
python -m threads_poster refresh-token    # トークン延長（50日ごとくらいに）
```

GitHubの Actions タブ →「Threads 自動投稿」→ Run workflow でも実行できます（初期値は dry-run）。

### 設定（Settings → Variables、任意）

| 名前 | 既定 | 内容 |
|---|---|---|
| `DISCLOSURE` | `【PR】` | 広告表記。`#PR` にすると末尾に付く |
| `MAX_PER_RUN` | `1` | 1回で投稿する件数 |
| `MIN_INTERVAL_MINUTES` | `120` | 前回投稿からの最低間隔（分） |

## 注意

- 定期実行は、このワークフローが**デフォルトブランチ（main）に入ってから**動きます。
- トークンは60日で切れます。切れる前に `refresh-token` で延長し、Secretを更新してください。
- 美容NG表現のチェックはキーワードで見ているだけです。注意が出たら言い回しを見直してください
  （例:「シミが消えた」→「メイクのノリが良くなった気がする」）。
