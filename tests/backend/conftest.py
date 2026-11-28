"""Harness for the backend sanity suite.

The app builds itself at import time (``app = create_app()`` in app/app.py) and
``load_dotenv()`` would otherwise read ``app/.env``, which points at the dev
database. So the environment is pinned *here*, at conftest import, before
anything imports the app. ``load_dotenv`` never overrides existing variables.

Every test starts from empty tables (TRUNCATE) in a throwaway ``*_test``
Postgres database whose schema comes from the real Alembic migrations.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError

from tests.backend.support.apiclient import Api
from tests.backend.support.seed import Seeder, build_catalog

APP_DIR = Path(__file__).resolve().parents[2] / "app"
MIGRATIONS_DIR = APP_DIR / "migrations"

ADMIN_USERNAME = "test-admin"
ADMIN_PASSWORD = "test-admin-password"
DEFAULT_TEST_DATABASE_URI = "postgresql://localhost/carnaticidx_test"


def _assert_test_database(uri: str) -> None:
    """Refuse to touch any database whose name doesn't end in ``_test``."""
    name = make_url(uri).database or ""
    if not name.endswith("_test"):
        raise pytest.UsageError(
            f"Refusing to run: test database {name!r} must end in '_test' "
            "(the suite truncates every table). Set TEST_DATABASE_URI to a "
            "throwaway database such as postgresql://localhost/carnaticidx_test."
        )


TEST_DATABASE_URI = os.environ.get("TEST_DATABASE_URI", DEFAULT_TEST_DATABASE_URI)
_assert_test_database(TEST_DATABASE_URI)

# Hard-assign (not setdefault) so nothing from the developer's shell or
# app/.env can leak into the run.
os.environ.update(
    {
        "DATABASE_URI": TEST_DATABASE_URI,
        "FLASK_ENV": "testing",
        "SECRET_KEY": "test-secret-key",
        "ADMIN_USERNAME": ADMIN_USERNAME,
        "ADMIN_PASSWORD": ADMIN_PASSWORD,
        "TURNSTILE_DISABLED": "1",
        "TURNSTILE_SITE_KEY": "test-site-key",
        "TURNSTILE_SECRET_KEY": "test-turnstile-secret",
        "RATELIMIT_STORAGE_URI": "memory://",
    }
)


@pytest.fixture(scope="session")
def flask_app():
    from app import app as flask_app  # first import happens after the env is pinned

    configured = flask_app.config["SQLALCHEMY_DATABASE_URI"]
    assert configured == TEST_DATABASE_URI, (
        f"app is configured for {configured!r}, not the test database"
    )
    _assert_test_database(configured)
    return flask_app


@pytest.fixture(scope="session", autouse=True)
def _database(flask_app):
    """Rebuild the schema from zero with the real migrations, once per session."""
    import flask_migrate

    engine = create_engine(TEST_DATABASE_URI, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as conn:
            conn.execute(text("DROP SCHEMA public CASCADE"))
            conn.execute(text("CREATE SCHEMA public"))
    except OperationalError as exc:
        pytest.exit(
            f"Cannot connect to the test database ({exc.orig}).\n"
            "Create it once with: createdb carnaticidx_test\n"
            "Or point TEST_DATABASE_URI at another throwaway *_test database.",
            returncode=2,
        )
    finally:
        engine.dispose()

    with flask_app.app_context():
        flask_migrate.upgrade(directory=str(MIGRATIONS_DIR))


@pytest.fixture(autouse=True)
def _clean_state(flask_app, _database):
    """Empty tables, reset sequences and the rate limiter before every test."""
    from app import limiter
    from dbmodel import db

    tables = ", ".join(f'"{table.name}"' for table in db.metadata.sorted_tables)
    with flask_app.app_context():
        db.session.execute(text(f"TRUNCATE TABLE {tables} RESTART IDENTITY CASCADE"))
        db.session.commit()
        db.session.remove()
    limiter.reset()


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    """Any real outbound HTTP call is a test bug. Tests that need a response
    (captcha) replace ``api.workflows.requests.post`` themselves."""
    import requests

    def blocked(*args, **kwargs):
        raise AssertionError("test attempted a real network request")

    monkeypatch.setattr(requests.sessions.Session, "request", blocked)


@pytest.fixture
def client(flask_app):
    return flask_app.test_client()


@pytest.fixture
def api(client):
    """Anonymous caller, like a visitor to the public site."""
    return Api(client)


@pytest.fixture
def admin(client):
    """Sends the admin Basic-auth header by default, like the /review/ page."""
    return Api(client, auth=(ADMIN_USERNAME, ADMIN_PASSWORD))


@pytest.fixture
def admin_credentials():
    return (ADMIN_USERNAME, ADMIN_PASSWORD)


@pytest.fixture
def seed(flask_app):
    """Insert rows straight through the repo layer (see support/seed.py)."""
    return Seeder(flask_app)


@pytest.fixture
def catalog(seed):
    """Two concerts with lineups and setlists over a handful of pieces."""
    return build_catalog(seed)
