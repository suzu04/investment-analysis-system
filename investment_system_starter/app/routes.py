from typing import Any
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from investment_system.common.schemas import AnalysisRequest
from investment_system.engines.integrator import IntegratedDecisionEngine
from investment_system.data.database import get_db
from investment_system.data.services.data_service import DataService


router = APIRouter()
engine = IntegratedDecisionEngine()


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


class SourceWriteRequest(BaseModel):
    source_name: str
    provider: str | None = None
    description: str | None = None
    source_type: str = "api"
    is_active: bool = True


def request_to_dict(request):
    if hasattr(request, "model_dump"):
        return request.model_dump()
    return request.dict()


def serialize_dataset(item):
    return {
        "id": item.id,
        "symbol": item.symbol,
        "market": item.market,
        "timeframe": item.timeframe,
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
        "id": item.id,
        "source_name": item.source_name,
        "provider": item.provider,
        "description": item.description,
        "source_type": item.source_type,
        "is_active": item.is_active,
    }


@router.get("/system/modules")
def get_modules():
    return {
        "modules": [
            "market",
            "macro",
            "flows",
            "technical",
            "fundamental",
            "quant",
            "integrated_decision",
            "risk",
            "portfolio",
            "backtesting",
        ],
        "status": "starter_scaffold",
    }


# Specific source routes are registered before dataset routes.

@router.post("/data/sources")
def register_data_source(
    request: SourceWriteRequest,
    db: Session = Depends(get_db),
):
    service = DataService(db)

    try:
        result = service.register_source(
            request_to_dict(request)
        )
        return serialize_source(result)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/data/sources")
def get_data_sources(
    active_only: bool = False,
    db: Session = Depends(get_db),
):
    service = DataService(db)

    try:
        results = service.list_sources(active_only=active_only)
        return {
            "count": len(results),
            "results": [serialize_source(item) for item in results],
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/data/{dataset}")
def save_data(
    dataset: str,
    request: DatasetWriteRequest,
    db: Session = Depends(get_db),
):
    service = DataService(db)

    try:
        result = service.save_dataset(
            dataset=dataset,
            record=request_to_dict(request),
        )
        return serialize_dataset(result)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/data/{dataset}")
def search_data(
    dataset: str,
    symbol: str | None = None,
    market: str | None = None,
    source: str | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    limit: int = Query(default=100, ge=1, le=1000),
    db: Session = Depends(get_db),
):
    service = DataService(db)

    try:
        results = service.search_dataset(
            dataset=dataset,
            symbol=symbol,
            market=market,
            source=source,
            start=start,
            end=end,
            limit=limit,
        )
        return {
            "count": len(results),
            "results": [serialize_dataset(item) for item in results],
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/analysis/demo")
def run_demo_analysis(request: AnalysisRequest):
    return engine.analyze(request)
