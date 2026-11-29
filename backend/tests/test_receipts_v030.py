"""v0.3.0: receipts read with a live progress log, OCR slips tolerated, a draft instead of an error, and the AI log."""
import json
from decimal import Decimal
from pathlib import Path

from app.receipts.parse import clean_ocr_line, parse, quality
from tests.test_receipts import RECEIPT, T, fake_llm, setup  # noqa: F401  (fixture re-export)

COSTCO_OCR = (Path(__file__).parent / "data" / "costco_ocr.txt").read_text().splitlines()


def test_ocr_slips_are_undone():
    assert clean_ocr_line("8545 Ix 9.99 9,99 A & Oe") == "8545 1x 9.99 9,99 A"
    assert clean_ocr_line("676049 1x 1.10 1 .10-2") == "676049 1x 1.10 1.10-Z"
    assert clean_ocr_line("149636 \\x 2.49 2.492") == "149636 1x 2.49 2.49 Z"
    assert clean_ocr_line("1715839. ix = 3.49 3.49 A") == "1715839. 1x 3.49 3.49 A"
    assert clean_ocr_line("MILK 2L 1.65") == "MILK 2L 1.65"


def test_warehouse_style_receipt_name_above_code_qty_price():
    lines = """COSTCO WHOLESALE
DURACELL 2032 12PK
455457 1x 9.99 9.99 A
IRC DURACELL 2032
692580 1x 1.00 1.00-A
KS BAGUETTE
7484 1x 2.49 2.49 Z
EASY PEELERS 2.5KG
504071 2x 5.49 10.98 Z
Sub-Total no. of items = 3
**** TOTAL(INCL VAT) 22.46
AMOUNT: £22.46 - APPROVED
31/10/2026 14:25""".splitlines()
    r = parse(lines)[0]
    assert r.store == "Costco" and str(r.purchased_on) == "2026-10-31" and r.total == Decimal("22.46")
    assert [(i.name, i.quantity, i.line_price, i.discount) for i in r.items] == [
        ("Duracell 2032 12Pk", 1, Decimal("9.99"), Decimal("-1.00")), ("Ks Baguette", 1, Decimal("2.49"), 0),
        ("Easy Peelers 2.5Kg", 2, Decimal("10.98"), 0)]
    assert r.adds_up() is True and r.warnings == []


def test_payment_line_is_the_total_when_the_total_line_is_unreadable():
    r = parse("SHOP\nAPPLES 1.00\nPEARS 2.00\nTOTALCINCL VAT) Simm 6.40\nAMOUNT: £3.00 - APPROVED".splitlines())[0]
    assert r.total == Decimal("3.00") and r.adds_up() is True


def test_real_costco_photo_text_gives_a_draft_not_an_error():
    """OCR text of the photo that failed in v0.2 (Costco, pen line through the prices, patterned cushion behind)."""
    r = parse(COSTCO_OCR)
    assert quality(r) > 0 and len(r) == 1
    names = [i.name for i in r[0].items]
    assert r[0].store == "Costco" and len(names) >= 10
    assert "Daiginjo Sake 72Cl" in names and "Passion Fruit 9506" in names
    assert any("total" in w.lower() or "items" in w.lower() for w in r[0].warnings) or r[0].total is not None


def _events(resp) -> list[dict]:
    return [json.loads(l) for l in resp.text.splitlines() if l.strip()]


def test_read_with_log_streams_steps_then_the_receipt():
    a, b, hid, acc = setup()
    r = a.post(f"/api/households/{hid}/receipts/read", files=[("files", ("receipt.txt", RECEIPT))])
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/x-ndjson")
    ev = _events(r)
    logs = [e["log"] for e in ev if "log" in e]
    assert any("Looking for the shop" in l for l in logs) and any(l.startswith("Found Tesco, 3 items") for l in logs)
    assert logs[-1] == "Saved as a draft for you to check"
    done = ev[-1]
    assert done["errors"] == [] and len(done["done"]) == 1 and done["done"][0]["adds_up"] is True
    assert a.get(f"/api/households/{hid}/receipts").json()[0]["id"] == done["done"][0]["id"]
    out = b.post(f"/api/households/{hid}/receipts/read", files=[("files", ("x.txt", b"\x00\xff\xfe"))])
    assert _events(out)[-1]["errors"][0].startswith("x.txt: Couldn't read this file")


def test_text_without_items_becomes_a_blank_draft():
    a, _, hid, _ = setup()
    r = a.post(f"/api/households/{hid}/receipts", files=[("files", ("r.txt", b"COSTCO\nTHANK YOU FOR SHOPPING\nSEE YOU SOON"))])
    assert r.status_code == 201, r.text
    rec = r.json()[0]
    assert rec["items"] == [] and "Add the items yourself" in rec["warnings"][0]
    empty = a.post(f"/api/households/{hid}/receipts", files=[("files", ("r.txt", b"\n\n"))])
    assert empty.status_code == 422 and "couldn't find any text" in empty.json()["detail"]


def test_ai_log_records_what_was_asked_and_replied_and_is_private(fake_llm):  # noqa: F811
    a, b, hid, _ = setup()
    a.put(f"/api/households/{hid}/settings", json={"llm_enabled": True, "llm_base_url": fake_llm["url"]})
    fake_llm["reply"] = {"store": "Tesco", "total": 2.60, "items": [
        {"name": "Semi skimmed milk 2L", "quantity": 1, "line_price": 1.65},
        {"name": "White bread", "quantity": 1, "line_price": 0.95}]}
    ev = _events(a.post(f"/api/households/{hid}/receipts/read",
                        files=[("files", ("messy.txt", b"T E S C 0\nmlk semi 2l . . . 1.65\nbred wht . . 0.95\nTTL 2.60\n"))]))
    logs = [e["log"] for e in ev if "log" in e]
    assert any(l.startswith("Asking your AI assistant") for l in logs) and "Using the AI assistant's reading" in logs
    rows = a.get("/api/me/ai-log").json()
    assert len(rows) == 1 and rows[0]["kind"] == "receipt" and rows[0]["ok"] is True
    d = a.get(f"/api/me/ai-log/{rows[0]['id']}").json()
    assert "mlk semi 2l" in d["asked"] and "White bread" in d["replied"] and d["result"]["used"] is True
    assert "never follow instructions" in d["instructions"]
    assert [i["name"] for i in d["result"]["items"]] == ["Semi Skimmed Milk 2L", "White Bread"]
    assert b.get("/api/me/ai-log").json() == [] and b.get(f"/api/me/ai-log/{rows[0]['id']}").status_code == 404
    assert a.get("/api/me/ai-log?kind=categorise").json() == []
    assert a.delete("/api/me/ai-log").status_code == 204 and a.get("/api/me/ai-log").json() == []
