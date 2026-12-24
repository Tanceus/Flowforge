"""Authentication."""

from datetime import datetime, timedelta, timezone

import jwt

from tests.conftest import auth


def test_register_and_receive_token(client):
    response = client.post("/auth/register", json={"email": "New.User@Example.com", "password": "password123"})
    assert response.status_code == 201
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["access_token"]
    assert body["user"]["email"] == "new.user@example.com"
    assert "password" not in body["user"]


def test_register_duplicate_email(client, user_a):
    response = client.post("/auth/register", json={"email": "ada@example.com", "password": "password123"})
    assert response.status_code == 409


def test_register_invalid_email(client):
    response = client.post("/auth/register", json={"email": "not-an-email", "password": "password123"})
    assert response.status_code == 422


def test_register_short_password(client):
    response = client.post("/auth/register", json={"email": "short@example.com", "password": "short"})
    assert response.status_code == 422


def test_register_rejects_very_long_password(client):
    response = client.post("/auth/register", json={"email": "long@example.com", "password": "x" * 80})
    assert response.status_code == 422


def test_login_success(client, user_a):
    response = client.post("/auth/login", json={"email": "Ada@Example.com", "password": "password123"})
    assert response.status_code == 200
    assert response.json()["user"]["email"] == "ada@example.com"


def test_login_wrong_password(client, user_a):
    response = client.post("/auth/login", json={"email": "ada@example.com", "password": "wrong-password"})
    assert response.status_code == 401


def test_login_unknown_email(client):
    response = client.post("/auth/login", json={"email": "missing@example.com", "password": "password123"})
    assert response.status_code == 401


def test_me_returns_current_user(client, user_a):
    response = client.get("/auth/me", headers=auth(user_a))
    assert response.status_code == 200
    assert response.json()["id"] == user_a["user"]["id"]


def test_me_requires_token(client):
    response = client.get("/auth/me")
    assert response.status_code == 401


def test_me_rejects_bad_token(client):
    response = client.get("/auth/me", headers={"Authorization": "Bearer not-a-token"})
    assert response.status_code == 401


def test_me_rejects_expired_token(client, user_a):
    token = jwt.encode(
        {"sub": user_a["user"]["id"], "exp": datetime.now(timezone.utc) - timedelta(minutes=1)},
        "test-secret-not-for-production",
        algorithm="HS256",
    )
    response = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


def test_password_is_not_in_the_user_payload(client, user_a):
    assert "password_hash" not in user_a["user"]
    me = client.get("/auth/me", headers=auth(user_a))
    assert "password" not in me.text


def test_register_limits_password_bytes_not_characters(client):
    # 19 characters, 76 bytes. bcrypt only reads the first 72 bytes.
    response = client.post("/auth/register", json={"email": "emoji@example.com", "password": "\U0001f600" * 19})
    assert response.status_code == 422


def test_login_rejects_extra_text_after_72_bytes(client):
    password = "\U0001f600" * 18
    account = {"email": "emoji@example.com", "password": password}
    assert client.post("/auth/register", json=account).status_code == 201
    assert client.post("/auth/login", json=account).status_code == 200
    wrong = {**account, "password": password + "extra"}
    assert client.post("/auth/login", json=wrong).status_code == 401
