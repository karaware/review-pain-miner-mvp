import csv
import hashlib
import json
import math
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List

try:
    import pandas as pd
    from google_play_scraper import Sort, reviews
except ModuleNotFoundError as e:
    print(f"ERROR: 依存パッケージが不足しています: {e.name}")
    print("先に `pip install -r requirements.txt` を実行してください。")
    sys.exit(1)


REVIEWS_PER_APP = 50
AI_BATCH_SIZE = 10

INPUT_CSV = Path("app_ids.csv")
OUTPUT_CSV = Path("reviews_filtered.csv")
TMP_DIR = Path("tmp")

AI_CATEGORIES = [
    "bug",
    "ux",
    "price",
    "ads",
    "account",
    "support",
    "feature_gap",
    "performance",
    "notification",
    "payment",
    "data_loss",
    "other",
]

OUTPUT_COLUMNS = [
    "fetched_at",
    "app_id",
    "app_name",
    "review_id",
    "score",
    "at",
    "content",
    "thumbs_up_count",
    "ai_is_pain",
    "ai_category",
    "ai_pain_summary",
    "ai_user_need",
    "ai_service_seed",
    "ai_pain_level",
    "pain_score",
]


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def normalize_datetime(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.replace(microsecond=0).isoformat()
    return str(value)


def make_fallback_review_id(app_id: str, content: str, at: str) -> str:
    raw = f"{app_id}|{content}|{at}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def read_apps(path: Path) -> List[Dict[str, str]]:
    if not path.exists():
        raise FileNotFoundError(f"{path} が見つかりません")

    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        if "app_id" not in (reader.fieldnames or []):
            raise ValueError("app_ids.csv には app_id カラムが必要です")

        apps = []
        for row in reader:
            app_id = (row.get("app_id") or "").strip()
            if not app_id:
                continue
            apps.append(
                {
                    "app_id": app_id,
                    "app_name": (row.get("app_name") or app_id).strip() or app_id,
                }
            )
        return apps


def fetch_reviews_for_app(app: Dict[str, str], fetched_at: str) -> List[Dict[str, Any]]:
    app_id = app["app_id"]
    app_name = app["app_name"]

    print(f"レビュー取得中のapp_id: {app_id}")
    try:
        result, _ = reviews(
            app_id,
            lang="ja",
            country="jp",
            sort=Sort.NEWEST,
            count=REVIEWS_PER_APP,
        )
    except Exception as e:
        print(f"ERROR: レビュー取得失敗 app_id={app_id}: {e}")
        return []

    print(f"取得したレビュー件数: {len(result)} app_id={app_id}")

    filtered = []
    for review in result:
        score = review.get("score")
        if score not in (1, 2, 3):
            continue

        content = review.get("content") or ""
        at = normalize_datetime(review.get("at"))
        review_id = review.get("reviewId") or make_fallback_review_id(app_id, content, at)

        filtered.append(
            {
                "fetched_at": fetched_at,
                "app_id": app_id,
                "app_name": app_name,
                "review_id": str(review_id),
                "score": score,
                "at": at,
                "content": content,
                "thumbs_up_count": int(review.get("thumbsUpCount") or 0),
            }
        )

    print(f"星1〜3で残った件数: {len(filtered)} app_id={app_id}")
    return filtered


def dedupe_reviews(items: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen = set()
    deduped = []
    for item in items:
        review_id = item["review_id"]
        if review_id in seen:
            continue
        seen.add(review_id)
        deduped.append(item)
    return deduped


def chunked(items: List[Dict[str, Any]], size: int) -> Iterable[List[Dict[str, Any]]]:
    for i in range(0, len(items), size):
        yield items[i : i + size]


def build_ai_prompt(batch: List[Dict[str, Any]]) -> str:
    input_json = json.dumps(batch, ensure_ascii=False, indent=2)
    categories = json.dumps(AI_CATEGORIES, ensure_ascii=False)
    return f"""あなたはWebサービスの種を探すためのレビュー分析器です。
入力JSONにはGoogle Playの低評価レビューが複数件入っています。
各レビューについて、不満の内容を分析してください。
出力はJSON配列のみです。
Markdown、説明文、コードブロックは禁止です。
出力項目:
- review_id
- ai_is_pain: boolean
- ai_category: one of {categories}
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

入力JSON:
{input_json}
"""


def extract_json_array(text: str) -> List[Dict[str, Any]]:
    stripped = text.strip()
    try:
        parsed = json.loads(stripped)
    except json.JSONDecodeError:
        start = stripped.find("[")
        end = stripped.rfind("]")
        if start == -1 or end == -1 or end <= start:
            raise
        parsed = json.loads(stripped[start : end + 1])

    if not isinstance(parsed, list):
        raise ValueError("AI出力がJSON配列ではありません")
    return parsed


def failed_classification(review_id: str) -> Dict[str, Any]:
    return {
        "review_id": review_id,
        "ai_is_pain": False,
        "ai_category": "other",
        "ai_pain_summary": "AI classification failed",
        "ai_user_need": "",
        "ai_service_seed": "",
        "ai_pain_level": 0,
    }


def normalize_classification(item: Dict[str, Any], review_id: str) -> Dict[str, Any]:
    category = item.get("ai_category") if isinstance(item, dict) else None
    pain_level = item.get("ai_pain_level") if isinstance(item, dict) else 0

    try:
        pain_level = int(pain_level)
    except (TypeError, ValueError):
        pain_level = 0

    if category not in AI_CATEGORIES:
        category = "other"

    if item.get("review_id") != review_id:
        item["review_id"] = review_id

    return {
        "review_id": review_id,
        "ai_is_pain": bool(item.get("ai_is_pain", False)),
        "ai_category": category,
        "ai_pain_summary": str(item.get("ai_pain_summary") or ""),
        "ai_user_need": str(item.get("ai_user_need") or ""),
        "ai_service_seed": str(item.get("ai_service_seed") or ""),
        "ai_pain_level": max(0, min(5, pain_level)),
    }


def classify_batch(batch: List[Dict[str, Any]], batch_no: int) -> Dict[str, Dict[str, Any]]:
    TMP_DIR.mkdir(exist_ok=True)
    input_path = TMP_DIR / f"batch_{batch_no:03d}_input.json"
    output_path = TMP_DIR / f"batch_{batch_no:03d}_output.json"

    ai_input = [
        {
            "review_id": item["review_id"],
            "app_id": item["app_id"],
            "app_name": item["app_name"],
            "score": item["score"],
            "content": item["content"],
            "at": item["at"],
        }
        for item in batch
    ]
    input_path.write_text(json.dumps(ai_input, ensure_ascii=False, indent=2), encoding="utf-8")

    prompt = build_ai_prompt(ai_input)
    fallback = {item["review_id"]: failed_classification(item["review_id"]) for item in batch}

    try:
        proc = subprocess.run(
            [
                "codex",
                "exec",
                "--sandbox",
                "read-only",
                "--output-last-message",
                str(output_path),
                "-",
            ],
            input=prompt,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
    except Exception as e:
        print(f"ERROR: Codex CLI呼び出し失敗 batch={batch_no}: {e}")
        output_path.write_text("", encoding="utf-8")
        return fallback

    if proc.returncode != 0:
        print(f"ERROR: Codex CLI失敗 batch={batch_no}: {proc.stderr.strip()}")
        return fallback

    ai_output = output_path.read_text(encoding="utf-8") if output_path.exists() else proc.stdout
    if not ai_output.strip():
        ai_output = proc.stdout
        output_path.write_text(ai_output, encoding="utf-8")

    try:
        parsed = extract_json_array(ai_output)
    except Exception as e:
        print(f"ERROR: Codex CLI JSONパース失敗 batch={batch_no}: {e}")
        return fallback

    by_review_id = {}
    for item in parsed:
        if not isinstance(item, dict):
            continue
        review_id = str(item.get("review_id") or "")
        if review_id:
            by_review_id[review_id] = item

    result = {}
    for review in batch:
        review_id = review["review_id"]
        if review_id not in by_review_id:
            print(f"ERROR: AI分類結果不足 review_id={review_id} batch={batch_no}")
            result[review_id] = fallback[review_id]
            continue
        result[review_id] = normalize_classification(by_review_id[review_id], review_id)

    return result


def classify_reviews(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    batches = list(chunked(items, AI_BATCH_SIZE))
    print(f"AI分類バッチ数: {len(batches)}")

    classified = []
    for batch_no, batch in enumerate(batches, start=1):
        classifications = classify_batch(batch, batch_no)
        for item in batch:
            merged = {**item, **classifications[item["review_id"]]}
            classified.append(merged)
    return classified


def calculate_pain_score(row: Dict[str, Any]) -> int:
    score = 0
    stars = int(row.get("score") or 0)
    if stars == 1:
        score += 5
    elif stars == 2:
        score += 3
    elif stars == 3:
        score += 1

    score += int(row.get("ai_pain_level") or 0)

    if row.get("ai_is_pain") is True:
        score += 2

    if str(row.get("ai_service_seed") or "").strip():
        score += 1

    thumbs_up_count = int(row.get("thumbs_up_count") or 0)
    if thumbs_up_count > 0:
        score += int(math.log1p(thumbs_up_count))

    content = str(row.get("content") or "")
    if len(content) >= 80:
        score += 1

    repeat_words = ["毎回", "いつも", "何度も", "何回も", "繰り返し", "たびに"]
    if any(word in content for word in repeat_words):
        score += 2

    churn_words = ["解約", "退会", "アンインストール", "削除", "やめる", "使わない"]
    if any(word in content for word in churn_words):
        score += 2

    return score


def write_output(rows: List[Dict[str, Any]]) -> None:
    for row in rows:
        row["pain_score"] = calculate_pain_score(row)

    df = pd.DataFrame(rows, columns=OUTPUT_COLUMNS)
    if not df.empty:
        df = df.sort_values("pain_score", ascending=False)
    df.to_csv(OUTPUT_CSV, index=False, encoding="utf-8-sig")
    print(f"CSV出力件数: {len(df)} path={OUTPUT_CSV}")


def main() -> None:
    fetched_at = now_iso()

    try:
        apps = read_apps(INPUT_CSV)
    except Exception as e:
        print(f"ERROR: 入力ファイル読み込み失敗: {e}")
        return

    print(f"読み込んだアプリ数: {len(apps)}")

    all_reviews = []
    for app in apps:
        all_reviews.extend(fetch_reviews_for_app(app, fetched_at))

    deduped = dedupe_reviews(all_reviews)
    if len(deduped) != len(all_reviews):
        print(f"重複除外件数: {len(all_reviews) - len(deduped)}")

    classified = classify_reviews(deduped) if deduped else []
    write_output(classified)


if __name__ == "__main__":
    main()
