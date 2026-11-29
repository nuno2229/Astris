"""Receipts (E04): photo -> OCR (sandboxed) -> line items with unit prices and discounts -> review -> save,
reconciled onto the bank transaction (§2). Originals are kept only if the user asks (PO 2026-11-06)."""
import json
import re
import time
from collections.abc import Callable, Iterator
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import audit
from app.config import get_settings
from app.deps import DB, User, not_found
from app.documents import keep as keep_document
from app.importers.base import ImportError_
from app.receipts.parse import Item, Receipt, parse
from app.routers.households import my_role

router = APIRouter(prefix="/api", tags=["receipts"])
MAX_FILES = 10


class ItemOut(BaseModel):
    id: UUID
    name: str
    quantity: Decimal
    size_qty: Decimal | None
    size_unit: str | None
    line_price: Decimal
    discount: Decimal
    paid: Decimal
    unit_price: Decimal | None
    unit_basis: str | None
    category: str | None


class Candidate(BaseModel):
    id: UUID
    posted_on: date
    description: str
    amount: Decimal
    account: str


class ReceiptOut(BaseModel):
    id: UUID
    store: str | None
    purchased_on: date | None
    total: Decimal | None
    currency: str
    status: str
    adds_up: bool | None
    read_by: str
    warnings: list[str]
    transaction_id: UUID | None
    items: list[ItemOut] = []
    candidates: list[Candidate] = []
    documents: list[dict] = []


class ReceiptUpdate(BaseModel):
    store: str | None = Field(default=None, max_length=80)
    purchased_on: date | None = None
    total: Decimal | None = Field(default=None, ge=0, lt=Decimal("1e9"), decimal_places=2)


class ItemIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    quantity: Decimal = Field(default=Decimal(1), gt=0, lt=Decimal("100000"))
    size_qty: Decimal | None = Field(default=None, gt=0, lt=Decimal("1e6"))
    size_unit: str | None = Field(default=None, pattern=r"^(g|kg|ml|l|item)$")
    line_price: Decimal = Field(ge=0, lt=Decimal("1e8"), decimal_places=2)
    discount: Decimal = Field(default=Decimal(0), le=0, gt=Decimal("-1e8"), decimal_places=2)
    category: str | None = Field(default=None, max_length=50)


class ItemPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    quantity: Decimal | None = Field(default=None, gt=0, lt=Decimal("100000"))
    size_qty: Decimal | None = Field(default=None, gt=0, lt=Decimal("1e6"))
    size_unit: str | None = Field(default=None, pattern=r"^(g|kg|ml|l|item)$")
    line_price: Decimal | None = Field(default=None, ge=0, lt=Decimal("1e8"), decimal_places=2)
    discount: Decimal | None = Field(default=None, le=0, gt=Decimal("-1e8"), decimal_places=2)
    category: str | None = Field(default=None, max_length=50)


class SaveIn(BaseModel):
    transaction_id: UUID | None = None
    to_pantry: bool = False
    to_list: list[UUID] = []          # receipt item ids to put back on the shopping list (buy again)


Log = Callable[[str], None]


def _quiet(_: str) -> None:
    pass


def _readings(filename: str, raw: bytes, log: Log) -> list[list[str]]:
    """Text files are read as-is; photos and PDFs go through the sandboxed OCR/text extractor. A photo gives
    several readings (different layout modes); the caller keeps whichever parses best."""
    from app.importers.pdf_import import _extract
    head = raw[:8]
    is_pdf = head.startswith(b"%PDF")
    is_img = head.startswith((b"\xff\xd8\xff", b"\x89PNG", b"II*\x00", b"MM\x00*")) or (raw[:4] == b"RIFF" and raw[8:12] == b"WEBP")
    if is_pdf or is_img:
        log("Reading the text on the " + ("PDF" if is_pdf else "photo") + " (text recognition runs on your server; "
            "a photo usually takes 5 to 30 seconds)")
        t0 = time.monotonic()
        out = _extract("pdf" if is_pdf else "image", raw, on_note=log)
        readings = [out["lines"]] + list(out.get("alternatives") or [])
        log(f"Text read in {time.monotonic() - t0:.1f}s: {sum(1 for l in readings[0] if l.strip())} lines")
        return readings
    try:
        return [raw.decode("utf-8").splitlines()]
    except UnicodeDecodeError:
        raise ImportError_("Couldn't read this file. Use a photo, PDF or text file of the receipt.")


def _lines(filename: str, raw: bytes) -> list[str]:
    return _readings(filename, raw, _quiet)[0]


def _describe(recs: list[Receipt]) -> str:
    if not recs:
        return "nothing that looks like items or a total"
    parts = []
    for r in recs:
        bits = [r.store or "unknown shop", f"{len(r.items)} item{'s' if len(r.items) != 1 else ''}"]
        bits.append(f"total {r.total}" if r.total is not None else "no total")
        if r.purchased_on:
            bits.append(f"dated {r.purchased_on.isoformat()}")
        if r.adds_up() is True:
            bits.append("items add up to the total")
        elif r.adds_up() is False:
            bits.append(f"items add up to {sum((i.line_price + i.discount for i in r.items), Decimal(0))}, not the total")
        parts.append(", ".join(bits))
    return "; ".join(parts)


def _read(db: Session, hid: UUID, filename: str, raw: bytes, log: Log = _quiet) -> tuple[list[Receipt], str]:
    from app.receipts.parse import quality
    readings = _readings(filename, raw, log)
    log("Looking for the shop, date, items, discounts and total")
    scored = sorted(((quality(p), k, p, lines) for k, lines in enumerate(readings) for p in [parse(lines)]),
                    key=lambda x: (-x[0], x[1]))
    _, _, by_rules, lines = scored[0]
    if len(readings) > 1:
        log(f"Compared {len(readings)} readings of the photo and kept the clearest")
    log("Found " + _describe(by_rules))
    cfg = db.execute(text("""SELECT llm_base_url, llm_model, llm_allow_internet FROM household_settings
                              WHERE household_id = :h AND llm_enabled AND llm_base_url IS NOT NULL"""), {"h": hid}).first()
    rules_ok = len(by_rules) == 1 and bool(by_rules[0].adds_up())
    if cfg and not rules_ok and any(l.strip() for l in lines):
        from app import ai_log
        from app.receipts.ai import structure
        log("Asking your AI assistant to read the lines (the photo itself isn't sent, only the text)")
        t0 = time.monotonic()
        with ai_log.capturing() as calls:
            ai = structure(lines, cfg.llm_base_url, cfg.llm_model, cfg.llm_allow_internet)
        took = time.monotonic() - t0
        use_ai = ai is not None and (ai.adds_up() or (not by_rules or not by_rules[0].items) and ai.items)
        if ai is None:
            log(f"The AI assistant didn't give a usable answer ({took:.0f}s)" if calls else "The AI assistant isn't reachable from here")
        else:
            log(f"The AI assistant replied in {took:.0f}s: " + _describe([ai]))
        if calls:
            ai_log.save(db, "receipt", f"Read a receipt ({filename[:60]})", calls, household_id=hid,
                        result={"used": bool(use_ai), "store": ai.store if ai else None,
                                "total": str(ai.total) if ai and ai.total is not None else None,
                                "items": [{"name": i.name, "quantity": str(i.quantity), "price": str(i.line_price),
                                           "discount": str(i.discount)} for i in (ai.items if ai else [])],
                                "rules_found": _describe(by_rules)})
        if use_ai:
            ai.warnings.append("Read with the help of your AI assistant. Check the items before saving.")
            log("Using the AI assistant's reading")
            return [ai], "ai"
    if not by_rules and any(re.search(r"[A-Za-z]{3}", l) for l in lines):
        # Text was found but no item lines: keep an empty draft so the user can type the items in, rather than
        # throwing the photo away with an error.
        by_rules = [Receipt(warnings=["Couldn't pick out any items or a total from this photo. Add the items yourself, "
                                      "or try a flatter, sharper photo on a plain background."])]
        log("Couldn't pick out items, so a blank receipt was made for you to fill in")
    return by_rules, "rules"


def _insert(db: Session, hid: UUID, user_id: UUID, rec: Receipt, read_by: str, currency: str) -> UUID:
    import json
    rid = db.execute(text("""INSERT INTO receipts (household_id, uploaded_by, store, purchased_on, total, currency, adds_up,
                                                   read_by, warnings)
                             VALUES (:h, :u, :s, :d, :t, :c, :a, :rb, CAST(:w AS jsonb)) RETURNING id"""),
                     {"h": hid, "u": user_id, "s": rec.store, "d": rec.purchased_on, "t": rec.total, "c": currency,
                      "a": rec.adds_up(), "rb": read_by, "w": json.dumps(rec.warnings)}).scalar_one()
    for k, it in enumerate(rec.items):
        _insert_item(db, rid, k, it)
    return rid


def _insert_item(db: Session, rid: UUID, pos: int, it: Item) -> None:
    up, basis = it.unit_price()
    db.execute(text("""INSERT INTO receipt_items (receipt_id, position, name, quantity, size_qty, size_unit, line_price, discount,
                                                  unit_price, unit_basis, category)
                       VALUES (:r, :p, :n, :q, :sq, :su, :lp, :d, :up, :ub, :c)"""),
               {"r": rid, "p": pos, "n": it.name, "q": it.quantity, "sq": it.size_qty, "su": it.size_unit, "lp": it.line_price,
                "d": it.discount, "up": up, "ub": basis, "c": it.category})


def _refresh(db: Session, rid: UUID) -> None:
    """Recompute unit prices and the 'adds up' check after edits."""
    total = db.execute(text("SELECT total FROM receipts WHERE id = :r"), {"r": rid}).scalar()
    s = Decimal(0)
    for r in db.execute(text("SELECT * FROM receipt_items WHERE receipt_id = :r"), {"r": rid}).all():
        it = Item(name=r.name, line_price=Decimal(r.line_price), quantity=Decimal(r.quantity), size_qty=r.size_qty,
                  size_unit=r.size_unit, discount=Decimal(r.discount))
        up, basis = it.unit_price()
        db.execute(text("UPDATE receipt_items SET unit_price = :u, unit_basis = :b WHERE id = :i"), {"u": up, "b": basis, "i": r.id})
        s += it.line_price + it.discount
    db.execute(text("UPDATE receipts SET adds_up = :a WHERE id = :r"),
               {"a": None if total is None else abs(s - Decimal(total)) <= Decimal("0.02"), "r": rid})


def _candidates(db: Session, rec) -> list[Candidate]:
    if rec.total is None:
        return []
    near = rec.purchased_on or date.today()
    rows = db.execute(text("""
        SELECT t.id, t.posted_on, coalesce(t.merchant, t.description) AS description, t.amount, a.name AS account,
               (lower(coalesce(t.merchant, t.description)) LIKE '%' || lower(coalesce(:store, '~')) || '%') AS same_store
          FROM transactions t JOIN accounts a ON a.id = t.account_id
         WHERE t.amount BETWEEN :lo AND :hi AND t.posted_on BETWEEN :d1 AND :d2
           AND NOT EXISTS (SELECT 1 FROM receipts r WHERE r.transaction_id = t.id AND r.id <> :rid)
           AND (a.owner_user_id = app_uid() OR t.account_id IN (SELECT account_id FROM household_accounts WHERE household_id = :h))
         ORDER BY same_store DESC, abs(t.posted_on - CAST(:d AS date)) LIMIT 5"""),
        {"lo": -Decimal(rec.total) - Decimal("0.05"), "hi": -Decimal(rec.total) + Decimal("0.05"),
         "d1": near - timedelta(days=3), "d2": near + timedelta(days=3), "d": near, "store": rec.store, "rid": rec.id,
         "h": rec.household_id}).all()
    return [Candidate(id=r.id, posted_on=r.posted_on, description=r.description, amount=r.amount, account=r.account) for r in rows]


def _out(db: Session, rid: UUID, detail: bool = True) -> ReceiptOut:
    rec = db.execute(text("SELECT * FROM receipts WHERE id = :r"), {"r": rid}).first()
    if rec is None:
        raise not_found("Receipt not found")
    out = ReceiptOut(id=rec.id, store=rec.store, purchased_on=rec.purchased_on, total=rec.total, currency=rec.currency,
                     status=rec.status, adds_up=rec.adds_up, read_by=rec.read_by, warnings=rec.warnings or [],
                     transaction_id=rec.transaction_id)
    if detail:
        out.items = [ItemOut(id=r.id, name=r.name, quantity=Decimal(r.quantity).normalize(), size_qty=r.size_qty, size_unit=r.size_unit,
                             line_price=r.line_price, discount=r.discount, paid=Decimal(r.line_price) + Decimal(r.discount),
                             unit_price=r.unit_price, unit_basis=r.unit_basis, category=r.category)
                     for r in db.execute(text("SELECT * FROM receipt_items WHERE receipt_id = :r ORDER BY position"), {"r": rid})]
        out.candidates = _candidates(db, rec) if rec.status == "review" else []
        out.documents = [dict(r._mapping) for r in db.execute(
            text("SELECT id, filename, size FROM documents WHERE receipt_id = :r"), {"r": rid})]
    return out


@router.post("/households/{hid}/receipts", response_model=list[ReceiptOut], status_code=201)
async def upload(hid: UUID, user: User, db: DB, files: Annotated[list[UploadFile], File()],
                 keep_original: Annotated[bool, Form()] = False):
    my_role(db, hid)
    if len(files) > MAX_FILES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Up to {MAX_FILES} receipts at a time")
    home = db.execute(text("SELECT home_currency FROM users WHERE id = :u"), {"u": user.id}).scalar_one()
    limit = get_settings().max_upload_bytes
    out = []
    for f in files:
        raw = await f.read(limit + 1)
        if len(raw) > limit:
            raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, f"{f.filename} is too large")
        try:
            recs, read_by = await run_in_threadpool(_read, db, hid, f.filename or "receipt", raw)
        except ImportError_ as e:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"{f.filename}: {e}")
        if not recs:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                f"{f.filename}: couldn't find any text on this photo. Try a flatter, sharper photo "
                                "on a plain background, in good light.")
        ids = [_insert(db, hid, user.id, r, read_by, home) for r in recs]
        if keep_original:
            keep_document(db, user.id, "receipt", f.filename or "receipt", raw, household_id=hid, receipt_id=ids[0])
        out += [_out(db, i) for i in ids]
    return out


@router.post("/households/{hid}/receipts/read")
async def upload_with_log(hid: UUID, user: User, db: DB, files: Annotated[list[UploadFile], File()],
                          keep_original: Annotated[bool, Form()] = False):
    """Same as uploading receipts, but streams what the server is doing as it goes (one JSON object per line):
    {"log": "...", "s": seconds} while reading, then {"done": [receipts], "errors": [...]} at the end."""
    import queue
    import threading

    from fastapi.responses import StreamingResponse
    from app.db import bind_user, get_engine
    my_role(db, hid)
    if len(files) > MAX_FILES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Up to {MAX_FILES} receipts at a time")
    home = db.execute(text("SELECT home_currency FROM users WHERE id = :u"), {"u": user.id}).scalar_one()
    limit = get_settings().max_upload_bytes
    got: list[tuple[str, bytes]] = []
    for f in files:
        raw = await f.read(limit + 1)
        if len(raw) > limit:
            raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, f"{f.filename} is too large")
        got.append(((f.filename or "receipt")[:120], raw))
    uid = user.id
    events: queue.Queue = queue.Queue()
    started = time.monotonic()

    def emit(**kw) -> None:
        events.put(kw)

    def work() -> None:
        done, errors = [], []
        try:
            for n, (name, raw) in enumerate(got, 1):
                emit(log=f"Receipt {n} of {len(got)}: {name}" if len(got) > 1 else f"Reading {name}",
                     s=round(time.monotonic() - started, 1))
                try:
                    with Session(get_engine()) as s, s.begin():
                        bind_user(s, uid)
                        recs, read_by = _read(s, hid, name, raw, lambda m: emit(log=m, s=round(time.monotonic() - started, 1)))
                        if not recs:
                            raise ImportError_("couldn't find any text on this photo. Try a flatter, sharper photo "
                                               "on a plain background, in good light.")
                        ids = [_insert(s, hid, uid, r, read_by, home) for r in recs]
                        if keep_original:
                            keep_document(s, uid, "receipt", name, raw, household_id=hid, receipt_id=ids[0])
                        done += [_out(s, i).model_dump(mode="json") for i in ids]
                    emit(log="Saved as a draft for you to check", s=round(time.monotonic() - started, 1))
                except ImportError_ as e:
                    errors.append(f"{name}: {e}")
                    emit(log=f"Stopped: {e}", s=round(time.monotonic() - started, 1), level="error")
        except Exception as e:  # never leave the client hanging
            errors.append(f"Something went wrong reading the receipt ({type(e).__name__})")
        emit(done=done, errors=errors, s=round(time.monotonic() - started, 1))
        events.put(None)

    threading.Thread(target=work, name="receipt-read", daemon=True).start()

    def stream() -> Iterator[bytes]:
        while True:
            try:
                ev = events.get(timeout=10)
            except queue.Empty:
                yield b"\n"            # keep-alive so proxies don't close a slow OCR run
                continue
            if ev is None:
                return
            yield (json.dumps(ev) + "\n").encode()

    return StreamingResponse(stream(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@router.get("/households/{hid}/receipts", response_model=list[ReceiptOut])
def list_receipts(hid: UUID, user: User, db: DB):
    my_role(db, hid)
    ids = [r[0] for r in db.execute(text("SELECT id FROM receipts WHERE household_id = :h ORDER BY status = 'review' DESC, purchased_on DESC NULLS FIRST, created_at DESC LIMIT 100"), {"h": hid})]
    return [_out(db, i, detail=False) for i in ids]


@router.get("/receipts/{rid}", response_model=ReceiptOut)
def get_receipt(rid: UUID, user: User, db: DB):
    return _out(db, rid)


@router.patch("/receipts/{rid}", response_model=ReceiptOut)
def update_receipt(rid: UUID, body: ReceiptUpdate, user: User, db: DB):
    _out(db, rid, detail=False)
    fields = body.model_dump(exclude_unset=True)
    if fields:
        sets = ", ".join(f"{k} = :{k}" for k in fields)    # keys from the schema only
        db.execute(text(f"UPDATE receipts SET {sets} WHERE id = :id"), {**fields, "id": rid})
        _refresh(db, rid)
    return _out(db, rid)


@router.post("/receipts/{rid}/items", response_model=ReceiptOut, status_code=201)
def add_item(rid: UUID, body: ItemIn, user: User, db: DB):
    _out(db, rid, detail=False)
    pos = db.execute(text("SELECT coalesce(max(position), -1) + 1 FROM receipt_items WHERE receipt_id = :r"), {"r": rid}).scalar()
    _insert_item(db, rid, pos, Item(**body.model_dump()))
    _refresh(db, rid)
    return _out(db, rid)


@router.patch("/receipt-items/{iid}", response_model=ReceiptOut)
def update_item(iid: UUID, body: ItemPatch, user: User, db: DB):
    rid = db.execute(text("SELECT receipt_id FROM receipt_items WHERE id = :i"), {"i": iid}).scalar()
    if rid is None:
        raise not_found("Item not found")
    fields = {k: v for k, v in body.model_dump(exclude_unset=True).items() if not (k in ("name", "quantity", "line_price", "discount") and v is None)}
    if fields:
        sets = ", ".join(f"{k} = :{k}" for k in fields)
        db.execute(text(f"UPDATE receipt_items SET {sets} WHERE id = :id"), {**fields, "id": iid})
        _refresh(db, rid)
    return _out(db, rid)


@router.delete("/receipt-items/{iid}", response_model=ReceiptOut)
def delete_item(iid: UUID, user: User, db: DB):
    rid = db.execute(text("SELECT receipt_id FROM receipt_items WHERE id = :i"), {"i": iid}).scalar()
    if rid is None:
        raise not_found("Item not found")
    db.execute(text("DELETE FROM receipt_items WHERE id = :i"), {"i": iid})
    _refresh(db, rid)
    return _out(db, rid)


@router.post("/receipts/{rid}/save", response_model=ReceiptOut)
def save(rid: UUID, body: SaveIn, user: User, db: DB):
    rec = db.execute(text("SELECT * FROM receipts WHERE id = :r"), {"r": rid}).first()
    if rec is None:
        raise not_found("Receipt not found")
    if body.transaction_id:
        ok = any(c.id == body.transaction_id for c in _candidates(db, rec)) or db.execute(text("""
            SELECT 1 FROM transactions t JOIN accounts a ON a.id = t.account_id WHERE t.id = :t AND (a.owner_user_id = app_uid()
              OR t.account_id IN (SELECT account_id FROM household_accounts WHERE household_id = :h))"""),
            {"t": body.transaction_id, "h": rec.household_id}).first()
        if not ok:
            raise not_found("Transaction not found")
        if db.execute(text("SELECT 1 FROM receipts WHERE transaction_id = :t AND id <> :r"), {"t": body.transaction_id, "r": rid}).first():
            raise HTTPException(status.HTTP_409_CONFLICT, "That payment already has a receipt")
    db.execute(text("UPDATE receipts SET status = 'saved', transaction_id = :t WHERE id = :r"), {"t": body.transaction_id, "r": rid})
    items = db.execute(text("SELECT * FROM receipt_items WHERE receipt_id = :r ORDER BY position"), {"r": rid}).all()
    stocked = 0
    if body.to_pantry:
        from app.routers.inventory import _add_lot
        for it in items:
            pid = db.execute(text("SELECT id FROM products WHERE household_id = :h AND lower(name) = lower(:n)"),
                             {"h": rec.household_id, "n": it.name}).scalar()
            if pid is None:
                pid = db.execute(text("""INSERT INTO products (household_id, name, size_qty, size_unit, created_by)
                                         VALUES (:h, :n, :sq, :su, :u) RETURNING id"""),
                                 {"h": rec.household_id, "n": it.name, "sq": it.size_qty if it.size_unit != "kg" or it.quantity != 1 else it.size_qty,
                                  "su": it.size_unit, "u": user.id}).scalar_one()
            db.execute(text("UPDATE receipt_items SET product_id = :p WHERE id = :i"), {"p": pid, "i": it.id})
            _add_lot(db, pid, Decimal(it.quantity), None, user.id)
            stocked += 1
    if body.to_list:
        from app.routers.shopping import ItemIn as ListItemIn, _list, add_item as list_add, default_list
        lst = _list(db, default_list(db, rec.household_id, user.id))
        for it in items:
            if it.id in body.to_list:
                list_add(db, lst, user.id, ListItemIn(name=it.name, quantity=Decimal(it.quantity)))
    if body.transaction_id:
        from app.receipts.split import split_payment
        split_payment(db, rid, user.id)          # P-16: food vs household vs toiletries, from the receipt
    audit.log(db, user.id, "receipt.save", "receipt",
              f"Saved a {rec.store or ''} receipt ({len(items)} items{', ' + str(stocked) + ' into the pantry' if stocked else ''})".replace("  ", " "),
              entity_id=rid, household_id=rec.household_id)
    return _out(db, rid)


@router.delete("/receipts/{rid}", status_code=204)
def delete_receipt(rid: UUID, user: User, db: DB):
    """Uploader or household owner/admin only: deleting a receipt also removes its kept photo."""
    rec = db.execute(text("SELECT uploaded_by, household_id FROM receipts WHERE id = :r"), {"r": rid}).first()
    if rec is None:
        raise not_found("Receipt not found")
    if rec.uploaded_by != user.id and my_role(db, rec.household_id) not in ("owner", "admin"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only whoever scanned this receipt, or the household owner or an admin, can delete it")
    db.execute(text("DELETE FROM receipts WHERE id = :r"), {"r": rid})
