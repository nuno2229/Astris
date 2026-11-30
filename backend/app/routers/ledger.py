"""Statement import into the ledger + transaction lists + dashboard summary (M1)."""
from datetime import date, datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from decimal import Decimal
from sqlalchemy import text

from app.config import get_settings
from app.deps import DB, User, not_found
from app.importers.base import ImportError_, assign_fingerprints, check_amount
from app.importers.detect import parse_statement
from app.routers.accounts import require_own_account
from app.routers.households import my_role
from app.schemas import ImportResult, ManualTxIn, MoveToWalletIn, TransactionDetails, TransactionOut, TransactionUpdate, TransactionUpdated
from app.categorise import rules as cat_rules
from app.categorise.service import apply_rules, correct
from app import audit
from app.categorise.worker import worker
from app.recurring import detect as detect_recurring
from app.routers.recurring import RecurringOut, household_recurring
from app.routers.subscriptions import household_subscriptions

router = APIRouter(prefix="/api", tags=["ledger"])

_TX_COLS = "t.id, t.account_id, t.posted_on, t.amount, t.currency, t.description, t.merchant, " \
           "t.counterparty, t.category, t.running_balance, t.category_source, t.category_confidence, " \
           "t.needs_review, (a.owner_user_id = app_uid()) AS editable, t.merchant_key, t.source, " \
           "t.original_amount, t.original_currency, t.transfer_group, t.refund_of, " \
           "EXISTS (SELECT 1 FROM transaction_splits s WHERE s.transaction_id = t.id) AS split, " \
           "(SELECT r.id FROM receipts r WHERE r.transaction_id = t.id LIMIT 1) AS receipt_id, t.note, t.tags, " \
           "(a.owner_user_id = app_uid() AND EXISTS (SELECT 1 FROM payees p WHERE p.user_id = app_uid() " \
           "AND p.merchant_key = t.merchant_key AND p.logo IS NOT NULL)) AS payee_logo, t.cleared, " \
           "(t.reconciled_at IS NOT NULL) AS reconciled"


def parse_checked(filename: str, raw: bytes, options: dict | None = None):
    """Parse + the shared validation gate every importer goes through. Raises ImportError_."""
    parsed = parse_statement(filename, raw, options)
    for t in parsed.transactions:
        t.amount = check_amount(t.amount)
        t.running_balance = check_amount(t.running_balance, "balance")
        t.original_amount = check_amount(t.original_amount, "foreign amount")
    return parsed


def save_parsed(db: DB, user_id: UUID, acc, filename: str, parsed, run_id: UUID | None = None) -> tuple[UUID, int, int]:
    """Insert a parsed statement as one batch; duplicates are skipped by fingerprint. Returns (batch, total, new)."""
    if parsed.currency and parsed.currency != acc.currency:
        parsed.warnings.append(
            f"Statement currency {parsed.currency} differs from account currency {acc.currency}; "
            f"amounts were stored as {acc.currency}.")
    batch_id = db.execute(text("""INSERT INTO import_batches (account_id, imported_by, filename, format, run_id)
                                  VALUES (:a, :u, :f, :fmt, :r) RETURNING id"""),
                          {"a": acc.id, "u": user_id, "f": filename[:255], "fmt": parsed.format, "r": run_id}).scalar_one()
    rows = [{
        "a": acc.id, "b": batch_id, "d": t.posted_on, "amt": t.amount, "c": acc.currency,
        "desc": t.description[:500], "cp": (t.counterparty or None) and t.counterparty[:200],
        "bal": t.running_balance, "fp": fp, "bc": t.bank_category,
        "oa": t.original_amount if t.original_currency and t.original_currency != acc.currency else None,
        "oc": t.original_currency if t.original_currency and t.original_currency != acc.currency else None,
    } for t, fp in zip(parsed.transactions, assign_fingerprints(parsed.transactions))]
    # keep statement order: insert oldest first (newest-first files are reversed) with a per-row timestamp, so
    # "latest balance" on a day with several transactions is the statement's last line, not a random one
    txs = parsed.transactions
    if txs and txs[0].posted_on > txs[-1].posted_on:
        rows.reverse()
    new = 0
    for r in rows:
        new += db.execute(text("""
            INSERT INTO transactions (account_id, import_batch_id, posted_on, amount, currency, description,
                                      counterparty, running_balance, fingerprint, original_amount, original_currency, bank_category,
                                      created_at)
            VALUES (:a, :b, :d, :amt, :c, :desc, :cp, :bal, :fp, :oa, :oc, :bc, clock_timestamp())
            ON CONFLICT (account_id, fingerprint) DO NOTHING"""), r).rowcount
    total = len(rows)
    db.execute(text("UPDATE import_batches SET rows_total = :t, rows_new = :n, rows_duplicate = :d WHERE id = :b"),
               {"t": total, "n": new, "d": total - new, "b": batch_id})
    return batch_id, total, new


def after_import(db: DB, user_id: UUID, account_ids) -> None:
    apply_rules(db, user_id)              # instant offline categories; the LLM refines in the background
    from app.rules_engine import run_on_new
    run_on_new(db, user_id)               # your own rules (E26-07) on the lines this import added
    from app.routers.goals import apply_rules as goal_rules
    goal_rules(db, user_id)               # transfers you said count toward a savings goal (E11)
    from app.pots import link_pots
    link_pots(db, user_id)                # "To Bills pot": savings, not spending (PO 2026-11-08)
    from app.transfers import auto_link
    auto_link(db, user_id)                # current -> savings, card repayments: not spending (P-1)
    from app.refunds import auto_link as refunds
    refunds(db, user_id)
    from app.receipts.autolink import link_waiting_receipts
    link_waiting_receipts(db, user_id)    # receipts scanned before this statement: link (never double count) and split                  # money back from a shop: netted off that purchase's category (P-2)
    for aid in set(account_ids):
        detect_recurring(db, user_id, aid)  # regular payments, next due dates, missed/changed amounts (E06)
    from app.categorise.service import requeue_account
    for aid in set(account_ids):
        requeue_account(db, aid)          # rows the AI skipped or failed on before get another look with this import
    worker.wake()                         # the AI pass picks up the new rows straight after this commit


@router.post("/accounts/{aid}/imports", response_model=ImportResult, status_code=201)
async def import_statement(aid: UUID, user: User, db: DB, file: Annotated[UploadFile, File()],
                           keep_original: Annotated[bool, Form()] = False):
    acc = require_own_account(db, user, aid)  # bank import is the account master (§2): owner imports
    limit = get_settings().max_upload_bytes
    raw = await file.read(limit + 1)
    if len(raw) > limit:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "File too large")
    try:
        # parsing can be slow (PDF/OCR): keep it off the event loop so other requests aren't blocked
        from app.importers import profiles
        parsed = await run_in_threadpool(parse_checked, file.filename or "upload", raw, profiles.find(db, file.filename or "upload", raw))
    except ImportError_ as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    batch_id, total, new = save_parsed(db, user.id, acc, file.filename or "upload", parsed)
    if keep_original:   # opt-in (PO 2026-11-06); statements are visible to their owner only
        from app.documents import keep
        keep(db, user.id, "statement", file.filename or "statement", raw, account_id=aid, import_batch_id=batch_id)
    after_import(db, user.id, [aid])
    audit.log(db, user.id, "import.batch", "import", f"Imported {file.filename or 'a statement'}: {new} new",
              entity_id=batch_id, account_id=aid, after={"batch_id": batch_id, "rows_new": new})
    return ImportResult(batch_id=batch_id, format=parsed.format, rows_total=total, rows_new=new,
                        rows_duplicate=total - new, warnings=parsed.warnings)


@router.delete("/imports/{bid}", status_code=204)
def undo_import(bid: UUID, user: User, db: DB):
    """Undo a whole import (removes only the rows that import added)."""
    b = db.execute(text("SELECT account_id, filename FROM import_batches WHERE id = :b"), {"b": bid}).first()
    if b and db.execute(text("SELECT 1 FROM transactions WHERE import_batch_id = :b AND reconciled_at IS NOT NULL LIMIT 1"),
                        {"b": bid}).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Some lines from this import are reconciled. Undo the reconciliation first.")
    n = db.execute(text("DELETE FROM import_batches WHERE id = :b"), {"b": bid}).rowcount
    if not n:
        raise not_found("Import not found")
    audit.log(db, user.id, "import.undo", "import", f"Removed import {b.filename}", entity_id=bid, account_id=b.account_id)


@router.get("/accounts/{aid}/transactions", response_model=list[TransactionOut])
def account_transactions(aid: UUID, user: User, db: DB,
                         limit: Annotated[int, Query(ge=1, le=500)] = 100,
                         offset: Annotated[int, Query(ge=0)] = 0):
    rows = db.execute(text(f"""SELECT {_TX_COLS} FROM transactions t JOIN accounts a ON a.id = t.account_id
                               WHERE t.account_id = :a
                               ORDER BY t.posted_on DESC, t.created_at DESC LIMIT :l OFFSET :o"""),
                      {"a": aid, "l": limit, "o": offset}).all()
    if not rows and db.execute(text("SELECT 1 FROM accounts WHERE id = :a"), {"a": aid}).first() is None:
        raise not_found("Account not found")
    return [TransactionOut(**r._mapping) for r in rows]


@router.get("/households/{hid}/transactions", response_model=list[TransactionOut])
def household_transactions(hid: UUID, user: User, db: DB,
                           q: Annotated[str | None, Query(max_length=100)] = None,
                           review: bool = False,
                           category: Annotated[str | None, Query(max_length=50)] = None,
                           limit: Annotated[int, Query(ge=1, le=500)] = 100,
                           offset: Annotated[int, Query(ge=0)] = 0,
                           tag: Annotated[str | None, Query(max_length=30)] = None,
                           payee: Annotated[str | None, Query(max_length=100)] = None,
                           date_from: date | None = None, date_to: date | None = None,
                           amount_min: Annotated[Decimal | None, Query(ge=0, lt=Decimal("1e9"))] = None,
                           amount_max: Annotated[Decimal | None, Query(ge=0, lt=Decimal("1e9"))] = None,
                           direction: Annotated[str | None, Query(pattern="^(in|out)$")] = None,
                           account: UUID | None = None,
                           uncategorised: bool = False):
    """All transactions on accounts shared into this household (include AND hide — attribution never strips access),
    plus the viewer's own accounts that aren't shared (only the viewer sees those; household totals don't count them).
    Without this a freshly imported, not-yet-shared account showed nothing anywhere (fixed 2026-11-29).
    q also searches notes (E26-01); tag matches in any capitalisation (E26-02); payee = a merchant key (E26-03).
    Filter bar (E26-04): dates (inclusive), size of the amount either way, in/out, one account, uncategorised only."""
    my_role(db, hid)
    rows = db.execute(text(f"""
        SELECT {_TX_COLS} FROM transactions t
          JOIN accounts a ON a.id = t.account_id
          LEFT JOIN household_accounts ha ON ha.account_id = t.account_id AND ha.household_id = :h AND (ha.frozen_at IS NULL OR (t.posted_on <= ha.until AND t.created_at <= ha.frozen_at))
          LEFT JOIN household_people ow ON ow.household_id = :h AND ow.user_id = a.owner_user_id
         WHERE ((ha.account_id IS NOT NULL AND ow.user_id IS NOT NULL) OR a.owner_user_id = app_uid())
           AND (CAST(:q AS text) IS NULL OR t.description ILIKE '%' || CAST(:q AS text) || '%'
                OR t.merchant ILIKE '%' || CAST(:q AS text) || '%' OR t.note ILIKE '%' || CAST(:q AS text) || '%')
           AND (NOT :review OR t.needs_review)
           AND (CAST(:cat AS text) IS NULL OR t.category = CAST(:cat AS text))
           AND (CAST(:tag AS text) IS NULL OR EXISTS (SELECT 1 FROM unnest(t.tags) x WHERE lower(x) = lower(CAST(:tag AS text))))
           AND (CAST(:payee AS text) IS NULL OR t.merchant_key = CAST(:payee AS text))
           AND (CAST(:df AS date) IS NULL OR t.posted_on >= CAST(:df AS date))
           AND (CAST(:dt AS date) IS NULL OR t.posted_on <= CAST(:dt AS date))
           AND (CAST(:amin AS numeric) IS NULL OR abs(t.amount) >= CAST(:amin AS numeric))
           AND (CAST(:amax AS numeric) IS NULL OR abs(t.amount) <= CAST(:amax AS numeric))
           AND (CAST(:dir AS text) IS NULL OR (CAST(:dir AS text) = 'in' AND t.amount > 0) OR (CAST(:dir AS text) = 'out' AND t.amount < 0))
           AND (CAST(:acc AS uuid) IS NULL OR t.account_id = CAST(:acc AS uuid))
           AND (NOT :unc OR t.category IS NULL)
         ORDER BY t.posted_on DESC, t.created_at DESC LIMIT :l OFFSET :o"""),
        {"h": hid, "q": q, "review": review, "cat": category, "l": limit, "o": offset,
         "tag": (tag or "").strip() or None, "payee": payee, "df": date_from, "dt": date_to, "amin": amount_min,
         "amax": amount_max, "dir": direction, "acc": account, "unc": uncategorised})
    return [TransactionOut(**r._mapping) for r in rows]


class CurrencyTotals(BaseModel):
    currency: str
    spent: Decimal
    received: Decimal
    spent_today: Decimal


class DaySpend(BaseModel):
    currency: str
    day: date
    spent: Decimal


class Converted(BaseModel):
    currency: str                 # the viewer's home currency (E08-07)
    spent: Decimal
    received: Decimal
    spent_today: Decimal
    missing: list[str]            # included currencies with no exchange rate (shown separately, never guessed)
    daily: list[DaySpend]


class Summary(BaseModel):
    household_id: UUID
    period_start: date
    period_end: date
    included: list[CurrencyTotals]   # household roll-up: 'include' accounts only (§3.5)
    excluded: list[CurrencyTotals]   # transparency breakdown of 'hide' accounts (§3.5, §17)
    accounts_included: int
    accounts_excluded: int
    recent: list[TransactionOut]
    daily: list[DaySpend] = []       # included accounts only, days with spending (§17 time series, M1 scale)
    needs_review: int = 0            # transactions whose category is uncertain (E05-03)
    upcoming: list[RecurringOut] = []  # regular payments due in the next 14 days (E06-04)
    missed: list[RecurringOut] = []    # expected but never arrived (E06-03)
    scheduled: list[dict] = []         # known bills/income from a calendar, next 14 days (G-5)
    cards_due: list[dict] = []         # credit card payments due in the next 14 days, or overdue (v0.4.0)
    converted: Converted | None = None
    subscription_alerts: list[dict] = []
    goals: list[dict] = []          # active savings goals, for the Home widget (E11)
    budgets: list[dict] = []        # budgets you can see, most urgent first (E12)
    stock: dict = {}                # pantry: low / expiring soon / expired (E14)  # trial ending/converted, charged after cancel, renewing soon (E07-04)


@router.get("/households/{hid}/summary", response_model=Summary)
def household_summary(hid: UUID, user: User, db: DB,
                      month: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}$")] = None,
                      start: date | None = None, end: date | None = None):
    """Totals for a month (default: this month) or any date range start..end (both days included, v0.3.0)."""
    my_role(db, hid)
    today = date.today()
    if start or end:
        if not (start and end) or end < start or (end - start).days > 3 * 366:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Pick a start and end date, at most 3 years apart")
        end = end + timedelta(days=1)          # exclusive from here on
    else:
        start = date.fromisoformat(month + "-01") if month else today.replace(day=1)
        end = (start.replace(year=start.year + 1, month=1) if start.month == 12
               else start.replace(month=start.month + 1))
    rows = db.execute(text("""
        SELECT ha.attribution, t.currency,
               COALESCE(SUM(-t.amount) FILTER (WHERE (t.amount < 0 OR t.refund_of IS NOT NULL)), 0) AS spent,
               COALESCE(SUM(t.amount)  FILTER (WHERE (t.amount > 0 AND t.refund_of IS NULL)), 0) AS received,
               COALESCE(SUM(-t.amount) FILTER (WHERE (t.amount < 0 OR t.refund_of IS NOT NULL) AND t.posted_on = :today), 0) AS spent_today
          FROM transactions t
          JOIN household_accounts ha ON ha.account_id = t.account_id AND ha.household_id = :h AND (ha.frozen_at IS NULL OR (t.posted_on <= ha.until AND t.created_at <= ha.frozen_at))
          JOIN accounts a ON a.id = t.account_id
          JOIN household_people ow ON ow.household_id = :h AND ow.user_id = a.owner_user_id
         WHERE t.posted_on >= :s AND t.posted_on < :e AND t.transfer_group IS NULL
         GROUP BY ha.attribution, t.currency ORDER BY t.currency"""),
        {"h": hid, "s": start, "e": end, "today": today}).all()
    counts = dict(db.execute(text("""
        SELECT ha.attribution, count(*) FROM household_accounts ha
          JOIN accounts a ON a.id = ha.account_id
          JOIN household_people ow ON ow.household_id = ha.household_id AND ow.user_id = a.owner_user_id
         WHERE ha.household_id = :h GROUP BY ha.attribution"""), {"h": hid}).all())
    daily = db.execute(text("""
        SELECT t.currency, t.posted_on AS day, SUM(-t.amount) AS spent
          FROM transactions t
          JOIN household_accounts ha ON ha.account_id = t.account_id AND ha.household_id = :h AND ha.attribution = 'include' AND (ha.frozen_at IS NULL OR (t.posted_on <= ha.until AND t.created_at <= ha.frozen_at))
          JOIN accounts a ON a.id = t.account_id
          JOIN household_people ow ON ow.household_id = :h AND ow.user_id = a.owner_user_id
         WHERE t.posted_on >= :s AND t.posted_on < :e AND (t.amount < 0 OR t.refund_of IS NOT NULL) AND t.transfer_group IS NULL
         GROUP BY t.currency, t.posted_on ORDER BY t.posted_on"""), {"h": hid, "s": start, "e": end}).all()
    recent = household_transactions(hid, user, db, None, False, None, 12, 0, None, None)
    rec = household_recurring(db, hid)
    review_count = db.execute(text("""
        SELECT count(*) FROM transactions t
          JOIN household_accounts ha ON ha.account_id = t.account_id AND ha.household_id = :h AND (ha.frozen_at IS NULL OR (t.posted_on <= ha.until AND t.created_at <= ha.frozen_at))
          JOIN accounts a ON a.id = t.account_id
          JOIN memberships ow ON ow.household_id = :h AND ow.user_id = a.owner_user_id
         WHERE t.needs_review"""), {"h": hid}).scalar_one()
    pick = lambda attr: [CurrencyTotals(currency=r.currency, spent=r.spent, received=r.received,
                                        spent_today=r.spent_today) for r in rows if r.attribution == attr]
    home = db.execute(text("SELECT home_currency FROM users WHERE id = :u"), {"u": user.id}).scalar_one()
    from app.routers.fx import rate_table, convert
    rates = rate_table(db, hid)
    inc_rows = [r for r in rows if r.attribution == "include"]
    missing = sorted({r.currency for r in inc_rows if convert(Decimal(1), r.currency, home, rates) is None})
    conv = lambda v, c: convert(Decimal(v), c, home, rates) or Decimal(0)
    by_day: dict = {}
    for d in daily:
        if d.currency not in missing:
            by_day[d.day] = by_day.get(d.day, Decimal(0)) + conv(d.spent, d.currency)
    converted = Converted(
        currency=home, missing=missing,
        spent=sum((conv(r.spent, r.currency) for r in inc_rows if r.currency not in missing), Decimal(0)).quantize(Decimal("0.01")),
        received=sum((conv(r.received, r.currency) for r in inc_rows if r.currency not in missing), Decimal(0)).quantize(Decimal("0.01")),
        spent_today=sum((conv(r.spent_today, r.currency) for r in inc_rows if r.currency not in missing), Decimal(0)).quantize(Decimal("0.01")),
        daily=[DaySpend(currency=home, day=k, spent=v.quantize(Decimal("0.01"))) for k, v in sorted(by_day.items())])
    from app.routers.goals import household_goals
    goal_cards = [g.model_dump(include={"id", "name", "target", "currency", "saved", "progress", "achieved", "deadline",
                                        "on_track", "projected_date"}) for g in household_goals(db, hid, user.id)]
    from app.routers.budgets import visible_budgets
    budget_cards = [b.model_dump(include={"id", "label", "scope", "period", "amount", "currency", "spent", "committed",
                                          "used", "level", "message"}) for b in visible_budgets(db, hid, user.id)]
    from app.routers.inventory import household_stock
    pantry = household_stock(db, hid)
    stock = {"products": len(pantry), "low": [p.name for p in pantry if p.low][:8],
             "expiring": [{"name": p.name, "days_left": min(l.days_left for l in p.lots if l.state == "soon")}
                          for p in pantry if any(l.state == "soon" for l in p.lots)][:8],
             "expired": sum(1 for p in pantry for l in p.lots if l.state == "expired")}
    return Summary(household_id=hid, converted=converted, goals=goal_cards, budgets=budget_cards, stock=stock, period_start=start, period_end=end, included=pick("include"),
                   excluded=pick("hide"), accounts_included=counts.get("include", 0),
                   accounts_excluded=counts.get("hide", 0), recent=recent,
                   daily=[DaySpend(**r._mapping) for r in daily], needs_review=review_count,
                   upcoming=[r for r in rec if r.status == "active" and r.next_date <= today + timedelta(days=14)][:6],
                   missed=[r for r in rec if r.status == "missed"],
                   scheduled=[i.model_dump(mode="json") for i in _calendar_upcoming(db, hid)][:6],
                   cards_due=_cards_due(db, hid, today),
                   subscription_alerts=[{"subscription_id": str(sub.id), "provider": sub.provider, **a.model_dump()}
                                        for sub in household_subscriptions(db, hid) for a in sub.alerts
                                        if a.kind != "renewing" or (sub.next_renewal and (sub.next_renewal - today).days <= 3)])


def _cards_due(db, hid, today):
    from app.cards import due_soon
    return [{**d, "account_id": str(d["account_id"]), "due_on": d["due_on"].isoformat(),
             "amount": str(d["amount"]) if d["amount"] is not None else None} for d in due_soon(db, hid, today, 14)]


def _calendar_upcoming(db, hid):
    from app.routers.calendar import upcoming
    return upcoming(db, hid)


@router.get("/categories", response_model=list[str])
def categories(user: User, db: DB, household_id: UUID | None = None):
    """Built-in categories plus the household's own (G-13); without a household, those of all your households."""
    from app.categorise import custom
    if household_id:
        my_role(db, household_id)
        return custom.for_household(db, household_id)
    return custom.for_user(db)


@router.patch("/transactions/{tid}", response_model=TransactionUpdated)
def update_transaction(tid: UUID, body: TransactionUpdate, user: User, db: DB):
    """Set a category by hand (account owner only). remember=True teaches the app this merchant."""
    from app.categorise import custom
    if body.category not in custom.for_user(db):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown category")
    row = db.execute(text("""SELECT a.owner_user_id FROM transactions t JOIN accounts a ON a.id = t.account_id
                              WHERE t.id = :t"""), {"t": tid}).first()
    if row is None:
        raise not_found("Transaction not found")
    if row.owner_user_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the account owner can change this")
    before = db.execute(text("""SELECT t.category, t.merchant, t.category_source, t.category_confidence, t.needs_review,
                                       t.merchant_key, t.description, t.account_id FROM transactions t WHERE t.id = :t"""),
                        {"t": tid}).one()
    prev_rule = db.execute(text("SELECT category, merchant FROM merchant_rules WHERE user_id = :u AND merchant_key = :k"),
                           {"u": user.id, "k": before.merchant_key}).first() if before.merchant_key else None
    n = correct(db, user.id, tid, body.category, (body.merchant or "").strip() or None, body.remember)
    audit.log(db, user.id, "tx.category", "transaction",
              f"{before.merchant or before.description}: {before.category or 'no category'} → {body.category}"
              + (f" (+{n} more)" if n else ""),
              entity_id=tid, account_id=before.account_id, reason=body.reason,
              before={"category": before.category, "merchant": before.merchant, "category_source": before.category_source,
                      "category_confidence": before.category_confidence, "needs_review": before.needs_review,
                      "rule": dict(prev_rule._mapping) if prev_rule else None},
              after={"category": body.category, "rule_key": before.merchant_key if body.remember else None})
    tx = db.execute(text(f"SELECT {_TX_COLS} FROM transactions t JOIN accounts a ON a.id = t.account_id WHERE t.id = :t"),
                    {"t": tid}).one()
    return TransactionUpdated(transaction=TransactionOut(**tx._mapping), also_updated=n)


def clean_tags(tags: list[str]) -> list[str]:
    """Trim, squash spaces, drop empties and repeats in any capitalisation (the first spelling wins)."""
    out, seen = [], set()
    for t in tags:
        t = " ".join(str(t).replace(",", " ").split())
        if not t:
            continue
        if len(t) > 30:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Keep each tag to 30 characters")
        if t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    if len(out) > 10:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Up to 10 tags per transaction")
    return out


@router.patch("/transactions/{tid}/details", response_model=TransactionOut)
def update_details(tid: UUID, body: TransactionDetails, user: User, db: DB):
    """Note and tags (E26-01/02). Account owner only, like every other change to a transaction."""
    row = _own_tx(db, user, tid)
    sent = body.model_fields_set
    note = (body.note or "").strip() or None if "note" in sent else row.note
    tags = clean_tags(body.tags or []) if "tags" in sent else list(row.tags)
    if note == row.note and tags == list(row.tags):
        return _tx_out(db, tid)
    db.execute(text("UPDATE transactions SET note = :n, tags = CAST(:g AS text[]) WHERE id = :t"), {"n": note, "g": tags, "t": tid})
    what = " and ".join(w for w, changed in (("note", note != row.note), ("tags", tags != list(row.tags))) if changed)
    audit.log(db, user.id, "tx.details", "transaction", f"{row.merchant or row.description}: changed {what}",
              entity_id=tid, account_id=row.account_id,
              before={"note": row.note, "tags": list(row.tags)}, after={"note": note, "tags": tags})
    return _tx_out(db, tid)


@router.get("/households/{hid}/tags")
def household_tags(hid: UUID, user: User, db: DB) -> list[dict]:
    """Tags in use on this household's transactions, most used first; capitalisation from the latest use."""
    my_role(db, hid)
    rows = db.execute(text("""
        SELECT (array_agg(x ORDER BY t.posted_on DESC))[1] AS tag, count(*) AS count
          FROM transactions t CROSS JOIN LATERAL unnest(t.tags) x
          JOIN household_accounts ha ON ha.account_id = t.account_id AND ha.household_id = :h AND (ha.frozen_at IS NULL OR (t.posted_on <= ha.until AND t.created_at <= ha.frozen_at))
          JOIN accounts a ON a.id = t.account_id
          JOIN household_people ow ON ow.household_id = :h AND ow.user_id = a.owner_user_id
         GROUP BY lower(x) ORDER BY count(*) DESC, lower(x) LIMIT 200"""), {"h": hid}).all()
    return [{"tag": r.tag, "count": r.count} for r in rows]


def _own_tx(db: DB, user, tid: UUID):
    row = db.execute(text("""SELECT t.*, a.owner_user_id, a.type AS account_type, a.currency AS account_currency,
                                    a.name AS account_name
                               FROM transactions t JOIN accounts a ON a.id = t.account_id WHERE t.id = :t"""),
                     {"t": tid}).first()
    if row is None:
        raise not_found("Transaction not found")
    if row.owner_user_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the account owner can change this")
    return row


def _tx_out(db: DB, tid: UUID) -> TransactionOut:
    return TransactionOut(**db.execute(text(f"SELECT {_TX_COLS} FROM transactions t JOIN accounts a ON a.id = t.account_id "
                                            "WHERE t.id = :t"), {"t": tid}).one()._mapping)


@router.post("/accounts/{aid}/transactions", response_model=TransactionOut, status_code=201)
def add_manual(aid: UUID, body: ManualTxIn, user: User, db: DB):
    """Manual entry (cash spend, top-up, anything a statement won't show). Owner only (E08-02)."""
    import uuid as _uuid
    acc = require_own_account(db, user, aid)
    from app.categorise import custom
    if body.category is not None and body.category not in custom.for_user(db):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown category")
    if (body.original_amount is None) != (body.original_currency is None):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Give both the foreign amount and its currency")
    tid = db.execute(text("""
        INSERT INTO transactions (account_id, posted_on, amount, currency, description, category, category_source,
                                  category_confidence, needs_review, ai_status, fingerprint, source, created_by,
                                  original_amount, original_currency)
        VALUES (:a, :d, :amt, :c, :desc, :cat, CAST(:src AS category_source), :conf, false, :st, :fp, 'manual', :u, :oa, :oc)
        RETURNING id"""),
        {"a": aid, "d": body.posted_on, "amt": body.amount, "c": acc.currency, "desc": body.description.strip(),
         "cat": body.category, "src": "user" if body.category else None, "conf": 1 if body.category else None,
         "st": "done" if body.category else "pending", "fp": f"manual:{_uuid.uuid4()}", "u": user.id,
         "oa": body.original_amount, "oc": body.original_currency}).scalar_one()
    if not body.category:
        apply_rules(db, user.id)
    audit.log(db, user.id, "tx.create", "transaction", f"Added {body.description.strip()} ({body.amount} {acc.currency})",
              entity_id=tid, account_id=aid, after=audit.tx_row(db, tid))
    return _tx_out(db, tid)


@router.delete("/transactions/{tid}", status_code=204)
def delete_manual(tid: UUID, user: User, db: DB, reason: Annotated[str | None, Query(max_length=300)] = None):
    """Only entries you typed in (or cash-count adjustments) can be deleted; statement lines are the record (§2)."""
    row = _own_tx(db, user, tid)
    if row.source not in ("manual", "adjustment"):
        raise HTTPException(status.HTTP_409_CONFLICT, "Imported statement lines can't be deleted. Undo the import instead.")
    if row.reconciled_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This line is reconciled. Undo the reconciliation first to delete it.")
    snapshot = audit.tx_row(db, tid)
    db.execute(text("DELETE FROM transactions WHERE id = :t"), {"t": tid})
    audit.log(db, user.id, "tx.delete", "transaction", f"Deleted {row.description} ({row.amount} {row.currency})",
              entity_id=tid, account_id=row.account_id, before=snapshot, reason=reason)


@router.post("/transactions/{tid}/move-to-wallet", response_model=TransactionOut)
def move_to_wallet(tid: UUID, body: MoveToWalletIn, user: User, db: DB):
    """Reconcile an ATM withdrawal into your cash wallet (E08-03). Both legs become one transfer, so the cash
    isn't counted as spending twice (once at the ATM, again when spent)."""
    import uuid as _uuid
    tx = _own_tx(db, user, tid)
    if tx.amount >= 0 or tx.account_type == "cash":
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Pick a withdrawal from a bank or card account")
    if tx.transfer_group:
        raise HTTPException(status.HTTP_409_CONFLICT, "Already moved into a wallet")
    wallet = db.execute(text("SELECT id, currency, type, owner_user_id FROM accounts WHERE id = :w"), {"w": body.wallet_id}).first()
    if wallet is None or wallet.owner_user_id != user.id or wallet.type != "cash":
        raise not_found("Cash wallet not found")
    if wallet.currency == tx.account_currency:
        amount = -Decimal(tx.amount)
    elif tx.original_currency == wallet.currency and tx.original_amount is not None:
        amount = abs(Decimal(tx.original_amount))       # e.g. €200 from an ATM abroad, charged in £
    else:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            f"This withdrawal isn't in {wallet.currency}. Add the cash to the wallet by hand.")
    group = _uuid.uuid4()
    db.execute(text("UPDATE transactions SET transfer_group = :g, category = 'Cash', category_source = 'user', "
                    "category_confidence = 1, needs_review = false WHERE id = :t"), {"g": group, "t": tid})
    db.execute(text("""
        INSERT INTO transactions (account_id, posted_on, amount, currency, description, category, category_source,
                                  category_confidence, needs_review, ai_status, fingerprint, source, created_by, transfer_group)
        VALUES (:w, :d, :amt, :c, :desc, 'Cash', 'user', 1, false, 'done', :fp, 'transfer', :u, :g)"""),
        {"w": wallet.id, "d": tx.posted_on, "amt": amount, "c": wallet.currency,
         "desc": f"Cash from {tx.account_name}", "fp": f"transfer:{group}", "u": user.id, "g": group})
    audit.log(db, user.id, "tx.move_to_wallet", "transaction", f"Moved {abs(tx.amount)} {tx.account_currency} cash into a wallet",
              entity_id=tid, account_id=tx.account_id, after={"transfer_group": group, "wallet_id": wallet.id})
    return _tx_out(db, tid)


# ---------- one transaction in context (v0.2.0 transaction screen) ----------

class MerchantMonth(BaseModel):
    month: date              # first day of the month
    total: Decimal           # money out (or in) at this merchant that month, as a positive number
    count: int


class MerchantVisit(BaseModel):
    id: UUID
    posted_on: date
    amount: Decimal
    account_id: UUID
    category: str | None


class TxInsights(BaseModel):
    transaction: TransactionOut
    account_name: str
    account_type: str
    account_icon: str | None = None
    account_logo_at: datetime | None = None
    merchant_name: str
    direction: str                     # "out" | "in"
    currency: str
    this_month: Decimal
    last_month: Decimal
    last_12_months: Decimal
    all_time: Decimal
    count: int                         # payments at this merchant (same direction and currency)
    average: Decimal
    biggest: Decimal
    first_seen: date | None
    days_since_previous: int | None    # since the visit before this one
    months: list[MerchantMonth]        # last 12 months, oldest first, zero months included
    recent: list[MerchantVisit]        # other payments here, newest first
    category_this_month: Decimal | None = None   # all your spending in this category this month
    share_of_category: Decimal | None = None     # this merchant's part of that, 0..1
    recurring: dict | None = None      # a regular payment: cadence, expected amount, next date


@router.get("/transactions/{tid}/insights", response_model=TxInsights)
def transaction_insights(tid: UUID, user: User, db: DB):
    """Everything about one payment: where it came from, and how much you spend at this merchant over time.
    Only counts transactions you can see (yours, and accounts shared into your households)."""
    row = db.execute(text(f"""SELECT {_TX_COLS}, a.name AS account_name, a.type AS account_type, a.icon AS account_icon,
                                     a.logo_at AS account_logo_at
                                FROM transactions t JOIN accounts a ON a.id = t.account_id WHERE t.id = :t"""),
                     {"t": tid}).first()
    if row is None:
        raise not_found("Transaction not found")
    m = dict(row._mapping)
    acct = {k: m.pop(k) for k in ("account_name", "account_type", "account_icon", "account_logo_at")}
    tx = TransactionOut(**m)
    out = tx.amount < 0
    sign = -1 if out else 1
    same = """(CASE WHEN CAST(:k AS text) IS NOT NULL THEN t.merchant_key = CAST(:k AS text)
                    ELSE lower(t.description) = lower(CAST(:desc AS text)) END)
              AND t.currency = :c AND (CASE WHEN :out THEN t.amount < 0 ELSE t.amount > 0 END)
              AND t.transfer_group IS NULL"""
    p = {"k": tx.merchant_key, "desc": tx.description, "c": tx.currency, "out": out, "s": sign, "d": tx.posted_on, "id": tid}
    today = date.today()
    month0 = today.replace(day=1)
    prev0 = (month0 - timedelta(days=1)).replace(day=1)
    year0 = date(month0.year - 1, month0.month, 1)
    if month0.month == 12:
        year0 = date(month0.year, 1, 1)
    else:
        year0 = date(month0.year - 1, month0.month + 1, 1)   # 12 months including this one
    agg = db.execute(text(f"""
        SELECT COALESCE(sum(t.amount * :s) FILTER (WHERE t.posted_on >= :m0), 0) AS this_month,
               COALESCE(sum(t.amount * :s) FILTER (WHERE t.posted_on >= :p0 AND t.posted_on < :m0), 0) AS last_month,
               COALESCE(sum(t.amount * :s) FILTER (WHERE t.posted_on >= :y0), 0) AS last_12_months,
               COALESCE(sum(t.amount * :s), 0) AS all_time, count(*) AS n,
               COALESCE(max(t.amount * :s), 0) AS biggest, min(t.posted_on) AS first_seen,
               (SELECT max(x.posted_on) FROM transactions x WHERE x.id <> :id AND x.posted_on <= :d
                  AND x.currency = :c AND (CASE WHEN CAST(:k AS text) IS NOT NULL THEN x.merchant_key = CAST(:k AS text)
                      ELSE lower(x.description) = lower(CAST(:desc AS text)) END)
                  AND (CASE WHEN :out THEN x.amount < 0 ELSE x.amount > 0 END)) AS prev
          FROM transactions t WHERE {same}"""), {**p, "m0": month0, "p0": prev0, "y0": year0}).one()
    months = {r.month: r for r in db.execute(text(f"""
        SELECT date_trunc('month', t.posted_on)::date AS month, sum(t.amount * :s) AS total, count(*) AS n
          FROM transactions t WHERE {same} AND t.posted_on >= :y0 GROUP BY 1"""), {**p, "y0": year0})}
    series, cur = [], year0
    while cur <= month0:
        r = months.get(cur)
        series.append(MerchantMonth(month=cur, total=Decimal(r.total) if r else Decimal(0), count=r.n if r else 0))
        cur = date(cur.year + (cur.month == 12), cur.month % 12 + 1, 1)
    series = series[-12:]
    recent = [MerchantVisit(**r._mapping) for r in db.execute(text(f"""
        SELECT t.id, t.posted_on, t.amount, t.account_id, t.category FROM transactions t
         WHERE {same} AND t.id <> :id ORDER BY t.posted_on DESC, t.created_at DESC LIMIT 6"""), p)]
    cat_total = share = None
    if tx.category and out:
        cat_total = Decimal(db.execute(text("""
            SELECT COALESCE(sum(-t.amount), 0) FROM transactions t JOIN accounts a ON a.id = t.account_id
             WHERE t.category = :cat AND t.amount < 0 AND t.currency = :c AND t.posted_on >= :m0 AND t.transfer_group IS NULL"""),
            {"cat": tx.category, "c": tx.currency, "m0": month0}).scalar_one())
        share = (Decimal(agg.this_month) / cat_total).quantize(Decimal("0.001")) if cat_total > 0 else None
    rec = None
    if tx.merchant_key:
        r = db.execute(text("""SELECT cadence, expected_amount, next_date, status, occurrences FROM recurring_series
                                WHERE account_id = :a AND merchant_key = :k AND direction = :dir AND status <> 'dismissed'"""),
                       {"a": tx.account_id, "k": tx.merchant_key, "dir": "out" if out else "in"}).first()
        if r:
            rec = {"cadence": r.cadence, "expected_amount": str(r.expected_amount), "next_date": r.next_date.isoformat(),
                   "status": r.status, "occurrences": r.occurrences}
    n = agg.n or 0
    return TxInsights(
        transaction=tx, **acct, merchant_name=tx.merchant or tx.description, direction="out" if out else "in",
        currency=tx.currency, this_month=agg.this_month, last_month=agg.last_month, last_12_months=agg.last_12_months,
        all_time=agg.all_time, count=n, average=(Decimal(agg.all_time) / n).quantize(Decimal("0.01")) if n else Decimal(0),
        biggest=agg.biggest, first_seen=agg.first_seen,
        days_since_previous=(tx.posted_on - agg.prev).days if agg.prev else None,
        months=series, recent=recent, category_this_month=cat_total, share_of_category=share, recurring=rec)
