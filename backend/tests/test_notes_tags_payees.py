"""E26-01..03: notes, tags and payees."""
from tests.conftest import create_account, create_household, invite_and_join, make_user, upload

CSV = b"""Date,Description,Paid out,Paid in,Balance
01/11/2026,CARD PAYMENT TO AMZN MKTP UK*AB12CD,20.00,,980.00
02/11/2026,AMAZON PRIME*XY99,8.99,,971.01
03/11/2026,COSTA COFFEE 1234,3.20,,967.81
04/11/2026,COSTA COFFEE 5678,3.40,,964.41
05/11/2026,GREGGS PLC,2.10,,962.31
"""


def _setup(name="a"):
    a = make_user(name)
    hid = create_household(a)
    acc = create_account(a)
    a.put(f"/api/households/{hid}/accounts/{acc}", json={"attribution": "include"})
    assert upload(a, acc, "s.csv", CSV).status_code == 201
    return a, hid, acc


def _txs(c, hid, qs=""):
    return c.get(f"/api/households/{hid}/transactions?limit=50{qs}").json()


def _by_desc(c, hid, start):
    return next(t for t in _txs(c, hid) if t["description"].startswith(start))


def test_note_and_tags_saved_searched_and_undone():
    a, hid, _ = _setup()
    t = _by_desc(a, hid, "GREGGS")
    r = a.patch(f"/api/transactions/{t['id']}/details", json={"note": "  lunch with Sam ", "tags": ["Work", " work ", "Trip  2026", ""]})
    assert r.status_code == 200, r.text
    assert r.json()["note"] == "lunch with Sam" and r.json()["tags"] == ["Work", "Trip 2026"]
    # leaving a field out keeps it
    assert a.patch(f"/api/transactions/{t['id']}/details", json={"tags": ["work", "Trip 2026", "Bristol"]}).json()["note"] == "lunch with Sam"
    assert [x["id"] for x in _txs(a, hid, "&q=with%20sam")] == [t["id"]]          # search finds notes
    assert [x["id"] for x in _txs(a, hid, "&tag=BRISTOL")] == [t["id"]]           # tags in any capitalisation
    assert _txs(a, hid, "&tag=nope") == []
    tags = a.get(f"/api/households/{hid}/tags").json()
    assert {x["tag"].lower(): x["count"] for x in tags} == {"work": 1, "trip 2026": 1, "bristol": 1}
    # undo from the change history restores the previous note and tags
    e = next(x for x in a.get("/api/audit?limit=20").json() if x["action"] == "tx.details")
    assert e["can_undo"]
    assert a.post(f"/api/audit/{e['id']}/undo", json={}).status_code == 200
    after = _by_desc(a, hid, "GREGGS")
    assert after["tags"] == ["Work", "Trip 2026"] and after["note"] == "lunch with Sam"
    # clearing
    cleared = a.patch(f"/api/transactions/{t['id']}/details", json={"note": "", "tags": []}).json()
    assert cleared["note"] is None and cleared["tags"] == []


def test_details_limits_and_owner_only():
    a, hid, _ = _setup()
    t = _by_desc(a, hid, "GREGGS")
    assert a.patch(f"/api/transactions/{t['id']}/details", json={"tags": ["x" * 31]}).status_code == 422
    assert a.patch(f"/api/transactions/{t['id']}/details", json={"tags": [str(i) for i in range(11)]}).status_code == 422
    assert a.patch(f"/api/transactions/{t['id']}/details", json={"note": "x" * 1001}).status_code == 422
    b = make_user("b")
    invite_and_join(a, b, hid)
    assert any(x["id"] == t["id"] for x in _txs(b, hid))                         # b can see it...
    assert b.patch(f"/api/transactions/{t['id']}/details", json={"note": "mine"}).status_code == 403   # ...not change it
    outsider = make_user("c")
    assert outsider.patch(f"/api/transactions/{t['id']}/details", json={"note": "x"}).status_code == 404
    assert outsider.get(f"/api/households/{hid}/tags").status_code in (403, 404)


def test_payee_rename_applies_to_past_and_future():
    a, hid, acc = _setup()
    payees = {p["key"]: p for p in a.get("/api/payees").json()}
    assert payees["costa coffee"]["count"] == 2
    r = a.patch("/api/payees/costa coffee", json={"name": "Costa near work"})
    assert r.status_code == 200, r.text
    assert r.json()["payee"]["name"] == "Costa near work" and r.json()["payee"]["renamed"] and r.json()["updated"] == 2
    assert {t["merchant"] for t in _txs(a, hid, "&payee=costa%20coffee")} == {"Costa near work"}
    upload(a, acc, "s2.csv", b"Date,Description,Paid out,Paid in,Balance\n09/11/2026,COSTA COFFEE 9999,3.00,,959.41\n")
    assert {t["merchant"] for t in _txs(a, hid, "&payee=costa%20coffee")} == {"Costa near work"} and len(_txs(a, hid, "&payee=costa%20coffee")) == 3
    # back to the statement's own name
    a.patch("/api/payees/costa coffee", json={"name": None})
    assert all(t["merchant"] != "Costa near work" for t in _txs(a, hid, "&payee=costa%20coffee"))


def test_payee_default_category_fills_unset_lines_only():
    a, hid, _ = _setup()
    t = _by_desc(a, hid, "COSTA COFFEE 1234")
    a.patch(f"/api/transactions/{t['id']}", json={"category": "Groceries", "remember": False})   # set by hand: stays
    r = a.patch("/api/payees/costa coffee", json={"category": "Eating out"})
    assert r.status_code == 200 and r.json()["payee"]["category"] == "Eating out"
    cats = {x["description"]: x["category"] for x in _txs(a, hid, "&payee=costa%20coffee")}
    assert cats == {"COSTA COFFEE 1234": "Groceries", "COSTA COFFEE 5678": "Eating out"}
    assert a.patch("/api/payees/costa coffee", json={"category": "Not a category"}).status_code == 422
    assert a.patch("/api/payees/costa coffee", json={"category": None}).json()["payee"]["category"] is None


def test_merge_follows_future_imports_and_unmerge_restores():
    a, hid, acc = _setup()
    keys = {p["key"] for p in a.get("/api/payees").json()}
    amzn = next(k for k in keys if k.startswith("amzn"))
    prime = next(k for k in keys if k.startswith("amazon"))
    a.patch(f"/api/payees/{prime}", json={"name": "Amazon", "category": "Shopping"})
    r = a.post("/api/payees/merge", json={"keys": [amzn], "into": prime})
    assert r.status_code == 200, r.text
    p = r.json()["payee"]
    assert p["count"] == 2 and p["merged"] == [amzn] and p["name"] == "Amazon"
    merged = _txs(a, hid, f"&payee={prime}")
    assert {t["merchant"] for t in merged} == {"Amazon"} and {t["category"] for t in merged} == {"Shopping"}
    assert amzn not in {x["key"] for x in a.get("/api/payees").json()}
    # a merged payee can't be renamed on its own; a new statement line follows the merge
    upload(a, acc, "s3.csv", b"Date,Description,Paid out,Paid in,Balance\n10/11/2026,AMZN MKTP UK*ZZ11,5.00,,957.31\n")
    assert len(_txs(a, hid, f"&payee={prime}")) == 3
    assert a.post(f"/api/payees/{amzn}/unmerge").json()["updated"] == 2
    assert len(_txs(a, hid, f"&payee={prime}")) == 1
    assert len(_txs(a, hid, f"&payee={amzn}")) == 2
    assert a.post(f"/api/payees/{amzn}/unmerge").status_code == 404


def test_payees_are_per_owner():
    a, hid, _ = _setup("a")
    b = make_user("b")
    invite_and_join(a, b, hid)
    assert b.get("/api/payees").json() == []                       # a's lines are not b's payees
    assert b.patch("/api/payees/costa coffee", json={"name": "Mine"}).status_code == 404
    assert b.post("/api/payees/merge", json={"keys": ["greggs"], "into": "costa coffee"}).status_code == 404
    assert {t["merchant"] for t in _txs(a, hid, "&payee=costa%20coffee")} != {"Mine"}
