"""Run one specialist department independently from shared dataset snapshots."""
from investment_system.common.schemas import AnalysisRequest, DatasetSnapshot
from investment_system.departments.market import MarketAnalysis
from investment_system.departments.flows import FlowAnalysis
from investment_system.departments.technical import TechnicalAnalysis
from investment_system.departments.fundamental import FundamentalAnalysis
from investment_system.departments.quant import QuantAnalysis


DEPARTMENT_ANALYZERS = {
    "market": MarketAnalysis,
    "flows": FlowAnalysis,
    "technical": TechnicalAnalysis,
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
    """Execute one department only; use the newest snapshot per dataset type."""
    analyzer_class = DEPARTMENT_ANALYZERS.get(department_id)
    if analyzer_class is None:
        return None

    newest_by_type = {}
    for item in snapshots:
        key = DATASET_ALIASES.get(item.dataset_type, item.dataset_type)
        previous = newest_by_type.get(key)
        if previous is None or (item.fetched_at or item.data_as_of) > (previous.fetched_at or previous.data_as_of):
            newest_by_type[key] = item

    datasets = {}
    for key, item in newest_by_type.items():
        payload = item.payload if isinstance(item.payload, dict) else {}
        records = payload.get("records", [])
        if not isinstance(records, list):
            records = []
        records = [record for record in records if isinstance(record, dict)]
        if records and any("date" in record for record in records):
            records.sort(key=lambda record: str(record.get("date", "")))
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
