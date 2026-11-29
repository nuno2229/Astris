"""v0.3.0 data settings (PO 2026-11-29): delete a household, delete imports, back up / download / restore / delete
backups, wipe the server. Destructive actions need a typed confirmation (and the admin's password)."""
from sqlalchemy import text

from app import backup
from tests.conftest import create_account, create_household, invite_and_join, make_user, upload

CSV = b"Date,Description,Amount\n2026-11-01,TESCO STORES,-10.00\n2026-11-02,ZORBLAX,-5.00\n"
PW = "correct horse battery"


def admin_and_user():
    a = make_user("admin")          # first account on a fresh server is the admin
    b = make_user("b")
    assert a.get("/api/server").json()["is_admin"] is True
    return a, b


def test_delete_household_keeps_accounts():
    a, b = make_user("a"), make_user("b")
    hid = create_household(a, "Flat")
    invite_and_join(a, b, hid)
    acc = create_account(a)
    a.put(f"/api/households/{hid}/accounts/{acc}", json={"attribution": "include"})
    upload(a, acc, "s.csv", CSV)
    assert b.post(f"/api/households/{hid}/delete", json={"confirm": "Flat"}).status_code == 403
    assert a.post(f"/api/households/{hid}/delete", json={"confirm": "flat"}).status_code == 422
    assert a.post(f"/api/households/{hid}/delete", json={"confirm": "Flat"}).status_code == 204
    assert a.get("/api/me/households").json() == [] and b.get("/api/me/households").json() == []
    assert len(a.get(f"/api/accounts/{acc}/transactions").json()) == 2


def test_delete_imports_keeps_manual_entries():
    a, b = make_user("a"), make_user("b")
    acc, other = create_account(a), create_account(a, "Card", type_="card")
    upload(a, acc, "s.csv", CSV)
    upload(a, other, "s.csv", CSV)
    a.post(f"/api/accounts/{acc}/transactions", json={"posted_on": "2026-11-03", "description": "Window cleaner", "amount": "-15.00"})
    assert a.post("/api/me/imports/delete", json={"confirm": "yes"}).status_code == 422
    assert b.post("/api/me/imports/delete", json={"confirm": "DELETE", "account_id": acc}).status_code in (403, 404)
    r = a.post("/api/me/imports/delete", json={"confirm": "DELETE", "account_id": acc})
    assert r.json() == {"transactions": 2, "imports": 1}
    assert [t["description"] for t in a.get(f"/api/accounts/{acc}/transactions").json()] == ["Window cleaner"]
    assert len(a.get(f"/api/accounts/{other}/transactions").json()) == 2
    assert a.post("/api/me/imports/delete", json={"confirm": "DELETE"}).json()["transactions"] == 2


def test_backups_download_delete_need_admin_and_password():
    a, b = admin_and_user()
    name = a.post("/api/server/backups").json()["name"]
    assert b.post(f"/api/server/backups/{name}/download", json={"password": PW}).status_code == 403
    assert a.post(f"/api/server/backups/{name}/download", json={"password": "nope"}).status_code == 403
    r = a.post(f"/api/server/backups/{name}/download", json={"password": PW})
    assert r.status_code == 200 and r.content[:2] in (b"PK", b"AS")
    assert a.post("/api/server/backups/..%2Fetc/download", json={"password": PW}).status_code in (404, 405)
    assert b.delete(f"/api/server/backups/{name}").status_code == 403
    assert a.delete(f"/api/server/backups/{name}").status_code == 204
    a.post("/api/server/backups"); a.post("/api/server/backups")
    assert a.post("/api/server/backups/delete-all", json={"password": PW, "confirm": "no"}).status_code == 422
    assert a.post("/api/server/backups/delete-all", json={"password": PW, "confirm": "DELETE"}).json()["deleted"] >= 1
    assert backup.list_backups() == []


def test_restore_rejects_junk_and_needs_confirmation():
    a, b = admin_and_user()
    form = {"password": PW, "confirm": "RESTORE"}
    assert b.post("/api/server/restore", data=form, files={"file": ("x.astrisbak", b"PK..")}).status_code == 403
    assert a.post("/api/server/restore", data={**form, "confirm": "x"}, files={"file": ("x", b"PK")}).status_code == 422
    assert a.post("/api/server/restore", data=form, files={"file": ("x.astrisbak", b"hello")}).status_code == 422


def test_wipe_takes_a_backup_then_deletes_everything(owner_engine):
    a, b = admin_and_user()
    acc = create_account(a)
    upload(a, acc, "s.csv", CSV)
    assert b.post("/api/server/wipe", json={"password": PW, "confirm": "WIPE"}).status_code == 403
    assert a.post("/api/server/wipe", json={"password": PW, "confirm": "wipe"}).status_code == 422
    before = len(backup.list_backups())
    r = a.post("/api/server/wipe", json={"password": PW, "confirm": "WIPE"})
    assert r.status_code == 202 and "pre-wipe" in r.json()["backup"]
    assert len(backup.list_backups()) == before + 1
    with owner_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM users")).scalar() == 0
        assert c.execute(text("SELECT count(*) FROM transactions")).scalar() == 0
        assert c.execute(text("SELECT count(*) FROM server_settings")).scalar() == 1
    assert a.get("/api/accounts").status_code == 401


def test_restore_round_trip(owner_engine):
    a, _ = admin_and_user()
    acc = create_account(a, "Before")
    upload(a, acc, "s.csv", CSV)
    name = a.post("/api/server/backups").json()["name"]
    raw = backup.resolve(name).read_bytes()
    a.patch(f"/api/accounts/{acc}", json={"name": "After"})
    r = a.post("/api/server/restore", data={"password": PW, "confirm": "RESTORE"}, files={"file": ("b.astrisbak", raw)})
    assert r.status_code == 202, r.text
    with owner_engine.connect() as c:
        assert c.execute(text("SELECT name FROM accounts")).scalar() == "Before"
        assert c.execute(text("SELECT count(*) FROM transactions")).scalar() == 2
