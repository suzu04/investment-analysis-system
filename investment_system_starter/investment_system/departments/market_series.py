"""市場価格系列の共通正規化。時系列分析前に日付・終値を検証する。"""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd


def normalize_market_frame(records: list[dict[str, Any]]) -> tuple[pd.DataFrame, dict[str, int]]:
    """有効な終値だけを残し、日付順・重複排除済みの価格系列を返す。

    同一日の完全一致行は1件に統合し、内容が異なる行があればその日を除外する。date列がない場合は入力順を維持する。
    """
    frame = pd.DataFrame(records).copy()
    diagnostics = {
        "raw_records": int(len(frame)),
        "invalid_close_rows": 0,
        "invalid_date_rows": 0,
        "duplicate_date_rows": 0,
        "conflicting_duplicate_date_rows": 0,
        "observations": 0,
    }
    if "close" not in frame.columns:
        return pd.DataFrame(), diagnostics

    frame["_input_order"] = np.arange(len(frame))
    frame["close"] = pd.to_numeric(frame["close"], errors="coerce")
    valid_close = np.isfinite(frame["close"].to_numpy(dtype=float, na_value=np.nan)) & (frame["close"].to_numpy(dtype=float, na_value=np.nan) > 0)
    diagnostics["invalid_close_rows"] = int((~valid_close).sum())
    frame = frame.loc[valid_close].copy()

    if "date" in frame.columns:
        frame["date"] = pd.to_datetime(frame["date"], format="mixed", errors="coerce", utc=True)
        valid_date = frame["date"].notna()
        diagnostics["invalid_date_rows"] = int((~valid_date).sum())
        frame = frame.loc[valid_date].copy()
        # 日付のみの値と時刻付きの値を同じ暦日の観測として扱う。
        frame["date"] = frame["date"].dt.normalize()
        frame = frame.sort_values(["date", "_input_order"], kind="mergesort")
        duplicate_mask = frame.duplicated(subset=["date"], keep=False)
        diagnostics["duplicate_date_rows"] = int(duplicate_mask.sum() - frame.loc[duplicate_mask, "date"].nunique())
        conflicting_dates = set()
        for observation_date, group in frame.loc[duplicate_mask].groupby("date", sort=False):
            comparable = group.drop(columns=["_input_order", "date"], errors="ignore")
            if len(comparable.drop_duplicates()) > 1:
                conflicting_dates.add(observation_date)
        diagnostics["conflicting_duplicate_date_groups"] = len(conflicting_dates)
        if conflicting_dates:
            conflicting_mask = frame["date"].isin(conflicting_dates)
            diagnostics["conflicting_duplicate_date_rows"] = int(conflicting_mask.sum())
            frame = frame.loc[~conflicting_mask].copy()
        frame = frame.drop_duplicates(subset=["date"], keep="first")

    if "volume" in frame.columns:
        frame["volume"] = pd.to_numeric(frame["volume"], errors="coerce")
        frame.loc[~np.isfinite(frame["volume"]), "volume"] = np.nan

    frame = frame.drop(columns=["_input_order"], errors="ignore").reset_index(drop=True)
    diagnostics["observations"] = int(len(frame))
    return frame, diagnostics
