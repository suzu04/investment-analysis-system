from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, RedirectResponse

from app.routes import router
from investment_system.data.database import init_db


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize the local database when the API process starts."""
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


DASHBOARD_FILE = (
    Path(__file__).resolve().parents[1]
    / "investment_system" / "dashboard" / "templates" / "index.html"
)


@app.get("/", include_in_schema=False)
def dashboard_home():
    return RedirectResponse(url="/dashboard")


@app.get("/dashboard", include_in_schema=False)
def dashboard_page():
    return FileResponse(DASHBOARD_FILE, media_type="text/html")


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "investment-analysis-system",
    }
