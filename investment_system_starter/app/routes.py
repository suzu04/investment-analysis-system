from fastapi import APIRouter
from investment_system.common.schemas import AnalysisRequest
from investment_system.engines.integrator import IntegratedDecisionEngine

router = APIRouter()
engine = IntegratedDecisionEngine()

@router.get("/system/modules")
def modules():
    return {"modules": ["market", "macro", "flows", "technical", "fundamental", "quant",
                        "integrated_decision", "risk", "portfolio", "backtesting"],
            "status": "starter_scaffold"}

@router.post("/analysis/demo")
def demo_analysis(request: AnalysisRequest):
    return engine.analyze(request)
