"""v0.4.0: credit cards and more account types; E28-04 server admin view of users and households."""
import shutil
from datetime import date, timedelta
from pathlib import Path

import pytest

from app import cards
from app.config import get_settings
from tests.conftest import create_account, create_household, invite_and_join, make_user, upload

PW = "correct horse battery"


@pytest.fixture(autouse=True)
def clean_backups():
    d = Path(get_settings().backup_dir)
    shutil.rmtree(d, ignore_errors=True)
    yield
    shutil.rmtree(d, ignore_errors=True)


def csv(*rows):
    return ("Date,Description,Amount\n" + "".join(f"{d},{t},{a}\n" for d, t, a in rows)).encode()


# ---------- statement and due dates ----------

def test_statement_and_due_dates():
    assert cards.last_close(5, date(2026, 11, 29)) == date(2026, 11, 5)
    assert cards.last_close(30, date(2026, 11, 29)) == date(2026, 10, 30)
    assert cards.last_close(31, date(2026, 3, 1)) == date(2026, 2, 28)          # short month: last day
    assert cards.next_close(5, date(2026, 11, 5)) == date(2026, 12, 5)
    assert cards.due_after(25, date(2026, 11, 5)) == date(2026, 11, 25)          # due later the same month
    assert cards.due_after(3, date(2026, 11, 20)) == date(2026, 12, 3)            # due early next month
    assert cards.due_after(5, date(2026, 12, 5)) == date(2027, 1, 5)              # never the closing day itself


# ---------- account types ----------

def test_new_account_types_and_card_details():
    a = make_user("a")
    for t in ("loan", "mortgage", "investment"):
        r = a.post("/api/accounts", json={"name": t.title(), "type": t, "currency": "GBP"})
        assert r.status_code == 201 and r.json()["type"] == t
        assert r.json()["liability"] is (t != "investment")
    r = a.post("/api/accounts", json={"name": "Amex", "type": "card", "currency": "GBP", "credit_limit": "3000.00",
                                     "statement_day": 5, "due_day": 25, "pays_in_full": True, "interest_rate": "24.900"})
    assert r.status_code == 201, r.text
    c = r.json()
    assert float(c["credit_limit"]) == 3000.00 and c["statement_day"] == 5 and c["due_day"] == 25 and c["pays_in_full"] is True
    assert c["liability"] is True
    assert a.post("/api/accounts", json={"name": "X", "type": "card", "currency": "GBP", "due_day": 32}).status_code == 422
    assert a.post("/api/accounts", json={"name": "X", "type": "card", "currency": "GBP", "credit_limit": "-1"}).status_code == 422
    # change later; leave a field out to keep it, null clears
    r = a.patch(f"/api/accounts/{c['id']}", json={"credit_limit": "4500.00", "interest_rate": None})
    assert float(r.json()["credit_limit"]) == 4500.00 and r.json()["interest_rate"] is None and r.json()["due_day"] == 25
    # a current account can become a card
    cur = create_account(a)
    assert a.patch(f"/api/accounts/{cur}", json={"type": "card", "credit_limit": "500"}).json()["liability"] is True


def test_card_owed_available_and_due():
    a = make_user("a")
    hid = create_household(a)
    today = date.today()
    sd = 1 if today.day > 1 else 28                       # a statement day safely in the past
    closed = cards.last_close(sd, today)
    card = a.post("/api/accounts", json={"name": "Visa", "type": "card", "currency": "GBP", "credit_limit": "1000.00",
                                        "statement_day": sd, "due_day": 27, "pays_in_full": True}).json()["id"]
    a.put(f"/api/households/{hid}/accounts/{card}", json={"attribution": "include"})
    a.put(f"/api/accounts/{card}/opening", json={"balance": "0.00", "date": str(closed - timedelta(days=20))})
    before = closed - timedelta(days=3)
    upload(a, card, "k.csv", csv((before, "TESCO STORES", "-120.00"), (before, "SHELL FUEL", "-80.00")))
    r = a.get(f"/api/accounts/{card}").json()
    assert float(r["balance"]) == -200.00
    s = r["card"]
    assert float(s["owed"]) == 200.00 and float(s["available"]) == 800.00 and float(s["used"]) == 0.200
    assert s["last_statement"] == str(closed) and float(s["statement_owed"]) == 200.00
    due = cards.due_after(27, closed)
    if due >= today:
        assert s["due_on"] == str(due) and float(s["due_amount"]) == 200.00 and s["overdue"] is False
    else:
        assert s["overdue"] is True
    # part of it paid since the statement closed
    if closed < today:
        upload(a, card, "p.csv", csv((today, "PAYMENT RECEIVED THANK YOU", "50.00")))
        s = a.get(f"/api/accounts/{card}").json()["card"]
        assert float(s["paid_since"]) == 50.00 and float(s["owed"]) == 150.00
        if due >= today:
            assert float(s["due_amount"]) == 150.00
    # Home lists the payment when it's within two weeks
    home = a.get(f"/api/households/{hid}/summary").json()
    listed = [c for c in home["cards_due"] if c["account_id"] == card]
    assert bool(listed) == (s["overdue"] or (date.fromisoformat(s["due_on"]) - today).days <= 14)


def test_card_payment_is_a_transfer_not_spending():
    a = make_user("a")
    hid = create_household(a)
    cur, card = create_account(a), a.post("/api/accounts", json={"name": "Card", "type": "card", "currency": "GBP"}).json()["id"]
    for x in (cur, card):
        a.put(f"/api/households/{hid}/accounts/{x}", json={"attribution": "include"})
    d = date.today().replace(day=2) if date.today().day > 2 else date.today()
    upload(a, card, "k.csv", csv((d, "AMAZON", "-40.00"), (d, "PAYMENT THANK YOU", "40.00")))
    upload(a, cur, "c.csv", csv((d, "CARD PAYMENT TO VISA", "-40.00")))
    txs = a.get(f"/api/accounts/{cur}/transactions").json()
    assert txs[0]["transfer_group"] is not None
    inc = a.get(f"/api/households/{hid}/summary").json()["included"][0]
    assert float(inc["spent"]) == 40.0 and float(inc["received"]) == 0.0     # the purchase only; the payment is a transfer


def test_loan_counts_as_owed_in_net_worth():
    a = make_user("a")
    hid = create_household(a)
    loan = a.post("/api/accounts", json={"name": "Car loan", "type": "loan", "currency": "GBP"}).json()["id"]
    sav = a.post("/api/accounts", json={"name": "Savings", "type": "savings", "currency": "GBP"}).json()["id"]
    for x in (loan, sav):
        a.put(f"/api/households/{hid}/accounts/{x}", json={"attribution": "include"})
    a.put(f"/api/accounts/{loan}/opening", json={"balance": "-5000.00", "date": str(date.today() - timedelta(days=40))})
    a.put(f"/api/accounts/{sav}/opening", json={"balance": "8000.00", "date": str(date.today() - timedelta(days=40))})
    assert float(a.get(f"/api/accounts/{loan}").json()["balance"]) == -5000.00
    nw = a.get(f"/api/households/{hid}/net-worth").json()
    assert float(nw["now"]) == 3000.0


# ---------- E28-04 ----------

def admin_and_people():
    a, b, c = make_user("admin"), make_user("bea"), make_user("cal")
    hid = create_household(b, "Bea's home")
    invite_and_join(b, c, hid)
    acc = create_account(b)
    upload(b, acc, "s.csv", csv((date.today(), "TESCO", "-5.00")))
    return a, b, c, hid


def test_admin_sees_everyone_without_their_money():
    a, b, c, hid = admin_and_people()
    assert b.get("/api/server/users").status_code == 403 and b.get("/api/server/households").status_code == 403
    users = a.get("/api/server/users").json()
    by = {u["display_name"]: u for u in users}
    assert set(by) == {"Admin", "Bea", "Cal"} and by["Admin"]["is_me"] and by["Admin"]["is_server_admin"]
    assert by["Bea"]["accounts"] == 1 and by["Bea"]["transactions"] == 1 and by["Bea"]["households"] == 1
    assert "amount" not in str(users) and "TESCO" not in str(users)
    hh = a.get("/api/server/households").json()
    assert hh == [{**hh[0], "name": "Bea's home", "owner_name": "Bea", "members": 2, "member_names": ["Bea", "Cal"]}]


def test_admin_delete_household_needs_name_password_and_backs_up():
    a, b, c, hid = admin_and_people()
    url = f"/api/server/households/{hid}/delete"
    assert b.post(url, json={"confirm": "Bea's home", "password": PW}).status_code == 403
    assert a.post(url, json={"confirm": "bea's home", "password": PW}).status_code == 422
    assert a.post(url, json={"confirm": "Bea's home", "password": "wrong"}).status_code == 403
    r = a.post(url, json={"confirm": "Bea's home", "password": PW})
    assert r.status_code == 200, r.text
    assert r.json()["backup"].startswith("astris-") and "before-delete" in r.json()["backup"]
    assert a.get("/api/server/households").json() == []
    assert b.get("/api/me/households").json() == []
    assert len(b.get("/api/accounts").json()) == 1                       # their own money stays with them


def test_admin_delete_user_hands_over_households():
    a, b, c, hid = admin_and_people()
    bea = next(u for u in a.get("/api/server/users").json() if u["display_name"] == "Bea")
    me = next(u for u in a.get("/api/server/users").json() if u["is_me"])
    assert a.post(f"/api/server/users/{me['id']}/delete", json={"confirm": me["email"], "password": PW}).status_code == 422
    assert a.post(f"/api/server/users/{bea['id']}/delete", json={"confirm": "bea", "password": PW}).status_code == 422
    r = a.post(f"/api/server/users/{bea['id']}/delete", json={"confirm": bea["email"].upper(), "password": PW})
    assert r.status_code == 200, r.text and r.json()["handed_over"] == 1
    assert r.json()["handed_over"] == 1
    assert {u["display_name"] for u in a.get("/api/server/users").json()} == {"Admin", "Cal"}
    assert b.get("/api/me").status_code == 401                            # signed out everywhere
    hh = a.get("/api/server/households").json()
    assert hh[0]["owner_name"] == "Cal" and hh[0]["members"] == 1
    assert any("before-delete" in x["name"] for x in a.get("/api/server").json()["backups"])


def test_admin_list_needs_two_step_when_required(monkeypatch):
    a, *_ = admin_and_people()
    monkeypatch.setattr(get_settings(), "admin_requires_two_step", True)
    r = a.get("/api/server/users")
    assert r.status_code == 403 and "two-step" in r.json()["detail"]
