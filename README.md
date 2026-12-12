# Threads アフィリエイト自動投稿（@yuna_beautymemo 用）

1. **自動作成**: `data/products.csv` に商品を書くと、毎朝 6:47 に Claude が投稿文を作って `data/posts.csv` に追加します。
2. **自動投稿**: `data/posts.csv` の投稿を、Threads公式APIで1件ずつ自動投稿します。
GitHub Actions が日本時間 8:13 / 12:13 / 19:13 / 21:13 に動き、1回につき1件、前回から2時間以上空けて投稿します。

自動フォロー・自動いいね・自動コメントは、Threadsの規約違反でアカウント凍結
（＝Amazonアソシエイトの停止）につながるため入れていません。

## 投稿時に自動でやること・チェックすること

| 項目 | 内容 |
|---|---|
| 広告表記 | リンク付きの投稿には `#PR` を先頭に付ける（ステマ規制・アソシエイト規約）。リンクなしの普段の投稿には付けない |
| トピック | 「美容」トピックで投稿（本文の #PR がトピックにならないように） |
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
5. **Claude APIキーを取得**
   [platform.claude.com](https://platform.claude.com/) の「API Keys」でキーを作成（従量課金。目安は1投稿あたり数円）。
6. **GitHubに登録**
   リポジトリの Settings → Secrets and variables → Actions → New repository secret で、
   `THREADS_ACCESS_TOKEN` と `ANTHROPIC_API_KEY` を登録。**チャットやファイルには貼らないでください。**
7. **Amazonアソシエイト側**（連携済み）
   プロフィールに「Amazonのアソシエイトとして、yuna_beautymemoは適格販売により収入を得ています。」
   の記載があるか確認してください。

## 使い方① 商品を登録して自動作成

`data/products.csv` に1行1商品で追加します。

| 列 | 必須 | 内容 |
|---|---|---|
| id | ○ | 重複しない名前（例: `cream-001`） |
| name | ○ | 商品名 |
| url | ○ | アソシエイトリンク（SiteStripeの `amzn.to/…`） |
| notes |  | **自分の使用感・特徴のメモ**。ここに書いたことだけが体験として使われます |
| image_url / not_before |  | 下の posts.csv と同じ |

- メモが空だと「気になってる」「人気らしい」のような紹介文になります（使ってない商品の体験談は作りません。ステマ・景表法対策）。
- 価格・薬機法NG表現が入った下書きは、指摘して最大3回書き直させます。直らなければ追加しません。
- `data/style_examples.txt` に過去の投稿を空行区切りで貼ると、その文体に寄せます。
- 作った投稿は `posts.csv` に入り、そのまま自動投稿されます。気になるものは投稿前に `posts.csv` で直すか消してください。

```bash
pip install -r requirements.txt
python -m threads_poster generate --dry-run   # 作るだけ（保存しない）
python -m threads_poster generate             # posts.csv に追加
```

## 使い方② 自分で書いて投稿

`data/posts.csv` に1行1投稿で追加します（Excel・Googleスプレッドシートで編集してCSV保存でOK）。

| 列 | 必須 | 内容 |
|---|---|---|
| id | ○ | 重複しない名前（例: `cream-001`） |
| text | ○ | 本文。#PR とリンクは自動で付く |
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

GitHubの Actions タブ →「Threads 自動投稿」「Threads 投稿文の自動作成」→ Run workflow でも実行できます（初期値は dry-run）。

### 設定（Settings → Variables、任意）

| 名前 | 既定 | 内容 |
|---|---|---|
| `DISCLOSURE` | `#PR` | 広告表記（リンク付き投稿の先頭に付く）。`【PR】` なども可 |
| `TOPIC_TAG` | `美容` | Threadsのトピック |
| `MAX_PER_RUN` | `1` | 1回で投稿する件数 |
| `MIN_INTERVAL_MINUTES` | `120` | 前回投稿からの最低間隔（分） |
| `GENERATE_LIMIT` | `5` | 1日に自動作成する件数 |

## 注意

- 定期実行は、このワークフローが**デフォルトブランチ（main）に入ってから**動きます。
- トークンは60日で切れます。切れる前に `refresh-token` で延長し、Secretを更新してください。
- 美容NG表現のチェックはキーワードで見ているだけです。注意が出たら言い回しを見直してください
  （例:「シミが消えた」→「メイクのノリが良くなった気がする」）。
