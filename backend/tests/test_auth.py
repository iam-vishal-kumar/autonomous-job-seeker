from datetime import timedelta

import jwt
from sqlalchemy import update

from app.core.config import get_settings
from app.core.db import session_scope
from app.core.redis import get_redis
from app.core.security import create_access_token, now
from app.models import RefreshToken, Role, User

LOGIN = "/api/v1/auth/login"
REFRESH = "/api/v1/auth/refresh"


def test_register_login_and_me(user, client):
    assert user("GET", "/users/me", 200)["email"] == user.email
    response = client.post(LOGIN, json={"email": user.email.upper(), "password": user.password})
    assert response.status_code == 200
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/api/v1/auth" in cookie
    assert "refresh" not in response.text


def test_password_is_hashed_with_argon2(user):
    with session_scope() as db:
        stored = db.get(User, user.id).password_hash
    assert stored.startswith("$argon2id$") and user.password not in stored


def test_wrong_password_and_unknown_user_look_the_same(user, client):
    wrong = client.post(LOGIN, json={"email": user.email, "password": "not-this-1"})
    unknown = client.post(LOGIN, json={"email": "nobody@example.com", "password": "not-this-1"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["error"]["message"] == unknown.json()["error"]["message"]


def test_duplicate_and_weak_registration(user, client):
    body = {"email": user.email, "password": "another-pass-1", "full_name": "X"}
    assert client.post("/api/v1/auth/register", json=body).json()["error"]["code"] == "email_taken"
    weak = client.post(
        "/api/v1/auth/register", json={"email": "a@example.com", "password": "short", "full_name": "X"}
    )
    assert weak.status_code == 422 and "short" not in weak.text  # the password is never echoed


def test_role_cannot_be_chosen_at_sign_up(client):
    body = {"email": "a@example.com", "password": "long-enough-1", "full_name": "X", "role": "admin"}
    assert client.post("/api/v1/auth/register", json=body).status_code == 422


def test_refresh_rotates_and_reuse_closes_the_session(user):
    old = user.http.cookies["careersync_refresh"]
    assert user.http.post(REFRESH).status_code == 200
    new = user.http.cookies["careersync_refresh"]
    assert new != old
    with session_scope() as db:  # the old token was swapped a minute ago
        db.execute(
            update(RefreshToken)
            .where(RefreshToken.revoked_at.is_not(None))
            .values(revoked_at=now() - timedelta(minutes=1))
        )
    user.http.cookies.clear()
    stolen = user.http.post(REFRESH, headers={"Cookie": f"careersync_refresh={old}"})
    assert stolen.status_code == 401
    victim = user.http.post(REFRESH, headers={"Cookie": f"careersync_refresh={new}"})
    assert victim.status_code == 401, "the whole session must be closed after reuse"


def test_two_tabs_refreshing_together_stay_signed_in(user):
    old = user.http.cookies["careersync_refresh"]
    assert user.http.post(REFRESH).status_code == 200
    user.http.cookies.clear()
    assert user.http.post(REFRESH, headers={"Cookie": f"careersync_refresh={old}"}).status_code == 200


def test_logout_ends_the_session(user):
    token = user.http.cookies["careersync_refresh"]
    assert user.http.post("/api/v1/auth/logout").status_code == 204
    user.http.cookies.clear()
    assert user.http.post(REFRESH, headers={"Cookie": f"careersync_refresh={token}"}).status_code == 401


def test_cookie_routes_refuse_other_origins(user):
    assert user.http.post(REFRESH, headers={"Origin": "https://evil.example"}).status_code == 403
    assert user.http.post(REFRESH, headers={"Origin": "http://localhost:3000"}).status_code == 200


def test_access_token_must_be_ours_and_valid(user, client):
    secret = get_settings().jwt_secret
    claims = {
        "iss": "careersync",
        "aud": "careersync-api",
        "sub": str(user.id),
        "iat": now(),
        "exp": now() + timedelta(minutes=5),
    }
    bad = [
        None,
        "nonsense",
        jwt.encode(claims, "x" * 40, algorithm="HS256"),
        jwt.encode(claims | {"exp": now() - timedelta(seconds=5)}, secret, algorithm="HS256"),
        jwt.encode(claims | {"aud": "mcp:profile"}, secret, algorithm="HS256"),
        jwt.encode(claims, None, algorithm="none"),
    ]
    for token in bad:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        assert client.get("/api/v1/users/me", headers=headers).status_code == 401


def test_change_password_signs_out_everywhere(user, client):
    user(
        "POST",
        "/users/me/password",
        403,
        json={"current_password": "wrong", "new_password": "brand-new-pass-2"},
    )
    user(
        "POST",
        "/users/me/password",
        204,
        json={"current_password": user.password, "new_password": "brand-new-pass-2"},
    )
    assert user.http.post(REFRESH).status_code == 401
    assert client.post(LOGIN, json={"email": user.email, "password": "brand-new-pass-2"}).status_code == 200


def test_login_is_rate_limited(client):
    codes = [
        client.post(LOGIN, json={"email": "a@example.com", "password": "wrong-pass-1"}).status_code
        for _ in range(12)
    ]
    assert codes[:10] == [401] * 10 and codes[-1] == 429


def test_admin_routes(user, other):
    user("GET", "/users", 403)
    user("GET", "/agents/dead-letters", 403)
    user("PATCH", "/mcp/servers/profile", 403, json={"enabled": False})
    with session_scope() as db:
        db.get(User, user.id).role = Role.ADMIN
    assert user("GET", "/users", 200)["total"] == 2
    user("PATCH", f"/users/{other.id}", 200, json={"is_active": False})
    other("GET", "/users/me", 401)  # the still-valid access token stops working at once
    user("PATCH", f"/users/{user.id}", 409, json={"is_active": False})


def test_role_claim_in_a_token_is_not_trusted(user):
    token, _ = create_access_token(user.id, "admin")
    user("GET", "/users", 403, headers={"Authorization": f"Bearer {token}"})


def test_delete_account_removes_data(seeker):
    seeker("POST", "/users/me/delete", 403, json={"password": "wrong"})
    seeker("POST", "/users/me/delete", 204, json={"password": seeker.password})
    seeker("GET", "/users/me", 401)
    with session_scope() as db:
        assert db.get(User, seeker.id) is None


def test_errors_and_headers(client):
    response = client.get("/api/v1/nope", headers={"X-Request-ID": "abcdef123456"})
    assert response.status_code == 404 and response.json()["error"]["request_id"] == "abcdef123456"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert client.get("/api/health").json() == {"status": "ok"}
    assert client.get("/api/ready").json()["checks"] == {"database": "ok", "redis": "ok"}
    allowed = client.options(
        LOGIN, headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"}
    )
    assert "access-control-allow-origin" not in allowed.headers


def test_rate_limit_survives_a_redis_outage(client, monkeypatch):
    import redis

    def down(*_, **__):
        raise redis.ConnectionError

    monkeypatch.setattr(get_redis(), "pipeline", down)
    codes = {
        client.post(LOGIN, json={"email": "a@example.com", "password": "wrong-pass-1"}).status_code
        for _ in range(12)
    }
    assert codes == {401, 429}


def test_reloading_does_not_use_up_sign_in_attempts(user, monkeypatch):
    monkeypatch.setattr(get_settings(), "auth_rate_limit_per_minute", 3)
    for _ in range(12):
        assert user.http.post("/api/v1/auth/refresh").status_code == 200
    codes = [
        user.http.post("/api/v1/auth/login", json={"email": user.email, "password": "wrong"}).status_code
        for _ in range(5)
    ]
    assert codes[0] == 401 and codes[-1] == 429
