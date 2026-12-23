from typing import Any
from datetime import date, datetime, timezone
import math

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy.orm import Session

from investment_system.common.schemas import (
    AnalysisRequest, DatasetSnapshot, DataQuality, DataStatus,
)
from investment_system.engines.integrator import IntegratedDecisionEngine
from investment_system.engines.risk import RiskManagementEngine
from investment_system.backtesting.data_loader import BacktestDataLoader
from investment_system.backtesting.strategy import generate_signals
from investment_system.backtesting.simulator import run_backtest
from investment_system.backtesting.metrics import (
    total_return, annualized_return, annualized_volatility, sharpe_ratio, max_drawdown,
)
from investment_system.portfolio.allocator import capped_equal_weight
from investment_system.portfolio.planner import build_execution_plan
from investment_system.portfolio.risk import calculate_portfolio_risk
from investment_system.data.database import get_db
from investment_system.data.freshness import evaluate_freshness
from investment_system.data.models import (
    AnalysisRecord, MarketDataRecord, FundamentalDataRecord, MacroDataRecord, FlowDataRecord,
)
from investment_system.data.services.data_service import DataService
from investment_system.data.services.market_data_service import MarketDataService
from investment_system.data.providers.registry import list_providers
from investment_system.data.providers.jpx_investor_type import fetch_latest_weekly, JPXDataError
from investment_system.data.providers.boj_macro import fetch_latest_macro, BOJDataError
from investment_system.data.providers.jquants_fundamental import fetch_latest_financials, JQuantsDataError


router = APIRouter()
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
    symbols: list[str] = Field(min_length=1)
    max_weight: float = Field(default=0.10, gt=0, le=1)



class PortfolioExecutionPlanRequest(BaseModel):
    symbols: list[str] = Field(..., min_length=1, max_length=50)
    portfolio_value: float = Field(..., gt=0)
    max_weight: float = Field(default=0.10, gt=0, le=1)
    lot_size: int = Field(default=100, gt=0)
    holdings: dict[str, int] = Field(default_factory=dict)

    @field_validator("symbols")
    @classmethod
    def normalize_plan_symbols(cls, values):
        normalized = [value.strip().upper() for value in values if isinstance(value, str)]
        if len(normalized) != len(values) or any(not value for value in normalized):
            raise ValueError("symbolsに空欄または文字列以外の値は指定できません。")
        if len(set(normalized)) != len(normalized):
            raise ValueError("symbolsに重複した銘柄コードは指定できません。")
        return normalized

    @field_validator("holdings")
    @classmethod
    def normalize_plan_holdings(cls, values):
        normalized = {}
        for symbol, shares in values.items():
            key = symbol.strip().upper() if isinstance(symbol, str) else ""
            if not key or key in normalized:
                raise ValueError("holdingsの銘柄コードが不正または重複しています。")
            if isinstance(shares, bool) or not isinstance(shares, int) or shares < 0:
                raise ValueError("保有株数は0以上の整数で指定してください。")
            normalized[key] = shares
        return normalized

    @model_validator(mode="after")
    def validate_holdings_symbols(self):
        unknown = set(self.holdings) - set(self.symbols)
        if unknown:
            raise ValueError(f"holdingsにsymbols未指定の銘柄があります: {sorted(unknown)}")
        return self


class PortfolioRiskRequest(BaseModel):
    symbols: list[str] = Field(..., min_length=1, max_length=50)
    portfolio_value: float = Field(..., gt=0)
    holdings: dict[str, int]
    periods_per_year: int = Field(default=252, gt=0)

    @field_validator("symbols")
    @classmethod
    def normalize_risk_symbols(cls, values):
        normalized = [value.strip().upper() for value in values if isinstance(value, str)]
        if len(normalized) != len(values) or any(not value for value in normalized):
            raise ValueError("symbolsに空欄または文字列以外の値は指定できません。")
        if len(set(normalized)) != len(normalized):
            raise ValueError("symbolsに重複した銘柄コードは指定できません。")
        return normalized

    @field_validator("holdings")
    @classmethod
    def validate_risk_holdings(cls, values):
        normalized = {}
        for symbol, shares in values.items():
            key = symbol.strip().upper() if isinstance(symbol, str) else ""
            if not key or key in normalized:
                raise ValueError("holdingsの銘柄コードが不正または重複しています。")
            if isinstance(shares, bool) or not isinstance(shares, int) or shares < 0:
                raise ValueError("保有株数は0以上の整数で指定してください。")
            normalized[key] = shares
        return normalized

    @model_validator(mode="after")
    def validate_risk_request(self):
        if set(self.holdings) - set(self.symbols):
            raise ValueError("holdingsにはsymbolsに含まれる銘柄のみ指定できます。")
        if not math.isfinite(self.portfolio_value):
            raise ValueError("portfolio_valueは有限値で指定してください。")
        if not any(self.holdings.get(symbol, 0) > 0 for symbol in self.symbols):
            raise ValueError("リスク計算には1銘柄以上の保有株数が必要です。")
        return self


class RiskAssessmentRequest(BaseModel):
    symbol: str
    proposed_weight: float
    # 個別銘柄の年率ボラティリティ
    annualized_volatility: float | None = None
    # ポートフォリオ全体の年率ボラティリティ
    portfolio_annualized_volatility: float | None = None
    portfolio_weight: float | None = None
    liquidity_value: float | None = None


class BacktestRunRequest(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=32)
    start: date
    end: date
    short_window: int = Field(default=20, gt=0)
    long_window: int = Field(default=50, gt=1)
    initial_capital: float = Field(default=1_000_000, gt=0)
    commission_rate: float = Field(default=0.001, ge=0, lt=1)
    slippage_rate: float = Field(default=0.0005, ge=0, lt=1)
    lot_size: int = Field(default=100, gt=0)

    @model_validator(mode="after")
    def validate_request(self):
        if self.start > self.end:
            raise ValueError("startはend以前の日付を指定してください。")
        if self.short_window >= self.long_window:
            raise ValueError("short_windowはlong_windowより小さくしてください。")
        return self


class BacktestMetricsRequest(BaseModel):
    returns: list[float]
    risk_free_rate: float = 0.0
    periods_per_year: int = Field(default=252, gt=0)


def request_to_dict(request):
    if hasattr(request, "model_dump"):
        return request.model_dump()
    return request.dict()


def serialize_dataset(item):
    return {
        "id": item.id, "symbol": item.symbol, "market": item.market,
        "timeframe": item.timeframe, "data_as_of": item.data_as_of,
        "fetched_at": item.fetched_at, "source": item.source,
        "quality": item.quality, "status": item.status,
        "payload": item.payload, "warnings": item.warnings,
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


@router.get("/data/providers")
def get_data_providers():
    return {"providers": list_providers()}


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


@router.post("/data/fetch/fundamental/jquants")
def fetch_jquants_fundamental_data(
    symbol: str = Query(default="7203.T", min_length=1, max_length=32),
    code: str | None = Query(default=None, min_length=4, max_length=5),
    db: Session = Depends(get_db),
):
    """J-Quants API V2の財務サマリーを取得し、共通fundamentalデータセットへ保存する。"""
    try:
        result = fetch_latest_financials(symbol=symbol, code=code)
        disclosed = result.get("data_as_of")
        data_as_of = (
            datetime.strptime(disclosed, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            if disclosed else None
        )
        service = DataService(db)
        item = service.save_dataset(
            "fundamental",
            {
                "symbol": symbol,
                "market": "JP",
                "timeframe": "quarterly",
                "data_as_of": data_as_of,
                "source": result["source"],
                "quality": result["quality"],
                "status": result["status"],
                "payload": {
                    "scope": "single_equity_fundamental_summary",
                    "records": [result["latest"]],
                    "raw_record_count": len(result["records"]),
                    "code": result["code"],
                    "comparison_basis": result["latest"]["comparison_basis"],
                },
                "warnings": result["warnings"],
            },
        )
        return {
            "dataset": serialize_dataset(item),
            "symbol": symbol,
            "code": result["code"],
            "raw_record_count": len(result["records"]),
            "latest_disclosure_date": disclosed,
            "automatic_order_execution": False,
        }
    except JQuantsDataError as exc:
        db.rollback()
        message = str(exc)
        status_code = 503 if "未設定" in message else 422
        raise HTTPException(status_code=status_code, detail=message)
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=502,
            detail=f"J-Quants財務データの取得・保存に失敗しました: {type(exc).__name__}",
        )


@router.post("/data/fetch/macro/boj")
def fetch_boj_macro_data(db: Session = Depends(get_db)):
    """日本銀行公式APIから主要マクロ指標を取得し、共通DBへ保存する。"""
    try:
        result = fetch_latest_macro()
        service = DataService(db)
        item = service.save_dataset(
            "macro",
            {
                "symbol": None,
                "market": "JP",
                "timeframe": "mixed",
                "data_as_of": result["data_as_of"],
                "source": result["source"],
                "quality": "medium",
                "status": "available",
                "payload": {
                    "scope": "japan_macro_indicators",
                    "records": result["records"],
                    "observation_dates": result["observation_dates"],
                },
                "warnings": result["warnings"],
            },
        )
        return {
            "dataset": serialize_dataset(item),
            "records": len(result["records"]),
            "series_count": result["series_count"],
            "observation_dates": result["observation_dates"],
            "automatic_order_execution": False,
        }
    except (BOJDataError, ValueError) as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=502,
            detail=f"日本銀行マクロデータの取得に失敗しました: {type(exc).__name__}",
        )


@router.post("/data/fetch/flows/jpx")
def fetch_jpx_investor_type_data(db: Session = Depends(get_db)):
    """JPX公式の週次投資部門別売買状況を取得し、市場全体フローとして保存する。"""
    try:
        result = fetch_latest_weekly()
        data_as_of = datetime.combine(
            result["period_end"], datetime.min.time(), tzinfo=timezone.utc
        )
        service = DataService(db)
        item = service.save_dataset(
            "flows",
            {
                "symbol": None,
                "market": "JP",
                "timeframe": "1w",
                "data_as_of": data_as_of,
                "source": result["source"],
                "quality": "medium",
                "status": "available",
                "payload": {
                    "scope": "japan_equity_market_wide",
                    "period_start": result["period_start"].isoformat(),
                    "period_end": result["period_end"].isoformat(),
                    "unit_convention": "JPY for net value; shares for net volume",
                    "records": result["records"],
                    "source_url": result["url"],
                },
                "warnings": result["warnings"],
            },
        )
        return {
            "dataset": serialize_dataset(item),
            "records": len(result["records"]),
            "period": {
                "start": result["period_start"],
                "end": result["period_end"],
            },
            "scope": "japan_equity_market_wide",
            "automatic_order_execution": False,
        }
    except (JPXDataError, ValueError) as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=502,
            detail=f"JPX公式データの取得に失敗しました: {type(exc).__name__}",
        )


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
    }
    snapshots = {}
    for dataset in request.datasets:
        model = model_by_dataset.get(dataset)
        if model is None:
            raise HTTPException(status_code=400, detail=f"Unsupported dataset: {dataset}")
        records = service.search_dataset(
            dataset=dataset, symbol=request.symbol, limit=1
        )
        # JPX投資部門別データは市場全体の統計でsymbol=NULL。
        # 個別銘柄データがない場合に限り、公式JPXの市場全体snapshotを補完する。
        if not records and dataset in ("flow", "flows"):
            market_flow_records = service.search_dataset(
                dataset=dataset, symbol=None, market="JP", limit=100
            )
            records = [
                record for record in market_flow_records
                if record.symbol is None
                and record.source == "jpx_official_investor_type_weekly"
            ][:1]
        # 日本銀行マクロ統計は市場全体・国内経済の観測値としてsymbol=NULLで保存する。
        # 個別銘柄データがない場合に限り、同一市場のBOJ公式マクロsnapshotを補完する。
        if not records and dataset == "macro":
            market_macro_records = service.search_dataset(
                dataset="macro", symbol=None, market=request.market, limit=100
            )
            records = [
                record for record in market_macro_records
                if record.symbol is None
                and record.source == "boj_time_series_api"
            ][:1]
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
        freshness = evaluate_freshness(canonical_name, item.data_as_of, item.status)
        try:
            status = DataStatus(freshness["status"])
        except (ValueError, TypeError):
            status = DataStatus.unavailable
        dataset_warnings = list(item.warnings or [])
        if freshness["warning"]:
            dataset_warnings.append(freshness["warning"])
        snapshots[canonical_name] = DatasetSnapshot(
            dataset=canonical_name, symbol=item.symbol, market=item.market,
            timeframe=item.timeframe, records=rows, source=item.source,
            fetched_at=item.fetched_at, data_as_of=item.data_as_of,
            quality=quality, status=status, warnings=dataset_warnings,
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


@router.post("/portfolio/risk")
def calculate_saved_portfolio_risk(
    request: PortfolioRiskRequest,
    db: Session = Depends(get_db),
):
    """共通DBの価格履歴と保有株数から、現在ポートフォリオの実現ボラティリティを算出する。"""
    loader = BacktestDataLoader(db)
    price_records = {}
    price_metadata = {}
    weights = {}
    data_quality = {}
    invested_value = 0.0
    try:
        for symbol in request.symbols:
            shares = request.holdings.get(symbol, 0)
            if shares <= 0:
                continue
            price_data = loader.load(symbol, date.min, date.max)
            freshness = evaluate_freshness("market", price_data.data_as_of, price_data.latest_status)
            if freshness["status"] in ("stale", "unavailable"):
                raise HTTPException(
                    status_code=409,
                    detail=f"市場データの状態が{freshness['status']}のためリスク計算できません: {symbol}",
                )
            rows = price_data.records
            latest = rows[-1]
            if price_data.data_as_of and date.fromisoformat(latest["date"]) > price_data.data_as_of:
                raise HTTPException(
                    status_code=409,
                    detail=f"価格行の日付がsnapshot基準日より新しいため計算できません: {symbol}",
                )
            price_records[symbol] = rows
            risk_warnings = list(price_data.warnings)
            if freshness["warning"]:
                risk_warnings.append(freshness["warning"])
            price_metadata[symbol] = {
                "shares": shares, "source": price_data.source, "quality": price_data.quality,
                "status": freshness["status"], "historical_status": price_data.status,
                "latest_snapshot_status": price_data.latest_status, "data_as_of": price_data.data_as_of,
                "freshness_age_days": freshness["age_days"],
                "warnings": risk_warnings,
            }

        # 各銘柄の最新日が違う場合、保有評価額とリターン系列の基準日が
        # ずれる。全銘柄で共通する最終価格日を評価日として統一する。
        common_price_dates = set.intersection(*(
            {str(row["date"])[:10] for row in rows}
            for rows in price_records.values()
        )) if price_records else set()
        if not common_price_dates:
            raise ValueError("保有銘柄間で共通する価格評価日がありません。")
        valuation_date = max(common_price_dates)
        for symbol, rows in price_records.items():
            valuation_row = next(row for row in rows if str(row["date"])[:10] == valuation_date)
            price = float(valuation_row["close"])
            shares = price_metadata[symbol]["shares"]
            market_value = price * shares
            invested_value += market_value
            data_quality[symbol] = {
                **price_metadata[symbol], "price": price, "price_date": valuation_date,
                "market_value": market_value,
            }

        if invested_value > request.portfolio_value + 1e-6:
            raise ValueError("保有銘柄の時価合計がportfolio_valueを超えています")
        weights = {
            symbol: item["market_value"] / request.portfolio_value
            for symbol, item in data_quality.items()
        }
        result = calculate_portfolio_risk(
            price_records, weights, periods_per_year=request.periods_per_year,
        )
        result["valuation_date"] = valuation_date
        result["portfolio_value"] = request.portfolio_value
        result["current_invested_value"] = invested_value
        result["data_quality"] = data_quality
        # 実現リスク計算をリスク管理エンジンへ接続し、銘柄集中と
        # 個別・ポートフォリオ全体のボラティリティ上限を別々に検査する。
        risk_reviews = {}
        for symbol, weight in weights.items():
            assessment = risk_engine.assess(
                symbol=symbol,
                proposed_weight=weight,
                annualized_volatility=result["asset_annualized_volatility"][symbol],
                portfolio_annualized_volatility=result["portfolio_annualized_volatility"],
            )
            risk_reviews[symbol] = {
                "approved_for_review": assessment.approved_for_review,
                "flags": assessment.flags,
                "metrics": assessment.metrics,
                "execution_authorized": False,
            }
        result["risk_reviews"] = risk_reviews
        result["risk_review_passed"] = all(
            item["approved_for_review"] for item in risk_reviews.values()
        )
        result["automatic_order_execution"] = False
        result["execution_authorized"] = False
        result["notice"] = "過去の共通取引日リターンから算出した実現リスクであり、将来のリスクを保証しません。リスクレビューは発注承認を意味しません。"
        return result
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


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



@router.post("/portfolio/execution-plan")
def create_portfolio_execution_plan(
    request: PortfolioExecutionPlanRequest,
    db: Session = Depends(get_db),
):
    """DB上の最新統合分析と市場価格から、レビュー専用の売買計画を作成する。"""
    service = DataService(db)
    decisions = {}
    prices = {}
    data_quality = {}
    for symbol in request.symbols:
        analysis = (
            db.query(AnalysisRecord)
            .filter(AnalysisRecord.symbol == symbol, AnalysisRecord.department == "integrated")
            .order_by(AnalysisRecord.created_at.desc(), AnalysisRecord.id.desc())
            .first()
        )
        if analysis is None:
            raise HTTPException(status_code=404, detail=f"統合分析履歴がありません: {symbol}")
        payload = analysis.payload if isinstance(analysis.payload, dict) else {}
        decisions[symbol] = {
            "signal": payload.get("signal", analysis.signal),
            "score": payload.get("score", analysis.score),
            "confidence": payload.get("confidence", analysis.confidence),
        }

        snapshots = service.search_dataset("market", symbol=symbol, limit=1)
        if not snapshots:
            raise HTTPException(status_code=404, detail=f"市場データがありません: {symbol}")
        snapshot = snapshots[0]

        # 新しい価格と古い統合判断を混在させない。過去データ形式の
        # 分析履歴で基準日が記録されていない場合は警告付きで互換対応する。
        department_results = payload.get("department_results", [])
        market_result = next(
            (item for item in department_results
             if isinstance(item, dict) and item.get("department") == "market"),
            None,
        ) if isinstance(department_results, list) else None
        analysis_market_as_of = market_result.get("data_as_of") if market_result else None
        alignment_warning = None
        if analysis_market_as_of and snapshot.data_as_of:
            try:
                analysis_date = datetime.fromisoformat(str(analysis_market_as_of).replace("Z", "+00:00"))
                snapshot_date = snapshot.data_as_of
                if analysis_date.tzinfo is None:
                    analysis_date = analysis_date.replace(tzinfo=timezone.utc)
                if snapshot_date.tzinfo is None:
                    snapshot_date = snapshot_date.replace(tzinfo=timezone.utc)
                if analysis_date != snapshot_date:
                    raise HTTPException(
                        status_code=409,
                        detail=f"分析判断と最新市場データの基準日が一致しません: {symbol}。先に統合分析を再実行してください。",
                    )
            except ValueError:
                raise HTTPException(
                    status_code=409,
                    detail=f"分析判断の市場データ基準日を確認できません: {symbol}。先に統合分析を再実行してください。",
                )
        else:
            alignment_warning = "分析履歴に市場データ基準日がないため、価格と判断の同時点性を検証できません。"

        freshness = evaluate_freshness("market", snapshot.data_as_of, snapshot.status)
        if freshness["status"] in ("stale", "unavailable"):
            raise HTTPException(
                status_code=409,
                detail=f"市場データの状態が{freshness['status']}のため、ポートフォリオ計画を作成できません: {symbol}",
            )
        rows = snapshot.payload.get("records", []) if isinstance(snapshot.payload, dict) else []
        valid_rows = []
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("date"), str):
                continue
            close = row.get("close")
            if isinstance(close, bool) or not isinstance(close, (int, float)):
                continue
            if not math.isfinite(float(close)) or close <= 0:
                continue
            valid_rows.append(row)
        if not valid_rows:
            raise HTTPException(status_code=404, detail=f"有効な終値データがありません: {symbol}")
        latest = max(valid_rows, key=lambda row: str(row.get("date", "")))
        if snapshot.data_as_of:
            try:
                latest_price_date = date.fromisoformat(str(latest["date"])[:10])
                if latest_price_date > snapshot.data_as_of.date():
                    raise HTTPException(
                        status_code=409,
                        detail=f"価格行の日付がsnapshot基準日より新しいため、計画を作成できません: {symbol}",
                    )
            except ValueError:
                raise HTTPException(
                    status_code=409,
                    detail=f"最新価格行の日付を確認できません: {symbol}",
                )
        prices[symbol] = float(latest["close"])
        warnings = list(snapshot.warnings or [])
        if freshness["warning"]:
            warnings.append(freshness["warning"])
        if alignment_warning:
            warnings.append(alignment_warning)
        data_quality[symbol] = {
            "source": snapshot.source, "quality": snapshot.quality,
            "status": freshness["status"], "freshness_age_days": freshness["age_days"],
            "data_as_of": snapshot.data_as_of,
            "price_date": latest.get("date"),
            "analysis_market_data_as_of": analysis_market_as_of,
            "warnings": warnings,
        }

    try:
        plan = build_execution_plan(
            decisions=decisions, prices=prices, holdings=request.holdings,
            portfolio_value=request.portfolio_value, max_weight=request.max_weight,
            lot_size=request.lot_size,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    plan["data_quality"] = data_quality
    plan["analysis_source"] = "latest_integrated_analysis_record"
    return plan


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



@router.post("/backtesting/run")
def run_backtest_from_database(request: BacktestRunRequest, db: Session = Depends(get_db)):
    """共通DBの最新市場snapshotからバックテストを実行する。"""
    try:
        price_data = BacktestDataLoader(db).load(request.symbol, request.start, request.end)
        signals = generate_signals(price_data.records, request.short_window, request.long_window)
        simulation = run_backtest(
            price_data.records, signals, request.initial_capital,
            request.commission_rate, request.slippage_rate, request.lot_size,
        )
        equity = [point["equity"] for point in simulation["curve"]]
        returns = ([equity[0] / request.initial_capital - 1]
                   + [equity[i] / equity[i - 1] - 1 for i in range(1, len(equity))]) if equity else []
        return {
            "symbol": price_data.symbol,
            "period": {"start": price_data.records[0]["date"], "end": price_data.records[-1]["date"]},
            "data": {"source": price_data.source, "quality": price_data.quality,
                     "status": price_data.status, "data_as_of": price_data.data_as_of,
                     "warnings": price_data.warnings, "records": len(price_data.records)},
            "parameters": {"short_window": request.short_window, "long_window": request.long_window,
                           "initial_capital": request.initial_capital, "commission_rate": request.commission_rate,
                           "slippage_rate": request.slippage_rate, "lot_size": request.lot_size},
            "metrics": {
                "total_return": simulation["total_return"],
                "annualized_return": annualized_return(returns),
                "annualized_volatility": annualized_volatility(returns),
                "sharpe_ratio": sharpe_ratio(returns),
                "max_drawdown": max_drawdown(returns),
                "final_equity": simulation["final_equity"],
                "completed_round_trips": simulation["completed_round_trips"],
                "open_position_shares": simulation["open_position_shares"],
            },
            "signals": signals, "trades": simulation["trades"],
            "equity_curve": simulation["curve"],
            "automatic_order_execution": False,
            "notice": "過去データによる検証結果であり、将来の成績を保証しません。",
        }
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/dashboard/overview")
def dashboard_overview(db: Session = Depends(get_db)):
    """共通データ・部門分析・統合判断の接続状況を返すダッシュボードAPI。"""
    datasets = {
        "market": MarketDataRecord, "fundamental": FundamentalDataRecord,
        "macro": MacroDataRecord, "flows": FlowDataRecord,
    }
    snapshot_counts = {name: db.query(model).count() for name, model in datasets.items()}
    # 複数snapshotに同じ日付の観測値が重複保存されるため、
    # snapshot件数とは別に、銘柄・時間軸・観測日で重複を除いた件数を集計する。
    observation_counts = {}
    observation_date_fields = (
        "date", "datetime", "timestamp", "period", "fiscal_period",
        "report_date", "announced_at", "quarter", "year",
    )
    for name, model in datasets.items():
        observation_keys = set()
        for record in db.query(model).all():
            payload = record.payload if isinstance(record.payload, dict) else {}
            records = payload.get("records")
            base_key = (record.symbol or "", record.timeframe or "")
            if isinstance(records, list):
                for index, observation in enumerate(records):
                    if isinstance(observation, dict):
                        observation_date = next(
                            (observation.get(field) for field in observation_date_fields
                             if observation.get(field) is not None),
                            None,
                        )
                    else:
                        observation_date = None
                    if observation_date is None:
                        # 日付のない形式はsnapshot内の位置も含め、誤った統合を避ける。
                        observation_keys.add(
                            (*base_key, str(record.data_as_of), str(record.fetched_at), index)
                        )
                    else:
                        observation_keys.add((*base_key, str(observation_date)))
            elif payload:
                observation_keys.add(
                    (*base_key, str(record.data_as_of), str(record.fetched_at))
                )
        observation_counts[name] = len(observation_keys)
    latest_data = {}
    for name, model in datasets.items():
        record = (
            db.query(model)
            .order_by(model.data_as_of.desc(), model.id.desc())
            .first()
        )
        if record is None:
            latest_data[name] = None
        else:
            freshness = evaluate_freshness(name, record.data_as_of, record.status)
            warnings = list(record.warnings or [])
            if freshness["warning"]:
                warnings.append(freshness["warning"])
            latest_data[name] = {
                "symbol": record.symbol, "source": record.source,
                "quality": record.quality, "status": freshness["status"],
                "freshness_age_days": freshness["age_days"],
                "freshness_max_age_days": freshness["max_age_days"],
                "data_as_of": record.data_as_of, "warnings": warnings,
            }

    recent = (
        db.query(AnalysisRecord)
        .filter(AnalysisRecord.department == "integrated")
        .order_by(AnalysisRecord.created_at.desc(), AnalysisRecord.id.desc())
        .limit(20)
        .all()
    )
    recent_decisions = [{
        "symbol": row.symbol, "signal": row.signal, "score": row.score,
        "confidence": row.confidence, "created_at": row.created_at,
    } for row in recent]

    return {
        "service": "investment-analysis-system",
        "modules": get_modules()["modules"],
        # 互換用dataset_record_countsは実際の観測レコード数を返す。
        "dataset_record_counts": observation_counts,
        "dataset_snapshot_counts": snapshot_counts,
        "dataset_observation_counts": observation_counts,
        "latest_data": latest_data,
        "analysis_record_count": db.query(AnalysisRecord).count(),
        "recent_integrated_decisions": recent_decisions,
        "connections": {
            "shared_database_to_analysis": True,
            "integrated_decision_to_portfolio_plan": True,
            "portfolio_plan_to_order_execution": False,
        },
        "database_status": "connected",
        "automatic_order_execution": False,
    }
