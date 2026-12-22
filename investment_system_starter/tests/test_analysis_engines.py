from datetime import datetime, timezone

import pytest

from investment_system.common.schemas import (
    AnalysisRequest, DataQuality, DataStatus, DatasetSnapshot, Signal,
)
from investment_system.departments.flows import FlowAnalysis
from investment_system.departments.quant import QuantAnalysis
from investment_system.engines.integrator import IntegratedDecisionEngine
from investment_system.engines.risk import RiskManagementEngine
from investment_system.portfolio.allocator import capped_equal_weight
from investment_system.backtesting.metrics import (
    total_return, annualized_return, annualized_volatility, sharpe_ratio, max_drawdown,
)


def test_flow_analysis_uses_flow_dataset():
    snapshot = DatasetSnapshot(
        dataset="flows", symbol="TEST",
        records=[{"net_flow": 2_000_000_000, "flow_pct": 1.2, "positioning_change": 3}],
        source="test", data_as_of=datetime.now(timezone.utc),
        quality=DataQuality.high, status=DataStatus.available,
    )
    result = FlowAnalysis().analyze(AnalysisRequest(symbol="TEST", datasets={"flows": snapshot}))
    assert result.signal == Signal.bullish
    assert result.confidence > 0
    assert "net_flow" in result.metrics


def test_quant_analysis_requires_real_history():
    result = QuantAnalysis().analyze(AnalysisRequest(symbol="TEST"))
    assert result.signal == Signal.unavailable
    assert result.confidence == 0


def test_integrator_returns_unavailable_when_no_department_has_data():
    result = IntegratedDecisionEngine().analyze(AnalysisRequest(symbol="TEST"))
    assert result.signal == Signal.unavailable
    assert result.confidence == 0
    assert result.data_status == DataStatus.unavailable
    assert len(result.department_results) == 6


def test_risk_engine_flags_concentration_and_invalid_weight():
    engine = RiskManagementEngine(max_single_weight=.1)
    concentration = engine.assess("TEST", .15)
    # 単一銘柄上限を超えた場合はレビュー承認もしない（ハードゲート）。
    assert not concentration.approved_for_review
    assert concentration.flags
    invalid = engine.assess("TEST", 1.5)
    assert not invalid.approved_for_review


def test_capped_equal_weight_respects_cap_and_budget():
    weights = capped_equal_weight(["A", "B", "C"], max_weight=.4)
    assert weights == {"A": pytest.approx(1/3), "B": pytest.approx(1/3), "C": pytest.approx(1/3)}
    capped = capped_equal_weight(["A", "B", "C"], max_weight=.2)
    assert all(value <= .2 for value in capped.values())
    assert sum(capped.values()) == pytest.approx(.6)


def test_backtest_metrics():
    returns = [0.1, -0.2, 0.05]
    assert total_return(returns) == pytest.approx(1.1 * .8 * 1.05 - 1)
    assert max_drawdown(returns) == pytest.approx(-.2)
    assert annualized_volatility(returns) > 0
    assert isinstance(annualized_return(returns), float)
    assert isinstance(sharpe_ratio(returns), float)


def test_integrator_does_not_inflate_confidence_for_correlated_market_departments():
    from investment_system.common.schemas import AnalysisResult

    class FixedDepartment:
        def __init__(self, name, score=0.4):
            self.name = name
            self.score = score

        def analyze(self, request):
            return AnalysisResult(
                department=self.name,
                symbol=request.symbol,
                signal=Signal.bullish,
                score=self.score,
                confidence=0.6,
                summary="test",
                data_quality=DataQuality.high,
                data_status=DataStatus.available,
            )

    request = AnalysisRequest(symbol="TEST")
    single = IntegratedDecisionEngine()
    single.departments = [FixedDepartment("market")]
    single_result = single.analyze(request)

    correlated = IntegratedDecisionEngine()
    correlated.departments = [
        FixedDepartment("market", 0.4),
        FixedDepartment("technical", 0.4),
        FixedDepartment("quant", 0.4),
    ]
    correlated_result = correlated.analyze(request)

    # 同一市場価格系列を使う部門を3つに増やしても信頼度は増えない。
    assert correlated_result.confidence == pytest.approx(single_result.confidence)
    assert correlated_result.score == pytest.approx(single_result.score)
    assert any("独立したデータ領域" in flag for flag in correlated_result.risk_flags)


def test_integrator_confidence_increases_with_independent_data_domains():
    from investment_system.common.schemas import AnalysisResult

    class FixedDepartment:
        def __init__(self, name):
            self.name = name

        def analyze(self, request):
            return AnalysisResult(
                department=self.name,
                symbol=request.symbol,
                signal=Signal.bullish,
                score=0.4,
                confidence=0.6,
                summary="test",
                data_quality=DataQuality.high,
                data_status=DataStatus.available,
            )

    request = AnalysisRequest(symbol="TEST")
    market_only = IntegratedDecisionEngine()
    market_only.departments = [FixedDepartment("market")]
    one_domain = market_only.analyze(request)

    diversified = IntegratedDecisionEngine()
    diversified.departments = [
        FixedDepartment("market"),
        FixedDepartment("macro"),
        FixedDepartment("flows"),
    ]
    three_domains = diversified.analyze(request)

    assert three_domains.confidence > one_domain.confidence
    assert not any("独立したデータ領域" in flag for flag in three_domains.risk_flags)


def test_market_departments_normalize_unsorted_duplicate_and_invalid_prices():
    from datetime import timedelta
    from investment_system.departments.market import MarketAnalysis
    from investment_system.departments.technical import TechnicalAnalysis

    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    records = [
        {
            "date": (start + timedelta(days=i)).date().isoformat(),
            "close": 100 + i,
            "volume": 1000 + i,
        }
        for i in reversed(range(25))
    ]
    # 同一日付の後着レコードを採用し、非有限値は除外する。
    records.append({
        "date": (start + timedelta(days=9)).date().isoformat(),
        "close": 109.5,
        "volume": 2000,
    })
    records.append({
        "date": (start + timedelta(days=25)).date().isoformat(),
        "close": float("inf"),
        "volume": 1000,
    })
    snapshot = DatasetSnapshot(
        dataset="market",
        symbol="TEST",
        records=records,
        source="test",
        data_as_of=start + timedelta(days=24),
        quality=DataQuality.high,
        status=DataStatus.available,
    )
    request = AnalysisRequest(symbol="TEST", datasets={"market": snapshot})

    market = MarketAnalysis().analyze(request)
    quant = QuantAnalysis().analyze(request)
    technical = TechnicalAnalysis().analyze(request)

    # 有効な日付は25日分。重複日は統合され、終値系列は日付昇順。
    assert market.metrics["observations"] == 25
    assert market.metrics["momentum_20"] == pytest.approx(124 / 104 - 1)
    assert quant.metrics["observations"] == 25
    assert quant.metrics["momentum_20"] == pytest.approx(124 / 104 - 1)
    assert technical.metrics["latest_close"] == pytest.approx(124)
    assert any("重複" in warning for warning in market.risks)
    assert any("非数値・非正数" in warning for warning in market.risks)


def test_integrator_marks_status_available_when_all_independent_domains_exist():
    from investment_system.common.schemas import AnalysisResult

    class FixedDepartment:
        def __init__(self, name):
            self.name = name

        def analyze(self, request):
            return AnalysisResult(
                department=self.name, symbol=request.symbol,
                signal=Signal.bullish, score=0.3, confidence=0.6,
                summary="test", data_quality=DataQuality.high,
                data_status=DataStatus.available,
            )

    engine = IntegratedDecisionEngine()
    # 6つの専門部門ではなく、4つの独立データ領域が揃っていることを確認。
    engine.departments = [
        FixedDepartment("market"), FixedDepartment("technical"),
        FixedDepartment("macro"), FixedDepartment("flows"),
        FixedDepartment("fundamental"),
    ]
    result = engine.analyze(AnalysisRequest(symbol="TEST"))
    assert result.data_status == DataStatus.available

    engine.departments = [
        FixedDepartment("market"), FixedDepartment("technical"),
        FixedDepartment("macro"), FixedDepartment("flows"),
    ]
    incomplete = engine.analyze(AnalysisRequest(symbol="TEST"))
    assert incomplete.data_status == DataStatus.partial



def test_integrator_does_not_treat_unrelated_department_as_required_evidence():
    from investment_system.common.schemas import AnalysisResult

    class FixedDepartment:
        def __init__(self, name):
            self.name = name

        def analyze(self, request):
            return AnalysisResult(
                department=self.name, symbol=request.symbol,
                signal=Signal.bullish, score=0.3, confidence=0.6,
                summary="test", data_quality=DataQuality.high,
                data_status=DataStatus.available,
            )

    engine = IntegratedDecisionEngine()
    # 新しい部門が増えても、必須の財務データ領域を代替した扱いにはしない。
    engine.departments = [
        FixedDepartment("market"), FixedDepartment("macro"),
        FixedDepartment("flows"), FixedDepartment("sentiment"),
    ]
    result = engine.analyze(AnalysisRequest(symbol="TEST"))
    assert result.data_status == DataStatus.partial



def test_integrator_flags_missing_required_domain_even_with_three_domains():
    from investment_system.common.schemas import AnalysisResult

    class FixedDepartment:
        def __init__(self, name):
            self.name = name

        def analyze(self, request):
            return AnalysisResult(
                department=self.name, symbol=request.symbol,
                signal=Signal.bullish, score=0.3, confidence=0.6,
                summary="test", data_quality=DataQuality.high,
                data_status=DataStatus.available,
            )

    engine = IntegratedDecisionEngine()
    engine.departments = [
        FixedDepartment("market"), FixedDepartment("macro"),
        FixedDepartment("flows"),
    ]
    result = engine.analyze(AnalysisRequest(symbol="TEST"))
    assert result.data_status == DataStatus.partial
    assert any("fundamental_data" in flag for flag in result.risk_flags)
    assert any("正解確率を示すものではありません" in flag for flag in result.risk_flags)



def test_integrator_excludes_unclassified_department_from_score_and_confidence():
    from investment_system.common.schemas import AnalysisResult

    class FixedDepartment:
        def __init__(self, name, score):
            self.name = name
            self.score = score

        def analyze(self, request):
            return AnalysisResult(
                department=self.name, symbol=request.symbol,
                signal=Signal.bullish, score=self.score, confidence=0.8,
                summary="test", data_quality=DataQuality.high,
                data_status=DataStatus.available,
            )

    engine = IntegratedDecisionEngine()
    engine.departments = [
        FixedDepartment("market", 0.4),
        FixedDepartment("macro", 0.4),
        FixedDepartment("flows", 0.4),
        FixedDepartment("fundamental", 0.4),
        FixedDepartment("unregistered_sentiment", -1.0),
    ]
    baseline = engine.analyze(AnalysisRequest(symbol="TEST"))
    engine.departments = engine.departments[:4]
    without_unregistered = engine.analyze(AnalysisRequest(symbol="TEST"))

    assert baseline.score == without_unregistered.score
    assert baseline.confidence == without_unregistered.confidence
    assert any("unregistered_sentiment" in flag for flag in baseline.risk_flags)
