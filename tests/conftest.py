"""Keep local deployment credentials out of the test environment."""

import pytest


@pytest.fixture(autouse=True)
def isolate_migration_token(monkeypatch):
    # Tests requiring authentication explicitly set their own test token.
    # Never inherit a token exported for the running Docker deployment.
    monkeypatch.delenv("MIGRATION_TOKEN", raising=False)
