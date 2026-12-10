import os

from dotenv import load_dotenv
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

try:
    from database import _mysql_connection_kwargs
except ImportError:
    from backend.database import _mysql_connection_kwargs


BACKEND_DIR = os.path.dirname(os.path.dirname(__file__))
load_dotenv(os.path.join(BACKEND_DIR, ".env"))


def _sqlite_engine() -> Engine:
    database_path = os.path.join(BACKEND_DIR, "studypilot.db")
    engine = create_engine(
        f"sqlite:///{database_path}",
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def enable_sqlite_foreign_keys(connection, _record):
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    return engine


def _create_engine() -> Engine:
    db_type = os.environ.get("DB_TYPE", "sqlite").lower()
    if db_type == "mysql":
        from sqlalchemy.engine import URL

        options = _mysql_connection_kwargs()
        url = URL.create(
            "mysql+pymysql",
            username=options["user"],
            password=options["password"],
            host=options["host"],
            port=options["port"],
            database=options["database"],
        )
        connect_args = {
            key: options[key]
            for key in ("ssl_ca", "ssl_verify_cert", "ssl_verify_identity")
            if key in options
        }
        return create_engine(
            url,
            connect_args=connect_args,
            pool_pre_ping=True,
        )

    if db_type == "sqlite":
        return _sqlite_engine()

    raise ValueError(f"Unsupported DB_TYPE: {db_type}")


engine = _create_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_session():
    session: Session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
