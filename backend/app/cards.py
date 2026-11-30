"""Credit cards (v0.4.0). Modelled on Actual Budget and Firefly III: a card is an account that sits below zero,
purchases keep their own categories, and paying it off is a transfer from your current account (app.transfers),
so it's never counted as spending. On top of that Astris knows the limit, the statement day and the due day.
"""
import calendar
from datetime import date
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.schemas import CardSummary


def _on(year: int, month: int, day: int) -> date:
    """That day of the month, or the month's last day (statement day 31 in February is the 28th/29th)."""
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def _shift(d: date, months: int) -> tuple[int, int]:
    m = d.month - 1 + months
    return d.year + m // 12, m % 12 + 1


def last_close(day: int, today: date) -> date:
    """The most recent statement close on or before today."""
    d = _on(today.year, today.month, day)
    if d > today:
        d = _on(*_shift(today, -1), day)
    return d


def next_close(day: int, after: date) -> date:
    return _on(*_shift(after, 1), day) if _on(after.year, after.month, day) <= after else _on(after.year, after.month, day)


def due_after(due_day: int, closed: date) -> date:
    """The first due day after a statement closes."""
    d = _on(closed.year, closed.month, due_day)
    return d if d > closed else _on(*_shift(closed, 1), due_day)


def owed_on(db: Session, account_id, opening_balance, opening_date, on: date) -> Decimal | None:
    """What the card owed at the end of `on` (positive), from statements' running balance, else start + entries."""
    v = db.execute(text("""SELECT running_balance FROM transactions WHERE account_id = :a AND running_balance IS NOT NULL
                             AND posted_on <= :d ORDER BY posted_on DESC, created_at DESC LIMIT 1"""),
                   {"a": account_id, "d": on}).scalar()
    if v is not None:
        return abs(Decimal(v))
    has_running = db.execute(text("SELECT 1 FROM transactions WHERE account_id = :a AND running_balance IS NOT NULL LIMIT 1"),
                             {"a": account_id}).first()
    if has_running or (opening_date and opening_date > on):
        return None
    s = db.execute(text("""SELECT COALESCE(sum(amount), 0) FROM transactions WHERE account_id = :a AND posted_on <= :d
                             AND (CAST(:o AS date) IS NULL OR posted_on >= CAST(:o AS date))"""),
                   {"a": account_id, "d": on, "o": opening_date}).scalar_one()
    return max(Decimal(0), -(Decimal(opening_balance or 0) + Decimal(s)))


def summary(db: Session, acc, today: date | None = None) -> CardSummary:
    today = today or date.today()
    owed = max(Decimal(0), -Decimal(acc.balance))
    limit = acc.credit_limit
    out = dict(owed=owed, available=(limit - owed) if limit is not None else None,
               used=(min(Decimal(1), owed / limit).quantize(Decimal("0.001")) if limit else None),
               last_statement=None, next_statement=None, statement_owed=None, paid_since=Decimal(0),
               spent_since=Decimal(0), due_on=None, due_amount=None)
    if acc.statement_day:
        closed = last_close(acc.statement_day, today)
        out["last_statement"] = closed
        out["next_statement"] = next_close(acc.statement_day, closed)
        r = db.execute(text("""SELECT COALESCE(sum(amount) FILTER (WHERE amount > 0), 0) AS paid,
                                      COALESCE(-sum(amount) FILTER (WHERE amount < 0), 0) AS spent
                                 FROM transactions WHERE account_id = :a AND posted_on > :d AND posted_on <= :t"""),
                       {"a": acc.id, "d": closed, "t": today}).one()
        out["paid_since"], out["spent_since"] = Decimal(r.paid), Decimal(r.spent)
        out["statement_owed"] = owed_on(db, acc.id, acc.opening_balance, acc.opening_date, closed)
        if acc.due_day:
            due = due_after(acc.due_day, closed)
            if out["statement_owed"] is not None:
                out["due_amount"] = max(Decimal(0), out["statement_owed"] - out["paid_since"])
            if due < today and out["due_amount"] == 0:
                due = due_after(acc.due_day, out["next_statement"])   # paid: show the next one
                out["due_amount"] = None
            out["due_on"] = due
            out["overdue"] = due < today and bool(out["due_amount"])
    elif acc.due_day:
        d = _on(today.year, today.month, acc.due_day)
        out["due_on"] = d if d >= today else _on(*_shift(today, 1), acc.due_day)
    return CardSummary(**out)


def due_soon(db: Session, hid, today: date, days: int = 5) -> list[dict]:
    """Cards in this household with a payment due within `days` (for Home and reminders). Caller's RLS applies."""
    rows = db.execute(text("""
        SELECT a.id FROM household_accounts ha JOIN accounts a ON a.id = ha.account_id
         WHERE ha.household_id = :h AND a.type = 'card' AND a.due_day IS NOT NULL
           AND a.id IN (SELECT app_visible_account_ids())"""), {"h": hid}).scalars().all()
    out = []
    if not rows:
        return out
    from app.routers.accounts import _ACCOUNT_SELECT
    from app.schemas import AccountOut
    uid = db.execute(text("SELECT app_uid()")).scalar_one()
    for aid in rows:
        r = db.execute(text(_ACCOUNT_SELECT + " WHERE a.id = :a"), {"u": uid, "a": aid}).first()
        acc = AccountOut(**r._mapping)
        if acc.balance is None:
            continue
        s = summary(db, acc, today)
        if s.due_on and (s.overdue or 0 <= (s.due_on - today).days <= days) and (s.due_amount is None or s.due_amount > 0):
            out.append({"account_id": acc.id, "name": acc.name, "currency": acc.currency, "due_on": s.due_on,
                        "amount": s.due_amount, "overdue": s.overdue, "pays_in_full": acc.pays_in_full})
    return out

