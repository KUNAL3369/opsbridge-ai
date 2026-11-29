import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.base import Base
from app.db.session import check_database_connection, get_db


def test_settings_effective_database_url_explicit_override() -> None:
    settings = Settings(
        database_url="postgresql+psycopg://custom:pass@localhost:5439/customdb"
    )
    assert (
        settings.effective_database_url
        == "postgresql+psycopg://custom:pass@localhost:5439/customdb"
    )


def test_settings_effective_database_url_assembled_from_components() -> None:
    settings = Settings(
        database_url=None,
        postgres_user="u1",
        postgres_password="p1",
        postgres_host="127.0.0.1",
        postgres_port=5434,
        postgres_db="db1",
    )
    assert (
        settings.effective_database_url
        == "postgresql+psycopg://u1:p1@127.0.0.1:5434/db1"
    )


def test_base_metadata_has_naming_convention() -> None:
    assert "pk" in Base.metadata.naming_convention
    assert "fk" in Base.metadata.naming_convention


def test_get_db_connects_to_postgresql_and_executes_select_1() -> None:
    db_gen = get_db()
    db = next(db_gen)
    try:
        check_database_connection(db)
        result = db.execute(text("SELECT 1")).scalar_one()
        assert result == 1
    finally:
        db_gen.close()


def test_check_database_connection_raises_on_unreachable_database() -> None:
    bad_engine = create_engine(
        "postgresql+psycopg://opsbridge:wrong@127.0.0.1:59999/opsbridge",
        connect_args={"connect_timeout": 1},
    )
    try:
        with Session(bad_engine) as session:
            with pytest.raises(SQLAlchemyError):
                check_database_connection(session)
    finally:
        bad_engine.dispose()
