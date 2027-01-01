"""Registry for the 14 department workspaces in the investment intelligence platform.

This registry describes scope and coverage; it does not run a central investment decision.
"""
from copy import deepcopy

DEPARTMENTS = [
    {
        "department_id": "overall",
        "implemented_inputs": ["dataset_snapshots", "provider_coverage", "department_reports", "freshness_and_quality_metadata"],
        "planned_inputs": ["ingestion_runs", "automated_data_health_monitoring"],
        "name": "統括・情報管理",
        "description": "データ更新、品質、分析範囲、レポート、情報不足を横断管理する。",
        "inputs": ["all_datasets", "ingestion_runs", "department_reports"],
        "outputs": ["coverage_report", "data_health_report"],
        "implementation_status": "partial",
    },
    {
        "department_id": "market",
        "implemented_inputs": ["market.close", "market.volume", "market.date (trend, returns, volatility, volume change)"],
        "planned_inputs": ["indices", "macro_series", "rates", "fx", "cross_asset_market_regime"],
        "name": "市場分析",
        "description": "銘柄・指数の価格モメンタム、変動率、出来高を整理する。マクロ指標との統合は今後の拡張範囲。",
        "inputs": ["market_ohlcv", "indices", "macro_series", "rates", "fx"],
        "outputs": ["market_environment_report"],
        "implementation_status": "partial",
    },
    {
        "department_id": "macro",
        "implemented_inputs": ["macro.gdp_growth", "macro.policy_rate_change", "macro.unemployment_change", "macro.inflation", "macro.inflation_target", "macro.fx_change_pct"],
        "planned_inputs": ["separate_rates_series", "inflation_series", "employment_series", "region_aware_fx_series"],
        "name": "マクロ経済分析",
        "description": "金利・物価・景気・雇用・為替などのマクロ指標を整理する。国・通貨・資産クラスごとの影響差を考慮し、銘柄別の売買判断へ短絡しない。",
        "inputs": ["macro_series", "rates", "inflation", "employment", "fx"],
        "outputs": ["macro_environment_report"],
        "implementation_status": "partial",
    },
    {
        "department_id": "market_structure",
        "implemented_inputs": ["futures.close/price/open_interest/volume/expiry", "options_surface.iv/open_interest/volume/call_put/expiry", "positioning.net_position/change_net/participant", "derivatives (supported reported fields)"],
        "planned_inputs": ["automated_derivatives_feed", "dealer_gamma_model", "term_structure_and_roll_adjustment"],
        "name": "市場構造分析",
        "description": "先物・オプション、建玉、IV、需給、ポジショニングを分析する。",
        "inputs": ["derivatives", "options_surface", "futures", "positioning"],
        "outputs": ["market_structure_report"],
        "implementation_status": "partial",
    },
    {
        "department_id": "flows",
        "implemented_inputs": ["flows.net_flow", "flows.flow_pct", "flows.positioning_change", "flows.institutional_net", "flows.etf_flow"],
        "planned_inputs": ["foreign_net", "margin_balance_change", "dedicated_margin_credit_analysis", "automated_investor_flow_feeds"],
        "name": "資金フロー分析",
        "description": "登録された純資金フロー、フロー比率、機関投資家純売買、ETFフロー、建玉変化を整理する。信用・証拠金の専用分析は今後の拡張範囲。",
        "inputs": ["investor_flows", "etf_flows", "margin_credit", "positioning"],
        "outputs": ["flow_report"],
        "implementation_status": "partial",
    },
    {
        "department_id": "sector",
        "implemented_inputs": ["sector_membership.symbol/sector/region/weight", "market.close/volume", "fundamental.revenue_growth/earnings_growth/roe/pe/pb/debt_to_equity", "flow.latest_record", "earnings.eps_surprise_pct/surprise_pct"],
        "planned_inputs": ["standardized_industry_taxonomy", "sector_fund_flow_series", "industry_adjusted_earnings_cycle"],
        "name": "セクター分析",
        "description": "業種別の相対強度、資金循環、業績サイクルを整理する。",
        "inputs": ["sector_membership", "market", "fundamental", "flow", "earnings"],
        "outputs": ["sector_rotation_report"],
        "implementation_status": "partial",
    },
    {
        "department_id": "discovery",
        "implemented_inputs": ["market.multi_symbol_close/volume/date", "flows.net_flow/flow_pct/institutional_net/etf_flow/positioning_change/foreign_net/margin_balance_change", "derivatives.vix/implied_volatility/put_call_ratio/dealer_gamma/gamma_exposure/volatility_index", "news.title/headline/published_at/source/url/sentiment"],
        "planned_inputs": ["automated_news_feed", "event_classification", "advanced_anomaly_detection"],
        "name": "先行指標・銘柄発見",
        "description": "異常値、出来高変化、モメンタム、材料から分析候補を抽出する。",
        "inputs": ["market", "flow", "derivatives", "news"],
        "outputs": ["candidate_screen_report"],
        "implementation_status": "partial",
    },
    {
        "department_id": "company",
        "implemented_inputs": ["fundamental.revenue_growth/earnings_growth/roe/pe/pb/debt_to_equity"],
        "planned_inputs": ["earnings_surprise", "company_guidance", "company_metadata", "competitive_advantage_and_industry_peer_analysis"],
        "name": "企業分析",
        "description": "登録された成長性、収益性、PER/PBR、財務レバレッジを整理する。決算サプライズ・会社予想・競争力分析は今後の拡張範囲。",
        "inputs": ["fundamentals", "earnings", "guidance", "company_metadata"],
        "outputs": ["company_research_report"],
        "implementation_status": "partial",
    },
    {
        "department_id": "technical",
        "implemented_inputs": ["market.open/high/low/close/volume/date (SMA, RSI, MACD and Bollinger-related indicators where supported)"],
        "planned_inputs": ["corporate_actions_adjustment", "advanced_pattern_recognition"],
        "name": "テクニカル分析",
        "description": "価格系列から移動平均、RSI、MACD、ボリンジャーバンド等を算出する。企業行動補正は今後の拡張範囲。",
        "inputs": ["market_ohlcv", "corporate_actions"],
        "outputs": ["technical_report"],
        "implementation_status": "partial",
    },
    {
        "department_id": "quant",
        "implemented_inputs": ["market.close/date (returns, volatility, momentum and descriptive statistics)"],
        "planned_inputs": ["factor_models", "cross_asset_correlation", "anomaly_detection", "trained_and_validated_prediction_models"],
        "name": "AI・クオンツ分析",
        "description": "価格系列のリターン、変動率、モメンタム等の記述統計を算出する。ファクター、相関、異常検知、学習モデルは今後の拡張範囲。",
        "inputs": ["market_ohlcv", "fundamentals", "macro_series", "flows", "derivatives"],
        "outputs": ["quant_research_report"],
        "implementation_status": "partial",
    },
    {
        "department_id": "research_pack",
        "implemented_inputs": ["selected_department_reports", "linked_dataset_snapshots", "evidence_and_limitations", "cross_department_differences"],
        "planned_inputs": ["external_ai_provider_integrations", "automated_source_retrieval"],
        "name": "統合分析資料",
        "description": "選択された部門レポートの根拠、相違点、未確認事項を整理する。自動売買判断は行わない。",
        "inputs": ["department_reports", "dataset_snapshots"],
        "outputs": ["cross_department_research_pack"],
        "implementation_status": "partial",
    },
    {
        "department_id": "risk",
        "implemented_inputs": ["market.close/date (realized_volatility, downside_moves, VaR/CVaR, maximum_drawdown)"],
        "planned_inputs": ["liquidity_risk", "derivatives_risk", "portfolio_level_stress_testing", "scenario_analysis"],
        "name": "リスク分析",
        "description": "価格履歴から実現ボラティリティ、下方変動、VaR/CVaR、最大ドローダウンを算出する。流動性・デリバティブ・ストレス分析は今後の拡張範囲。",
        "inputs": ["market_ohlcv", "portfolio_input", "liquidity", "derivatives"],
        "outputs": ["risk_report"],
        "implementation_status": "partial",
    },
    {
        "department_id": "portfolio",
        "implemented_inputs": ["portfolio_input.symbol", "portfolio_input.market_value or quantity+price or weight", "portfolio_input.currency/asset_class/sector/region", "portfolio_input.daily_returns+return_dates"],
        "planned_inputs": ["market_price_based_revaluation", "risk_report_linkage", "automated_asset_and_region_classification"],
        "name": "ポートフォリオ分析",
        "description": "配分、集中、分散、資産・地域・業種別エクスポージャーを分析する。",
        "inputs": ["portfolio_input", "market_ohlcv", "fundamentals", "risk_report"],
        "outputs": ["portfolio_report"],
        "implementation_status": "partial",
    },
    {
        "department_id": "trade_planning",
        "implemented_inputs": ["trade_planning_input.entry_price/stop_price/target_price/capital/risk_budget_pct/max_allocation_pct/lot_size/fee_rate/slippage_rate/side", "optional market.close for reference price"],
        "planned_inputs": ["technical_report_linkage", "risk_report_linkage", "portfolio_report_linkage", "liquidity_aware_execution_planning"],
        "name": "売買戦略分析",
        "description": "売買シナリオ、価格水準、数量、コスト、分割執行案を整理する。発注は行わない。",
        "inputs": ["market_ohlcv", "technical_report", "risk_report", "portfolio_report", "liquidity"],
        "outputs": ["trade_plan_report"],
        "implementation_status": "partial",
    },
]


def list_departments():
    """Return a defensive copy of the department registry."""
    return deepcopy(DEPARTMENTS)


def get_department(department_id: str):
    """Return one department definition, or None when not registered."""
    for department in DEPARTMENTS:
        if department["department_id"] == department_id:
            return deepcopy(department)
    return None


# 現行アナライザーが実行に最低限必要とするデータ。
# 複数データを参照する部門でも、分析の実行に必須でないものは下の任意データに分類する。
DEPARTMENT_DATASET_REQUIREMENTS = {
    "overall": [],
    "market": ["market"],
    "macro": ["macro"],
    "market_structure": [],
    "flows": ["flow"],
    "sector": ["sector_membership"],
    "discovery": ["market"],
    "company": ["fundamental"],
    "technical": ["market"],
    "quant": ["market"],
    "research_pack": [],
    "risk": ["market"],
    "portfolio": ["portfolio_input"],
    "trade_planning": ["trade_planning_input"],
}

# market_structure は以下のいずれか1種類以上があれば分析を実行できる。
DEPARTMENT_REQUIRED_DATASET_GROUPS = {
    "market_structure": [
        ["derivatives", "options_surface", "futures", "positioning"]
    ],
}

# 分析に利用するが、単独で分析実行の必須条件にはしないデータ。
DEPARTMENT_OPTIONAL_DATASET_TYPES = {
    "overall": [],
    "market": [],
    "macro": [],
    "market_structure": ["market"],
    "flows": [],
    "sector": ["market", "fundamental", "flow", "earnings"],
    "discovery": ["flow", "derivatives", "news"],
    "company": [],
    "technical": [],
    "quant": [],
    "research_pack": [],
    "risk": [],
    "portfolio": [],
    "trade_planning": ["market"],
}


def get_department_dataset_requirements(department_id: str):
    """部門別に常時必須となるデータ種別を返す。"""
    return list(DEPARTMENT_DATASET_REQUIREMENTS.get(department_id, []))


def get_department_required_dataset_groups(department_id: str):
    """部門別に、いずれか1種類以上が必要なデータ種別グループを返す。"""
    return [list(group) for group in DEPARTMENT_REQUIRED_DATASET_GROUPS.get(department_id, [])]


def get_department_optional_dataset_types(department_id: str):
    """分析で参照するが、実行の必須条件ではないデータ種別を返す。"""
    return list(DEPARTMENT_OPTIONAL_DATASET_TYPES.get(department_id, []))
