"""The API must not start with a signing key that is public in this repository."""

import pytest
from pydantic import ValidationError

from app.config import Settings


@pytest.fixture
def load(monkeypatch):
    def build(**env):
        for key in ("JWT_SECRET", "APP_ENV"):
            monkeypatch.delenv(key, raising=False)
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        return Settings(_env_file=None)

    return build


@pytest.mark.parametrize("env", [{}, {"JWT_SECRET": ""}, {"JWT_SECRET": "dev-only-change-me"}])
def test_missing_or_public_secret_is_refused(load, env):
    with pytest.raises(ValidationError, match="JWT_SECRET"):
        load(**env)


def test_public_secret_is_allowed_in_explicit_development(load):
    assert load(JWT_SECRET="dev-only-change-me", APP_ENV="development").jwt_secret == "dev-only-change-me"


def test_private_secret_is_accepted(load):
    assert load(JWT_SECRET="a-private-value").jwt_secret == "a-private-value"
