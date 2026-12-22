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
