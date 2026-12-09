from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api.routes import ai, auth, excel_and_reminders, students, tracker
from app.core.config import get_settings
from app.db.base import Base
from app.db.session import engine

settings = get_settings()


def _ensure_schema_columns() -> None:
    schema_prefix = f'"{Base.metadata.schema}".' if Base.metadata.schema else ""
    alters: list[tuple[str, str, str]] = [
        ("milestones", "college_id", "VARCHAR(36)"),
        ("milestones", "cycle", "VARCHAR(32) NOT NULL DEFAULT 'target'"),
        ("tasks", "college_id", "VARCHAR(36)"),
        ("tasks", "milestone_id", "VARCHAR(36)"),
        ("tasks", "cycle", "VARCHAR(32) NOT NULL DEFAULT 'target'"),
        ("tasks", "is_archived", "BOOLEAN NOT NULL DEFAULT FALSE"),
        ("deadlines", "cycle", "VARCHAR(32) NOT NULL DEFAULT 'target'"),
        ("deadlines", "source_title", "VARCHAR(255) NOT NULL DEFAULT ''"),
        ("deadlines", "confidence", "FLOAT"),
        ("ai_research_runs", "tokens_used", "INTEGER"),
        ("ai_research_runs", "sources", "JSON NOT NULL DEFAULT '[]'"),
    ]
    is_pg = engine.dialect.name.startswith("postgresql")
    with engine.begin() as conn:
        for table, col, col_def in alters:
            if is_pg:
                conn.execute(
                    text(f"ALTER TABLE {schema_prefix}{table} ADD COLUMN IF NOT EXISTS {col} {col_def}")
                )
            else:
                cols = {
                    row[1]
                    for row in conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
                }
                if col not in cols:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {col_def}"))


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if Base.metadata.schema:
        with engine.begin() as conn:
            conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{Base.metadata.schema}"'))
    Base.metadata.create_all(bind=engine)
    _ensure_schema_columns()
    yield


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(students.router)
app.include_router(tracker.router)
app.include_router(ai.router)
app.include_router(excel_and_reminders.router)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
