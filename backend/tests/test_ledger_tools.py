"""v0.3.0 ledger tools: filter bar + saved filters (E26-04), bulk edit (E26-05), category groups/rename/merge (E26-06),
rule engine (E26-07), reconcile (E26-08)."""
from datetime import date, timedelta
from decimal import Decimal

from tests.conftest import create_account, create_household, invite_and_join, make_user, upload

T = date.today()
D = [T - timedelta(days=k) for k in range(10)]
CSV = ("Date,Description,Amount\n"
       f"{D[0]},CARD PAYMENT TO TESCO STORES 2041,-12.50\n"
       f"{D[1]},DELIVEROO LONDON,-31.00\n"
       f"{D[2]},ACME LTD SALARY,2000.00\n"
       f"{D[3]},ZORBLAX GADGETS 77,-149.99\n"
       f"{D[5]},PRET A MANGER,-4.20\n"
       f"{D[8]},GYM MEMBERSHIP PUREGYM,-24.99\n").encode()


def setup():
    a, b = make_user("a"), make_user("b")
    hid = create_household(a)
    invite_and_join(a, b, hid)
    acc = create_account(a)
    a.put(f"/api/households/{hid}/accounts/{acc}", json={"attribution": "include"})
    assert upload(a, acc, "s.csv", CSV).status_code == 201
    return a, b, hid, acc


def tx(c, hid, **q):
    qs = "&".join(f"{k}={v}" for k, v in q.items())
    r = c.get(f"/api/households/{hid}/transactions?{qs}")
    assert r.status_code == 200, r.text
    return r.json()


def test_filter_bar_and_saved_filters():
    a, b, hid, acc = setup()
    assert [t["description"] for t in tx(a, hid, amount_min=20, amount_max=200, direction="out")] == \
        ["DELIVEROO LONDON", "ZORBLAX GADGETS 77", "GYM MEMBERSHIP PUREGYM"]
    assert [t["description"] for t in tx(a, hid, date_from=D[5], date_to=D[3])] == ["ZORBLAX GADGETS 77", "PRET A MANGER"]
    assert [t["description"] for t in tx(a, hid, direction="in")] == ["ACME LTD SALARY"]
    assert [t["description"] for t in tx(a, hid, uncategorised="true")] == ["ZORBLAX GADGETS 77"]
    assert len(tx(a, hid, account=acc)) == 6 and tx(a, hid, account="00000000-0000-0000-0000-000000000000") == []
    f = a.post(f"/api/households/{hid}/saved-filters", json={"name": "Big spends", "params": {"amount_min": "100", "direction": "out", "evil": "x"}})
    assert f.status_code == 201 and f.json()["params"] == {"amount_min": "100", "direction": "out"}
    again = a.post(f"/api/households/{hid}/saved-filters", json={"name": "big spends", "params": {"amount_min": "50"}}).json()
    saved = a.get(f"/api/households/{hid}/saved-filters").json()
    assert len(saved) == 1 and saved[0]["params"] == {"amount_min": "50"} and again["id"] == saved[0]["id"]
    assert b.get(f"/api/households/{hid}/saved-filters").json() == []                  # yours only
    assert b.delete(f"/api/saved-filters/{saved[0]['id']}").status_code == 404
    assert a.post(f"/api/households/{hid}/saved-filters", json={"name": "x", "params": {}}).status_code == 422
    assert a.delete(f"/api/saved-filters/{saved[0]['id']}").status_code == 204


def test_bulk_edit_only_touches_your_lines():
    a, b, hid, acc = setup()
    acc_b = create_account(b, "B's")
    b.put(f"/api/households/{hid}/accounts/{acc_b}", json={"attribution": "include"})
    upload(b, acc_b, "b.csv", f"Date,Description,Amount\n{D[0]},B SHOP,-5.00\n".encode())
    ids = [t["id"] for t in tx(a, hid, direction="out")]
    r = a.post("/api/transactions/bulk", json={"ids": ids, "category": "Shopping", "add_tag": "Holiday 2026"}).json()
    assert r == {"updated": 5, "not_yours": 1, "not_found": 0}
    mine = [t for t in tx(a, hid, direction="out") if t["editable"]]
    assert all(t["category"] == "Shopping" and t["tags"] == ["Holiday 2026"] and t["category_source"] == "user" for t in mine)
    assert [t for t in tx(a, hid) if t["description"] == "B SHOP"][0]["category"] != "Shopping"
    two = [t["id"] for t in mine][:2]
    r = a.post("/api/transactions/bulk", json={"ids": two, "remove_tag": "holiday 2026", "payee": "Treat"}).json()
    assert r["updated"] == 2 and {t["merchant"] for t in tx(a, hid) if t["id"] in two} == {"Treat"}
    assert all(t["tags"] == [] for t in tx(a, hid) if t["id"] in two)
    assert a.post("/api/transactions/bulk", json={"ids": ids, "category": "Nope"}).status_code == 422
    b_only = [t["id"] for t in tx(b, hid) if t["description"] == "B SHOP"]
    assert a.post("/api/transactions/bulk", json={"ids": b_only, "category": "Shopping"}).status_code == 403
    assert a.get("/api/audit?limit=5").json()[0]["summary"].startswith("Changed 2 transactions")


def test_category_groups_rename_and_merge_across_history():
    a, b, hid, acc = setup()
    a.post(f"/api/households/{hid}/categories", json={"name": "Takeaway"})
    deliveroo = [t for t in tx(a, hid) if t["description"] == "DELIVEROO LONDON"][0]
    a.patch(f"/api/transactions/{deliveroo['id']}", json={"category": "Takeaway", "remember": True})
    a.post(f"/api/households/{hid}/budgets", json={"kind": "category", "category": "Takeaway", "amount": "50", "currency": "GBP"})
    assert a.put(f"/api/households/{hid}/category-groups", json={"category": "Takeaway", "group": "Food"}).json() == {"Takeaway": "Food"}
    assert b.put(f"/api/households/{hid}/category-groups", json={"category": "Groceries", "group": "Food"}).status_code == 403
    assert b.get(f"/api/households/{hid}/category-groups").json() == {"Takeaway": "Food"}
    # rename a custom category: lines, budgets, groups and learned rules follow
    r = a.post(f"/api/households/{hid}/categories/rename", json={"from": "Takeaway", "to": "Delivery"}).json()
    assert r["lines"] >= 1 and r["merged"] is False
    names = [c["name"] for c in a.get(f"/api/households/{hid}/categories").json()]
    assert "Delivery" in names and "Takeaway" not in names
    assert [t for t in tx(a, hid) if t["description"] == "DELIVEROO LONDON"][0]["category"] == "Delivery"
    assert a.get(f"/api/households/{hid}/category-groups").json() == {"Delivery": "Food"}
    assert [x for x in a.get(f"/api/households/{hid}/budgets").json() if x.get("label") == "Delivery"]
    assert [x for x in a.get("/api/me/rules").json()["learned"] if x["category"] == "Delivery"]
    # merge a built-in into another: the built-in stays offered, its lines move
    r = a.post(f"/api/households/{hid}/categories/rename", json={"from": "Delivery", "to": "eating out"}).json()
    assert r["merged"] is True and r["to"] == "Eating out"
    assert {t["category"] for t in tx(a, hid) if t["description"] in ("DELIVEROO LONDON", "PRET A MANGER")} == {"Eating out"}
    assert b.post(f"/api/households/{hid}/categories/rename", json={"from": "Groceries", "to": "Food"}).status_code == 403


def test_rules_preview_apply_and_run_on_import():
    a, b, hid, acc = setup()
    rule = {"name": "Big gadgets", "conditions": {"description": "gadget", "amount_min": "100", "direction": "out"},
            "actions": {"category": "Shopping", "add_tag": "Tech", "note": "Check warranty"}}
    p = a.post("/api/me/rules/preview", json={"conditions": rule["conditions"], "actions": rule["actions"]}).json()
    assert p["matching"] == 1 and p["would_change"] == 1 and p["sample"][0]["changes"]["category"] == [None, "Shopping"]
    assert tx(a, hid, q="ZORBLAX")[0]["category"] is None                      # preview changes nothing
    r = a.post("/api/me/rules", json=rule).json()
    assert a.post(f"/api/me/rules/{r['id']}/apply").json() == {"changed": 1}
    z = tx(a, hid, q="ZORBLAX")[0]
    assert (z["category"], z["tags"], z["note"], z["category_source"]) == ("Shopping", ["Tech"], "Check warranty", "user_rule")
    # future imports follow the rule
    upload(a, acc, "s2.csv", f"Date,Description,Amount\n{T},ZORBLAX GADGETS MEGA,-300.00\n{T},ZORBLAX GADGETS MINI,-5.00\n".encode())
    new = {t["description"]: t for t in tx(a, hid, q="ZORBLAX GADGETS M")}
    assert new["ZORBLAX GADGETS MEGA"]["category"] == "Shopping" and new["ZORBLAX GADGETS MINI"]["category"] != "Shopping"
    # a transfer rule takes the line out of spending
    t = a.post("/api/me/rules", json={"name": "Gym is a transfer", "conditions": {"payee": "puregym"}, "actions": {"transfer": True}}).json()
    a.post(f"/api/me/rules/{t['id']}/apply")
    assert tx(a, hid, q="PUREGYM")[0]["transfer_group"] is not None
    assert b.get("/api/me/rules").json()["rules"] == [] and b.post(f"/api/me/rules/{r['id']}/apply").status_code == 404
    assert a.post("/api/me/rules", json={"name": "x", "conditions": {}, "actions": {"category": "Shopping"}}).status_code == 422
    assert a.post("/api/me/rules", json={"name": "x", "conditions": {"payee": "a"}, "actions": {}}).status_code == 422


def test_learned_rules_are_editable_and_become_full_rules():
    a, b, hid, acc = setup()
    pret = tx(a, hid, q="PRET")[0]
    a.patch(f"/api/transactions/{pret['id']}", json={"category": "Groceries", "remember": True})
    learned = a.get("/api/me/rules").json()["learned"]
    key = [x for x in learned if x["category"] == "Groceries"][0]["merchant_key"]
    assert a.put(f"/api/me/learned-rules/{key}", json={"category": "Eating out"}).status_code == 200
    r = a.post(f"/api/me/learned-rules/{key}/to-rule").json()
    assert r["conditions"] == {"payee": key} and r["actions"] == {"category": "Eating out", "transfer": False}
    assert all(x["merchant_key"] != key for x in a.get("/api/me/rules").json()["learned"])
    assert a.delete(f"/api/me/learned-rules/{key}").status_code == 404


def test_reconcile_locks_cleared_lines_and_can_be_undone(owner_engine):
    a, b, hid, acc = setup()
    lines = {t["description"]: t for t in tx(a, hid, account=acc)}
    pick = [lines["DELIVEROO LONDON"]["id"], lines["ACME LTD SALARY"]["id"]]
    assert a.post(f"/api/accounts/{acc}/cleared", json={"ids": pick}).json() == {"changed": 2}
    st = a.get(f"/api/accounts/{acc}/reconcile").json()
    assert Decimal(st["cleared_balance"]) == Decimal("1969.00") and st["cleared_count"] == 2
    bad = a.post(f"/api/accounts/{acc}/reconcile", json={"statement_date": str(T), "statement_balance": "1970.00"})
    assert bad.status_code == 409 and "difference +1.00" in bad.json()["detail"]
    ok = a.post(f"/api/accounts/{acc}/reconcile", json={"statement_date": str(T), "statement_balance": "1969.00"}).json()
    assert ok["locked"] == 2 and Decimal(ok["starting_balance"]) == Decimal("1969.00") and ok["starting_from"] == "last reconciliation"
    locked = {t["description"]: t for t in tx(a, hid, account=acc)}
    assert locked["DELIVEROO LONDON"]["reconciled"] is True and locked["PRET A MANGER"]["reconciled"] is False
    from sqlalchemy import text
    with owner_engine.connect() as c:
        batch = c.execute(text("SELECT import_batch_id FROM transactions WHERE id = :t"), {"t": pick[0]}).scalar()
    assert a.delete(f"/api/imports/{batch}").status_code == 409
    assert a.post(f"/api/accounts/{acc}/cleared", json={"ids": pick, "cleared": False}).json() == {"changed": 0}   # locked
    assert b.get(f"/api/accounts/{acc}/reconcile").status_code == 403
    u = a.post(f"/api/accounts/{acc}/reconcile/undo").json()
    assert u["unlocked"] == 2 and u["starting_from"] == "opening balance"
    assert a.post(f"/api/accounts/{acc}/reconcile/undo").status_code == 409
