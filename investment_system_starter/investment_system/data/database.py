from sqlalchemy import create_engine, inspect, text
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

    # 既存DBにも後方互換で共通スナップショット参照列を追加する。
    inspector = inspect(engine)
    for table_name in ("market_data", "fundamental_data", "macro_data", "flow_data"):
        if table_name not in inspector.get_table_names():
            continue
        columns = {column["name"] for column in inspector.get_columns(table_name)}
        additions = {
            "shared_dataset_id": "VARCHAR(36)",
            "unit": "VARCHAR(64)",
            "currency": "VARCHAR(16)",
            "timezone_name": "VARCHAR(64)",
        }
        for column_name, column_type in additions.items():
            if column_name not in columns:
                with engine.begin() as connection:
                    connection.execute(
                        text(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_type}")
                    )


    # create_all() は既存テーブルへの列追加を行わないため、旧DBを段階的に拡張する。
    inspector = inspect(engine)
    if "dataset_snapshots" in inspector.get_table_names():
        columns = {column["name"] for column in inspector.get_columns("dataset_snapshots")}
        additions = {
            "market": "VARCHAR(32) NOT NULL DEFAULT 'unknown'",
            "timeframe": "VARCHAR(32)",
        }
        for column_name, column_type in additions.items():
            if column_name not in columns:
                with engine.begin() as connection:
                    connection.execute(
                        text(f"ALTER TABLE dataset_snapshots ADD COLUMN {column_name} {column_type}")
                    )


def get_db():
    """APIなどから利用するDBセッションを提供する。"""

    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
