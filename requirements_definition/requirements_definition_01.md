ほぼ全部ですが、Codexに渡す用としては少し長いです。
実用上は、前回の内容をそのまま渡すより、圧縮版の完成版 .md を渡す方がよいです。

以下が「これ1つ渡せばOK」の版です。

# Google Playレビュー不満収集MVP 要件定義
## 目的
Google Playの低評価レビューから、Webサービスの種になりそうな「ユーザーの不満」を収集・AI分類し、CSVとして出力する個人用MVPを作る。
このMVPは外部公開するWebサービスではなく、サービスアイデア発掘のためのローカル実行ツールである。
## 前提
- 実行環境はMacローカル
- 開発・修正には Codex CLI を使う
- レビュー分類にも Codex CLI を使う
- OpenAI APIなどの有料APIは直接使わない
- GitHub Actions、Oracle Cloud VM、DB、Web画面は今回作らない
- まずは `python main.py` で動けばよい
## 技術スタック
- Python
- google-play-scraper
- pandas
- Codex CLI
## 入力ファイル
### app_ids.csv
```csv
app_id,app_name
jp.naver.line.android,LINE
jp.co.rakuten.mobile.ecare,Rakuten Mobile

カラム	必須	説明
app_id	必須	Google PlayのアプリID
app_name	任意	出力CSVで見やすくするための名前

処理フロー

1. app_ids.csv を読み込む
2. 各アプリIDについてGoogle Playレビューを取得する
3. lang="ja"、country="jp"、sort=Sort.NEWEST で取得する
4. 星1〜3のレビューだけ残す
5. 重複レビューを除外する
6. レビューを10件程度ずつJSONにまとめる
7. Codex CLIでレビューをAI分類する
8. AI分類結果を元レビューに結合する
9. pain_score を計算する
10. reviews_filtered.csv に出力する

レビュー取得要件

* google-play-scraper を使う
* 1アプリあたり最大30〜50件程度でよい
* 取得件数は定数で変更できるようにする

REVIEWS_PER_APP = 50
AI_BATCH_SIZE = 10

重複除外

レビューIDが取れる場合はレビューIDで重複除外する。

レビューIDが取れない場合は、以下を連結してハッシュ化した値を使う。

app_id + content + at

AI分類方式

レビュー分類には Codex CLI を使う。

Pythonから codex exec を呼び出し、レビューを10件程度ずつ分類する。

1件ずつ分類しない。理由は以下。

* 遅い
* 呼び出し回数が増える
* 出力が不安定になりやすい

AI分類入力JSON

[
  {
    "review_id": "abc123",
    "app_id": "jp.example.app",
    "app_name": "Example App",
    "score": 1,
    "content": "ログインできない。何度やってもエラーになる。",
    "at": "2026-05-16T10:00:00"
  }
]

AI分類出力JSON

Codex CLIには、以下のJSON配列のみを出力させる。

[
  {
    "review_id": "abc123",
    "ai_is_pain": true,
    "ai_category": "account",
    "ai_pain_summary": "ログインできずアプリを利用開始できない",
    "ai_user_need": "エラーなくログインしてサービスを使いたい",
    "ai_service_seed": "ログイン障害や認証トラブルを横断的に可視化する不満監視ツール",
    "ai_pain_level": 5
  }
]

AI分類項目

カラム	型	説明
review_id	string	入力レビューと対応させるID
ai_is_pain	boolean	不満・困りごとかどうか
ai_category	string	不満カテゴリ
ai_pain_summary	string	不満の要約
ai_user_need	string	ユーザーが本当に求めていること
ai_service_seed	string	Webサービスの種になりそうな仮説
ai_pain_level	integer	不満の強さ。1〜5

ai_category 候補

以下のいずれかに分類する。

bug
ux
price
ads
account
support
feature_gap
performance
notification
payment
data_loss
other

Codex CLI分類プロンプト

Python側で以下のようなプロンプトを生成し、codex exec に渡す。

あなたはWebサービスの種を探すためのレビュー分析器です。
入力JSONにはGoogle Playの低評価レビューが複数件入っています。
各レビューについて、不満の内容を分析してください。
出力はJSON配列のみです。
Markdown、説明文、コードブロックは禁止です。
出力項目:
- review_id
- ai_is_pain: boolean
- ai_category: one of ["bug", "ux", "price", "ads", "account", "support", "feature_gap", "performance", "notification", "payment", "data_loss", "other"]
- ai_pain_summary: string
- ai_user_need: string
- ai_service_seed: string
- ai_pain_level: integer 1-5
注意:
- 入力件数と出力件数を一致させる
- review_id は入力と同じ値を返す
- 不満ではない場合は ai_is_pain=false にする
- 困りごとがあれば ai_is_pain=true にする
- ai_service_seed は具体的なWebサービス案の仮説として書く
- 出力はJSON配列のみ

pain_score

pain_score は以下を合算して計算する。

条件	加点
星1	+5
星2	+3
星3	+1
ai_pain_level	+1〜5
ai_is_pain=true	+2
ai_service_seed が空でない	+1
thumbs_up_count が多い	log補正で加点
レビュー本文が80文字以上	+1
「毎回」「いつも」「何度も」など反復表現がある	+2
「解約」「退会」「アンインストール」など離脱表現がある	+2

出力ファイル

reviews_filtered.csv

pain_score の降順で出力する。

出力カラム:

fetched_at
app_id
app_name
review_id
score
at
content
thumbs_up_count
ai_is_pain
ai_category
ai_pain_summary
ai_user_need
ai_service_seed
ai_pain_level
pain_score

エラーハンドリング

以下を満たすこと。

* 1つのアプリ取得に失敗しても全体処理を止めない
* 1つのレビュー分類に失敗しても全体処理を止めない
* Codex CLIのJSONパースに失敗した場合も全体処理を止めない
* エラー内容は標準出力に表示する

Codex CLI分類に失敗したレビューは以下で埋める。

ai_is_pain=false
ai_category=other
ai_pain_summary=AI classification failed
ai_user_need=
ai_service_seed=
ai_pain_level=0

ログ出力

実行時に最低限以下を標準出力する。

読み込んだアプリ数
レビュー取得中のapp_id
取得したレビュー件数
星1〜3で残った件数
AI分類バッチ数
CSV出力件数
エラー内容

ファイル構成

まずは1ファイル構成でよい。

review-pain-miner-mvp/
├── main.py
├── app_ids.csv
├── requirements.txt
├── README.md
├── tmp/
│   ├── batch_001_input.json
│   └── batch_001_output.json
└── reviews_filtered.csv

requirements.txt

google-play-scraper
pandas

README.md に書くこと

READMEには以下を記載する。

* このツールの目的
* セットアップ方法
* Codex CLIが必要であること
* app_ids.csv の書き方
* 実行方法
* 出力CSVの見方
* うまく動かない場合の確認点

セットアップ例:

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python main.py

Codex CLIはインストール・ログイン済みである前提でよい。

MVPでやらないこと

以下は今回やらない。

* Web画面
* DB保存
* GitHub Actions
* Oracle Cloud VMでの自動実行
* Slack通知
* Notion連携
* OpenAI APIの直接利用
* Ollama利用
* 複雑なダッシュボード
* 全レビューの永続保存

完成条件

以下を満たせばMVP完成とする。

* python main.py で実行できる
* app_ids.csv のアプリからレビューを取得できる
* 星1〜3だけに絞れている
* 重複レビューが除外されている
* Codex CLIでAI分類されている
* reviews_filtered.csv が出力される
* CSVが pain_score 降順になっている
* 一部失敗しても全体処理が止まらない

最初の規模

MVPでは負荷を抑えるため、最初は以下でよい。

対象アプリ: 3〜5個
1アプリあたりレビュー: 30〜50件
AI分類バッチサイズ: 10件

実装時の注意

分類処理は後で差し替え可能にする。

例:

classify_reviews_with_codex()

のような関数にまとめる。

将来的に以下へ差し替えられるようにする。

* Ollama
* OpenAI API
* Claude API
* キーワード分類

ただしMVPでは Codex CLI のみ実装する。

最優先事項

コードのきれいさよりも、まず以下を優先する。

1. Macローカルで動く
2. CSVが出る
3. Codex CLIでレビュー分類される
4. 途中で一部失敗しても止まらない
5. 結果を見てサービスの種を探せる

これで全部です。  
Codexに渡すなら、前回までの分割版ではなく **この圧縮版だけ渡す** のがよいです。
