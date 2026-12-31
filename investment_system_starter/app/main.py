from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse

from app.routes import router
from investment_system.data.database import init_db


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="Investment Analysis System",
    description="Integrated Investment Analysis Platform",
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(
    router,
    prefix="/api/v1",
)


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "investment-analysis-system",
    }



@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def research_workspace():
    """ブラウザーで利用する研究ワークスペース画面。"""
    dashboard_path = Path(__file__).with_name("dashboard.html")
    return HTMLResponse(dashboard_path.read_text(encoding="utf-8"))
