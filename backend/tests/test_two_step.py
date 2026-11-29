"""P-17 two-step sign-in (authenticator app), approved 2026-11-29."""
import time

from fastapi.testclient import TestClient

from app import totp
from app.config import get_settings
from app.main import app
from tests.conftest import make_user

PW = "correct horse battery"


def test_rfc6238_vector():
    # RFC 6238 appendix B, SHA-1 secret "12345678901234567890", T=59 -> 94287082 (8 digits); 6-digit = 287082
    import base64
    secret = base64.b32encode(b"12345678901234567890").decode()
    assert totp.now_code(secret, at=59) == "287082"
    assert totp.verify(secret, "287082", None, at=59) == 1
    assert totp.verify(secret, "287082", 1, at=59) is None          # no replay


def turn_on(c):
    s = c.post("/api/me/two-step/setup").json()
    assert s["uri"].startswith("otpauth://totp/Astris:") and "<svg" in s["qr_svg"]
    assert c.post("/api/me/two-step/enable", json={"code": "000000" if totp.now_code(s["secret"]) != "000000" else "111111"}).status_code == 422
    r = c.post("/api/me/two-step/enable", json={"code": totp.now_code(s["secret"])})
    assert r.status_code == 200
    return s["secret"], r.json()["recovery_codes"]


def login(email, **kw):
    c = TestClient(app)
    return c, c.post("/api/auth/login", json={"email": email, "password": PW, **kw})


def test_login_needs_code_once_on_and_recovery_codes_work_once():
    a = make_user("a")
    secret, codes = turn_on(a)
    assert len(codes) == 8 and a.get("/api/me/two-step").json()["enabled"] is True
    email = a.me["email"]
    _, r = login(email)
    assert r.status_code == 401 and r.json()["detail"] == "code_required"
    _, r = login(email, code="123456" if totp.now_code(secret) != "123456" else "654321")
    assert r.status_code == 401 and r.json()["detail"] == "Wrong code"
    _, r = login(email, code=codes[0])
    assert r.status_code == 200
    _, r = login(email, code=codes[0])                     # used up
    assert r.status_code == 401
    assert a.get("/api/me/two-step").json()["recovery_left"] == 7


def test_too_many_wrong_codes_locks_for_a_while():
    a = make_user("a")
    secret, _ = turn_on(a)
    wrong = "000000" if totp.now_code(secret) != "000000" else "111111"
    for _ in range(5):
        assert login(a.me["email"], code=wrong)[1].status_code == 401
    r = login(a.me["email"], code=totp.now_code(secret, time.time() + 30))[1]
    assert r.status_code == 429


def test_turn_off_needs_password_and_code():
    a = make_user("a")
    secret, codes = turn_on(a)
    assert a.post("/api/me/two-step/disable", json={"password": "nope", "code": codes[1]}).status_code == 403
    assert a.post("/api/me/two-step/disable", json={"password": PW, "code": codes[1]}).status_code == 204
    assert login(a.me["email"])[1].status_code == 200


def test_admin_actions_need_two_step(monkeypatch):
    monkeypatch.setattr(get_settings(), "admin_requires_two_step", True)
    a = make_user("admin")
    assert a.get("/api/server").json()["two_step_needed"] is True
    r = a.post("/api/server/backups")
    assert r.status_code == 403 and "two-step" in r.json()["detail"]
    turn_on(a)
    assert a.get("/api/server").json()["two_step_needed"] is False
    assert a.post("/api/server/backups").status_code == 201
