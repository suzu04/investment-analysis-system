"""Run one specialist department independently from shared dataset snapshots."""
from investment_system.common.schemas import AnalysisRequest, DatasetSnapshot
from investment_system.departments.market import MarketAnalysis
from investment_system.departments.macro import MacroAnalysis
from investment_system.departments.flows import FlowAnalysis
from investment_system.departments.technical import TechnicalAnalysis
from investment_system.departments.fundamental import FundamentalAnalysis
from investment_system.departments.quant import QuantAnalysis


DEPARTMENT_ANALYZERS = {
    "market": MarketAnalysis,
    "macro": MacroAnalysis,
    "flows": FlowAnalysis,
    "technical": TechnicalAnalysis,
    "fundamental": FundamentalAnalysis,
    "company": FundamentalAnalysis,
    "quant": QuantAnalysis,
}

DATASET_ALIASES = {
    "market": "market",
    "macro": "macro",
    "flow": "flows",
    "flows": "flows",
    "fundamental": "fundamental",
}


def supported_analysis_departments():
    return sorted(DEPARTMENT_ANALYZERS)


def run_department_analysis(department_id: str, symbol: str, snapshots: list):
    """Execute one department only; never combines it with other departments."""
    analyzer_class = DEPARTMENT_ANALYZERS.get(department_id)
    if analyzer_class is None:
        return None

    datasets = {}
    for item in snapshots:
        key = DATASET_ALIASES.get(item.dataset_type, item.dataset_type)
        payload = item.payload if isinstance(item.payload, dict) else {}
        records = payload.get("records", [])
        if not isinstance(records, list):
            records = []
        datasets[key] = DatasetSnapshot(
            dataset=key,
            symbol=item.subject,
            records=records,
            source=item.provider,
            fetched_at=item.fetched_at,
            data_as_of=item.data_as_of,
            quality=item.quality,
            status=item.status,
            unit=item.unit,
            warnings=item.warnings or [],
        )

    request = AnalysisRequest(symbol=symbol, datasets=datasets)
    result = analyzer_class().analyze(request)
    if result.department != department_id:
        result = result.model_copy(update={"department": department_id})
    return result, request
