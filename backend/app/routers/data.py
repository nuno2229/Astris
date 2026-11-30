"""Your data (v0.3.0, PO 2026-11-29): delete a household, delete imported transactions, and for the server admin
back up / download / restore / delete backups and wipe the server. Every destructive action needs a typed
confirmation; server-wide ones also need the admin's password, and a backup is taken first."""
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import text

from app import audit, backup
from app.deps import DB, User, not_found
from app.routers.admin import _require_admin

router = APIRouter(prefix="/api", tags=["data"])
log = logging.getLogger("astris.data")
MAX_RESTORE = 512 * 1024 * 1024


def check_password(db: DB, user, password: str) -> None:
    from app.security import verify_password
    email = db.execute(text("SELECT email FROM users WHERE id = :u"), {"u": user.id}).scalar_one()
    row = db.execute(text("SELECT * FROM auth_login_lookup(:e)"), {"e": email}).first()
    if not verify_password(password, row.password_hash if row else None):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Wrong password")


def _confirm(given: str, expected: str) -> None:
    if (given or "").strip() != expected:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Type {expected} to confirm")


# ---------- household ----------

class DeleteHouseholdIn(BaseModel):
    confirm: str = Field(max_length=100)          # the household's name


@router.post("/households/{hid}/delete", status_code=204)
def delete_household(hid: UUID, body: DeleteHouseholdIn, user: User, db: DB):
    """Owner only. Removes the household, its budgets, goals, lists, pantry, settings and shares. Everyone's own
    accounts and transactions stay with them."""
    from app.routers.households import my_role
    if my_role(db, hid) != "owner":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the household owner can delete it")
    name = db.execute(text("SELECT name FROM households WHERE id = :h"), {"h": hid}).scalar_one()
    _confirm(body.confirm, name)
    audit.log(db, user.id, "household.delete", "household", f"Deleted household {name}")
    db.execute(text("DELETE FROM households WHERE id = :h"), {"h": hid})


# ---------- imports ----------

class DeleteImportsIn(BaseModel):
    confirm: str = Field(max_length=20)           # "DELETE"
    account_id: UUID | None = None                # one account, or all of yours


class DeleteImportsOut(BaseModel):
    transactions: int
    imports: int


@router.post("/me/imports/delete", response_model=DeleteImportsOut)
def delete_imports(body: DeleteImportsIn, user: User, db: DB):
    """Remove every transaction that came from a statement on your accounts (or one account). Things you added by
    hand, cash wallets and your accounts themselves stay."""
    _confirm(body.confirm, "DELETE")
    if body.account_id:
        from app.routers.accounts import require_own_account
        require_own_account(db, user, body.account_id)
    accs = [r[0] for r in db.execute(text("""SELECT id FROM accounts WHERE owner_user_id = :u
                                                AND (CAST(:a AS uuid) IS NULL OR id = CAST(:a AS uuid))"""),
                                     {"u": user.id, "a": str(body.account_id) if body.account_id else None})]
    n_tx = db.execute(text("SELECT count(*) FROM transactions WHERE account_id = ANY(:a) AND import_batch_id IS NOT NULL"),
                      {"a": accs}).scalar_one()
    n_b = db.execute(text("DELETE FROM import_batches WHERE account_id = ANY(:a)"), {"a": accs}).rowcount
    db.execute(text("""DELETE FROM import_runs r WHERE r.user_id = :u
                        AND NOT EXISTS (SELECT 1 FROM import_batches b WHERE b.run_id = r.id)"""), {"u": user.id})
    from app.recurring import detect
    for a in accs:
        detect(db, user.id, a)
    audit.log(db, user.id, "import.delete_all", "import", f"Deleted {n_tx} imported transactions from {n_b} imports",
              after={"transactions": n_tx, "imports": n_b, "account_id": body.account_id})
    return DeleteImportsOut(transactions=n_tx, imports=n_b)


# ---------- server: backups, restore, wipe (server admin) ----------

class PasswordConfirm(BaseModel):
    password: str = Field(min_length=1, max_length=200)
    confirm: str = Field(default="", max_length=20)


@router.post("/server/backups/{name}/download")
def download_backup(name: str, body: PasswordConfirm, user: User, db: DB):
    """A whole-server backup holds everyone's data, so only the server admin, with their password, can download it
    (PO 2026-11-29; was server-only before)."""
    _require_admin(db, user)
    check_password(db, user, body.password)
    try:
        p = backup.resolve(name)
    except FileNotFoundError:
        raise not_found("Backup not found")
    audit.log(db, user.id, "server.backup_download", "server", f"Downloaded backup {p.name}")
    return Response(p.read_bytes(), media_type="application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="{p.name}"', "Cache-Control": "no-store"})


@router.delete("/server/backups/{name}", status_code=204)
def delete_backup(name: str, user: User, db: DB):
    _require_admin(db, user)
    try:
        p = backup.resolve(name)
    except FileNotFoundError:
        raise not_found("Backup not found")
    p.unlink()
    audit.log(db, user.id, "server.backup_delete", "server", f"Deleted backup {p.name}")


@router.post("/server/backups/delete-all")
def delete_all_backups(body: PasswordConfirm, user: User, db: DB):
    _require_admin(db, user)
    _confirm(body.confirm, "DELETE")
    check_password(db, user, body.password)
    n = 0
    for b in backup.list_backups():
        backup.resolve(b["name"]).unlink(missing_ok=True)
        n += 1
    audit.log(db, user.id, "server.backup_delete_all", "server", f"Deleted all {n} backups")
    return {"deleted": n}


def _release(db) -> None:
    """Commit and end this request's own transaction (the request session then has nothing left to do)."""
    db.commit()
    db.close()


def _restore_job(path: Path, passphrase: str | None) -> bool:
    try:
        m = backup.restore(path, passphrase)
        log.warning("restored backup %s from %s", path.name, m.get("created_at"))
        return True
    except Exception:
        log.exception("restore of %s failed", path.name)
        return False


def _wipe_job() -> bool:
    import psycopg
    try:
        with psycopg.connect(backup._dsn()) as conn, conn.cursor() as cur:
            tables = [t for t in backup._tables(cur) if t != "server_settings"]
            cur.execute("TRUNCATE " + ", ".join(f'public."{t}"' for t in tables) + " CASCADE")
            cur.execute("UPDATE server_settings SET registration_open = true")
            conn.commit()
        log.warning("server wiped")
        return True
    except Exception:
        log.exception("wipe failed")
        return False


@router.post("/server/restore", status_code=202)
async def restore_backup(user: User, db: DB, file: Annotated[UploadFile, File()],
                         password: Annotated[str, Form(max_length=200)], confirm: Annotated[str, Form(max_length=20)],
                         passphrase: Annotated[str | None, Form(max_length=500)] = None):
    """Replace ALL data on this server with an uploaded backup. A backup of the current data is taken first.
    Everyone is signed out; sign in with the accounts from the backup."""
    _require_admin(db, user)
    _confirm(confirm, "RESTORE")
    check_password(db, user, password)
    raw = await file.read(MAX_RESTORE + 1)
    if len(raw) > MAX_RESTORE:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "That file is too large for a backup")
    if not (raw.startswith(backup.MAGIC) or raw.startswith(b"PK")):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "That isn't an Astris backup file")
    if raw.startswith(b"PK"):           # check it reads before touching anything
        import io
        import json
        import zipfile
        try:
            m = json.loads(zipfile.ZipFile(io.BytesIO(raw)).read("manifest.json"))
            assert m.get("format") == 1
        except Exception:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "That isn't an Astris backup file")
    else:
        try:
            backup.decrypt(raw, passphrase or backup.get_settings().backup_passphrase)
        except Exception:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Couldn't open that backup: wrong passphrase?")
    await run_in_threadpool(backup.create, "pre-restore")
    name = f"astris-{datetime.now():%Y%m%d-%H%M%S}-uploaded.astrisbak" + (".enc" if raw.startswith(backup.MAGIC) else "")
    path = backup.backup_dir() / name
    path.write_bytes(raw)
    path.chmod(0o600)
    audit.log(db, user.id, "server.restore", "server", f"Restoring backup {file.filename or name}")
    _release(db)                       # our own transaction must not hold locks while tables are rebuilt
    ok = await run_in_threadpool(_restore_job, path, passphrase)
    if not ok:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Restore failed; your data before it is in the pre-restore backup")
    return {"status": "restored", "backup_taken_first": True}


@router.post("/server/wipe", status_code=202)
async def wipe_server(body: PasswordConfirm, user: User, db: DB):
    """Delete EVERYTHING: every user, household, account and transaction. A backup is taken first (kept in the
    backups folder). Afterwards Astris starts fresh; the first person to sign up (or ADMIN_EMAIL) is the admin."""
    _require_admin(db, user)
    _confirm(body.confirm, "WIPE")
    check_password(db, user, body.password)
    p = await run_in_threadpool(backup.create, "pre-wipe")
    audit.log(db, user.id, "server.wipe", "server", "Wiping the server")
    _release(db)
    if not await run_in_threadpool(_wipe_job):
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Wipe failed; nothing was lost (see the pre-wipe backup)")
    return {"status": "wiped", "backup": p.name}


# ---------- users and households, for the server admin (E28-04) ----------

class AdminUserOut(BaseModel):
    id: UUID
    email: str
    display_name: str
    is_server_admin: bool
    created_at: datetime
    last_seen_at: datetime | None
    two_step: bool
    households: int
    accounts: int
    transactions: int
    is_me: bool = False


class AdminHouseholdOut(BaseModel):
    id: UUID
    name: str
    created_at: datetime
    owner_name: str | None
    owner_id: UUID | None
    members: int
    accounts: int
    member_names: list[str]


class AdminDeleteIn(BaseModel):
    confirm: str = Field(max_length=320)          # the user's email, or the household's name
    password: str = Field(min_length=1, max_length=200)


class AdminDeleteOut(BaseModel):
    backup: str                                   # taken just before the delete
    handed_over: int = 0                          # households that got a new owner


@router.get("/server/users", response_model=list[AdminUserOut])
def admin_users(user: User, db: DB):
    """Everyone on this server: who they are and how much they have, never their transactions."""
    _require_admin(db, user)
    return [AdminUserOut(**r._mapping, is_me=r.id == user.id) for r in db.execute(text("SELECT * FROM admin_users()"))]


@router.get("/server/households", response_model=list[AdminHouseholdOut])
def admin_households(user: User, db: DB):
    _require_admin(db, user)
    return [AdminHouseholdOut(**r._mapping) for r in db.execute(text("SELECT * FROM admin_households()"))]


async def _backup_first(db, user, what: str) -> str:
    p = await run_in_threadpool(backup.create, "before-delete")
    audit.log(db, user.id, "server.backup", "server", f"Backup created before deleting {what}: {p.name}")
    return p.name


@router.post("/server/users/{uid}/delete", response_model=AdminDeleteOut)
async def admin_delete_user(uid: UUID, body: AdminDeleteIn, user: User, db: DB):
    """Delete someone's account and everything that's theirs. Type their email; needs your password; a backup is
    taken first. Households they owned pass to the next member, or go if they were alone."""
    _require_admin(db, user)
    if uid == user.id:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "To delete your own account use Settings → Account")
    target = next((u for u in db.execute(text("SELECT * FROM admin_users()")) if u.id == uid), None)
    if target is None:
        raise not_found("User not found")
    _confirm(body.confirm.lower(), target.email.lower())
    check_password(db, user, body.password)
    name = await _backup_first(db, user, target.display_name)
    handed = db.execute(text("SELECT * FROM admin_delete_user(:t)"), {"t": uid}).all()
    audit.log(db, user.id, "server.user_delete", "server",
              f"Deleted {target.display_name}'s account ({target.accounts} accounts, {target.transactions} transactions)")
    log.warning("server admin deleted user %s", uid)
    return AdminDeleteOut(backup=name, handed_over=len(handed))


@router.post("/server/households/{hid}/delete", response_model=AdminDeleteOut)
async def admin_delete_household(hid: UUID, body: AdminDeleteIn, user: User, db: DB):
    """Delete a household (its budgets, goals, lists, pantry, settings and shares). Members keep their own
    accounts and transactions. Type its name; needs your password; a backup is taken first."""
    _require_admin(db, user)
    target = next((h for h in db.execute(text("SELECT * FROM admin_households()")) if h.id == hid), None)
    if target is None:
        raise not_found("Household not found")
    _confirm(body.confirm, target.name)
    check_password(db, user, body.password)
    name = await _backup_first(db, user, target.name)
    db.execute(text("SELECT admin_delete_household(:h)"), {"h": hid})
    audit.log(db, user.id, "server.household_delete", "server", f"Deleted household {target.name} ({target.members} members)")
    log.warning("server admin deleted household %s", hid)
    return AdminDeleteOut(backup=name)
