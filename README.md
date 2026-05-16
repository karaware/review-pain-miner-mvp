# review-pain-miner-mvp

Google Play の低評価レビューから、Webサービスの種になりそうな不満を収集し、Codex CLI で分類して CSV に出力するローカル実行用MVPです。

## セットアップ

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Codex CLI が利用できる状態で実行してください。

```bash
codex --version
```

## 入力

`app_ids.csv` に対象アプリを指定します。

```csv
app_id,app_name
jp.naver.line.android,LINE
jp.co.rakuten.mobile.ecare,Rakuten Mobile
```

`app_name` は任意です。空の場合は `app_id` を使います。

## 実行

```bash
python main.py
```

## 出力

`reviews_filtered.csv` に `pain_score` 降順で出力します。

AI分類の入出力はデバッグ用に `tmp/batch_001_input.json`、`tmp/batch_001_output.json` のように保存します。

## 調整

取得件数とAI分類バッチサイズは [main.py](/Users/k-hirata/Documents/review-pain-miner-mvp/main.py:20) の定数で変更できます。

```python
REVIEWS_PER_APP = 50
AI_BATCH_SIZE = 10
```
