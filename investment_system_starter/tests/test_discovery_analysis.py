from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from investment_system.common.schemas import AnalysisRequest, DatasetSnapshot, DataQuality, DataStatus, Signal
from investment_system.departments.discovery import DiscoveryAnalysis
from investment_system.departments.runner import run_department_analysis, supported_analysis_departments


def snap(dataset, records):
    return DatasetSnapshot(dataset=dataset, symbol="JP_UNIVERSE", records=records,
        source="manual", quality=DataQuality.high, status=DataStatus.available)


def test_discovery_calculates_separate_price_rankings_and_breakout():
    records = []
    for symbol, multiplier in (("AAA", 1.02), ("BBB", 1.005)):
        for i in range(1, 70):
            day = datetime(2026, 1, 1) + timedelta(days=i - 1)
            records.append({"symbol": symbol, "date": day.strftime("%Y-%m-%d"),
                            "close": 100 * multiplier ** i, "volume": 1000})
    result = DiscoveryAnalysis().analyze(AnalysisRequest(symbol="JP_UNIVERSE", datasets={
        "market": snap("market", records)}))
    assert result.signal == Signal.neutral
    assert result.metrics["candidate_count"] == 2
    assert result.metrics["rankings"]["momentum_20"][0]["symbol"] == "AAA"
    assert result.metrics["candidates"]["AAA"]["momentum_60"] is not None
    assert result.metrics["candidates"]["AAA"]["breakout_20d"] is True


def test_discovery_attaches_explicit_flows_derivatives_and_news_by_symbol():
    result = DiscoveryAnalysis().analyze(AnalysisRequest(symbol="JP_UNIVERSE", datasets={
        "market": snap("market", [{"symbol": "AAA", "date": (datetime(2026, 1, 1) + timedelta(days=i - 1)).strftime("%Y-%m-%d"),
                                  "close": 100+i, "volume": 1000+i} for i in range(1, 35)]),
        "flows": snap("flows", [{"symbol": "AAA", "date": "2026-02-10", "net_flow": 123}]),
        "derivatives": snap("derivatives", [{"symbol": "AAA", "date": "2026-02-10", "put_call_ratio": 1.2}]),
        "news": snap("news", [
            {"symbol": "AAA", "published_at": "2026-02-10", "url": "https://example.com/a",
             "headline": "Company event", "publisher": "Source", "sentiment": "positive"},
            {"symbol": "AAA", "published_at": "2026-02-10", "url": "https://example.com/a",
             "headline": "Company event duplicate", "publisher": "Source"},
        ]),
    }))
    item = result.metrics["candidates"]["AAA"]
    assert item["reported_flows"]["net_flow"] == 123
    assert item["reported_derivatives"]["put_call_ratio"] == 1.2
    assert item["news"][0]["title"] == "Company event"
    assert item["news"][0]["provider_sentiment"] == "positive"
    assert item["news"][0]["freshness"] == "stale"
    assert item["news_count"] == 1
    assert item["news_duplicate_count"] == 1
    assert item["news_stale_count"] == 1
    assert item["flows_as_of"] == "2026-02-10"
    assert item["flows_freshness"] == "stale"


def test_discovery_runner_registered_and_missing_optional_data_is_reported():
    assert "discovery" in supported_analysis_departments()
    stored = SimpleNamespace(dataset_type="market", subject="JP_UNIVERSE", provider="manual",
        payload={"records": [{"symbol": "AAA", "date": "2026-01-01", "close": 100}]},
        fetched_at=datetime.now(timezone.utc), data_as_of=None, quality="high",
        status="available", unit=None, warnings=[])
    result, _ = run_department_analysis("discovery", "JP_UNIVERSE", [stored])
    assert result.department == "discovery"
    assert result.signal == Signal.neutral
    assert result.metrics["candidate_count"] == 1
    assert any("flows" in risk for risk in result.risks)


def test_discovery_without_market_is_unavailable():
    result = DiscoveryAnalysis().analyze(AnalysisRequest(symbol="JP_UNIVERSE", datasets={}))
    assert result.signal == Signal.unavailable


def test_discovery_normalizes_duplicate_and_invalid_price_rows():
    records = [
        {"symbol": "AAA", "date": (datetime(2026, 1, 1) + timedelta(days=i)).strftime("%Y-%m-%d"),
         "close": 100 + i, "volume": 1000}
        for i in range(25)
    ]
    records.append({"symbol": "AAA", "date": "2026-01-10", "close": 500, "volume": 1200})
    records.append({"symbol": "AAA", "date": "2026-01-26", "close": 0, "volume": 1300})
    result = DiscoveryAnalysis().analyze(AnalysisRequest(symbol="JP_UNIVERSE", datasets={
        "market": snap("market", records),
    }))
    assert result.data_status == DataStatus.partial
    assert result.metrics["market_series_diagnostics"]["duplicate_date_rows"] == 1
    assert result.metrics["market_series_diagnostics"]["invalid_close_rows"] == 1
    assert result.metrics["candidates"]["AAA"]["observations"] == 24



def test_discovery_marks_news_without_publication_date_as_unknown():
    result = DiscoveryAnalysis().analyze(AnalysisRequest(symbol="JP_UNIVERSE", datasets={
        "market": snap("market", [
            {"symbol": "AAA", "date": (datetime(2026, 1, 1) + timedelta(days=i)).strftime("%Y-%m-%d"),
             "close": 100+i, "volume": 1000} for i in range(25)
        ]),
        "news": snap("news", [{"symbol": "AAA", "headline": "Undated item", "publisher": "Source"}]),
    }))
    article = result.metrics["candidates"]["AAA"]["news"][0]
    assert article["freshness"] == "unknown"
    assert article["age_days"] is None
