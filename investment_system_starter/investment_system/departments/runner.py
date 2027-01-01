"""Run one specialist department independently from shared dataset snapshots."""
from investment_system.common.schemas import AnalysisRequest, DataQuality, DataStatus, DatasetSnapshot
from investment_system.common.data_reliability import input_data_reliability_for_snapshots
from investment_system.departments.market import MarketAnalysis
from investment_system.departments.macro import MacroAnalysis
from investment_system.departments.flows import FlowAnalysis
from investment_system.departments.technical import TechnicalAnalysis
from investment_system.departments.fundamental import FundamentalAnalysis
from investment_system.departments.quant import QuantAnalysis
from investment_system.departments.risk_analysis import RiskAnalysis
from investment_system.departments.portfolio_analysis import PortfolioAnalysis
from investment_system.departments.trade_planning import TradePlanningAnalysis
from investment_system.departments.market_structure import MarketStructureAnalysis
from investment_system.departments.sector_analysis import SectorAnalysis
from investment_system.departments.discovery import DiscoveryAnalysis


DEPARTMENT_ANALYZERS = {
    "market": MarketAnalysis,
    "macro": MacroAnalysis,
    "flows": FlowAnalysis,
    "technical": TechnicalAnalysis,
    "company": FundamentalAnalysis,
    "quant": QuantAnalysis,
    "risk": RiskAnalysis,
    "portfolio": PortfolioAnalysis,
    "trade_planning": TradePlanningAnalysis,
    "market_structure": MarketStructureAnalysis,
    "sector": SectorAnalysis,
    "discovery": DiscoveryAnalysis,
}

DATASET_ALIASES = {
    "market": "market",
    "market_ohlcv": "market",
    "indices": "market",
    "macro": "macro",
    "flow": "flows",
    "flows": "flows",
    "investor_flows": "flows",
    "fundamental": "fundamental",
    "fundamentals": "fundamental",
    "earnings": "earnings",
    "sector_membership": "sector_membership",
    "derivatives": "derivatives",
    "news": "news",
}


def supported_analysis_departments():
    return sorted(DEPARTMENT_ANALYZERS)


def apply_input_evidence_metadata(result, request=None):
    """Preserve method confidence while attaching the weakest input evidence metadata.

    The historical function name is retained for compatibility. Dataset quality and
    availability are reported separately; they never multiply or overwrite the
    analyzer's confidence or signal.
    """
    input_datasets = [
        (name, snapshot)
        for name, snapshot in (request.datasets.items() if request is not None else [])
        if snapshot.records
    ]
    status_factors = {
        DataStatus.available: 1.0,
        DataStatus.partial: 0.8,
        DataStatus.stale: 0.5,
        DataStatus.unavailable: 0.0,
    }
    quality_factors = {
        DataQuality.high: 1.0,
        DataQuality.medium: 0.9,
        DataQuality.low: 0.6,
        DataQuality.unavailable: 0.0,
    }
    statuses = [result.data_status] + [snapshot.status for _, snapshot in input_datasets]
    qualities = [result.data_quality] + [snapshot.quality for _, snapshot in input_datasets]
    effective_status = min(statuses, key=lambda value: status_factors.get(value, 0.0))
    effective_quality = min(qualities, key=lambda value: quality_factors.get(value, 0.0))

    risks = list(result.risks)
    if effective_status != DataStatus.available or effective_quality != DataQuality.high:
        note = (
            "入力データの品質・状態は別項目で記録し、分析手法の確信度には乗算していません: "
            f"status={effective_status.value}, quality={effective_quality.value}"
        )
        if note not in risks:
            risks.append(note)
    for name, snapshot in input_datasets:
        for warning in snapshot.warnings:
            note = f"入力データ警告（{name}）: {warning}"
            if note not in risks:
                risks.append(note)

    metrics = dict(result.metrics)
    metrics.setdefault("method_confidence", result.confidence)
    reliability_inputs = {name: snapshot for name, snapshot in input_datasets}
    reliability_defaults = input_data_reliability_for_snapshots(reliability_inputs)
    for key, value in reliability_defaults.items():
        metrics.setdefault(key, value)
    return result.model_copy(update={
        "metrics": metrics,
        "data_status": effective_status,
        "data_quality": effective_quality,
        "risks": risks,
    })



def apply_evidence_quality_adjustment(result, request=None):
    """Backward-compatible alias; input evidence never adjusts method confidence."""
    return apply_input_evidence_metadata(result, request)


def run_department_analysis(department_id: str, symbol: str, snapshots: list):
    """Execute one department only; use the newest snapshot per dataset type."""
    analyzer_class = DEPARTMENT_ANALYZERS.get(department_id)
    if analyzer_class is None:
        return None

    newest_by_type = {}
    security_price_departments = {"market", "technical", "quant", "risk", "trade_planning"}

    def freshness_key(item):
        # Observation date is primary; import time breaks ties between equal vintages.
        from datetime import timezone

        def timestamp(value):
            if value is None:
                return 0.0
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
            return value.timestamp()

        return (
            # 銘柄固有データは市場全体データより優先する。
            # 観測日が新しい全体データで、対象銘柄のデータを上書きしない。
            1 if item.subject == symbol else 0,
            1 if item.data_as_of is not None else 0,
            timestamp(item.data_as_of),
            timestamp(item.fetched_at),
            str(getattr(item, "id", "") or ""),
        )

    for item in snapshots:
        key = DATASET_ALIASES.get(item.dataset_type, item.dataset_type)

        # market価格は分析対象銘柄と一致するデータだけを使う。
        # 他銘柄のスナップショットを新しさだけで代用すると、指数価格で個別株を分析する事故になる。
        if key == "market" and department_id in security_price_departments and item.subject not in (None, symbol):
            continue

        previous = newest_by_type.get(key)
        if previous is None or freshness_key(item) > freshness_key(previous):
            newest_by_type[key] = item

    datasets = {}
    for key, item in newest_by_type.items():
        normalization_warnings = list(item.warnings or [])
        if not isinstance(item.payload, dict):
            records = []
            normalization_warnings.append(
                "入力データのpayloadがオブジェクト形式ではないため、レコードを読み込めませんでした。"
            )
        else:
            records_value = item.payload.get("records", item.payload.get("holdings", []))
            if not isinstance(records_value, list):
                records = []
                normalization_warnings.append(
                    "payload.records / holdings が配列形式ではないため、レコードを読み込めませんでした。"
                )
            else:
                invalid_count = sum(not isinstance(record, dict) for record in records_value)
                records = [record for record in records_value if isinstance(record, dict)]
                if invalid_count:
                    normalization_warnings.append(
                        f"不正なレコード形式を{invalid_count}件除外しました（オブジェクト形式以外）。"
                    )
        if records and any("date" in record for record in records):
            records.sort(key=lambda record: str(record.get("date", "")))
        normalized_status = (
            DataStatus.partial
            if normalization_warnings and len(normalization_warnings) > len(item.warnings or [])
            else item.status
        )
        if key == "market" and department_id in security_price_departments:
            row_symbol_keys = ("symbol", "ticker", "instrument", "instrument_id", "code")
            if item.subject is None:
                # 全体スナップショットは、行ごとに対象銘柄を特定できる場合のみ利用する。
                tagged_records = [
                    row for row in records
                    if any(row.get(field) is not None and str(row.get(field)).strip()
                           for field in row_symbol_keys)
                ]
                matching_records = [
                    row for row in tagged_records
                    if all(str(row.get(field)).strip() == symbol
                           for field in row_symbol_keys
                           if row.get(field) is not None and str(row.get(field)).strip())
                ]
                if matching_records:
                    excluded = len(records) - len(matching_records)
                    records = matching_records
                    if excluded:
                        normalization_warnings.append(
                            f"全体marketデータから対象銘柄 {symbol} の行のみを抽出し、他銘柄・銘柄不明の行を{excluded}件除外しました。"
                        )
                else:
                    records = []
                    normalization_warnings.append(
                        f"marketデータに対象銘柄 {symbol} を特定できる行がないため、個別銘柄の価格分析には使用しません。"
                    )
            else:
                # 銘柄スコープ付きスナップショットでも、明示された他銘柄行は混入させない。
                mismatched = [
                    row for row in records
                    if any(row.get(field) is not None and str(row.get(field)).strip()
                           and str(row.get(field)).strip() != symbol
                           for field in row_symbol_keys)
                ]
                if mismatched:
                    records = [
                        row for row in records
                        if not any(row.get(field) is not None and str(row.get(field)).strip()
                                   and str(row.get(field)).strip() != symbol
                                   for field in row_symbol_keys)
                    ]
                    normalization_warnings.append(
                        f"marketデータから対象銘柄 {symbol} と一致しない行を{len(mismatched)}件除外しました。"
                    )

        datasets[key] = DatasetSnapshot(
            dataset=key,
            snapshot_id=getattr(item, "id", None),
            symbol=item.subject if item.subject is not None else (symbol if key == "market" and department_id in security_price_departments and records else None),
            records=records,
            source=item.provider,
            market=getattr(item, "market", "unknown") or "unknown",
            timeframe=getattr(item, "timeframe", None),
            fetched_at=item.fetched_at,
            data_as_of=item.data_as_of,
            quality=item.quality,
            status=normalized_status,
            unit=item.unit,
            currency=getattr(item, "currency", None),
            timezone_name=getattr(item, "timezone_name", None),
            warnings=normalization_warnings,
        )

    # 複数入力の市場・時間軸が一致する場合だけ、分析リクエストへ引き継ぐ。
    # 異なる値が混在する場合は推測で一つに決めず、明示的な混在値として残す。
    markets = {
        snapshot.market for snapshot in datasets.values()
        if snapshot.market and snapshot.market != "unknown"
    }
    timeframes = {
        snapshot.timeframe for snapshot in datasets.values()
        if snapshot.timeframe
    }
    request_market = next(iter(markets)) if len(markets) == 1 else (
        "mixed" if len(markets) > 1 else "unknown"
    )
    request_timeframe = next(iter(timeframes)) if len(timeframes) == 1 else (
        "mixed" if len(timeframes) > 1 else "1d"
    )
    request = AnalysisRequest(
        symbol=symbol, market=request_market,
        timeframe=request_timeframe, datasets=datasets,
    )
    result = analyzer_class().analyze(request)
    if result.department != department_id:
        result = result.model_copy(update={"department": department_id})
    result = apply_input_evidence_metadata(result, request)
    return result, request
