from datetime import datetime, timezone
from enum import Enum
from typing import Any
from pydantic import BaseModel, Field

class Signal(str, Enum):
    bullish = "bullish"
    neutral = "neutral"
    bearish = "bearish"
    unavailable = "unavailable"

class AnalysisRequest(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=32)
    market: str = "unknown"
    timeframe: str = "1d"

class AnalysisResult(BaseModel):
    department: str
    symbol: str
    signal: Signal
    score: float = Field(ge=-1, le=1)
    confidence: float = Field(ge=0, le=1)
    summary: str
    evidence: list[str] = []
    risks: list[str] = []
    metrics: dict[str, Any] = {}
    as_of: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    source: str = "starter/demo"

class IntegratedDecision(BaseModel):
    symbol: str
    signal: Signal
    score: float
    confidence: float
    rationale: list[str]
    risk_flags: list[str]
    department_results: list[AnalysisResult]
