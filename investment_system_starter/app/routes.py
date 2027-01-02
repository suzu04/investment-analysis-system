from typing import Any
import json
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, StrictFloat, StrictInt, StrictStr, field_validator, model_validator
from sqlalchemy import func
from sqlalchemy.orm import Session

from investment_system.common.schemas import (
    AnalysisRequest, DatasetSnapshot, DataQuality, DataStatus,
)
from investment_system.engines.integrator import IntegratedDecisionEngine
from investment_system.engines.risk import RiskManagementEngine
from investment_system.backtesting.metrics import (
    total_return, annualized_return, annualized_volatility, sharpe_ratio, max_drawdown,
)
from investment_system.portfolio.allocator import capped_equal_weight
from investment_system.data.database import get_db
from investment_system.data.models import (
    AnalysisRecord, DataSourceRecord, MarketDataRecord, FundamentalDataRecord, MacroDataRecord, FlowDataRecord,
    DatasetSnapshotRecord, DepartmentReportRecord,
)
from investment_system.data.services.data_service import DataService
from investment_system.data.services.market_data_service import MarketDataService
from investment_system.data.services.fundamental_data_service import FundamentalDataService
from investment_system.data.services.macro_data_service import MacroDataService
from investment_system.data.services.jpx_flow_data_service import JpxFlowDataService
from investment_system.data.providers.bank_of_japan import BankOfJapanProvider
from investment_system.data.providers.registry import list_providers, get_data_coverage
from investment_system.departments.registry import (
    list_departments, get_department, get_department_dataset_requirements,
    get_department_required_dataset_groups, get_department_optional_dataset_types,
)
from investment_system.departments.runner import run_department_analysis, supported_analysis_departments
from investment_system.departments.research_pack import (
    DATASET_FRESHNESS_DAYS, dataset_freshness, review_research_package,
    _dataset_period,
)


router = APIRouter()


DATASET_TYPE_ALIASES = {
    "market_ohlcv": "market",
    "indices": "market",
    "flow": "flows",
    "flows": "flows",
    "investor_flows": "flows",
    "fundamentals": "fundamental",
}


def _canonical_dataset_type(dataset_type: str) -> str:
    """同義のデータセット名を共通の比較キーへ正規化する。"""
    return DATASET_TYPE_ALIASES.get(dataset_type, dataset_type)


def _dataset_type_variants(dataset_type: str) -> tuple[str, ...]:
    canonical = _canonical_dataset_type(dataset_type)
    return tuple(sorted({
        canonical,
        *[alias for alias, target in DATASET_TYPE_ALIASES.items() if target == canonical],
    }))


engine = IntegratedDecisionEngine()
risk_engine = RiskManagementEngine()


class DatasetWriteRequest(BaseModel):
    symbol: str | None = None
    market: str = "unknown"
    timeframe: str | None = None
    data_as_of: datetime | None = None
    source: str
    quality: str = "unavailable"
    status: str = "available"
    unit: str | None = None
    currency: str | None = None
    timezone_name: str | None = None
    payload: dict[str, Any]
    warnings: list[str] = Field(default_factory=list)


class MarketDataFetchRequest(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=32)
    market: str = Field(..., min_length=1, max_length=32)
    start: date
    end: date
    provider: str = "yahoo_finance"
    interval: str = "1d"

    @model_validator(mode="after")
    def validate_date_range(self):
        if self.start >= self.end:
            raise ValueError("startはendより前の日付を指定してください。")
        if self.interval != "1d":
            raise ValueError("現バージョンで取得できるintervalは1dのみです。")
        return self


class FundamentalDataFetchRequest(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=32)
    market: str = Field(..., min_length=1, max_length=32)
    provider: str = "yahoo_finance"

    @field_validator("symbol", "market")
    @classmethod
    def normalize_required_text(cls, value):
        normalized = value.strip()
        if not normalized:
            raise ValueError("symbolとmarketは空欄にできません。")
        return normalized


class MacroDataFetchRequest(BaseModel):
    db_name: str = Field(..., min_length=2, max_length=8)
    series_codes: list[str] = Field(..., min_length=1, max_length=250)
    frequency: str = Field(..., min_length=1, max_length=2)
    start_period: str = Field(..., min_length=4, max_length=8)
    end_period: str = Field(..., min_length=4, max_length=8)

    @field_validator("db_name", "frequency", "start_period", "end_period")
    @classmethod
    def normalize_macro_text(cls, value):
        normalized = value.strip().upper()
        if not normalized:
            raise ValueError("必須項目を空欄にできません。")
        return normalized

    @field_validator("series_codes")
    @classmethod
    def normalize_series_codes(cls, values):
        normalized = [value.strip() for value in values if isinstance(value, str)]
        if len(normalized) != len(values) or any(not value for value in normalized):
            raise ValueError("series_codesに空欄または文字列以外の値は指定できません。")
        if len(set(normalized)) != len(normalized):
            raise ValueError("series_codesに重複があります。")
        return normalized


class MarketDataBatchFetchRequest(BaseModel):
    symbols: list[str] = Field(..., min_length=1, max_length=50)
    market: str = Field(..., min_length=1, max_length=32)
    start: date
    end: date
    provider: str = "yahoo_finance"
    interval: str = "1d"

    @field_validator("symbols")
    @classmethod
    def normalize_symbols(cls, values):
        normalized = [value.strip() for value in values if isinstance(value, str)]
        if len(normalized) != len(values) or any(not value for value in normalized):
            raise ValueError("symbolsに空欄または文字列以外の値は指定できません。")
        if any(len(value) > 32 for value in normalized):
            raise ValueError("symbolは32文字以内で指定してください。")
        if len({value.upper() for value in normalized}) != len(normalized):
            raise ValueError("symbolsに重複した銘柄コードは指定できません。")
        return normalized

    @model_validator(mode="after")
    def validate_batch_request(self):
        if self.start >= self.end:
            raise ValueError("startはendより前の日付を指定してください。")
        if self.interval != "1d":
            raise ValueError("現バージョンで取得できるintervalは1dのみです。")
        return self


class SourceWriteRequest(BaseModel):
    source_name: str
    provider: str | None = None
    description: str | None = None
    source_type: str = "api"
    is_active: bool = True


class AnalysisFromDatabaseRequest(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=32)
    market: str = "unknown"
    timeframe: str = "1d"
    datasets: list[str] = Field(
        default_factory=lambda: ["market", "fundamental", "macro", "flows"],
        min_length=1,
    )


class PortfolioAllocationRequest(BaseModel):
    symbols: list[StrictStr] = Field(min_length=1)
    max_weight: StrictFloat = Field(default=0.10, gt=0, le=1)


class RiskAssessmentRequest(BaseModel):
    symbol: StrictStr = Field(..., min_length=1)
    proposed_weight: StrictFloat
    annualized_volatility: StrictFloat | None = None
    portfolio_weight: StrictFloat | None = None
    liquidity_value: StrictFloat | None = None


class BacktestMetricsRequest(BaseModel):
    returns: list[StrictFloat]
    risk_free_rate: StrictFloat = 0.0
    periods_per_year: StrictInt = Field(default=252, gt=0)


def request_to_dict(request):
    if hasattr(request, "model_dump"):
        return request.model_dump()
    return request.dict()


def serialize_dataset(item):
    """旧来の部門別データ行と共通スナップショットの両方をAPI向けに変換する。"""
    if hasattr(item, "dataset_type"):
        return {
            "id": item.id,
            "dataset_id": item.id,
            "dataset_type": item.dataset_type,
            "subject": item.subject,
            "symbol": item.subject,
            "provider": item.provider,
            "source": item.provider,
            "data_as_of": item.data_as_of,
            "fetched_at": item.fetched_at,
            "quality": item.quality,
            "status": item.status,
            "unit": item.unit,
            "currency": item.currency,
            "timezone_name": item.timezone_name,
            "market": item.market,
            "timeframe": item.timeframe,
            "coverage": item.coverage,
            "payload": item.payload,
            "warnings": item.warnings,
            "schema_version": item.schema_version,
        }
    return {
        "id": item.id,
        "shared_dataset_id": item.shared_dataset_id,
        "symbol": item.symbol,
        "market": item.market,
        "timeframe": item.timeframe,
        "unit": item.unit,
        "currency": item.currency,
        "timezone_name": item.timezone_name,
        "data_as_of": item.data_as_of,
        "fetched_at": item.fetched_at,
        "source": item.source,
        "quality": item.quality,
        "status": item.status,
        "payload": item.payload,
        "warnings": item.warnings,
    }


def serialize_source(item):
    return {
        "id": item.id, "source_name": item.source_name, "provider": item.provider,
        "description": item.description, "source_type": item.source_type,
        "is_active": item.is_active,
    }


@router.get("/system/modules")
def get_modules():
    return {
        "modules": [
            "market", "macro", "flows", "technical", "fundamental", "quant",
            "integrated_decision", "risk", "portfolio", "execution_plan",
            "backtesting", "dashboard",
        ],
        "status": "modular_analysis_v1",
    }


@router.get("/departments")
def get_department_registry():
    """14部門の役割・入力データ・出力レポート・実装状況を返す。"""
    supported = set(supported_analysis_departments())
    departments = list_departments()
    for department in departments:
        department["analysis_endpoint_available"] = department["department_id"] in supported
        department["workflow_endpoint_available"] = department["department_id"] in {"research_pack", "overall"}
        department["analysis_execution"] = (
            "independent_analyzer" if department["analysis_endpoint_available"]
            else "platform_overview_workflow" if department["department_id"] == "overall"
            else "report_aggregation_workflow" if department["workflow_endpoint_available"]
            else "data_workspace_and_report_storage_only"
        )
    return {"count": len(departments), "departments": departments,
            "independent_analyzer_count": len(supported)}


def _global_market_snapshot_matches_subject(snapshot, subject: str) -> bool:
    """全体marketスナップショットに対象銘柄の行が含まれるかを保守的に判定する。"""
    payload = snapshot.payload if isinstance(snapshot.payload, dict) else {}
    records = payload.get("records", payload.get("holdings", []))
    if not isinstance(records, list):
        return False
    symbol_keys = ("symbol", "ticker", "instrument", "instrument_id", "code")
    for row in records:
        if not isinstance(row, dict):
            continue
        identifiers = [
            str(row.get(key)).strip()
            for key in symbol_keys
            if row.get(key) is not None and str(row.get(key)).strip()
        ]
        if identifiers and all(value == subject for value in identifiers):
            return True
    return False


def _select_department_snapshot(db, dataset_type: str, subject: str | None, department_id: str):
    """部門の対象・データ種別に適合する最新スナップショットを選ぶ。"""
    query = db.query(DatasetSnapshotRecord).filter(
        DatasetSnapshotRecord.dataset_type.in_(_dataset_type_variants(dataset_type)),
        DatasetSnapshotRecord.status.in_(("available", "partial")),
    )
    if subject:
        item = query.filter(
            DatasetSnapshotRecord.subject == subject
        ).order_by(
            DatasetSnapshotRecord.data_as_of.desc().nullslast(),
            DatasetSnapshotRecord.fetched_at.desc(),
        ).first()
        if item is not None:
            return item
        global_query = query.filter(
            DatasetSnapshotRecord.subject.is_(None)
        ).order_by(
            DatasetSnapshotRecord.data_as_of.desc().nullslast(),
            DatasetSnapshotRecord.fetched_at.desc(),
        )
        if (_canonical_dataset_type(dataset_type) == "market"
                and department_id in {"market", "technical", "quant", "risk", "trade_planning"}):
            return next(
                (candidate for candidate in global_query.all()
                 if _global_market_snapshot_matches_subject(candidate, subject)),
                None,
            )
        return global_query.first()
    return query.order_by(
        DatasetSnapshotRecord.data_as_of.desc().nullslast(),
        DatasetSnapshotRecord.fetched_at.desc(),
    ).first()


@router.get("/departments/readiness")
def get_departments_readiness(
    subject: str | None = None,
    db: Session = Depends(get_db),
):
    """全14部門の必要データ・取得状況・分析実行可否を横断表示する。"""
    coverage_items = {
        item["dataset_type"]: item
        for item in get_data_coverage().get("coverage", [])
    }
    results = []
    for department in list_departments():
        department_id = department["department_id"]
        required_types = get_department_dataset_requirements(department_id)
        required_groups = get_department_required_dataset_groups(department_id)
        optional_types = get_department_optional_dataset_types(department_id)
        available = []
        missing = []
        available_groups = []
        missing_groups = []
        optional_available = []
        optional_missing = []

        def freshness_entry(item, dataset_type):
            freshness_info = dataset_freshness({
                "dataset_type": item.dataset_type,
                "data_as_of": item.data_as_of,
                "fetched_at": item.fetched_at,
                "status": item.status,
            })
            return {
                "dataset_type": dataset_type,
                "dataset_id": item.id,
                "subject": item.subject,
                "quality": item.quality,
                "status": item.status,
                "data_as_of": item.data_as_of,
                "provider": item.provider,
                "freshness": freshness_info["state"],
                "age_days": freshness_info["age_days"],
                "freshness_threshold_days": freshness_info["threshold_days"],
                "freshness_reference_field": freshness_info["reference_field"],
                "observation_date_verified": freshness_info["observation_date_verified"],
            }

        for dataset_type in required_types:
            item = _select_department_snapshot(db, dataset_type, subject, department_id)
            if item is None:
                provider_info = coverage_items.get(dataset_type, {})
                missing.append({
                    "dataset_type": dataset_type,
                    "provider_status": provider_info.get("status", "unavailable"),
                    "provider": provider_info.get("provider"),
                })
            else:
                available.append(freshness_entry(item, dataset_type))

        for group in required_groups:
            matched = next(
                ((dataset_type, item) for dataset_type in group
                 if (item := _select_department_snapshot(db, dataset_type, subject, department_id)) is not None),
                None,
            )
            if matched is None:
                missing_groups.append({"any_of": group})
            else:
                dataset_type, item = matched
                available_groups.append({
                    "any_of": group,
                    "matched_type": dataset_type,
                    **freshness_entry(item, dataset_type),
                })

        for dataset_type in optional_types:
            item = _select_department_snapshot(db, dataset_type, subject, department_id)
            if item is None:
                optional_missing.append(dataset_type)
            else:
                optional_available.append(freshness_entry(item, dataset_type))

        required_count = len(required_types) + len(required_groups)
        mandatory_available = available + available_groups
        missing_count = len(missing) + len(missing_groups)
        partial_count = sum(item["status"] == "partial" for item in mandatory_available)
        fresh_count = sum(item["freshness"] == "fresh" for item in mandatory_available)
        stale_count = sum(item["freshness"] == "stale" for item in mandatory_available)
        unknown_freshness_count = sum(item["freshness"] == "unknown" for item in mandatory_available)
        unavailable_freshness_count = sum(item["freshness"] == "unavailable" for item in mandatory_available)
        report_count = db.query(DepartmentReportRecord).filter(
            DepartmentReportRecord.department_id == department_id
        ).count()
        results.append({
            "department_id": department_id,
            "name": department["name"],
            "implementation_status": department["implementation_status"],
            "analysis_supported": department_id in supported_analysis_departments(),
            "workflow_supported": department_id in {"research_pack", "overall"},
            "required_count": required_count,
            "available_count": len(mandatory_available),
            "missing_count": missing_count,
            "partial_count": partial_count,
            "fresh_count": fresh_count,
            "stale_count": stale_count,
            "unknown_freshness_count": unknown_freshness_count,
            "unavailable_freshness_count": unavailable_freshness_count,
            "coverage": round(len(mandatory_available) / required_count, 4) if required_count else None,
            "readiness_state": (
                "data_requirements_missing" if required_count and missing_count
                else "partial_data_present" if required_count and partial_count
                else "stale_data_present" if required_count and stale_count
                else "freshness_unknown" if required_count and unknown_freshness_count
                else "data_requirements_met" if required_count
                else "workflow_available" if department_id in {"overall", "research_pack"}
                else "no_fixed_dataset_requirement"
            ),
            "available": available,
            "missing": missing,
            "required_dataset_groups": required_groups,
            "available_groups": available_groups,
            "missing_groups": missing_groups,
            "optional_dataset_types": optional_types,
            "optional_available": optional_available,
            "optional_missing": optional_missing,
            "report_count": report_count,
        })
    return {
        "subject": subject,
        "department_count": len(results),
        "departments_with_complete_data": sum(
            x["required_count"] > 0 and x["missing_count"] == 0 and x["partial_count"] == 0
            for x in results
        ),
        "departments_with_fresh_data": sum(
            x["required_count"] > 0
            and x["missing_count"] == 0
            and x["partial_count"] == 0
            and x["stale_count"] == 0
            and x["unknown_freshness_count"] == 0
            and x["unavailable_freshness_count"] == 0
            for x in results
        ),
        "departments_with_stale_data": sum(x["stale_count"] > 0 for x in results),
        "departments_with_unknown_freshness": sum(x["unknown_freshness_count"] > 0 for x in results),
        "departments_without_fixed_dataset_requirements": sum(x["required_count"] == 0 for x in results),
        "departments_with_analysis_runner": sum(x["analysis_supported"] for x in results),
        "departments": results,
        "notice": "データ要件の充足は取得済みスナップショットの有無を示します。品質・鮮度・適合性の確認は別途必要です。",
    }


@router.get("/departments/{department_id}")
def get_department_detail(department_id: str):
    """指定部門の定義を返す。"""
    department = get_department(department_id)
    if department is None:
        raise HTTPException(status_code=404, detail="Department not found")
    supported = set(supported_analysis_departments())
    department["analysis_endpoint_available"] = department_id in supported
    department["workflow_endpoint_available"] = department_id in {"research_pack", "overall"}
    department["analysis_execution"] = (
        "independent_analyzer" if department_id in supported
        else "platform_overview_workflow" if department_id == "overall"
        else "report_aggregation_workflow" if department_id == "research_pack"
        else "data_workspace_and_report_storage_only"
    )
    return department


@router.get("/departments/{department_id}/workspace-data")
def get_department_workspace_data(
    department_id: str,
    subject: str | None = None,
    db: Session = Depends(get_db),
):
    """部門の必要データと、現在参照できる最新スナップショットを照合する。"""
    department = get_department(department_id)
    if department is None:
        raise HTTPException(status_code=404, detail="Department not found")

    required_types = get_department_dataset_requirements(department_id)
    required_groups = get_department_required_dataset_groups(department_id)
    optional_types = get_department_optional_dataset_types(department_id)
    available = []
    missing = []
    available_groups = []
    missing_groups = []
    optional_available = []
    optional_missing = []

    def record_dataset(dataset_type, destination, label):
        item = _select_department_snapshot(db, dataset_type, subject, department_id)
        if item is None:
            destination.append(label)
        else:
            available.append({
                "required_type": label,
                "dataset": serialize_dataset(item),
                "subject_match": item.subject == subject if subject else None,
            })
        return item

    for dataset_type in required_types:
        record_dataset(dataset_type, missing, dataset_type)
    for group in required_groups:
        matched = None
        for dataset_type in group:
            item = _select_department_snapshot(db, dataset_type, subject, department_id)
            if item is not None:
                matched = (dataset_type, item)
                break
        if matched:
            dataset_type, item = matched
            available_groups.append({
                "any_of": group,
                "matched_type": dataset_type,
                "dataset": serialize_dataset(item),
            })
        else:
            missing_groups.append({"any_of": group})
    for dataset_type in optional_types:
        item = _select_department_snapshot(db, dataset_type, subject, department_id)
        target = optional_available if item is not None else optional_missing
        target.append({
            "dataset_type": dataset_type,
            **({"dataset": serialize_dataset(item)} if item is not None else {}),
        })

    requirement_count = len(required_types) + len(required_groups)
    available_requirement_count = len(available) + len(available_groups)

    return {
        "department_id": department_id,
        "department_name": department["name"],
        "subject": subject,
        "required_dataset_types": required_types,
        "required_dataset_groups": required_groups,
        "available_count": available_requirement_count,
        "missing_count": len(missing) + len(missing_groups),
        "coverage": round(available_requirement_count / requirement_count, 4) if requirement_count else None,
        "readiness_state": (
            "data_requirements_met" if requirement_count and not missing and not missing_groups
            else "data_requirements_missing" if requirement_count
            else "workflow_available" if department_id in {"overall", "research_pack"}
            else "no_fixed_dataset_requirement"
        ),
        "available": available,
        "available_groups": available_groups,
        "missing": missing,
        "missing_groups": missing_groups,
        "optional_available": optional_available,
        "optional_missing": optional_missing,
        "notice": "不足データは自動補完せず、部門分析時に未取得として扱います。",
    }


@router.get("/data/providers")
def get_data_providers():
    return {"providers": list_providers(), **get_data_coverage()}


@router.post("/data/fetch/market")
def fetch_market_data(
    request: MarketDataFetchRequest,
    db: Session = Depends(get_db),
):
    service = MarketDataService(db)
    try:
        item, saved_records, warnings = service.fetch_and_store(
            symbol=request.symbol,
            market=request.market,
            start=request.start,
            end=request.end,
            provider_name=request.provider,
            interval=request.interval,
        )
        return {
            "dataset": serialize_dataset(item),
            "saved_records": saved_records,
            "warnings": warnings,
            "automatic_order_execution": False,
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=str(e))


@router.post("/data/fetch/market/batch")
def fetch_market_data_batch(
    request: MarketDataBatchFetchRequest,
    db: Session = Depends(get_db),
):
    """複数銘柄を独立して取得する。一部銘柄の失敗で全体を中断しない。"""
    service = MarketDataService(db)
    results = []

    for symbol in request.symbols:
        try:
            item, saved_records, warnings = service.fetch_and_store(
                symbol=symbol,
                market=request.market,
                start=request.start,
                end=request.end,
                provider_name=request.provider,
                interval=request.interval,
            )
            results.append({
                "symbol": symbol,
                "status": "success",
                "dataset": serialize_dataset(item),
                "saved_records": saved_records,
                "warnings": warnings,
                "error": None,
            })
        except (ValueError, RuntimeError) as exc:
            results.append({
                "symbol": symbol,
                "status": "failed",
                "dataset": None,
                "saved_records": 0,
                "warnings": [],
                "error": str(exc),
            })
        except Exception:
            # 銘柄単位で失敗を隔離し、内部スタックトレースはAPIへ返さない。
            db.rollback()
            results.append({
                "symbol": symbol,
                "status": "failed",
                "dataset": None,
                "saved_records": 0,
                "warnings": [],
                "error": "予期しないエラーにより取得・保存に失敗しました。",
            })

    succeeded = sum(result["status"] == "success" for result in results)
    failed = len(results) - succeeded
    return {
        "requested": len(request.symbols),
        "succeeded": succeeded,
        "failed": failed,
        "saved_records": sum(result["saved_records"] for result in results),
        "results": results,
        "automatic_order_execution": False,
        "notice": "銘柄ごとに独立して保存します。失敗した銘柄以外の取得結果は保持されます。",
    }


@router.post("/data/fetch/fundamental")
def fetch_fundamental_data(
    request: FundamentalDataFetchRequest,
    db: Session = Depends(get_db),
):
    """企業財務・バリュエーションを取得し、共通データ基盤へ保存する。"""
    service = FundamentalDataService(db)
    try:
        item, warnings = service.fetch_and_store(
            symbol=request.symbol,
            market=request.market,
            provider_name=request.provider,
        )
        return {
            "dataset": serialize_dataset(item),
            "saved_records": 1,
            "warnings": warnings,
            "automatic_order_execution": False,
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@router.get("/data/providers/bank-of-japan/series")
def search_boj_series(
    db_name: str = Query(..., min_length=2, max_length=8),
    q: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=50, ge=1, le=200),
):
    """日本銀行の統計系列メタデータを検索し、実在する系列コードを確認する。"""
    try:
        series = BankOfJapanProvider().fetch_metadata(db_name=db_name)
        if q and q.strip():
            keyword = q.strip().casefold()
            series = [
                item for item in series
                if keyword in " ".join(str(value or "") for value in item.values()).casefold()
            ]
        return {
            "db_name": db_name.upper(),
            "count": len(series[:limit]),
            "total_matches": len(series),
            "results": series[:limit],
            "notice": "系列コード・頻度・単位・収録期間を確認してから取得APIへ指定してください。",
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@router.post("/data/fetch/macro")
def fetch_macro_data(
    request: MacroDataFetchRequest,
    db: Session = Depends(get_db),
):
    """日本銀行の時系列統計を取得し、共通データ基盤へ保存する。"""
    service = MacroDataService(db)
    try:
        item, warnings = service.fetch_and_store(
            db_name=request.db_name,
            series_codes=request.series_codes,
            frequency=request.frequency,
            start_period=request.start_period,
            end_period=request.end_period,
        )
        return {
            "dataset": serialize_dataset(item),
            "saved_records": len(item.payload.get("records", [])),
            "warnings": warnings,
            "automatic_order_execution": False,
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@router.post("/data/import/jpx/weekly")
def import_jpx_weekly_flows(request: dict, db: Session = Depends(get_db)):
    """JPX公式週次ファイル等から正規化した参加者別売買代金を市場全体フローとして保存する。"""
    service = JpxFlowDataService(db)
    try:
        item = service.save_normalized(
            records=request.get("records"),
            observation_date=request.get("observation_date"),
            period_start=request.get("period_start"),
            market_segment=request.get("market_segment"),
            source_unit=request.get("source_unit", "thousand_jpy"),
            source_url=request.get("source_url"),
            source_sha256=request.get("source_sha256"),
            warnings=request.get("warnings"),
        )
        return {
            "dataset": serialize_dataset(item),
            "saved_records": len(item.payload.get("records", [])),
            "scope": "market_wide",
            "notice": "JPXの市場全体統計であり、個別銘柄の売買フローではありません。",
            "automatic_order_execution": False,
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/data/sources")
def register_data_source(request: SourceWriteRequest, db: Session = Depends(get_db)):
    service = DataService(db)
    try:
        return serialize_source(service.register_source(request_to_dict(request)))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/data/sources")
def get_data_sources(active_only: bool = False, db: Session = Depends(get_db)):
    service = DataService(db)
    try:
        results = service.list_sources(active_only=active_only)
        return {"count": len(results), "results": [serialize_source(item) for item in results]}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/data/{dataset}")
def save_data(dataset: str, request: DatasetWriteRequest, db: Session = Depends(get_db)):
    service = DataService(db)
    try:
        result = service.save_dataset(dataset=dataset, record=request_to_dict(request))
        return serialize_dataset(result)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/data/{dataset}")
def search_data(
    dataset: str, symbol: str | None = None, market: str | None = None,
    source: str | None = None, start: datetime | None = None, end: datetime | None = None,
    limit: int = Query(default=100, ge=1, le=1000), db: Session = Depends(get_db),
):
    service = DataService(db)
    try:
        results = service.search_dataset(
            dataset=dataset, symbol=symbol, market=market, source=source,
            start=start, end=end, limit=limit,
        )
        return {"count": len(results), "results": [serialize_dataset(item) for item in results]}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/analysis/demo")
def run_demo_analysis(request: AnalysisRequest):
    """後方互換用。分析結果を返すがDB保存は行わない。"""
    return engine.analyze(request)


@router.post("/analysis/run")
def run_and_store_analysis(request: AnalysisRequest, db: Session = Depends(get_db)):
    """統合分析を実行し、部門別結果と統合結果を履歴保存する。"""
    decision = engine.analyze(request)
    rows = []
    for result in decision.department_results:
        rows.append(AnalysisRecord(
            symbol=result.symbol, department=result.department,
            signal=result.signal.value, score=result.score, confidence=result.confidence,
            payload=result.model_dump(mode="json"),
        ))
    rows.append(AnalysisRecord(
        symbol=decision.symbol, department="integrated",
        signal=decision.signal.value, score=decision.score, confidence=decision.confidence,
        payload=decision.model_dump(mode="json"),
    ))
    try:
        db.add_all(rows)
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="分析履歴の保存に失敗しました。")
    return {"decision": decision, "saved_records": len(rows)}


@router.post("/analysis/run-from-db")
def run_analysis_from_database(
    request: AnalysisFromDatabaseRequest,
    db: Session = Depends(get_db),
):
    """DBに保存済みの最新データを読み込み、統合分析して履歴保存する。"""
    service = DataService(db)
    model_by_dataset = {
        "market": MarketDataRecord,
        "fundamental": FundamentalDataRecord,
        "macro": MacroDataRecord,
        "flow": FlowDataRecord,
        "flows": FlowDataRecord,
        "derivatives": DatasetSnapshotRecord,
        "futures": DatasetSnapshotRecord,
        "options_surface": DatasetSnapshotRecord,
        "positioning": DatasetSnapshotRecord,
    }
    snapshots = {}
    for dataset in request.datasets:
        model = model_by_dataset.get(dataset)
        if model is None:
            raise HTTPException(status_code=400, detail=f"Unsupported dataset: {dataset}")
        if model is DatasetSnapshotRecord:
            stored_dataset_type = "flow" if dataset in ("flow", "flows") else dataset
            query = db.query(DatasetSnapshotRecord).filter(
                DatasetSnapshotRecord.dataset_type == stored_dataset_type
            )
            records = query.filter(
                DatasetSnapshotRecord.subject == request.symbol
            ).order_by(DatasetSnapshotRecord.fetched_at.desc()).limit(1).all()
            if not records:
                records = query.filter(
                    DatasetSnapshotRecord.subject.is_(None)
                ).order_by(DatasetSnapshotRecord.fetched_at.desc()).limit(1).all()
        else:
            records = service.search_dataset(
                dataset=dataset,
                # マクロは共通系列。銘柄別データがない場合は市場全体データも参照する。
                symbol=None if dataset == "macro" else request.symbol,
                limit=1,
            )
            # JPX投資部門別売買状況は銘柄別ではなく市場全体の統計。
            # 銘柄別フローがない場合に限り、symbol=NULLの最新データへフォールバックする。
            if not records and dataset in ("flow", "flows"):
                records = service.search_dataset(
                    dataset=dataset,
                    symbol=None,
                    limit=1,
                )
        if not records:
            continue
        item = records[0]
        payload = item.payload if isinstance(item.payload, dict) else {}
        rows = payload.get("records", [])
        if not isinstance(rows, list):
            rows = []
        canonical_name = "flows" if dataset in ("flow", "flows") else dataset
        try:
            quality = DataQuality(item.quality)
        except (ValueError, TypeError):
            quality = DataQuality.unavailable
        try:
            status = DataStatus(item.status)
        except (ValueError, TypeError):
            status = DataStatus.unavailable
        snapshots[canonical_name] = DatasetSnapshot(
            dataset=canonical_name,
            symbol=getattr(item, "symbol", getattr(item, "subject", None)),
            market=item.market,
            timeframe=getattr(item, "timeframe", None),
            records=rows,
            source=getattr(item, "source", getattr(item, "provider", "unknown")),
            fetched_at=item.fetched_at, data_as_of=item.data_as_of,
            quality=quality, status=status, warnings=item.warnings or [],
            unit=getattr(item, "unit", None),
            currency=getattr(item, "currency", None),
        )

    analysis_request = AnalysisRequest(
        symbol=request.symbol, market=request.market,
        timeframe=request.timeframe, datasets=snapshots,
    )
    decision = engine.analyze(analysis_request)
    rows_to_save = [
        AnalysisRecord(
            symbol=result.symbol, department=result.department,
            signal=result.signal.value, score=result.score,
            confidence=result.confidence, payload=result.model_dump(mode="json"),
        )
        for result in decision.department_results
    ]
    rows_to_save.append(AnalysisRecord(
        symbol=decision.symbol, department="integrated",
        signal=decision.signal.value, score=decision.score,
        confidence=decision.confidence, payload=decision.model_dump(mode="json"),
    ))
    try:
        db.add_all(rows_to_save)
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="分析履歴の保存に失敗しました。")
    return {
        "decision": decision,
        "loaded_datasets": sorted(snapshots.keys()),
        "saved_records": len(rows_to_save),
    }


@router.post("/risk/assess")
def assess_risk(request: RiskAssessmentRequest):
    result = risk_engine.assess(**request.model_dump())
    return {
        "approved_for_review": result.approved_for_review,
        "flags": result.flags, "metrics": result.metrics,
        "execution_authorized": False,
    }


@router.post("/portfolio/allocate")
def allocate_portfolio(request: PortfolioAllocationRequest):
    try:
        weights = capped_equal_weight(request.symbols, request.max_weight)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {
        "weights": weights, "invested_weight": round(sum(weights.values()), 8),
        "cash_weight": round(max(0.0, 1.0 - sum(weights.values())), 8),
        "method": "capped_equal_weight",
        "notice": "計算結果であり、投資推奨・注文指示ではありません。",
    }


@router.post("/backtesting/metrics")
def calculate_backtest_metrics(request: BacktestMetricsRequest):
    try:
        values = request.returns
        return {
            "total_return": total_return(values),
            "annualized_return": annualized_return(values, request.periods_per_year),
            "annualized_volatility": annualized_volatility(values, request.periods_per_year),
            "sharpe_ratio": sharpe_ratio(values, request.risk_free_rate, request.periods_per_year),
            "max_drawdown": max_drawdown(values),
            "observations": len(values),
            "return_unit": "decimal",
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/system/overview-report")
def create_system_overview_report(db: Session = Depends(get_db)):
    """共通データ・提供元・部門・レポートの運用状況をoverallレポートとして保存する。"""
    freshness = get_dataset_freshness_status(db=db)
    snapshots = db.query(DatasetSnapshotRecord).order_by(
        DatasetSnapshotRecord.fetched_at.desc()
    ).limit(5000).all()
    departments = []
    for department in list_departments():
        department_id = department["department_id"]
        required_types = get_department_dataset_requirements(department_id)
        available_types = {
            _canonical_dataset_type(item.dataset_type) for item in snapshots
            if item.status in ("available", "partial")
        }
        missing = sorted(
            item for item in required_types
            if _canonical_dataset_type(item) not in available_types
        )
        report_query = db.query(DepartmentReportRecord).filter(
            DepartmentReportRecord.department_id == department_id
        )
        latest = report_query.order_by(
            DepartmentReportRecord.generated_at.desc()
        ).first()
        departments.append({
            "department_id": department_id,
            "name": department["name"],
            "implementation_status": department["implementation_status"],
            "analysis_supported": department_id in supported_analysis_departments(),
            "workflow_supported": department_id in {"overall", "research_pack"},
            "report_count": report_query.count(),
            "latest_report_id": latest.id if latest else None,
            "latest_report_at": latest.generated_at.isoformat() if latest else None,
            "missing_dataset_types": missing,
        })

    dataset_type_counts = {
        key: count for key, count in db.query(
            DatasetSnapshotRecord.dataset_type, func.count()
        ).group_by(DatasetSnapshotRecord.dataset_type).all()
    }
    quality_counts = {
        key: count for key, count in db.query(
            DatasetSnapshotRecord.quality, func.count()
        ).group_by(DatasetSnapshotRecord.quality).all()
    }
    status_counts = {
        key: count for key, count in db.query(
            DatasetSnapshotRecord.status, func.count()
        ).group_by(DatasetSnapshotRecord.status).all()
    }
    latest_snapshot_ids = {item["dataset_id"] for item in freshness["results"]}
    latest_snapshots = [item for item in snapshots if item.id in latest_snapshot_ids]
    latest_quality_counts = {}
    latest_status_counts = {}
    warning_items = []
    for item in latest_snapshots:
        latest_quality_counts[item.quality] = latest_quality_counts.get(item.quality, 0) + 1
        latest_status_counts[item.status] = latest_status_counts.get(item.status, 0) + 1
        for warning in (item.warnings or []):
            warning_items.append({
                "dataset_id": item.id, "dataset_type": item.dataset_type,
                "subject": item.subject, "provider": item.provider,
                "warning": str(warning),
            })
    warning_items = warning_items[:100]
    report_status_counts = {
        status: db.query(DepartmentReportRecord).filter(
            DepartmentReportRecord.status == status
        ).count()
        for status in ("available", "partial", "unavailable", "failed")
    }
    freshness_items = [
        {
            **item,
            "data_as_of": item["data_as_of"].isoformat() if item.get("data_as_of") else None,
            "fetched_at": item["fetched_at"].isoformat() if item.get("fetched_at") else None,
        }
        for item in freshness["results"]
    ]
    provider_coverage = get_data_coverage()
    provider_items = provider_coverage.get("coverage", [])
    provider_status_counts = {}
    for item in provider_items:
        state = item.get("status", "unknown")
        provider_status_counts[state] = provider_status_counts.get(state, 0) + 1

    missing_department_inputs = [
        {"department_id": item["department_id"], "dataset_types": item["missing_dataset_types"]}
        for item in departments if item["missing_dataset_types"]
    ]
    data_source_items = db.query(DataSourceRecord).order_by(DataSourceRecord.source_name).all()
    status_reasons = []
    for state in ("stale", "unknown", "unavailable"):
        count = freshness["counts"].get(state, 0)
        if count:
            status_reasons.append({"type": "dataset_freshness", "state": state, "count": count})
    for state in ("low", "unavailable"):
        count = latest_quality_counts.get(state, 0)
        if count:
            status_reasons.append({"type": "latest_dataset_quality", "state": state, "count": count})
    for state in ("partial", "failed", "unavailable"):
        count = latest_status_counts.get(state, 0)
        if count:
            status_reasons.append({"type": "latest_dataset_status", "state": state, "count": count})
    if missing_department_inputs:
        status_reasons.append({
            "type": "missing_department_inputs",
            "department_count": len(missing_department_inputs),
        })
    if warning_items:
        status_reasons.append({"type": "latest_dataset_warnings", "count": len(warning_items)})
    status = "partial" if status_reasons else "available"
    body = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "database": {
            "status": "connected",
            "dataset_snapshot_count": db.query(DatasetSnapshotRecord).count(),
            "snapshot_detail_limit": 5000,
            "department_report_count": sum(report_status_counts.values()),
        },
        "datasets": {
            "counts_by_type": dataset_type_counts,
            "counts_by_quality": quality_counts,
            "counts_by_status": status_counts,
            "latest_counts_by_quality": latest_quality_counts,
            "latest_counts_by_status": latest_status_counts,
            "freshness_counts": freshness["counts"],
            "freshness_items_count": freshness["count"],
            "freshness_detail_limit": 2000,
            "freshness_rules_days": freshness["freshness_rules_days"],
            "freshness_items": freshness_items,
        },
        "providers": {
            "coverage_status_counts": provider_status_counts,
            "coverage": provider_items,
            "registered_sources": [
                {"source_name": item.source_name, "provider": item.provider,
                 "source_type": item.source_type, "is_active": item.is_active}
                for item in data_source_items
            ],
        },
        "departments": departments,
        "reports": {"counts_by_status": report_status_counts},
        "missing_department_inputs": missing_department_inputs,
        "status_reasons": status_reasons,
        "recent_warnings": warning_items,
        "recent_warning_scan_limit": 2000,
        "notice": "これはシステム運用状況の集計です。データの正確性・完全性や投資判断の妥当性を保証しません。",
    }
    report = DepartmentReportRecord(
        department_id="overall",
        title="システム状況レポート",
        subject=None,
        status=status,
        input_dataset_ids=[item.id for item in snapshots],
        upstream_report_ids=[],
        body=body,
        methodology="共通データスナップショット、既存の鮮度判定、データ提供元カタログ、14部門の定義、部門レポート件数を読み取り集計。",
        limitations=[
            "取得状況はDBに登録されたスナップショットに基づき、外部提供元の実稼働やデータ内容の正しさを独立検証しません。",
            "必要データの有無は種別単位の概況であり、対象銘柄・期間・単位の適合性までは保証しません。",
            "鮮度の閾値は初期目安です。休場日・公表周期・提供元の遅延を完全には考慮しません。",
            "履歴件数は全スナップショットを集計します。最新品質・状態と警告は鮮度判定で取得した最新スナップショット最大2000件を対象とします。入力データ参照は最新5000件に制限されます。",
            "このレポートは運用管理用であり、市場分析・投資推奨・自動発注を行いません。",
        ],
    )
    try:
        db.add(report)
        db.commit()
        db.refresh(report)
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="システム状況レポートの保存に失敗しました。")
    return {"report": serialize_department_report(report), "status": status, "overview": body}


@router.get("/dashboard/overview")
def dashboard_overview(db: Session = Depends(get_db)):
    """初期ダッシュボード用の稼働・データ蓄積状況。"""
    datasets = {
        "market": MarketDataRecord, "fundamental": FundamentalDataRecord,
        "macro": MacroDataRecord, "flows": FlowDataRecord,
    }
    counts = {name: db.query(model).count() for name, model in datasets.items()}
    return {
        "service": "investment-analysis-system",
        "modules": get_modules()["modules"],
        "dataset_record_counts": counts,
        "analysis_record_count": db.query(AnalysisRecord).count(),
        "shared_dataset_snapshot_count": db.query(DatasetSnapshotRecord).count(),
        "department_report_count": db.query(DepartmentReportRecord).count(),
        "database_status": "connected",
        "automatic_order_execution": False,
    }



class DatasetSnapshotWriteRequest(BaseModel):
    dataset_type: str = Field(..., min_length=1, max_length=64)
    subject: str | None = Field(default=None, max_length=128)
    provider: str = Field(..., min_length=1, max_length=128)
    data_as_of: datetime | None = None
    quality: str = "unavailable"
    status: str = "available"
    unit: str | None = None
    currency: str | None = None
    timezone_name: str | None = None
    market: str = "unknown"
    timeframe: str | None = None
    coverage: dict[str, Any] = Field(default_factory=dict)
    payload: dict[str, Any]
    warnings: list[str] = Field(default_factory=list)
    schema_version: str = "1.1"

    @field_validator("dataset_type", "provider")
    @classmethod
    def trim_required_text(cls, value):
        normalized = value.strip()
        if not normalized:
            raise ValueError("dataset_typeとproviderは空欄にできません。")
        return normalized

    @field_validator("quality")
    @classmethod
    def validate_quality(cls, value):
        if value not in {"high", "medium", "low", "unavailable"}:
            raise ValueError("qualityはhigh / medium / low / unavailableのいずれかです。")
        return value

    @field_validator("status")
    @classmethod
    def validate_status(cls, value):
        if value not in {"available", "partial", "unavailable", "failed"}:
            raise ValueError("statusはavailable / partial / unavailable / failedのいずれかです。")
        return value


class DatasetSnapshotBatchWriteRequest(BaseModel):
    datasets: list[DatasetSnapshotWriteRequest] = Field(..., min_length=1, max_length=500)


class DepartmentReportWriteRequest(BaseModel):
    department_id: str = Field(..., min_length=1, max_length=64)
    title: str = Field(..., min_length=1, max_length=256)
    subject: str | None = Field(default=None, max_length=128)
    period_start: datetime | None = None
    period_end: datetime | None = None
    status: str = "available"
    input_dataset_ids: list[str] = Field(default_factory=list, max_length=500)
    upstream_report_ids: list[str] = Field(default_factory=list, max_length=100)
    body: dict[str, Any]
    methodology: str | None = None
    limitations: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_period(self):
        if self.period_start and self.period_end and self.period_start > self.period_end:
            raise ValueError("period_startはperiod_end以前にしてください。")
        return self


class ResearchPackageRequest(BaseModel):
    dataset_ids: list[str] = Field(default_factory=list, max_length=100)
    report_ids: list[str] = Field(default_factory=list, max_length=100)
    include_lineage: bool = True


class ResearchPackAnalysisRequest(ResearchPackageRequest):
    subject: str | None = Field(default=None, max_length=128)
    title: str | None = Field(default=None, max_length=256)

    @model_validator(mode="after")
    def require_material(self):
        if not self.report_ids and not self.dataset_ids:
            raise ValueError("report_idsまたはdataset_idsを1件以上指定してください。")
        return self


class DepartmentAnalysisRunRequest(BaseModel):
    subject: str = Field(..., min_length=1, max_length=128)
    dataset_ids: list[str] | None = Field(default=None, max_length=100)
    title: str | None = Field(default=None, max_length=256)


class DepartmentAnalysisBatchRequest(BaseModel):
    subject: str = Field(..., min_length=1, max_length=128)
    department_ids: list[str] | None = Field(default=None, min_length=1, max_length=12)

    @field_validator("department_ids")
    @classmethod
    def validate_department_ids(cls, values):
        if values is not None and len(set(values)) != len(values):
            raise ValueError("department_idsに重複を指定できません。")
        return values


def serialize_snapshot(item):
    return {
        "dataset_id": item.id,
        "dataset_type": item.dataset_type,
        "subject": item.subject,
        "provider": item.provider,
        "data_as_of": item.data_as_of,
        "fetched_at": item.fetched_at,
        "quality": item.quality,
        "status": item.status,
        "unit": item.unit,
        "currency": item.currency,
        "timezone": item.timezone_name,
        "market": item.market,
        "timeframe": item.timeframe,
        "coverage": item.coverage or {},
        "payload": item.payload,
        "warnings": item.warnings or [],
        "schema_version": item.schema_version,
    }


def serialize_department_report(item):
    return {
        "report_id": item.id,
        "department_id": item.department_id,
        "title": item.title,
        "subject": item.subject,
        "period_start": item.period_start,
        "period_end": item.period_end,
        "generated_at": item.generated_at,
        "status": item.status,
        "input_dataset_ids": item.input_dataset_ids or [],
        "upstream_report_ids": item.upstream_report_ids or [],
        "body": item.body,
        "methodology": item.methodology,
        "limitations": item.limitations or [],
    }


@router.post("/datasets")
def create_dataset_snapshot(
    request: DatasetSnapshotWriteRequest,
    db: Session = Depends(get_db),
):
    """部門共通形式のデータセットを履歴スナップショットとして保存する。"""
    item = DatasetSnapshotRecord(**request.model_dump())
    db.add(item)
    try:
        db.commit()
        db.refresh(item)
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="データセットの保存に失敗しました。")
    return serialize_snapshot(item)


@router.post("/datasets/batch")
def create_dataset_snapshot_batch(
    request: DatasetSnapshotBatchWriteRequest,
    db: Session = Depends(get_db),
):
    """外部データを共通スナップショット形式でまとめて登録する。"""
    items = [
        DatasetSnapshotRecord(**item.model_dump())
        for item in request.datasets
    ]
    try:
        db.add_all(items)
        db.commit()
        for item in items:
            db.refresh(item)
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="データセット一括保存に失敗しました。")
    return {
        "saved_count": len(items),
        "datasets": [serialize_snapshot(item) for item in items],
        "notice": "入力データを加工・推定せず、受け取った内容をスナップショットとして保存しました。",
    }


@router.get("/datasets")
def list_dataset_snapshots(
    dataset_type: str | None = None,
    subject: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    query = db.query(DatasetSnapshotRecord)
    if dataset_type:
        query = query.filter(DatasetSnapshotRecord.dataset_type == dataset_type)
    if subject:
        query = query.filter(DatasetSnapshotRecord.subject == subject)
    items = query.order_by(DatasetSnapshotRecord.fetched_at.desc()).limit(limit).all()
    return {"count": len(items), "results": [serialize_snapshot(item) for item in items]}


@router.get("/datasets/status")
def get_dataset_freshness_status(
    dataset_type: str | None = None,
    subject: str | None = None,
    db: Session = Depends(get_db),
):
    """データセットごとの最新取得状況・鮮度・欠損を一覧化する。"""
    freshness_days = DATASET_FRESHNESS_DAYS
    query = db.query(DatasetSnapshotRecord)
    if dataset_type:
        query = query.filter(
            DatasetSnapshotRecord.dataset_type.in_(_dataset_type_variants(dataset_type))
        )
    if subject:
        query = query.filter(DatasetSnapshotRecord.subject == subject)

    items = query.order_by(
        DatasetSnapshotRecord.data_as_of.desc().nullslast(),
        DatasetSnapshotRecord.fetched_at.desc(),
    ).limit(2000).all()
    latest = {}
    for item in items:
        # flow / flows は同じ論理データ種別として扱い、最新スナップショットを一つにまとめる。
        key = (_canonical_dataset_type(item.dataset_type), item.subject or "")
        if key not in latest:
            latest[key] = item

    results = []
    for item in latest.values():
        freshness_info = dataset_freshness({
            "dataset_type": item.dataset_type,
            "data_as_of": item.data_as_of,
            "fetched_at": item.fetched_at,
            "status": item.status,
        })
        results.append({
            "dataset_id": item.id,
            "dataset_type": item.dataset_type,
            "subject": item.subject,
            "provider": item.provider,
            "data_as_of": item.data_as_of,
            "fetched_at": item.fetched_at,
            "age_days": freshness_info["age_days"],
            "freshness_threshold_days": freshness_info["threshold_days"],
            "freshness": freshness_info["state"],
            "freshness_reference_field": freshness_info["reference_field"],
            "observation_date_verified": freshness_info["observation_date_verified"],
            "quality": item.quality,
            "status": item.status,
            "record_count": (item.coverage or {}).get("records"),
            "warnings": item.warnings or [],
        })
    results.sort(key=lambda row: (row["dataset_type"], row["subject"] or ""))
    counts = {
        state: sum(row["freshness"] == state for row in results)
        for state in ("fresh", "stale", "unknown", "unavailable")
    }
    return {
        "count": len(results),
        "counts": counts,
        "freshness_rules_days": freshness_days,
        "results": results,
        "notice": "鮮度の判定日数は初期目安です。データ種別・提供元に応じて調整してください。",
    }


@router.get("/datasets/{dataset_id}")
def get_dataset_snapshot(dataset_id: str, db: Session = Depends(get_db)):
    item = db.get(DatasetSnapshotRecord, dataset_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Dataset snapshot not found")
    return serialize_snapshot(item)



@router.post("/departments/{department_id}/analyze")
def analyze_department_from_shared_data(
    department_id: str,
    request: DepartmentAnalysisRunRequest,
    db: Session = Depends(get_db),
):
    """共通スナップショットから単一部門だけを実行し、結果を部門レポートとして保存する。"""
    department = get_department(department_id)
    if department is None:
        raise HTTPException(status_code=404, detail="Department not found")

    supported = supported_analysis_departments()
    if department_id not in supported:
        raise HTTPException(
            status_code=501,
            detail={
                "message": "この部門の専用分析処理はまだ実装されていません。データ要件と保存機能は利用できます。",
                "supported_departments": supported,
                "department_id": department_id,
            },
        )

    required_types = get_department_dataset_requirements(department_id)
    required_groups = get_department_required_dataset_groups(department_id)
    optional_types = get_department_optional_dataset_types(department_id)
    allowed_dataset_types = {
        _canonical_dataset_type(dataset_type)
        for dataset_type in (
            required_types
            + optional_types
            + [item for group in required_groups for item in group]
        )
    }
    selected = []
    excluded_unusable_dataset_ids = []
    excluded_dataset_details = []
    usable_statuses = ("available", "partial")
    if request.dataset_ids is not None:
        requested_items = db.query(DatasetSnapshotRecord).filter(
            DatasetSnapshotRecord.id.in_(request.dataset_ids)
        ).all()
        found_ids = {item.id for item in requested_items}
        missing_ids = [item_id for item_id in request.dataset_ids if item_id not in found_ids]
        if missing_ids:
            raise HTTPException(status_code=400, detail={"missing_dataset_ids": missing_ids})
        for item in requested_items:
            reasons = []
            if item.status not in usable_statuses:
                excluded_unusable_dataset_ids.append(item.id)
                reasons.append("unusable_status")
            if item.subject not in (None, request.subject):
                reasons.append("subject_mismatch")
            if _canonical_dataset_type(item.dataset_type) not in allowed_dataset_types:
                reasons.append("not_declared_for_department")
            if reasons:
                excluded_dataset_details.append({
                    "dataset_id": item.id,
                    "dataset_type": item.dataset_type,
                    "subject": item.subject,
                    "status": item.status,
                    "reasons": reasons,
                })
        selected = [
            item for item in requested_items
            if (
                item.status in usable_statuses
                and item.subject in (None, request.subject)
                and _canonical_dataset_type(item.dataset_type) in allowed_dataset_types
            )
        ]
    else:
        # 通常実行では必須データに加え、分析部門が参照する任意データも自動選択する。
        # 必須グループは候補のうち取得済みの先頭1種類を選ぶ。明示dataset_ids指定時は利用者の選択を優先する。
        selected_by_id = {}
        for dataset_type in required_types:
            item = _select_department_snapshot(
                db, dataset_type, request.subject, department_id
            )
            if item is not None:
                selected_by_id[item.id] = item
        for group in required_groups:
            # グループは「いずれか1種類以上」が実行条件。
            # 実際の分析では複数データを併用できるため、取得済みの全種類を渡す。
            for dataset_type in group:
                item = _select_department_snapshot(
                    db, dataset_type, request.subject, department_id
                )
                if item is not None:
                    selected_by_id[item.id] = item
        seen_optional_types = set()
        for dataset_type in optional_types:
            canonical_type = _canonical_dataset_type(dataset_type)
            if canonical_type in seen_optional_types:
                continue
            seen_optional_types.add(canonical_type)
            item = _select_department_snapshot(
                db, dataset_type, request.subject, department_id
            )
            if item is not None:
                selected_by_id[item.id] = item
        selected = list(selected_by_id.values())

    result_bundle = run_department_analysis(department_id, request.subject, selected)
    if result_bundle is None:
        raise HTTPException(status_code=501, detail="専用分析処理が未実装です。")
    result, analysis_request = result_bundle

    normalized_snapshots = {
        snapshot.snapshot_id: snapshot
        for snapshot in analysis_request.datasets.values()
        if snapshot.snapshot_id
    }
    used_ids = set(normalized_snapshots)
    selected_by_id = {item.id: item for item in selected}
    used_items = [item for item in selected if item.id in used_ids]
    for item in selected:
        if item.id not in used_ids and item.id not in {
            detail["dataset_id"] for detail in excluded_dataset_details
        }:
            excluded_dataset_details.append({
                "dataset_id": item.id,
                "subject": item.subject,
                "status": item.status,
                "reasons": ["superseded_by_newer_snapshot_or_alias"],
            })

    loaded_types = sorted({item.dataset_type for item in used_items})
    loaded_canonical_types = {_canonical_dataset_type(item.dataset_type) for item in used_items}
    missing_types = sorted(
        item for item in required_types
        if _canonical_dataset_type(item) not in loaded_canonical_types
    )
    missing_groups = [
        group for group in required_groups
        if not any(_canonical_dataset_type(item) in loaded_canonical_types for item in group)
    ]
    input_freshness = {
        item.id: dataset_freshness({
            "dataset_type": item.dataset_type,
            "data_as_of": item.data_as_of,
            "fetched_at": item.fetched_at,
            "status": item.status,
        })
        for item in used_items
    }
    normalization_warnings = {
        snapshot.snapshot_id: list(snapshot.warnings)
        for snapshot in normalized_snapshots.values()
    }
    normalization_warnings = {
        item_id: [
            warning for warning in warnings
            if warning not in (selected_by_id[item_id].warnings or [])
        ]
        for item_id, warnings in normalization_warnings.items()
        if item_id in selected_by_id
    }
    degraded_inputs = [
        item for item in used_items
        if (
            item.status not in ("available",)
            or item.quality in ("low", "unavailable")
            or input_freshness[item.id]["state"] in ("stale", "unknown", "unavailable")
            or bool(normalization_warnings.get(item.id))
        )
    ]
    report_status = (
        "partial"
        if (
            missing_types or missing_groups or degraded_inputs
            or result.signal.value == "unavailable"
            or result.data_status != DataStatus.available
            or result.data_quality in (DataQuality.low, DataQuality.unavailable)
        )
        else "available"
    )
    report_limitations = list(result.limitations or [])
    if missing_types:
        report_limitations.append(
            "必須データが不足しています: " + ", ".join(missing_types)
        )
    if missing_groups:
        report_limitations.append(
            "次の必須データグループのいずれかが必要です: "
            + "; ".join(" / ".join(group) for group in missing_groups)
        )
    for item in used_items:
        if input_freshness[item.id]["state"] == "stale":
            report_limitations.append(
                f"入力データ {item.id} ({item.dataset_type}) は鮮度目安を超えています。"
            )
        elif input_freshness[item.id]["state"] in ("unknown", "unavailable"):
            report_limitations.append(
                f"入力データ {item.id} ({item.dataset_type}) の鮮度を確認できません。"
            )
        for warning in normalization_warnings.get(item.id, []):
            report_limitations.append(f"入力データ {item.id} の正規化警告: {warning}")
    report_limitations = list(dict.fromkeys(report_limitations))
    body = {
        "analysis": result.model_dump(mode="json"),
        "loaded_dataset_types": loaded_types,
        "missing_required_dataset_types": missing_types,
        "missing_required_dataset_groups": missing_groups,
        "used_dataset_ids": [item.id for item in used_items],
        "excluded_unusable_dataset_ids": excluded_unusable_dataset_ids,
        "excluded_dataset_details": excluded_dataset_details,
        "input_dataset_manifest": [
            {
                "dataset_id": item.id,
                "dataset_type": item.dataset_type,
                "subject": item.subject,
                "provider": item.provider,
                "data_as_of": item.data_as_of.isoformat() if item.data_as_of else None,
                "fetched_at": item.fetched_at.isoformat() if item.fetched_at else None,
                "unit": item.unit,
                "currency": item.currency,
                "timezone": item.timezone_name,
                "market": item.market,
                "timeframe": item.timeframe,
                "quality": item.quality,
                "status": item.status,
                "coverage": item.coverage or {},
                "schema_version": item.schema_version,
                "warnings": list(item.warnings or []),
                "freshness": input_freshness[item.id],
                "normalization_warnings": normalization_warnings.get(item.id, []),
            }
            for item in used_items
        ],
        "input_warnings": [
            warning
            for item in used_items
            for warning in (
                list(item.warnings or []) + normalization_warnings.get(item.id, [])
            )
        ],
        "notice": "単一部門の専門分析結果です。自動統合判断・投資推奨・注文指示ではありません。",
    }
    # 部門レポートの分析期間は、実際に使用した全データの期間が
    # 判明し、かつ同一範囲の場合だけ設定する。異なる期間を合成しない。
    used_periods = [
        _dataset_period({"payload": item.payload})
        for item in used_items
    ]
    known_periods = [item for item in used_periods if item is not None]
    report_period_start = report_period_end = None
    if used_items and len(known_periods) == len(used_items):
        period_ranges = {(item["start"], item["end"]) for item in known_periods}
        if len(period_ranges) == 1:
            period_start_text, period_end_text = next(iter(period_ranges))
            report_period_start = datetime.combine(
                date.fromisoformat(period_start_text), datetime.min.time(), tzinfo=timezone.utc
            )
            report_period_end = datetime.combine(
                date.fromisoformat(period_end_text), datetime.min.time(), tzinfo=timezone.utc
            )
        else:
            report_limitations.append(
                "入力データ間で分析対象期間が一致しないため、レポート全体の期間は設定していません。"
            )
    elif used_items:
        report_limitations.append(
            "入力データの一部で観測期間を特定できないため、レポート全体の期間は設定していません。"
        )

    report = DepartmentReportRecord(
        department_id=department_id,
        title=request.title or f"{department['name']} - {request.subject}",
        subject=request.subject,
        period_start=report_period_start,
        period_end=report_period_end,
        status=report_status,
        input_dataset_ids=[item.id for item in used_items],
        upstream_report_ids=[],
        body=body,
        methodology=result.methodology,
        limitations=report_limitations,
    )
    try:
        db.add(report)
        db.commit()
        db.refresh(report)
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="分析レポートの保存に失敗しました。")
    return {
        "report": serialize_department_report(report),
        "analysis": result.model_dump(mode="json"),
        "loaded_dataset_types": loaded_types,
        "missing_required_dataset_types": missing_types,
        "used_dataset_ids": [item.id for item in used_items],
        "excluded_unusable_dataset_ids": excluded_unusable_dataset_ids,
        "excluded_dataset_details": excluded_dataset_details,
        "status": report_status,
    }


@router.post("/departments/analyze-all")
def analyze_all_departments(
    request: DepartmentAnalysisBatchRequest,
    db: Session = Depends(get_db),
):
    """指定対象について各専門部門を独立実行し、個別レポートとして保存する。"""
    supported = supported_analysis_departments()
    selected_departments = request.department_ids or supported
    invalid = [item for item in selected_departments if item not in supported]
    if invalid:
        raise HTTPException(
            status_code=400,
            detail={
                "message": "独立分析に未対応の部門が含まれています。",
                "invalid_department_ids": invalid,
                "supported_departments": supported,
            },
        )

    results = []
    failures = []
    for department_id in selected_departments:
        try:
            result = analyze_department_from_shared_data(
                department_id,
                DepartmentAnalysisRunRequest(subject=request.subject),
                db,
            )
            results.append(result)
        except HTTPException as exc:
            db.rollback()
            failures.append({
                "department_id": department_id,
                "status_code": exc.status_code,
                "detail": exc.detail,
            })
        except Exception as exc:
            db.rollback()
            failures.append({
                "department_id": department_id,
                "status_code": 500,
                "detail": f"分析処理に失敗しました: {type(exc).__name__}",
            })

    return {
        "subject": request.subject,
        "requested_department_ids": selected_departments,
        "succeeded_count": len(results),
        "failed_count": len(failures),
        "results": results,
        "failures": failures,
        "notice": "各部門は独立して分析・保存されています。このAPIは部門間の投票・統合判断・投資推奨・発注を行いません。",
    }


@router.post("/reports")
def create_department_report(
    request: DepartmentReportWriteRequest,
    db: Session = Depends(get_db),
):
    """部門レポートを保存し、入力データ・上流レポートとの接続を保持する。"""
    if get_department(request.department_id) is None:
        raise HTTPException(status_code=404, detail="Department not found")
    if request.status not in ("available", "partial", "unavailable", "failed"):
        raise HTTPException(
            status_code=422,
            detail="statusはavailable / partial / unavailable / failedのいずれかにしてください。",
        )
    missing_datasets = [
        item_id for item_id in request.input_dataset_ids
        if db.get(DatasetSnapshotRecord, item_id) is None
    ]
    missing_reports = [
        item_id for item_id in request.upstream_report_ids
        if db.get(DepartmentReportRecord, item_id) is None
    ]
    if missing_datasets or missing_reports:
        raise HTTPException(
            status_code=400,
            detail={
                "message": "参照先が存在しません。",
                "missing_dataset_ids": missing_datasets,
                "missing_report_ids": missing_reports,
            },
        )
    item = DepartmentReportRecord(**request.model_dump())
    db.add(item)
    try:
        db.commit()
        db.refresh(item)
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="部門レポートの保存に失敗しました。")
    return serialize_department_report(item)


@router.get("/reports")
def list_department_reports(
    department_id: str | None = None,
    subject: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    query = db.query(DepartmentReportRecord)
    if department_id:
        query = query.filter(DepartmentReportRecord.department_id == department_id)
    if subject:
        query = query.filter(DepartmentReportRecord.subject == subject)
    items = query.order_by(DepartmentReportRecord.generated_at.desc()).limit(limit).all()
    return {"count": len(items), "results": [serialize_department_report(item) for item in items]}


@router.get("/reports/summary")
def summarize_department_reports(db: Session = Depends(get_db)):
    """14部門ごとのレポート蓄積・最新状態を一覧化する。"""
    departments = list_departments()
    summary = []
    for department in departments:
        department_id = department["department_id"]
        query = db.query(DepartmentReportRecord).filter(
            DepartmentReportRecord.department_id == department_id
        )
        report_count = query.count()
        latest = query.order_by(DepartmentReportRecord.generated_at.desc()).first()
        status_counts = {
            status: query.filter(DepartmentReportRecord.status == status).count()
            for status in ("available", "partial", "unavailable", "failed")
        }
        summary.append({
            "department_id": department_id,
            "name": department["name"],
            "implementation_status": department["implementation_status"],
            "analysis_endpoint_available": department_id in supported_analysis_departments(),
            "workflow_endpoint_available": department_id in {"research_pack", "overall"},
            "report_count": report_count,
            "status_counts": status_counts,
            "latest_report": serialize_department_report(latest) if latest else None,
        })
    return {
        "department_count": len(summary),
        "departments_with_reports": sum(item["report_count"] > 0 for item in summary),
        "total_reports": sum(item["report_count"] for item in summary),
        "departments": summary,
    }


@router.get("/reports/lineage")
def get_report_lineage(
    subject: str | None = None,
    department_id: str | None = None,
    limit: int = Query(default=500, ge=1, le=2000),
    db: Session = Depends(get_db),
):
    """保存済みレポートと入力データの参照関係を再帰的に返す。"""
    query = db.query(DepartmentReportRecord)
    if subject:
        query = query.filter(DepartmentReportRecord.subject == subject)
    if department_id:
        query = query.filter(DepartmentReportRecord.department_id == department_id)
    total_roots = query.count()
    roots = query.order_by(DepartmentReportRecord.generated_at.desc()).limit(limit).all()
    reports_by_id = {}
    pending = [item.id for item in roots]
    dataset_ids = set()
    while pending:
        report_id = pending.pop()
        if report_id in reports_by_id:
            continue
        item = db.get(DepartmentReportRecord, report_id)
        if item is None:
            continue
        reports_by_id[report_id] = item
        dataset_ids.update(item.input_dataset_ids or [])
        pending.extend(
            upstream_id for upstream_id in (item.upstream_report_ids or [])
            if upstream_id not in reports_by_id
        )
    datasets = {}
    for dataset_id in dataset_ids:
        item = db.get(DatasetSnapshotRecord, dataset_id)
        if item is not None:
            datasets[dataset_id] = item
    nodes = []
    edges = []
    for item in reports_by_id.values():
        nodes.append({
            "id": item.id, "node_type": "report",
            "department_id": item.department_id, "title": item.title,
            "subject": item.subject, "status": item.status,
            "generated_at": item.generated_at,
        })
        for dataset_id in (item.input_dataset_ids or []):
            edges.append({"source": item.id, "target": dataset_id, "relation": "uses_dataset"})
        for upstream_id in (item.upstream_report_ids or []):
            edges.append({"source": item.id, "target": upstream_id, "relation": "derived_from_report"})
    for item in datasets.values():
        nodes.append({
            "id": item.id, "node_type": "dataset",
            "dataset_type": item.dataset_type, "provider": item.provider,
            "subject": item.subject, "quality": item.quality,
            "status": item.status, "data_as_of": item.data_as_of,
        })
    known_ids = {node["id"] for node in nodes}
    missing_references = sorted({
        edge["target"] for edge in edges if edge["target"] not in known_ids
    })
    return {
        "node_count": len(nodes), "report_count": len(reports_by_id),
        "dataset_count": len(datasets), "edge_count": len(edges),
        "nodes": nodes, "edges": edges,
        "missing_references": missing_references,
        "truncated": total_roots > limit,
    }


@router.get("/reports/{report_id}")
def get_department_report(report_id: str, db: Session = Depends(get_db)):
    item = db.get(DepartmentReportRecord, report_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Department report not found")
    return serialize_department_report(item)


@router.post("/research-packages/build")
def build_research_package(
    request: ResearchPackageRequest,
    db: Session = Depends(get_db),
):
    """選択レポートと上流参照をたどり、AIへ渡せる研究資料にまとめる。"""
    dataset_ids = set(request.dataset_ids)
    report_ids = set(request.report_ids)
    missing_dataset_ids = set()
    missing_report_ids = set()
    reports_by_id = {}
    pending = list(request.report_ids)

    while pending:
        report_id = pending.pop()
        if report_id in reports_by_id:
            continue
        item = db.get(DepartmentReportRecord, report_id)
        if item is None:
            missing_report_ids.add(report_id)
            continue
        reports_by_id[report_id] = item
        if request.include_lineage:
            dataset_ids.update(item.input_dataset_ids or [])
            for upstream_id in item.upstream_report_ids or []:
                if upstream_id not in reports_by_id:
                    pending.append(upstream_id)

    datasets = []
    for dataset_id in sorted(dataset_ids):
        item = db.get(DatasetSnapshotRecord, dataset_id)
        if item is None:
            missing_dataset_ids.add(dataset_id)
        else:
            datasets.append(serialize_snapshot(item))

    reports = [
        serialize_department_report(item)
        for item in sorted(reports_by_id.values(), key=lambda value: value.generated_at)
    ]
    package = {
        "package_type": "investment_research_package",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "include_lineage": request.include_lineage,
        "dataset_count": len(datasets),
        "report_count": len(reports),
        "datasets": datasets,
        "reports": reports,
        "missing_dataset_ids": sorted(missing_dataset_ids),
        "missing_report_ids": sorted(missing_report_ids),
        "notice": "この資料は分析用データの整理物であり、自動的な投資判断・売買指示ではありません。",
        "interpretation_instructions": [
            "部門ごとの見解・シグナルの不一致を保持し、投票・平均化・多数決で結論を統合しない。",
            "観測データ、計算値、分析者の解釈・仮説を明確に区別し、根拠となるレポートID・データセットIDを示す。",
            "データの観測日時、取得日時、品質、状態、単位、通貨、タイムゾーン、警告、制約を確認し、古い・不明・欠損のデータを明示する。",
            "存在しないデータや欠損値を推測で補完せず、欠損値をゼロとして扱わない。",
            "明示的な為替レートと換算条件がない限り、異なる通貨の金額・リターンを換算・合算・直接比較しない。",
            "対象、対象期間、計測基準、単位が異なる数値を同一条件として比較しない。",
            "この資料だけから自動的な最終投資判断、売買推奨、発注指示を作成しない。",
        ],
    }
    package["review"] = review_research_package(package)
    return package


@router.post("/research-packages/analyze-and-save")
def analyze_and_save_research_package(
    request: ResearchPackAnalysisRequest,
    db: Session = Depends(get_db),
):
    """選択レポートを横断点検し、research_pack部門のレポートとして保存する。"""
    package_request = ResearchPackageRequest(
        report_ids=request.report_ids, dataset_ids=request.dataset_ids,
        include_lineage=request.include_lineage,
    )
    package = build_research_package(package_request, db)
    review = package["review"]
    subjects = sorted(review["subject_distribution"])
    report_subjects = [item.get("subject") for item in package["reports"]]
    # 対象が全レポートで明示され、かつ同一の場合だけ単一銘柄を付与する。
    # 未指定subjectを含む場合も、指定値で穴埋めして誤認させない。
    subject = (
        subjects[0]
        if len(subjects) == 1 and report_subjects and all(value == subjects[0] for value in report_subjects)
        else request.subject if not package["reports"] else None
    )
    report_status = "partial" if review["issues"] or review["unverified_items"] else "available"
    report_ids = [item["report_id"] for item in package["reports"]]
    dataset_ids = [item["dataset_id"] for item in package["datasets"]]
    report = DepartmentReportRecord(
        department_id="research_pack",
        title=request.title or (f"統合分析資料 - {subject}" if subject else "統合分析資料"),
        subject=subject, status=report_status,
        input_dataset_ids=dataset_ids, upstream_report_ids=report_ids,
        body={
            "package_type": package["package_type"], "created_at": package["created_at"],
            "review": review, "included_report_ids": report_ids,
            "included_dataset_ids": dataset_ids,
            "missing_report_ids": package["missing_report_ids"],
            "missing_dataset_ids": package["missing_dataset_ids"],
            "notice": review["notice"],
        },
        methodology="選択された部門レポートと明示された入力データ・上流レポートを収集し、対象の混在、部門重複、シグナルの方向性不一致、品質・状態・警告・制約を横断点検。",
        limitations=[
            "部門間の相違は自動解消せず、各部門の根拠・対象期間・前提を人間または外部AIが確認してください。",
            "異なるsubject、期間、通貨、単位のレポートは直接比較できない場合があります。",
            "この資料は情報整理であり、最終投資判断・売買推奨・発注を行いません。",
        ] + [item["text"] for item in review["limitations"]],
    )
    try:
        db.add(report)
        db.commit()
        db.refresh(report)
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="統合分析資料レポートの保存に失敗しました。")
    return {"report": serialize_department_report(report), "package": package,
            "status": report_status, "notice": review["notice"]}


@router.post("/research-packages/export-markdown")
def export_research_package_markdown(
    request: ResearchPackageRequest,
    db: Session = Depends(get_db),
):
    """研究資料パッケージをAIへ貼り付けやすいMarkdownに変換する。"""
    package = build_research_package(request, db)
    lines = [
        "# Investment Research Package",
        "",
        f"- Created at (UTC): {package['created_at']}",
        f"- Reports: {package['report_count']}",
        f"- Datasets: {package['dataset_count']}",
        f"- Lineage included: {package['include_lineage']}",
        "",
        "> " + package["notice"],
        "",
        "## Included reports",
        "",
    ]
    if not package["reports"]:
        lines.append("レポートは含まれていません。")
    for report in package["reports"]:
        lines.extend([
            f"### {report.get('title') or report['report_id']}",
            "",
            f"- Report ID: {report['report_id']}",
            f"- Department: {report['department_id']}",
            f"- Subject: {report.get('subject') or 'N/A'}",
            f"- Status: {report['status']}",
            f"- Period: {report.get('period_start') or 'N/A'} to {report.get('period_end') or 'N/A'}",
            f"- Generated at: {report.get('generated_at') or 'N/A'}",
            f"- Input dataset IDs: {', '.join(report.get('input_dataset_ids') or []) or 'None'}",
            f"- Upstream report IDs: {', '.join(report.get('upstream_report_ids') or []) or 'None'}",
            "",
            "#### Methodology",
            "",
            report.get("methodology") or "Not specified",
            "",
            "#### Limitations",
            "",
        ])
        limitations = report.get("limitations") or []
        lines.extend([f"- {value}" for value in limitations] or ["- Not specified"])
        lines.extend(["", "#### Report body", "", "~~~json",
                      json.dumps(report.get("body") or {}, ensure_ascii=False, indent=2, default=str),
                      "~~~", ""])
    lines.extend(["## Dataset snapshots", ""])
    if not package["datasets"]:
        lines.append("データセットは含まれていません。")
    for dataset in package["datasets"]:
        lines.extend([
            f"### {dataset['dataset_type']} — {dataset.get('subject') or 'Global'}",
            "",
            f"- Dataset ID: {dataset['dataset_id']}",
            f"- Provider: {dataset['provider']}",
            f"- Data as of: {dataset.get('data_as_of') or 'N/A'}",
            f"- Fetched at: {dataset.get('fetched_at') or 'N/A'}",
            f"- Quality / status: {dataset['quality']} / {dataset['status']}",
            f"- Unit / currency / timezone: {dataset.get('unit') or 'N/A'} / {dataset.get('currency') or 'N/A'} / {dataset.get('timezone') or 'N/A'}",
            f"- Market / timeframe: {dataset.get('market') or 'N/A'} / {dataset.get('timeframe') or 'N/A'}",
            f"- Coverage: {json.dumps(dataset.get('coverage') or {}, ensure_ascii=False, default=str)}",
            f"- Schema version: {dataset.get('schema_version') or 'N/A'}",
            f"- Warnings: {', '.join(dataset.get('warnings') or []) or 'None'}",
            "",
            "#### Payload",
            "",
            "~~~json",
            json.dumps(dataset.get("payload") or {}, ensure_ascii=False, indent=2, default=str),
            "~~~",
            "",
        ])
    review = package.get("review") or {}
    lines.extend(["## Cross-department review", "", "### Signal distribution (not a consensus score)", ""])
    for signal, count in sorted((review.get("signal_distribution") or {}).items()):
        lines.append(f"- {signal}: {count}")
    if not review.get("signal_distribution"):
        lines.append("- シグナル情報を抽出できるレポートはありません。")
    lines.extend(["", "### Method confidence and input data reliability", ""])
    for item in review.get("department_confidence") or []:
        method = item.get("method_confidence")
        reliability = item.get("input_data_reliability")
        lines.append(
            f"- {item.get('department_id')} / {item.get('subject') or 'N/A'} "
            f"(report {item.get('report_id')}): method confidence={method if method is not None else 'unknown'}; "
            f"input data reliability={reliability if reliability is not None else 'unknown'}"
        )
        by_dataset = item.get("input_data_reliability_by_dataset") or {}
        if by_dataset:
            lines.append("  - Per-dataset reliability: " + json.dumps(by_dataset, ensure_ascii=False, default=str))
    if not review.get("department_confidence"):
        lines.append("- 部門別の信頼性メタデータを持つレポートはありません。")
    lines.extend(["", "### Data period coverage", ""])
    for item in review.get("period_coverage") or []:
        lines.append(
            f"- {item['department_id']} / {item['dataset_type']}: "
            f"{item['start']} to {item['end']} "
            f"({item['record_count']} records; dataset {item['dataset_id']})"
        )
    if not review.get("period_coverage"):
        lines.append("- 入力レコードから期間を特定できるデータはありません。")
    lines.extend(["", "### Dataset freshness", ""])
    for item in review.get("dataset_freshness") or []:
        age = f"{item['age_days']} days" if item.get("age_days") is not None else "unknown age"
        threshold = (
            f"{item['threshold_days']} days"
            if item.get("threshold_days") is not None else "no configured threshold"
        )
        basis = (
            "observation date"
            if item.get("reference_field") == "data_as_of"
            else "import time only (observation date unverified)"
            if item.get("reference_field") == "fetched_at_only"
            else "timestamp unavailable"
        )
        lines.append(
            f"- {item.get('dataset_type')} / {item.get('subject') or 'Global'} "
            f"(dataset {item.get('dataset_id')}): {item['state']} "
            f"({basis}; {age}; threshold {threshold})"
        )
    if not review.get("dataset_freshness"):
        lines.append("- データセットは含まれていません。")
    lines.extend(["", "### Differences and consistency checks", ""])
    for issue in review.get("issues") or []:
        lines.append(f"- [{issue.get('type')}] {issue.get('message')}")
        if issue.get("details"):
            lines.append("  - Details: " + json.dumps(issue["details"], ensure_ascii=False, default=str))
    if not review.get("issues"):
        lines.append("- 明示的な相違点は検出されませんでした（矛盾がないことの保証ではありません）。")
    lines.extend(["", "### Unverified items", ""])
    for item in review.get("unverified_items") or []:
        lines.append(f"- {json.dumps(item, ensure_ascii=False, default=str)}")
    if not review.get("unverified_items"):
        lines.append("- 未確認項目は検出されませんでした。")
    lines.extend(["", "### Report limitations", ""])
    for item in review.get("limitations") or []:
        lines.append(f"- {item.get('report_id')}: {item.get('text')}")
    if not review.get("limitations"):
        lines.append("- 各レポートに記載された制約事項はありません。")
    lines.append("")
    lines.extend(["## Missing references", ""])
    lines.append("- Missing dataset IDs: " + (", ".join(package["missing_dataset_ids"]) or "None"))
    lines.append("- Missing report IDs: " + (", ".join(package["missing_report_ids"]) or "None"))
    lines.extend(["", "## Interpretation instructions", ""])
    lines.extend(
        f"- {instruction}"
        for instruction in package.get("interpretation_instructions") or []
    )
    lines.append("")
    return {
        "format": "markdown",
        "filename": "investment_research_package.md",
        "content": "\n".join(lines),
        "report_count": package["report_count"],
        "dataset_count": package["dataset_count"],
        "missing_dataset_ids": package["missing_dataset_ids"],
        "missing_report_ids": package["missing_report_ids"],
    }



class BacktestingRunRequest(BaseModel):
    """保存済み日足データを使う移動平均バックテスト。"""
    symbol: StrictStr = Field(..., min_length=1, max_length=32)
    start: date
    end: date
    short_window: StrictInt = Field(default=20, gt=0)
    long_window: StrictInt = Field(default=50, gt=1)
    initial_capital: float = Field(default=1_000_000, gt=0)
    commission_rate: float = Field(default=0.001, ge=0, lt=1)
    slippage_rate: float = Field(default=0.0005, ge=0, lt=1)
    risk_free_rate: float = Field(default=0.0, gt=-1)
    lot_size: StrictInt = Field(default=100, gt=0)
    periods_per_year: StrictInt = Field(default=252, gt=0)

    @field_validator("symbol")
    @classmethod
    def normalize_backtest_symbol(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("symbolは空欄にできません。")
        return value

    @field_validator("initial_capital", "commission_rate", "slippage_rate", "risk_free_rate", mode="before")
    @classmethod
    def validate_backtest_numeric(cls, value):
        import math
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("バックテスト数値は数値で指定してください。")
        if not math.isfinite(value):
            raise ValueError("バックテスト数値は有限値で指定してください。")
        return float(value)

    @model_validator(mode="after")
    def validate_backtest_request(self):
        if self.start > self.end:
            raise ValueError("startはend以前の日付を指定してください。")
        if self.short_window >= self.long_window:
            raise ValueError("short_windowはlong_windowより小さくしてください。")
        return self


@router.post("/backtesting/run")
def run_database_backtest(request: BacktestingRunRequest, db: Session = Depends(get_db)):
    """共通DBの日足OHLCVで翌営業日始値約定のMA戦略を検証する。"""
    from investment_system.backtesting.data_loader import BacktestDataLoader
    from investment_system.backtesting.strategy import generate_signals
    from investment_system.backtesting.simulator import run_backtest

    try:
        loaded = BacktestDataLoader(db).load(request.symbol, request.start, request.end)
        if loaded.status in ("unavailable", "failed"):
            raise HTTPException(status_code=409, detail="市場データが利用可能な状態ではありません。")
        if len(loaded.records) <= request.long_window:
            raise HTTPException(
                status_code=422,
                detail=f"価格履歴が不足しています。必要日数は{request.long_window + 1}日、取得日数は{len(loaded.records)}日です。",
            )
        signals = generate_signals(
            loaded.records, short_window=request.short_window, long_window=request.long_window
        )
        simulation = run_backtest(
            loaded.records, signals,
            initial_capital=request.initial_capital,
            commission_rate=request.commission_rate,
            slippage_rate=request.slippage_rate,
            lot_size=request.lot_size,
        )
        equity = [item["equity"] for item in simulation["curve"]]
        period_returns = [
            equity[index] / equity[index - 1] - 1
            for index in range(1, len(equity)) if equity[index - 1] > 0
        ]
        metrics = {
            "final_equity": simulation["final_equity"],
            "total_return": simulation["total_return"],
            "annualized_return": annualized_return(period_returns, request.periods_per_year),
            "annualized_volatility": annualized_volatility(period_returns, request.periods_per_year),
            "sharpe_ratio": sharpe_ratio(period_returns, risk_free_rate=request.risk_free_rate, periods_per_year=request.periods_per_year),
            "max_drawdown": max_drawdown(period_returns),
            "observations": len(period_returns),
            "completed_round_trips": simulation["completed_round_trips"],
            "open_position_shares": simulation["open_position_shares"],
            "cash": simulation["cash"],
        }
        first_open = float(loaded.records[0]["open"])
        last_close = float(loaded.records[-1]["close"])
        buy_hold_entry = first_open * (1 + request.slippage_rate)
        buy_hold_shares = int(
            request.initial_capital
            // (buy_hold_entry * (1 + request.commission_rate) * request.lot_size)
        ) * request.lot_size
        buy_hold_entry_fee = buy_hold_entry * buy_hold_shares * request.commission_rate
        buy_hold_cash = (
            request.initial_capital
            - buy_hold_entry * buy_hold_shares
            - buy_hold_entry_fee
        )
        buy_hold_final = buy_hold_cash + buy_hold_shares * last_close
        return {
            "symbol": request.symbol,
            "period": {"start": loaded.records[0]["date"], "end": loaded.records[-1]["date"]},
            "strategy": {
                "name": "moving_average_crossover_long_only",
                "short_window": request.short_window,
                "long_window": request.long_window,
                "execution": "signal_on_close_next_session_open",
                "commission_rate": request.commission_rate,
                "slippage_rate": request.slippage_rate,
                "risk_free_rate": request.risk_free_rate,
                "periods_per_year": request.periods_per_year,
                "lot_size": request.lot_size,
            },
            "data": {
                "records": len(loaded.records), "source": loaded.source,
                "quality": loaded.quality, "status": loaded.status,
                "latest_status": loaded.latest_status, "data_as_of": loaded.data_as_of,
                "warnings": loaded.warnings,
            },
            "metrics": metrics,
            "buy_and_hold": {
                "final_equity": buy_hold_final,
                "total_return": buy_hold_final / request.initial_capital - 1,
                "shares": buy_hold_shares,
                "cash": buy_hold_cash,
                "entry_price": buy_hold_entry,
                "entry_fee": buy_hold_entry_fee,
                "assumptions": "初日始値で全額買付（売買単位・買付手数料・スリッページを反映）、最終日終値で評価。最終日の売却手数料は含まない。",
            },
            "signals": signals,
            "trades": simulation["trades"],
            "equity_curve": simulation["curve"],
            "automatic_order_execution": False,
            "execution_authorized": False,
            "limitations": [
                "配当・税金・金利/資金調達費用・市場インパクトは反映していません。",
                "株式分割等の企業行動は独立に補正していません。取得元のOHLC価格をそのまま使用します。",
                "指定期間より前の価格データは移動平均のウォームアップに使用しません。開始直後は長期移動平均が形成されるまで売買シグナルが出ません。",
                "買い持ち比較は初日始値で買付し、最終日終値で評価します。最終日の売却コストは含みません。",
                "ロングオンリーの単一銘柄モデルであり、ポートフォリオ全体の資金配分や流動性制約は扱いません。",
            ],
            "notice": "過去データによる研究用検証結果であり、将来の収益を保証しません。実注文・自動発注は行いません。",
        }
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
