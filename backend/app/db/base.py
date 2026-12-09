from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

from app.core.config import get_settings

_settings = get_settings()
_pg_schema: str | None = (
    _settings.db_schema.strip()
    if _settings.sqlalchemy_database_url.startswith("postgresql") and _settings.db_schema.strip()
    else None
)


class Base(DeclarativeBase):
    metadata = MetaData(schema=_pg_schema)
