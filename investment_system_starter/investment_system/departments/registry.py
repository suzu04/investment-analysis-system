"""Registry for the 13 specialist workspaces in the investment intelligence platform.

This registry describes scope and coverage; it does not run a central investment decision.
"""
from copy import deepcopy

DEPARTMENTS = [
    {
        "department_id": "overall",
        "name": "統括・情報管理",
        "description": "データ更新、品質、分析範囲、レポート、情報不足を横断管理する。",
        "inputs": ["all_datasets", "ingestion_runs", "department_reports"],
        "outputs": ["coverage_report", "data_health_report"],
        "implementation_status": "planned",
    },
    {
        "department_id": "market",
        "name": "市場分析",
        "description": "株式市場、指数、金利、為替、マクロ環境と市場レジームを整理する。",
        "inputs": ["market_ohlcv", "indices", "macro_series", "rates", "fx"],
        "outputs": ["market_environment_report"],
        "implementation_status": "partial",
    },
    {
        "department_id": "market_structure",
        "name": "市場構造分析",
        "description": "先物・オプション、建玉、IV、需給、ポジショニングを分析する。",
        "inputs": ["market", "derivatives", "options_surface", "futures", "positioning"],
        "outputs": ["market_structure_report"],
        "implementation_status": "partial",
    },
    {
        "department_id": "flows",
        "name": "資金フロー分析",
        "description": "投資主体別売買、ETFフロー、信用・証拠金、資金移動を分析する。",
        "inputs": ["investor_flows", "etf_flows", "margin_credit", "positioning"],
        "outputs": ["flow_report"],
        "implementation_status": "partial",
    },
    {
        "department_id": "sector",
        "name": "セクター分析",
        "description": "業種別の相対強度、資金循環、業績サイクルを整理する。",
        "inputs": ["sector_membership", "market_ohlcv", "fundamentals", "earnings", "flows"],
        "outputs": ["sector_rotation_report"],
        "implementation_status": "partial",
    },
    {
        "department_id": "discovery",
        "name": "先行指標・銘柄発見",
        "description": "異常値、出来高変化、モメンタム、材料から分析候補を抽出する。",
        "inputs": ["market_ohlcv", "sector_reports", "flows", "derivatives", "news_events"],
        "outputs": ["candidate_screen_report"],
        "implementation_status": "planned",
    },
    {
        "department_id": "company",
        "name": "企業分析",
        "description": "財務、決算、会社予想、バリュエーション、競争力を整理する。",
        "inputs": ["fundamentals", "earnings", "guidance", "company_metadata"],
        "outputs": ["company_research_report"],
        "implementation_status": "partial",
    },
    {
        "department_id": "technical",
        "name": "テクニカル分析",
        "description": "トレンド、移動平均、オシレーター、価格帯、出来高を分析する。",
        "inputs": ["market_ohlcv", "corporate_actions"],
        "outputs": ["technical_report"],
        "implementation_status": "partial",
    },
    {
        "department_id": "quant",
        "name": "AI・クオンツ分析",
        "description": "統計、ファクター、相関、異常検知、検証済みモデルを扱う。",
        "inputs": ["market_ohlcv", "fundamentals", "macro_series", "flows", "derivatives"],
        "outputs": ["quant_research_report"],
        "implementation_status": "partial",
    },
    {
        "department_id": "research_pack",
        "name": "統合分析資料",
        "description": "選択された部門レポートの根拠、相違点、未確認事項を整理する。自動売買判断は行わない。",
        "inputs": ["department_reports", "dataset_snapshots"],
        "outputs": ["cross_department_research_pack"],
        "implementation_status": "planned",
    },
    {
        "department_id": "risk",
        "name": "リスク分析",
        "description": "変動率、下方リスク、相関、流動性、ストレスシナリオを整理する。",
        "inputs": ["market_ohlcv", "portfolio_input", "liquidity", "derivatives"],
        "outputs": ["risk_report"],
        "implementation_status": "partial",
    },
    {
        "department_id": "portfolio",
        "name": "ポートフォリオ分析",
        "description": "配分、集中、分散、資産・地域・業種別エクスポージャーを分析する。",
        "inputs": ["portfolio_input", "market_ohlcv", "fundamentals", "risk_report"],
        "outputs": ["portfolio_report"],
        "implementation_status": "partial",
    },
    {
        "department_id": "trade_planning",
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


# 部門が参照する共通データ種別。未実装データも要件として明示し、存在しない値は欠損扱いにする。
DEPARTMENT_DATASET_REQUIREMENTS = {
    "overall": ["market", "macro", "flow", "fundamental", "derivatives", "news"],
    "market": ["market", "macro"],
    "market_structure": ["market", "derivatives", "options_surface", "futures", "positioning"],
    "flows": ["flow", "etf_flows", "margin_credit", "positioning"],
    "sector": ["sector_membership", "market", "fundamental", "flow", "earnings"],
    "discovery": ["market", "flow", "derivatives", "news"],
    "company": ["fundamental", "earnings", "guidance"],
    "technical": ["market", "corporate_actions"],
    "quant": ["market", "fundamental", "macro", "flow", "derivatives"],
    "research_pack": ["market", "macro", "flow", "fundamental", "derivatives", "news"],
    "risk": ["market", "derivatives", "liquidity"],
    "portfolio": ["portfolio_input"],
    "trade_planning": ["trade_planning_input", "market"],
}


def get_department_dataset_requirements(department_id: str):
    """部門別に必要なデータ種別を返す。"""
    return list(DEPARTMENT_DATASET_REQUIREMENTS.get(department_id, []))
