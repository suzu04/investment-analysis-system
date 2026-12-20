from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from config.settings import DATABASE_URL


_engine_kwargs = (
    {"connect_args": {"check_same_thread": False}}
    if DATABASE_URL.startswith("sqlite")
    else {}
)

engine = create_engine(
    DATABASE_URL,
    future=True,
    **_engine_kwargs,
)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
    future=True,
)


class Base(DeclarativeBase):
    pass


def init_db():
    """登録されている全データテーブルを初期化する。"""

    from investment_system.data import models  # noqa: F401

    Base.metadata.create_all(bind=engine)


def get_db():
    """APIなどから利用するDBセッションを提供する。"""

    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
