"""The schema the app runs on: real migrations, pg_trgm, no model drift."""

from __future__ import annotations

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import text

from tests.backend.conftest import MIGRATIONS_DIR


def test_migrations_reach_head(flask_app):
    from alembic.config import Config
    from dbmodel import db

    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    expected = ScriptDirectory.from_config(cfg).get_heads()

    with flask_app.app_context():
        current = db.session.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
        db.session.remove()
    assert sorted(current) == sorted(expected)


def test_pg_trgm_extension_installed(flask_app):
    """Autocomplete (word_similarity) and ingest resolution (similarity) need it."""
    from dbmodel import db

    with flask_app.app_context():
        found = db.session.execute(
            text("SELECT 1 FROM pg_extension WHERE extname = 'pg_trgm'")
        ).scalar()
        db.session.remove()
    assert found == 1


def test_models_match_migrations(flask_app):
    """Fails when dbmodel.py changed but no migration was generated for it."""
    from dbmodel import db

    with flask_app.app_context():
        with db.engine.connect() as conn:
            diff = compare_metadata(MigrationContext.configure(conn), db.metadata)
    assert diff == [], f"models and migrations differ: {diff}"
