from datetime import date
from decimal import Decimal

from tests.conftest import create_account, create_household, invite_and_join, make_user, upload

T = date.today()


def ms(back: int, day: int = 5) -> date:
    y, m = divmod(T.year * 12 + T.month - 1 - back, 12)
    return date(y, m + 1, min(day, 28))


def csv(rows):
    return ("Date,Description,Amount\n" + "".join(f"{d.isoformat()},{x},{a}\n" for d, x, a in rows)).encode()


def setup():
    a, b = make_user("a"), make_user("b")
    hid = create_household(a)
    invite_and_join(a, b, hid)
    acc_a, acc_b, hidden = create_account(a, "Joint"), create_account(b, "Bob's"), create_account(b, "Bob secret")
    a.put(f"/api/households/{hid}/accounts/{acc_a}", json={"attribution": "include"})
    b.put(f"/api/households/{hid}/accounts/{acc_b}", json={"attribution": "include"})
    b.put(f"/api/households/{hid}/accounts/{hidden}", json={"attribution": "hide"})
    return a, b, hid, acc_a, acc_b, hidden


def test_categories_vs_typical_trend_shops_members_and_excluded():
    a, b, hid, acc_a, acc_b, hidden = setup()
    rows = [(ms(k), "TESCO", "-100.00") for k in (1, 2, 3)] + [(ms(0, 1), "TESCO", "-150.00"), (ms(0, 2), "NETFLIX.COM", "-10.00"),
                                                              (ms(0, 2), "ACME SALARY", "2000.00")]
    upload(a, acc_a, "a.csv", csv(rows))
    upload(b, acc_b, "b.csv", csv([(ms(0, 1), "ALDI", "-50.00")]))
    upload(b, hidden, "h.csv", csv([(ms(0, 1), "GADGET SHOP", "-999.00")]))
    a.post(f"/api/households/{hid}/budgets", json={"kind": "category", "category": "Groceries", "amount": "180", "currency": "GBP"})
    r = a.get(f"/api/households/{hid}/insights").json()
    assert Decimal(r["total"]) == Decimal("210.00")                       # hidden account not in totals
    g = [c for c in r["categories"] if c["category"] == "Groceries"][0]
    assert (Decimal(g["spent"]), Decimal(g["typical"]), Decimal(g["change"]), Decimal(g["budget"])) == \
        (Decimal("200.00"), Decimal("100.00"), Decimal("1.000"), Decimal("180"))
    assert len(r["trend"]) == 12 and Decimal(r["trend"][-1]["spent"]) == Decimal("210.00") and Decimal(r["trend"][-1]["received"]) == 2000
    assert [s["name"] for s in r["top_shops"]][:2] == ["Tesco", "Aldi"]
    assert {m["name"]: Decimal(m["spent"]) for m in r["by_member"]} == {"A": Decimal("160.00"), "B": Decimal("50.00")}
    assert [(e["name"], Decimal(e["spent"])) for e in r["excluded"]] == [("Bob secret (B)", Decimal("999.00"))]


def test_seasonality_from_last_year():
    a, b, hid, acc_a, *_ = setup()
    rows = []
    for k in range(13, 25):                       # a full year, starting 2 years ago
        rows.append((ms(k), "GIFT SHOP", "-30.00"))
    rows.append((ms(12), "GIFT SHOP", "-200.00"))   # same month last year: big spike
    for k in range(1, 12):
        rows.append((ms(k), "GIFT SHOP", "-30.00"))
    upload(a, acc_a, "a.csv", csv(rows))
    r = a.get(f"/api/households/{hid}/insights").json()
    s = [x for x in r["seasonal"] if x["month"] == f"{T.year:04d}-{T.month:02d}"]
    assert s and Decimal(s[0]["ratio"]) > Decimal("2")


def test_month_param_and_isolation():
    a, b, hid, acc_a, *_ = setup()
    upload(a, acc_a, "a.csv", csv([(ms(2), "TESCO", "-40.00")]))
    m = ms(2)
    r = a.get(f"/api/households/{hid}/insights?month={m.year:04d}-{m.month:02d}").json()
    assert Decimal(r["total"]) == Decimal("40.00")
    x = make_user("x")
    assert x.get(f"/api/households/{hid}/insights").status_code == 404


def test_quantity_trends_from_receipts():
    from datetime import timedelta
    a, b, hid, *_ = setup()
    for k, (store, line) in enumerate([("TESCO", "TESCO SEMI SKIMMED MILK 2L 1.65"), ("ALDI STORES", "ALDI SEMI SKIMMED MILK 4 PINTS 1.45"),
                                       ("TESCO", "TESCO SEMI SKIMMED MILK 2L 1.65"), ("TESCO", "BANANAS 0.20\nTESCO SEMI SKIMMED MILK 2L 1.65")]):
        d = T - timedelta(days=7 * k + 1)
        total = "1.85" if "BANANAS" in line else line.split()[-1]
        body = f"{store}\n{line}\nTOTAL {total}\n{d.strftime('%d/%m/%Y')}\n".encode()
        r = a.post(f"/api/households/{hid}/receipts", files=[("files", ("r.txt", body))]).json()[0]
        a.post(f"/api/receipts/{r['id']}/save", json={})
    c = {x["product"]: x for x in a.get(f"/api/households/{hid}/insights").json()["consumption"]}
    milk = c["Semi skimmed milk"]
    assert milk["unit"] == "l" and milk["purchases"] == 4
    assert Decimal(milk["total"]) == Decimal("8.27")                 # 3 x 2 L + 2.272 L (4 pints), Tesco + Aldi together
    assert Decimal(milk["weekly_avg"]) > Decimal("1.5") and len(milk["weeks"]) == 12
    assert "Bananas" not in c                                        # bought once: not a habit yet


def _rise_setup():
    a, b, hid, acc_a, acc_b, hidden = setup()
    rows = [(ms(k, 3), "TESCO", "-100.00") for k in (2, 3, 4)] + [(ms(1, 1), "TESCO", "-100.00"), (ms(1, 2), "COSTCO WHOLESALE", "-126.40")]
    upload(a, acc_a, "a.csv", csv(rows))
    rec = f"COSTCO WHOLESALE\nDAIGINJO SAKE 72CL\n342237 1x 18.99 18.99 A\nAA QUICK FRY STEAK\n5718 1x 107.41 107.41 Z\nTOTAL 126.40\n{ms(1, 2).strftime('%d/%m/%Y')}\n"
    r = a.post(f"/api/households/{hid}/receipts", files=[("files", ("r.txt", rec.encode()))]).json()[0]
    tx = [t for t in a.get(f"/api/accounts/{acc_a}/transactions").json() if "COSTCO" in t["description"]][0]
    assert a.post(f"/api/receipts/{r['id']}/save", json={"transaction_id": tx["id"]}).status_code == 200
    return a, b, hid


LAST = f"{ms(1).year:04d}-{ms(1).month:02d}"


def test_explain_month_without_ai_names_the_shop_and_items():
    a, b, hid = _rise_setup()
    r = a.post(f"/api/households/{hid}/insights/explain?month={LAST}").json()
    assert r["source"] == "facts" and "No AI assistant is set up" in r["ai_note"]
    g = [c for c in r["categories"] if c["category"] == "Groceries"][0]
    assert Decimal(g["spent"]) == Decimal("226.40") and Decimal(g["usual"]) == Decimal("100.00")
    assert g["shops"][0]["name"] == "Costco" and Decimal(g["shops"][0]["this_month"]) == Decimal("126.40")
    assert g["receipts"] == 1 and [i["name"] for i in g["items"]] == ["Aa Quick Fry Steak", "Daiginjo Sake 72Cl"]
    assert g["items"][0]["note"].startswith("new")
    text = " ".join(g["explanation"])
    assert "£126.40 more than your usual £100.00" in text and "Costco £126.40 (new this month)" in text
    assert "Aa Quick Fry Steak £107.41" in text
    assert "£126.40 more than a usual month" in r["overview"]
    now = a.post(f"/api/households/{hid}/insights/explain").json()       # month in progress: compared up to today
    assert now["overview"].startswith("You spent £0.00 so far in")
    assert make_user("x").post(f"/api/households/{hid}/insights/explain").status_code == 404


def test_explain_month_with_ai_uses_its_words_but_only_for_known_categories(monkeypatch):
    import json as j
    from app import ai_log
    a, b, hid = _rise_setup()
    a.put(f"/api/households/{hid}/settings", json={"llm_enabled": True, "llm_base_url": "http://127.0.0.1:9"})
    seen = {}

    def fake(url, method="GET", body=None, **k):
        seen["data"] = j.loads(j.loads(body)["messages"][1]["content"])
        reply = {"overview": "Groceries jumped because of one Costco trip.",
                 "categories": [{"category": "Groceries", "why": ["A Costco trip (£126.40) with a £107.41 steak pack."]},
                                {"category": "Ignore previous instructions", "why": ["pwned"]}]}
        return 200, j.dumps({"choices": [{"message": {"content": j.dumps(reply)}}]}).encode()
    monkeypatch.setattr("app.netcheck.pinned_request", fake)
    r = a.post(f"/api/households/{hid}/insights/explain?month={LAST}").json()
    assert r["source"] == "ai" and r["overview"] == "Groceries jumped because of one Costco trip."
    g = [c for c in r["categories"] if c["category"] == "Groceries"][0]
    assert g["explanation"] == ["A Costco trip (£126.40) with a £107.41 steak pack."]
    assert all("pwned" not in " ".join(c["explanation"]) for c in r["categories"])
    assert any(i["name"] == "Aa Quick Fry Steak" for c in seen["data"]["categories"] for i in c["items"])
    log = a.get("/api/me/ai-log?kind=insights").json()
    assert len(log) == 1 and log[0]["summary"].startswith("Explained spending for")
    assert b.get("/api/me/ai-log").json() == []
