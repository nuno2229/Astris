"""Rule engine (E26-07): "if payee/description/amount/account/date match, then set category, payee, tag, note, or
mark as a transfer". A rule is previewed before it touches anything, can be applied to past lines, and runs on
every new import after the learned (merchant) rules. Everything runs as the owner; RLS limits it to their lines."""
import json
from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text
from sqlalchemy.orm import Session


class Conditions(BaseModel):
    payee: str | None = Field(default=None, max_length=80)            # merchant name or key contains
    description: str | None = Field(default=None, max_length=80)      # bank text contains
    amount_min: Decimal | None = Field(default=None, ge=0, lt=Decimal("1e9"))   # size of the amount, either way
    amount_max: Decimal | None = Field(default=None, ge=0, lt=Decimal("1e9"))
    direction: Literal["in", "out"] | None = None
    account_id: UUID | None = None
    date_from: date | None = None
    date_to: date | None = None

    @model_validator(mode="after")
    def something(self):
        if not any(v not in (None, "") for v in self.model_dump().values()):
            raise ValueError("Add at least one condition")
        if self.amount_min is not None and self.amount_max is not None and self.amount_min > self.amount_max:
            raise ValueError("The smallest amount is bigger than the largest")
        return self


class Actions(BaseModel):
    category: str | None = Field(default=None, max_length=50)
    payee: str | None = Field(default=None, max_length=60)
    add_tag: str | None = Field(default=None, max_length=30)
    note: str | None = Field(default=None, max_length=1000)
    transfer: bool = False                                             # not spending: money moving between your accounts

    @model_validator(mode="after")
    def something(self):
        if not (self.category or self.payee or self.add_tag or self.note or self.transfer):
            raise ValueError("Pick at least one thing for the rule to do")
        return self


def where(c: Conditions) -> tuple[str, dict]:
    parts, p = ["a.owner_user_id = app_uid()"], {}
    if c.payee:
        parts.append("(t.merchant ILIKE '%' || :r_payee || '%' OR t.merchant_key ILIKE '%' || :r_payee || '%')")
        p["r_payee"] = c.payee.strip()
    if c.description:
        parts.append("t.description ILIKE '%' || :r_desc || '%'")
        p["r_desc"] = c.description.strip()
    if c.amount_min is not None:
        parts.append("abs(t.amount) >= :r_min")
        p["r_min"] = c.amount_min
    if c.amount_max is not None:
        parts.append("abs(t.amount) <= :r_max")
        p["r_max"] = c.amount_max
    if c.direction:
        parts.append("t.amount > 0" if c.direction == "in" else "t.amount < 0")
    if c.account_id:
        parts.append("t.account_id = :r_acc")
        p["r_acc"] = c.account_id
    if c.date_from:
        parts.append("t.posted_on >= :r_from")
        p["r_from"] = c.date_from
    if c.date_to:
        parts.append("t.posted_on <= :r_to")
        p["r_to"] = c.date_to
    return " AND ".join(parts), p


def matches(db: Session, c: Conditions, limit: int | None = None, extra: str = "", params: dict | None = None):
    w, p = where(c)
    sql = f"""SELECT t.id, t.posted_on, t.description, t.merchant, t.amount, t.currency, t.category, t.category_source,
                     t.tags, t.note, t.transfer_group, t.reconciled_at
                FROM transactions t JOIN accounts a ON a.id = t.account_id
               WHERE {w} {extra} ORDER BY t.posted_on DESC, t.created_at DESC""" + (" LIMIT :r_lim" if limit else "")
    if limit:
        p["r_lim"] = limit
    return db.execute(text(sql), {**p, **(params or {})}).all()


def changes(row, a: Actions, keep_manual: bool) -> dict:
    """What the rule would change on this line (empty = nothing)."""
    ch = {}
    if a.category and row.category != a.category and not (keep_manual and row.category_source == "user"):
        ch["category"] = [row.category, a.category]
    if a.payee and row.merchant != a.payee:
        ch["payee"] = [row.merchant, a.payee]
    if a.add_tag and a.add_tag.lower() not in {t.lower() for t in (row.tags or [])}:
        ch["tags"] = [list(row.tags or []), list(row.tags or []) + [a.add_tag]]
    if a.note and (row.note or "") != a.note:
        ch["note"] = [row.note, a.note]
    if a.transfer and row.transfer_group is None:
        ch["transfer"] = [False, True]
    return ch


def apply(db: Session, c: Conditions, a: Actions, keep_manual: bool = True, extra: str = "", params: dict | None = None) -> int:
    n = 0
    for r in matches(db, c, extra=extra, params=params):
        ch = changes(r, a, keep_manual)
        if not ch:
            continue
        sets, p = [], {"id": r.id}
        if "category" in ch:
            sets += ["category = :cat", "category_source = 'user_rule'", "category_confidence = 1", "needs_review = false",
                     "ai_status = 'done'"]
            p["cat"] = a.category
        if "payee" in ch:
            sets.append("merchant = :m")
            p["m"] = a.payee
        if "tags" in ch:
            sets.append("tags = CAST(:g AS text[])")
            p["g"] = ch["tags"][1][:10]
        if "note" in ch:
            sets.append("note = :n")
            p["n"] = a.note
        if "transfer" in ch:
            sets += ["transfer_group = gen_random_uuid()", "needs_review = false", "ai_status = 'done'"]
            if not a.category:
                sets += ["category = 'Transfers'", "category_source = 'user_rule'"]
        db.execute(text(f"UPDATE transactions SET {', '.join(sets)} WHERE id = :id"), p)
        n += 1
    return n


def run_on_new(db: Session, owner: UUID, batch_id: UUID | None = None) -> int:
    """After an import: enabled rules, in order, on the lines that import added."""
    n = 0
    for r in db.execute(text("SELECT id, conditions, actions FROM tx_rules WHERE user_id = :u AND enabled ORDER BY position, created_at"),
                        {"u": owner}).all():
        try:
            c, a = Conditions(**r.conditions), Actions(**r.actions)
        except Exception:
            continue
        extra = "AND t.created_at >= now()" if batch_id is None else "AND t.import_batch_id = :r_batch"
        k = apply(db, c, a, keep_manual=True, extra=extra, params={"r_batch": batch_id} if batch_id else None)
        if k:
            db.execute(text("UPDATE tx_rules SET applied_count = applied_count + :k, last_applied_at = now() WHERE id = :i"),
                       {"k": k, "i": r.id})
        n += k
    return n


def dumps(m: BaseModel) -> str:
    return json.dumps(m.model_dump(mode="json", exclude_none=True))
