from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import (
    DateTime,
    Float,
    Integer,
    JSON,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from investment_system.data.database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class AnalysisRecord(Base):
    """各専門部門・統合エンジンの分析結果"""

    __tablename__ = "analysis_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    department: Mapped[str] = mapped_column(String(64), index=True)
    signal: Mapped[str] = mapped_column(String(24))
    score: Mapped[float] = mapped_column(Float)
    confidence: Mapped[float] = mapped_column(Float)
    payload: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )


class DataSourceRecord(Base):
    """外部データ提供元の管理"""

    __tablename__ = "data_sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_name: Mapped[str] = mapped_column(
        String(128), unique=True, index=True
    )
    provider: Mapped[str | None] = mapped_column(String(128), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_type: Mapped[str] = mapped_column(String(64), default="api")
    is_active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )


class DataRecordMixin:
    """各データテーブルで共通して使用する項目"""

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    shared_dataset_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    unit: Mapped[str | None] = mapped_column(String(64), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(16), nullable=True)
    timezone_name: Mapped[str | None] = mapped_column(String(64), nullable=True)

    symbol: Mapped[str | None] = mapped_column(
        String(32), index=True, nullable=True
    )
    market: Mapped[str] = mapped_column(
        String(32), default="unknown"
    )
    timeframe: Mapped[str | None] = mapped_column(
        String(32), nullable=True
    )

    data_as_of: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )

    source: Mapped[str] = mapped_column(String(128), index=True)
    quality: Mapped[str] = mapped_column(
        String(24), default="unavailable"
    )
    status: Mapped[str] = mapped_column(
        String(24), default="available"
    )

    payload: Mapped[dict] = mapped_column(JSON)
    warnings: Mapped[list] = mapped_column(JSON, default=list)


class DatasetSnapshotRecord(Base):
    """部門間で共有する不変のデータセットスナップショット。"""

    __tablename__ = "dataset_snapshots"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    dataset_type: Mapped[str] = mapped_column(String(64), index=True)
    subject: Mapped[str | None] = mapped_column(String(128), index=True, nullable=True)
    provider: Mapped[str] = mapped_column(String(128), index=True)
    data_as_of: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True)
    quality: Mapped[str] = mapped_column(String(24), default="unavailable")
    status: Mapped[str] = mapped_column(String(24), default="unavailable")
    unit: Mapped[str | None] = mapped_column(String(64), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(16), nullable=True)
    timezone_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    market: Mapped[str] = mapped_column(String(32), default="unknown")
    timeframe: Mapped[str | None] = mapped_column(String(32), nullable=True)
    coverage: Mapped[dict] = mapped_column(JSON, default=dict)
    payload: Mapped[dict] = mapped_column(JSON)
    warnings: Mapped[list] = mapped_column(JSON, default=list)
    schema_version: Mapped[str] = mapped_column(String(16), default="1.0")


class DepartmentReportRecord(Base):
    """部門別レポートと、その入力データ・上流レポートの参照関係。"""

    __tablename__ = "department_reports"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    department_id: Mapped[str] = mapped_column(String(64), index=True)
    title: Mapped[str] = mapped_column(String(256))
    subject: Mapped[str | None] = mapped_column(String(128), index=True, nullable=True)
    period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True)
    status: Mapped[str] = mapped_column(String(24), default="available")
    input_dataset_ids: Mapped[list] = mapped_column(JSON, default=list)
    upstream_report_ids: Mapped[list] = mapped_column(JSON, default=list)
    body: Mapped[dict] = mapped_column(JSON)
    methodology: Mapped[str | None] = mapped_column(Text, nullable=True)
    limitations: Mapped[list] = mapped_column(JSON, default=list)


class MarketDataRecord(DataRecordMixin, Base):
    """株価・出来高・OHLCV"""

    __tablename__ = "market_data"


class FundamentalDataRecord(DataRecordMixin, Base):
    """財務諸表・業績・バリュエーション"""

    __tablename__ = "fundamental_data"


class MacroDataRecord(DataRecordMixin, Base):
    """金利・為替・景気・経済指標"""

    __tablename__ = "macro_data"


class FlowDataRecord(DataRecordMixin, Base):
    """投資主体別売買・ETF・先物資金フロー"""

    __tablename__ = "flow_data"
