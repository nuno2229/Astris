"""v0.2.0 fixes from real use (2026-11-29): an import into an account that isn't shared yet showed up nowhere and the
AI never looked at it; accounts couldn't be renamed or deleted from the app; logos; the transaction screen.

The earlier tests always shared the account into the household before importing, so none of this was caught."""
import io
import json

from PIL import Image
from sqlalchemy import text

from app.categorise import worker
from tests.conftest import create_account, create_household, invite_and_join, make_user, upload
from tests.test_categorise import CSV, fake_llm  # noqa: F401  (fixture)

WIZ = (b"Date,Description,Amount\n"
       b"2026-11-01,CARD PAYMENT TO DELIVEROO,-23.50\n"
       b"2026-11-08,CARD PAYMENT TO DELIVEROO,-18.00\n"
       b"2026-10-12,CARD PAYMENT TO DELIVEROO,-30.00\n"
       b"2026-11-09,ZORBLAX GADGETS 77,-19.99\n")


def png(w=300, h=200, color=(200, 30, 30)) -> bytes:
    b = io.BytesIO()
    Image.new("RGB", (w, h), color).save(b, "PNG")
    return b.getvalue()


def wizard_import(c, acc, name="nov.csv", body=WIZ):
    p = c.post(f"/api/accounts/{acc}/imports/preview", files=[("files", (name, body))]).json()
    r = c.post("/api/import-runs", json={"preview_ids": [x["id"] for x in p]})
    assert r.status_code == 201, r.text
    return r.json()


def test_import_into_unshared_account_shows_in_my_activity_only():
    a, b = make_user("a"), make_user("b")
    hid = create_household(a)
    invite_and_join(a, b, hid)
    acc = create_account(a)                      # new accounts start "Not shared"
    assert wizard_import(a, acc)["rows_new"] == 4
    mine = a.get(f"/api/households/{hid}/transactions").json()
    assert len(mine) == 4 and all(t["account_id"] == acc for t in mine)
    assert len(a.get(f"/api/households/{hid}/summary").json()["recent"]) == 4
    # the other member still sees nothing: it isn't shared
    assert b.get(f"/api/households/{hid}/transactions").json() == []
    # and household totals still only count shared accounts
    s = a.get(f"/api/households/{hid}/summary?month=2026-11").json()
    assert s["accounts_included"] == 0 and s["included"] == []


def test_ai_categorises_unshared_account_after_import(fake_llm):  # noqa: F811
    fake_llm["reply"] = lambda txs: {"results": [{"i": x["i"], "merchant": "Zorblax", "category": "Shopping",
                                                  "confidence": 0.9} for x in txs]}
    a = make_user("a")
    hid = create_household(a)
    assert a.put(f"/api/households/{hid}/settings", json={"llm_enabled": True, "llm_base_url": fake_llm["url"]}).status_code == 200
    acc = create_account(a)                      # not shared anywhere
    wizard_import(a, acc)
    worker.run_once()
    z = next(t for t in a.get(f"/api/accounts/{acc}/transactions").json() if t["description"].startswith("ZORBLAX"))
    assert (z["category"], z["category_source"]) == ("Shopping", "llm")


def test_ai_never_uses_someone_elses_ai_for_a_private_account(fake_llm, owner_engine):  # noqa: F811
    a, b = make_user("a"), make_user("b")
    hid = create_household(a)
    a.put(f"/api/households/{hid}/settings", json={"llm_enabled": True, "llm_base_url": fake_llm["url"]})
    invite_and_join(a, b, hid)
    acc = create_account(b)                      # b's private account; the AI is a's
    upload(b, acc, "s.csv", CSV)
    worker.run_once()
    assert fake_llm["requests"] == []
    with owner_engine.connect() as c:
        st = dict(c.execute(text("SELECT description, ai_status FROM transactions")).all())
    assert st["ZORBLAX GADGETS 77"] == "skipped"


def test_sharing_later_lets_the_ai_look_at_skipped_rows(fake_llm):  # noqa: F811
    fake_llm["reply"] = lambda txs: {"results": [{"i": x["i"], "category": "Shopping", "confidence": 0.8} for x in txs]}
    a, b = make_user("a"), make_user("b")
    hid = create_household(a)
    a.put(f"/api/households/{hid}/settings", json={"llm_enabled": True, "llm_base_url": fake_llm["url"]})
    invite_and_join(a, b, hid)
    acc = create_account(b)
    upload(b, acc, "s.csv", CSV)
    worker.run_once()                            # skipped: private account, someone else's AI
    assert b.put(f"/api/households/{hid}/accounts/{acc}", json={"attribution": "include"}).status_code == 200
    worker.run_once()
    z = next(t for t in b.get(f"/api/accounts/{acc}/transactions").json() if t["description"] == "ZORBLAX GADGETS 77")
    assert z["category"] == "Shopping"


def test_rename_account_and_icon():
    a, b = make_user("a"), make_user("b")
    acc = create_account(a, name="Current")
    r = a.patch(f"/api/accounts/{acc}", json={"name": "  Joint   current ", "icon": "🏦"})
    assert r.status_code == 200, r.text
    assert (r.json()["name"], r.json()["icon"]) == ("Joint current", "🏦")
    assert a.patch(f"/api/accounts/{acc}", json={"name": "   "}).status_code == 422
    assert a.patch(f"/api/accounts/{acc}", json={"name": None}).json()["name"] == "Joint current"
    assert a.patch(f"/api/accounts/{acc}", json={"icon": None}).json()["icon"] is None
    assert b.patch(f"/api/accounts/{acc}", json={"name": "Mine now"}).status_code in (403, 404)
    hist = a.get("/api/audit").json()
    items = hist["entries"] if isinstance(hist, dict) else hist
    assert any("Renamed Current to Joint current" in e["summary"] for e in items)


def test_delete_account_with_imports():
    a, b = make_user("a"), make_user("b")
    hid = create_household(a)
    invite_and_join(a, b, hid)
    acc = create_account(a)
    a.put(f"/api/households/{hid}/accounts/{acc}", json={"attribution": "include"})
    wizard_import(a, acc)
    assert b.delete(f"/api/accounts/{acc}").status_code in (403, 404)
    assert a.delete(f"/api/accounts/{acc}").status_code == 204
    assert a.get("/api/accounts").json() == []
    assert a.get(f"/api/households/{hid}/transactions").json() == []
    assert a.get("/api/import-runs").json()[0]["rows_present"] == 0


def test_account_logo_upload_is_redrawn_small():
    a, b = make_user("a"), make_user("b")
    acc = create_account(a)
    assert a.put(f"/api/accounts/{acc}/logo", files={"file": ("x.svg", b"<svg onload=alert(1)>")}).status_code == 422
    r = a.put(f"/api/accounts/{acc}/logo", files={"file": ("logo.png", png())})
    assert r.status_code == 200 and r.json()["logo_at"]
    img = a.get(f"/api/accounts/{acc}/logo")
    assert img.status_code == 200 and img.headers["content-type"] == "image/png"
    assert max(Image.open(io.BytesIO(img.content)).size) <= 128
    assert b.get(f"/api/accounts/{acc}/logo").status_code == 404      # not shared with b
    assert a.delete(f"/api/accounts/{acc}/logo").json()["logo_at"] is None


def test_brand_badges_and_logos_need_the_switch(monkeypatch):
    a, b = make_user("a"), make_user("b")
    hid = create_household(a)
    invite_and_join(a, b, hid)
    acc = create_account(a)
    wizard_import(a, acc)
    d = next(t for t in a.get(f"/api/households/{hid}/transactions").json() if "DELIVEROO" in t["description"])
    assert (d["brand"], d["brand_color"]) == ("deliveroo", "#00ccbc")
    state = a.get("/api/merchant-logos").json()
    assert state["enabled"] is False and state["brands"]["deliveroo"]["name"] == "Deliveroo"
    calls = []
    monkeypatch.setattr("app.logos.fetch_brand_logo", lambda domain: calls.append(domain) or png(64, 64))
    assert a.get("/api/merchant-logos/deliveroo").status_code == 404 and calls == []   # off: never goes online
    assert b.put(f"/api/households/{hid}/settings/merchant-logos", json={"enabled": True}).status_code == 403
    assert a.put(f"/api/households/{hid}/settings/merchant-logos", json={"enabled": True}).status_code == 200
    r = a.get("/api/merchant-logos/deliveroo")
    assert r.status_code == 200 and calls == ["deliveroo.co.uk"]
    assert a.get("/api/merchant-logos/deliveroo").status_code == 200 and len(calls) == 1          # kept on the server
    assert a.get("/api/merchant-logos/evil.example").status_code == 404                            # only known shops
    # AI settings are unchanged by the logo switch
    assert a.get(f"/api/households/{hid}/settings").json()["llm_enabled"] is False


def test_payee_logo_is_yours_only():
    a, b = make_user("a"), make_user("b")
    acc = create_account(a)
    wizard_import(a, acc)
    z = next(t for t in a.get(f"/api/accounts/{acc}/transactions").json() if t["description"].startswith("ZORBLAX"))
    key = z["merchant_key"]
    assert z["payee_logo"] is False
    assert b.put(f"/api/payees/{key}/logo", files={"file": ("l.png", png())}).status_code == 404
    assert a.put(f"/api/payees/{key}/logo", files={"file": ("l.png", png())}).status_code == 204
    z = next(t for t in a.get(f"/api/accounts/{acc}/transactions").json() if t["id"] == z["id"])
    assert z["payee_logo"] is True
    assert a.get(f"/api/payees/{key}/logo").status_code == 200
    assert b.get(f"/api/payees/{key}/logo").status_code == 404


def test_transaction_insights_merchant_spend():
    a, b = make_user("a"), make_user("b")
    hid = create_household(a)
    invite_and_join(a, b, hid)
    acc = create_account(a)
    wizard_import(a, acc)
    txs = a.get(f"/api/accounts/{acc}/transactions").json()
    latest = next(t for t in txs if t["posted_on"] == "2026-11-08")
    r = a.get(f"/api/transactions/{latest['id']}/insights")
    assert r.status_code == 200, r.text
    i = r.json()
    assert i["merchant_name"] == "Deliveroo" and i["direction"] == "out"
    assert i["count"] == 3 and float(i["all_time"]) == 71.5 and float(i["biggest"]) == 30
    assert float(i["average"]) == 23.83 and i["first_seen"] == "2026-10-12"
    assert i["days_since_previous"] == 7
    assert len(i["months"]) == 12 and [x["id"] for x in i["recent"]] != [] and latest["id"] not in [x["id"] for x in i["recent"]]
    assert i["account_name"] == "Current"
    assert b.get(f"/api/transactions/{latest['id']}/insights").status_code == 404   # not shared with b


def test_account_type_change_and_bank_brand(monkeypatch):
    a = make_user("a")
    hid = create_household(a)
    r = a.post("/api/accounts", json={"name": "Spending", "type": "bank", "currency": "GBP", "institution": "Monzo"})
    acc = r.json()
    assert (acc["brand"], acc["brand_color"]) == ("monzo", "#ff4f40")
    r = a.patch(f"/api/accounts/{acc['id']}", json={"type": "savings"})
    assert r.status_code == 200 and r.json()["type"] == "savings"
    assert a.patch(f"/api/accounts/{acc['id']}", json={"type": "pension"}).status_code == 422   # loan is a type since v0.4.0
    assert a.patch(f"/api/accounts/{acc['id']}", json={"type": None}).json()["type"] == "savings"
    monkeypatch.setattr("app.logos.fetch_brand_logo", lambda domain: png(64, 64))
    a.put(f"/api/households/{hid}/settings/merchant-logos", json={"enabled": True})
    assert a.get("/api/merchant-logos/monzo").status_code == 200
