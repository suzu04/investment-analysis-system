"""市場価格系列の共通クリーニング処理。"""
from typing import Any

import numpy as np
import pandas as pd


def prepare_market_frame(records: list[dict[str, Any]]) -> tuple[pd.DataFrame, list[str]]:
    """終値を数値化し、不正値を除外して日付昇順に統一する。"""
    frame = pd.DataFrame(records)
    warnings: list[str] = []
    if "close" not in frame.columns:
        return pd.DataFrame(), ["終値列がありません。"]

    original_count = len(frame)
    frame["close"] = pd.to_numeric(frame["close"], errors="coerce")
    valid_close = np.isfinite(frame["close"]) & (frame["close"] > 0)
    frame = frame.loc[valid_close].copy()
    invalid_count = original_count - len(frame)
    if invalid_count:
        warnings.append(f"終値が欠損・非数値・非正数の{invalid_count}行を除外しました。")

    if "date" in frame.columns:
        frame["date"] = pd.to_datetime(frame["date"], errors="coerce", utc=True)
        invalid_dates = int(frame["date"].isna().sum())
        if invalid_dates:
            warnings.append(f"日付を解釈できない{invalid_dates}行を除外しました。")
            frame = frame.dropna(subset=["date"])
        frame = frame.sort_values("date", kind="stable")
        duplicate_count = int(frame.duplicated(subset=["date"], keep="last").sum())
        if duplicate_count:
            warnings.append(f"同一日付の重複{duplicate_count}行を統合しました。")
            frame = frame.drop_duplicates(subset=["date"], keep="last")

    return frame.reset_index(drop=True), warnings
