"""データセットの更新頻度に応じた鮮度判定。"""
from datetime import date, datetime, timezone
from typing import Any


MAX_AGE_DAYS = {
    "market": 7,
    "flow": 14,
    "flows": 14,
    "macro": 45,
    "fundamental": 180,
}


def evaluate_freshness(
    dataset: str,
    data_as_of: date | datetime | None,
    status: str = "available",
    now: datetime | None = None,
) -> dict[str, Any]:
    """データ種別ごとの最大経過日数を使い、保存状態を壊さず有効状態を返す。"""
    canonical = "flow" if dataset == "flows" else dataset
    max_age = MAX_AGE_DAYS.get(canonical)
    valid_statuses = {"available", "partial", "unavailable", "stale"}
    if status not in valid_statuses:
        status = "unavailable"
    result = {
        "status": status,
        "age_days": None,
        "max_age_days": max_age,
        "warning": None,
    }
    if data_as_of is None:
        result["status"] = "unavailable"
        result["warning"] = "データ基準日がないため鮮度を評価できません。"
        return result
    if max_age is None:
        result["warning"] = f"未定義のデータ種別のため鮮度基準がありません: {dataset}"
        return result

    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    if isinstance(data_as_of, datetime):
        observed = data_as_of
    elif isinstance(data_as_of, date):
        observed = datetime.combine(data_as_of, datetime.min.time(), tzinfo=timezone.utc)
    else:
        result["status"] = "unavailable"
        result["warning"] = "データ基準日の形式が不正です。"
        return result
    if observed.tzinfo is None:
        observed = observed.replace(tzinfo=timezone.utc)

    age_days = (current - observed).total_seconds() / 86400
    result["age_days"] = round(age_days, 2)
    if age_days < -1:
        result["status"] = "unavailable"
        result["warning"] = "データ基準日が未来の日付です。"
    elif age_days > max_age:
        result["status"] = "stale"
        result["warning"] = (
            f"{dataset}データは基準日から{age_days:.1f}日経過しており、"
            f"鮮度基準{max_age}日を超えています。"
        )
    return result
