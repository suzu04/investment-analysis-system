from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Signal(str, Enum):
    bullish = "bullish"
    neutral = "neutral"
    bearish = "bearish"
    unavailable = "unavailable"


class DataQuality(str, Enum):
    high = "high"
    medium = "medium"
    low = "low"
    unavailable = "unavailable"


class DataStatus(str, Enum):
    available = "available"
    partial = "partial"
    unavailable = "unavailable"
    stale = "stale"


class DataField(BaseModel):
    """単一のデータ項目と、その出所・品質を管理する。"""

    value: Any
    unit: str | None = None
    source: str
    observed_at: datetime
    quality: DataQuality = DataQuality.unavailable
    status: DataStatus = DataStatus.available
    note: str | None = None


class DatasetSnapshot(BaseModel):
    """価格・財務・マクロなどのデータセットを共通形式で管理する。"""

    dataset: str
    snapshot_id: str | None = None
    symbol: str | None = None
    market: str = "unknown"
    timeframe: str | None = None
    currency: str | None = None
    timezone_name: str | None = None

    records: list[dict[str, Any]] = Field(default_factory=list)

    source: str
    fetched_at: datetime = Field(default_factory=utc_now)
    data_as_of: datetime | None = None

    quality: DataQuality = DataQuality.unavailable
    status: DataStatus = DataStatus.unavailable
    unit: str | None = None

    warnings: list[str] = Field(default_factory=list)


class AnalysisRequest(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=32)
    market: str = "unknown"
    timeframe: str = "1d"

    # 部門間で共有するデータ
    data: dict[str, DataField] = Field(default_factory=dict)
    datasets: dict[str, DatasetSnapshot] = Field(default_factory=dict)


class AnalysisResult(BaseModel):
    department: str
    symbol: str
    signal: Signal
    score: float = Field(ge=-1, le=1)
    confidence: float = Field(ge=0, le=1)
    summary: str

    evidence: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    metrics: dict[str, Any] = Field(default_factory=dict)

    # 分析結果の出所・時点・品質
    as_of: datetime = Field(default_factory=utc_now)
    data_as_of: datetime | None = None
    source: str = "starter/demo"
    data_quality: DataQuality = DataQuality.unavailable
    data_status: DataStatus = DataStatus.unavailable

    # 分析上の制約と使用手法
    limitations: list[str] = Field(default_factory=list)
    methodology: str | None = None


class IntegratedDecision(BaseModel):
    symbol: str
    signal: Signal
    score: float
    confidence: float

    rationale: list[str] = Field(default_factory=list)
    risk_flags: list[str] = Field(default_factory=list)
    department_results: list[AnalysisResult] = Field(default_factory=list)

    as_of: datetime = Field(default_factory=utc_now)
    data_quality: DataQuality = DataQuality.unavailable
    data_status: DataStatus = DataStatus.unavailable
