import os

import pytest

from app import db


@pytest.fixture
def conn():
    """A clean, throwaway Postgres. Never the real one: it only reads TEST_DATABASE_URL."""
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set")
    with db.connect(url) as connection:
        connection.execute("DROP SCHEMA public CASCADE")
        connection.execute("CREATE SCHEMA public")
        db.migrate(connection)
        yield connection
