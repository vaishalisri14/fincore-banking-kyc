from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    """Shared registry for FinCore's table definitions."""


DB_PATH = Path(__file__).resolve().parent.parent / "fincore.db"
engine = create_engine(f"sqlite:///{DB_PATH.as_posix()}")
SessionLocal = sessionmaker(bind=engine)


@event.listens_for(engine, "connect")
def enable_foreign_keys(connection, _record):
    # SQLite requires foreign key enforcement on each new connection.
    connection.execute("PRAGMA foreign_keys = ON")


def get_db() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session
