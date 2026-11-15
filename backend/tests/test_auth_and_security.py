from __future__ import annotations

from fastapi.testclient import TestClient

from .conftest import ADMIN


def test_health_and_docs(client):
    assert client.get("/api/health").json()["database"] is True
    assert client.get("/docs").status_code == 200
    paths = client.get("/openapi.json").json()["paths"]
    for expected in ("/api/agents", "/api/workflows", "/api/documents", "/api/approvals", "/api/odoo/status"):
        assert expected in paths


def test_setup_is_one_time_only(client):
    assert client.get("/api/auth/setup-status").json() == {"needs_setup": False}
    r = client.post("/api/auth/setup", json={"username": "intruder", "password": "Another-Passw0rd"})
    assert r.status_code == 409


def test_session_cookie_is_httponly_and_me_hides_hash(client):
    r = client.post("/api/auth/login", json={"username": ADMIN["username"], "password": ADMIN["password"]})
    assert r.status_code == 200
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    me = client.get("/api/auth/me").json()
    assert me["role"] == "admin"
    assert "password" not in str(me).lower()


def test_every_data_route_needs_a_session(client):
    anon = TestClient(client.app)
    for path in ("/api/agents", "/api/workflows", "/api/tasks", "/api/documents", "/api/approvals",
                 "/api/odoo/status", "/api/finance/summary", "/api/dashboard", "/api/settings", "/api/users",
                 "/api/audit", "/api/reports", "/api/conversations", "/api/network"):
        assert anon.get(path).status_code == 401, path


def test_wrong_password_is_generic_and_locks_after_five(client):
    client.post("/api/users", json={"username": "locky", "password": "Lock-Passw0rd-1", "role": "viewer"})
    anon = TestClient(client.app)
    unknown = anon.post("/api/auth/login", json={"username": "nobody", "password": "x"})
    wrong = anon.post("/api/auth/login", json={"username": "locky", "password": "x"})
    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json() == wrong.json()  # no username enumeration
    for _ in range(4):
        anon.post("/api/auth/login", json={"username": "locky", "password": "x"})
    locked = anon.post("/api/auth/login", json={"username": "locky", "password": "Lock-Passw0rd-1"})
    assert locked.status_code == 429


def test_weak_passwords_rejected(client):
    for bad in ("short1", "onlyletterslong", "12345678901"):
        r = client.post("/api/users", json={"username": "weak", "password": bad})
        assert r.status_code == 422, bad


def test_roles_viewer_cannot_write_operator_cannot_admin(client):
    client.post("/api/users", json={"username": "viewer1", "password": "View-Passw0rd-1", "role": "viewer"})
    client.post("/api/users", json={"username": "oper1", "password": "Oper-Passw0rd-1", "role": "operator"})
    viewer = TestClient(client.app)
    assert viewer.post("/api/auth/login", json={"username": "viewer1", "password": "View-Passw0rd-1"}).status_code == 200
    assert viewer.get("/api/agents").status_code == 200
    assert viewer.post("/api/conversations", json={"title": "x"}).status_code == 403
    assert viewer.get("/api/users").status_code == 403
    assert viewer.get("/api/audit").status_code == 403
    oper = TestClient(client.app)
    assert oper.post("/api/auth/login", json={"username": "oper1", "password": "Oper-Passw0rd-1"}).status_code == 200
    assert oper.post("/api/conversations", json={"title": "x"}).status_code == 201
    assert oper.patch("/api/agents/finance", json={"enabled": False}).status_code == 403
    assert oper.post("/api/odoo/mode", json={"mode": "mock"}).status_code == 403


def test_last_admin_cannot_be_demoted_or_disabled(client):
    me = client.get("/api/auth/me").json()
    assert client.patch(f"/api/users/{me['id']}", json={"role": "viewer"}).status_code == 409
    assert client.patch(f"/api/users/{me['id']}", json={"is_active": False}).status_code == 409


def test_cross_site_post_is_blocked(client):
    r = client.post("/api/conversations", json={"title": "x"}, headers={"Origin": "http://evil.example"})
    assert r.status_code == 403
    ok = client.post("/api/conversations", json={"title": "x"}, headers={"Origin": "http://localhost:3000"})
    assert ok.status_code == 201


def test_security_headers(client):
    r = client.get("/api/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"


def test_validation_errors_do_not_echo_input(client):
    r = client.post("/api/auth/login", json={"username": "a" * 500, "password": "SuperSecretValue123"})
    assert r.status_code == 422
    assert "SuperSecretValue123" not in r.text


def test_settings_expose_flags_not_secrets(client):
    from app.config import get_settings

    body = client.get("/api/settings").text
    assert get_settings().secret_key.get_secret_value() not in body
    providers = client.get("/api/settings").json()["providers"]
    assert {p["name"] for p in providers} == {"anthropic", "openai"}
    assert all(p["configured"] is False for p in providers)


def test_audit_trail_records_and_redacts(client):
    logs = client.get("/api/audit?limit=200").json()
    actions = {entry["action"] for entry in logs}
    assert {"auth.setup", "auth.login", "auth.login_failed", "user.created"} <= actions
    assert ADMIN["password"] not in str(logs)
    assert "Lock-Passw0rd-1" not in str(logs)


def test_redact_helper():
    from app.security import redact

    out = redact({"api_key": "sk-abcdef123456", "nested": {"Password": "x", "ok": "v"},
                  "text": "Authorization: Bearer abcdefghijklmnop"})
    assert out["api_key"] == "***" and out["nested"]["Password"] == "***" and out["nested"]["ok"] == "v"
    assert "abcdefghijklmnop" not in out["text"]


def test_websocket_requires_session_and_allowed_origin(client):
    import pytest
    from starlette.websockets import WebSocketDisconnect

    anon = TestClient(client.app)
    with pytest.raises(WebSocketDisconnect):
        with anon.websocket_connect("/ws"):
            pass
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws", headers={"Origin": "http://evil.example"}):
            pass
    with client.websocket_connect("/ws", headers={"Origin": "http://localhost:3000"}) as ws:
        hello = ws.receive_json()
        assert hello["type"] == "hello" and hello["user"] == "admin"
        ws.send_text("ping")
        assert ws.receive_json()["type"] == "pong"


def test_password_change_ends_older_sessions(client):
    """A stolen session must not survive the victim changing the password (or an admin resetting it)."""
    client.post("/api/users", json={"username": "rotator", "password": "Rotate-Passw0rd-1", "role": "operator"})
    user = TestClient(client.app)
    elsewhere = TestClient(client.app)  # the same account signed in on another device
    for c in (user, elsewhere):
        assert c.post("/api/auth/login", json={"username": "rotator", "password": "Rotate-Passw0rd-1"}).status_code == 200
    assert elsewhere.get("/api/auth/me").status_code == 200

    r = user.post("/api/auth/change-password",
                  json={"current_password": "Rotate-Passw0rd-1", "new_password": "Rotate-Passw0rd-2"})
    assert r.status_code == 200
    assert user.get("/api/auth/me").status_code == 200        # this browser got a fresh session
    assert elsewhere.get("/api/auth/me").status_code == 401   # the older session is gone

    uid = user.get("/api/auth/me").json()["id"]
    assert client.patch(f"/api/users/{uid}", json={"password": "Rotate-Passw0rd-3"}).status_code == 200
    assert user.get("/api/auth/me").status_code == 401        # an admin reset ends it too
    assert user.post("/api/auth/login", json={"username": "rotator", "password": "Rotate-Passw0rd-3"}).status_code == 200


def test_two_simultaneous_approvals_execute_only_once(client):
    """Two clicks / two admins at the same moment: exactly one decision wins, the other gets 409."""
    import asyncio

    from fastapi import HTTPException
    from sqlalchemy import select

    from app.api.approvals import _claim
    from app.db import get_sessionmaker
    from app.models import Approval, User

    async def scenario():
        maker = get_sessionmaker()
        async with maker() as db:
            admin = (await db.execute(select(User).where(User.role == "admin"))).scalars().first()
            approval = Approval(requested_by_agent="finance", action_type="financial_transaction",
                                title="Race test", summary="Pay vendor", status="pending")
            db.add(approval)
            await db.commit()
            approval_id = approval.id

        async def decide(new_status):
            async with maker() as db:
                try:
                    await _claim(db, approval_id, new_status, admin, "")
                    await db.commit()
                    return new_status
                except HTTPException as exc:
                    return exc.status_code

        outcomes = await asyncio.gather(decide("approved"), decide("rejected"), decide("approved"))
        async with maker() as db:
            final = (await db.get(Approval, approval_id)).status
        return outcomes, final

    outcomes, final = asyncio.run(scenario())
    winners = [o for o in outcomes if o != 409]
    assert len(winners) == 1 and outcomes.count(409) == 2, outcomes
    assert final == winners[0]
