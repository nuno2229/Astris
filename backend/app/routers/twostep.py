"""Two-step sign-in (P-17, PO approved 2026-11-29): an authenticator app code after the password. Optional for
everyone; the server admin must turn it on before using server admin actions (backups, restore, wipe, settings)."""
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import text

from app import audit, totp
from app.crypto import decrypt_text, encrypt_text
from app.deps import DB, User

router = APIRouter(prefix="/api", tags=["two-step"])
MAX_FAILURES = 5
LOCK = timedelta(minutes=5)


class TwoStepState(BaseModel):
    enabled: bool
    recovery_left: int = 0
    required: bool = False          # you're the server admin


class SetupOut(BaseModel):
    secret: str
    uri: str
    qr_svg: str


class CodeIn(BaseModel):
    code: str = Field(min_length=6, max_length=20)


class EnabledOut(BaseModel):
    recovery_codes: list[str]       # shown once


class DisableIn(BaseModel):
    password: str = Field(min_length=1, max_length=200)
    code: str = Field(min_length=6, max_length=20)


def _row(db, uid):
    return db.execute(text("SELECT * FROM user_totp WHERE user_id = :u"), {"u": uid}).first()


def is_enabled(db, uid) -> bool:
    """Caller has bound app.user_id = uid."""
    return bool(db.execute(text("SELECT 1 FROM user_totp WHERE user_id = :u AND enabled_at IS NOT NULL"), {"u": uid}).first())


def check(db, uid, code: str) -> bool:
    """Second step for uid (caller has bound app.user_id = uid). Accepts an app code or an unused recovery code.
    Counts failures and locks for a few minutes after too many."""
    r = _row(db, uid)
    if r is None or r.enabled_at is None:
        return True
    now = datetime.now(timezone.utc)
    if r.locked_until and r.locked_until > now:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many wrong codes. Wait a few minutes and try again.")
    secret = decrypt_text(r.secret, f"totp:{uid}")
    step = totp.verify(secret, code, r.last_step)
    if step is not None:
        db.execute(text("UPDATE user_totp SET last_step = :s, failures = 0, locked_until = NULL WHERE user_id = :u"), {"s": step, "u": uid})
        return True
    h = totp.hash_code(code)
    if h in (r.recovery or []):
        db.execute(text("UPDATE user_totp SET recovery = array_remove(recovery, :h), failures = 0 WHERE user_id = :u"), {"h": h, "u": uid})
        audit.log(db, uid, "auth.recovery_code", "user", "Signed in with a recovery code")
        return True
    fails = r.failures + 1
    db.execute(text("UPDATE user_totp SET failures = :f, locked_until = :l WHERE user_id = :u"),
               {"f": 0 if fails >= MAX_FAILURES else fails, "l": now + LOCK if fails >= MAX_FAILURES else None, "u": uid})
    return False


@router.get("/me/two-step", response_model=TwoStepState)
def state(user: User, db: DB):
    r = _row(db, user.id)
    admin = bool(db.execute(text("SELECT is_server_admin FROM users WHERE id = :u"), {"u": user.id}).scalar())
    return TwoStepState(enabled=bool(r and r.enabled_at), recovery_left=len(r.recovery) if r and r.enabled_at else 0, required=admin)


@router.post("/me/two-step/setup", response_model=SetupOut)
def setup(user: User, db: DB):
    """Start (or restart) setting up: a new secret to add to your authenticator app. Not active until confirmed."""
    r = _row(db, user.id)
    if r and r.enabled_at:
        raise HTTPException(status.HTTP_409_CONFLICT, "Two-step sign-in is already on. Turn it off first to set it up again.")
    secret = totp.new_secret()
    db.execute(text("""INSERT INTO user_totp (user_id, secret) VALUES (:u, :s)
                       ON CONFLICT (user_id) DO UPDATE SET secret = EXCLUDED.secret, enabled_at = NULL, recovery = '{}',
                           last_step = NULL, failures = 0, locked_until = NULL"""),
               {"u": user.id, "s": encrypt_text(secret, f"totp:{user.id}")})
    email = db.execute(text("SELECT email FROM users WHERE id = :u"), {"u": user.id}).scalar_one()
    u = totp.uri(secret, email)
    return SetupOut(secret=secret, uri=u, qr_svg=totp.qr_svg(u))


@router.post("/me/two-step/enable", response_model=EnabledOut)
def enable(body: CodeIn, user: User, db: DB):
    r = _row(db, user.id)
    if r is None or r.enabled_at:
        raise HTTPException(status.HTTP_409_CONFLICT, "Start the setup first")
    step = totp.verify(decrypt_text(r.secret, f"totp:{user.id}"), body.code, None)
    if step is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "That code didn't match. Check the time on your phone and try the newest code.")
    codes = totp.recovery_codes()
    db.execute(text("UPDATE user_totp SET enabled_at = now(), last_step = :s, recovery = :r WHERE user_id = :u"),
               {"s": step, "r": [totp.hash_code(c) for c in codes], "u": user.id})
    audit.log(db, user.id, "auth.two_step_on", "user", "Turned on two-step sign-in")
    return EnabledOut(recovery_codes=codes)


@router.post("/me/two-step/recovery", response_model=EnabledOut)
def new_recovery(body: CodeIn, user: User, db: DB):
    if not is_enabled(db, user.id) or not check(db, user.id, body.code):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "That code didn't match")
    codes = totp.recovery_codes()
    db.execute(text("UPDATE user_totp SET recovery = :r WHERE user_id = :u"), {"r": [totp.hash_code(c) for c in codes], "u": user.id})
    audit.log(db, user.id, "auth.recovery_new", "user", "Made new recovery codes")
    return EnabledOut(recovery_codes=codes)


@router.post("/me/two-step/disable", status_code=204)
def disable(body: DisableIn, user: User, db: DB):
    from app.routers.data import check_password
    check_password(db, user, body.password)
    if not check(db, user.id, body.code):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "That code didn't match")
    db.execute(text("DELETE FROM user_totp WHERE user_id = :u"), {"u": user.id})
    audit.log(db, user.id, "auth.two_step_off", "user", "Turned off two-step sign-in")
