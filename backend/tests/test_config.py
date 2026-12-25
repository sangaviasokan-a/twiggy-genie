"""Settings normalisation tests."""
from __future__ import annotations

from app.core.config import Settings


def test_plain_postgres_url_gets_a_driver():
    """Render/Heroku hand over `postgresql://…`; SQLAlchemy needs a driver."""
    assert Settings(database_url="postgresql://u:p@h:5432/db").database_url == \
        "postgresql+psycopg://u:p@h:5432/db"


def test_legacy_postgres_scheme_is_normalised():
    assert Settings(database_url="postgres://u:p@h/db").database_url == \
        "postgresql+psycopg://u:p@h/db"


def test_surrounding_quotes_and_spaces_are_stripped():
    assert Settings(database_url='  "postgresql://u:p@h/db" ').database_url == \
        "postgresql+psycopg://u:p@h/db"


def test_sqlite_url_is_untouched():
    assert Settings(database_url="sqlite:///./x.db").database_url == "sqlite:///./x.db"


def test_masked_target_hides_the_password():
    from app.db.base import _masked_target

    masked = _masked_target("postgresql+psycopg://user:supersecret@host:5432/db")
    assert "supersecret" not in masked
    assert "password length 11" in masked
    assert "user@host:5432/db" in masked
