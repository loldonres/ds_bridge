from __future__ import annotations

import uuid

import pytest

from app.core.security import (
    TOKEN_PREFIX,
    create_access_token,
    decode_access_token,
    decrypt_text,
    encrypt_text,
    generate_api_token,
    hash_password,
    hash_token,
    verify_password,
    verify_token_hash,
)


def test_generate_api_token_format() -> None:
    token, prefix, token_hash = generate_api_token()
    assert token.startswith(TOKEN_PREFIX)
    assert len(prefix) == 14
    assert prefix == token[:14]
    assert len(token_hash) == 64
    assert token_hash == hash_token(token)
    assert verify_token_hash(token, token_hash)
    assert not verify_token_hash(token + "x", token_hash)


def test_fernet_roundtrip() -> None:
    secret = '{"cookies": [{"name": "session", "value": "abc"}]}'
    encrypted = encrypt_text(secret)
    assert encrypted != secret
    assert decrypt_text(encrypted) == secret


def test_bcrypt_and_jwt() -> None:
    hashed = hash_password("s3cret-pass")
    assert hashed != "s3cret-pass"
    assert verify_password("s3cret-pass", hashed)
    assert not verify_password("wrong", hashed)

    jwt_token = create_access_token("admin-123", expires_minutes=5)
    assert decode_access_token(jwt_token) == "admin-123"
    assert decode_access_token("not-a-jwt") is None
    assert decode_access_token(jwt_token + "tamper") is None


@pytest.mark.asyncio
async def test_admin_login_and_tokens_crud(client, admin_headers) -> None:
    bad = await client.post("/api/admin/login", json={"email": "admin@example.com", "password": "nope"})
    assert bad.status_code == 401

    me = await client.get("/api/admin/me", headers=admin_headers)
    assert me.status_code == 200
    assert me.json()["email"] == "admin@example.com"

    unauth = await client.get("/api/admin/tokens")
    assert unauth.status_code == 401

    name = "tok-" + uuid.uuid4().hex[:6]
    created = await client.post(
        "/api/admin/tokens",
        headers=admin_headers,
        json={"name": name, "rpm_limit": 50, "rpd_limit": 500, "allowed_models": ["deepseek-chat"]},
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["token"].startswith("ds_live_")
    assert body["token_prefix"] == body["token"][:14]
    token_id = body["id"]

    listed = await client.get("/api/admin/tokens", headers=admin_headers)
    assert listed.status_code == 200
    assert listed.json(), "token list must not be empty"
    item = next(t for t in listed.json() if t["id"] == token_id)
    assert item["token_prefix"] == body["token_prefix"]
    assert "token" not in item
    assert body["token"] not in str(listed.json())

    # /v1/models works with the generated key and respects allowed_models
    models = await client.get("/v1/models", headers={"Authorization": f"Bearer {body['token']}"})
    assert models.status_code == 200
    ids = [m["id"] for m in models.json()["data"]]
    assert ids == ["deepseek-chat"]

    # Revoke via PATCH
    patched = await client.patch(
        f"/api/admin/tokens/{token_id}", headers=admin_headers, json={"is_active": False}
    )
    assert patched.status_code == 200
    assert patched.json()["is_active"] is False

    denied = await client.get("/v1/models", headers={"Authorization": f"Bearer {body['token']}"})
    assert denied.status_code == 401
    assert denied.json()["error"]["code"] == "invalid_api_key"

    deleted = await client.delete(f"/api/admin/tokens/{token_id}", headers=admin_headers)
    assert deleted.status_code == 204
    missing = await client.delete(f"/api/admin/tokens/{token_id}", headers=admin_headers)
    assert missing.status_code == 404


@pytest.mark.asyncio
async def test_v1_rejects_bad_authorization(client) -> None:
    no_header = await client.get("/v1/models")
    assert no_header.status_code == 401

    bad_header = await client.get("/v1/models", headers={"Authorization": "Bearer ds_live_wrongwrongwrong"})
    assert bad_header.status_code == 401
    payload = bad_header.json()
    assert payload["error"]["type"] == "invalid_request_error"
    assert payload["error"]["code"] == "invalid_api_key"
