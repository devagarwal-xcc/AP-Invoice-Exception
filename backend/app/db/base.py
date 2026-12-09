"""Declarative base and shared column types for the database models."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import JSON, DateTime, MetaData, Numeric
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.types import TypeDecorator

# Stable constraint names, so Alembic migrations are the same on SQLite and Postgres.
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_MS = timedelta(milliseconds=1)


class EpochMillis(TypeDecorator):
    """A UTC timestamp column (``timestamptz`` on Postgres) that Python code reads and writes as epoch
    milliseconds, the unit the engine and the frontend use."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return _EPOCH + timedelta(milliseconds=value)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:  # SQLite keeps no zone: values are always written in UTC
            value = value.replace(tzinfo=UTC)
        ms = (value - _EPOCH) / _MS
        return int(ms) if ms == int(ms) else ms


# Money and quantities: exact decimal in the database, float in Python (the engine's maths is float, like the
# frontend). Six decimals cover unit prices such as 1.218 or 0.0425.
Amount = Numeric(18, 6, asdecimal=False)

# JSON documents (engine output, extraction results); JSONB on Postgres.
JsonDoc = JSON().with_variant(JSONB(), "postgresql")
