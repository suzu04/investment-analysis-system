"""分析手法の確からしさと入力データの信頼性を分けて記録する。"""
from typing import Any

from investment_system.common.schemas import DataQuality, DataStatus, DatasetSnapshot


_QUALITY_SCORE = {
    DataQuality.high: 1.0,
    DataQuality.medium: 0.8,
    DataQuality.low: 0.5,
    DataQuality.unavailable: 0.0,
}
_STATUS_SCORE = {
    DataStatus.available: 1.0,
    DataStatus.partial: 0.75,
    # Freshness is evaluated separately from data_as_of; do not penalize it twice.
    DataStatus.stale: 1.0,
    DataStatus.unavailable: 0.0,
}


def input_data_reliability(
    snapshot: DatasetSnapshot,
    diagnostics: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """品質・状態・除外レコード率から入力信頼性の参考値を算出する。

    鮮度は別途 data_as_of を使って評価するため、この値には含めない。
    分析スコアや既存 confidence は変更しない。
    """
    quality_score = _QUALITY_SCORE.get(snapshot.quality, 0.0)
    has_observations = bool(snapshot.records)
    status_score = _STATUS_SCORE.get(snapshot.status, 0.0) if has_observations else 0.0
    diagnostics = diagnostics or {}
    raw_records = max(0, int(diagnostics.get("raw_records", 0) or 0))
    excluded = sum(
        max(0, int(diagnostics.get(key, 0) or 0))
        for key in (
            "invalid_close_rows",
            "invalid_date_rows",
            "conflicting_duplicate_date_rows",
        )
    )
    excluded_ratio = min(1.0, excluded / raw_records) if raw_records else 0.0
    integrity_score = 1.0 - excluded_ratio
    reliability = quality_score * status_score * integrity_score
    return {
        "input_data_reliability": round(reliability, 4),
        "input_data_quality_score": round(quality_score, 4),
        "input_data_status_score": round(status_score, 4),
        "input_data_integrity_score": round(integrity_score, 4),
        "input_data_excluded_record_ratio": round(excluded_ratio, 4),
        "input_data_observation_count": len(snapshot.records),
        "input_data_no_observations": not has_observations,
        "input_data_stale_status": snapshot.status == DataStatus.stale,
        "input_data_freshness_included": False,
    }



def input_data_reliability_for_snapshots(
    snapshots: dict[str, DatasetSnapshot],
    diagnostics_by_dataset: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """複数入力の信頼性を入力別に保持し、最も低い値を保守的な全体値として返す。

    平均値で低品質データを隠さない。入力別内訳を必ず残し、
    freshnessは各snapshotのdata_as_ofを使う別処理に委ねる。
    """
    diagnostics_by_dataset = diagnostics_by_dataset or {}
    by_dataset = {
        name: input_data_reliability(snapshot, diagnostics_by_dataset.get(name))
        for name, snapshot in sorted(snapshots.items())
    }
    values = [item["input_data_reliability"] for item in by_dataset.values()]
    return {
        "input_data_reliability": min(values) if values else None,
        "input_data_reliability_aggregation": "minimum",
        "input_data_reliability_by_dataset": by_dataset,
        "input_data_reliability_input_count": len(by_dataset),
        "input_data_freshness_included": False,
    }
