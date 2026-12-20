from fastapi import FastAPI

from app.routes import router
from investment_system.data.database import init_db


app = FastAPI(
    title="Investment Analysis System",
    description="Integrated Investment Analysis Platform",
    version="0.1.0",
)

app.include_router(
    router,
    prefix="/api/v1",
)


@app.on_event("startup")
def startup():
    init_db()


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "investment-analysis-system",
    }
