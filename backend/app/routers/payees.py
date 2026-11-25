"""Payees (E26-03): the cleaned merchants on your own accounts, which you can rename, merge and give a default category.

A payee is the merchant key the categoriser already derives from each statement line ("tesco", "amzn mktp").
Everything here acts on the signed-in person's own accounts only, like every other change to a transaction (§2):
someone else's lines in a shared household keep the names and categories their owner chose.
"""
from datetime import date
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import audit
from app.categorise import rules as cat_rules
from app.deps import DB, User, not_found

router = APIRouter(prefix="/api", tags=["payees"])


class PayeeOut(BaseModel):
    key: str
    name: str
    renamed: bool            # you chose this name
    category: str | None     # default category (a remembered rule), if any
    count: int               # transactions on your accounts
    last_date: date | None
    merged: list[str] = []   # other payees merged into this one


class PayeeUpdate(BaseModel):
    """Leave a field out to keep it. name null/"" goes back to the name from the statement; category null forgets
    the default (transactions keep the category they have)."""
    name: str | None = Field(default=None, max_length=100)
    category: str | None = Field(default=None, max_length=50)


class PayeeMerge(BaseModel):
    keys: list[str] = Field(min_length=1, max_length=20)
    into: str = Field(min_length=1, max_length=100)


class PayeeChanged(BaseModel):
    payee: PayeeOut
    updated: int             # transactions changed


def overrides(db: Session, owner: UUID) -> tuple[dict[str, str], dict[str, str]]:
    """(names you chose, merged key -> the payee it was merged into) for the categoriser."""
    names, merged = {}, {}
    for r in db.execute(text("SELECT merchant_key, name, merged_into FROM payees WHERE user_id = :u"), {"u": owner}):
        if r.merged_into:
            merged[r.merchant_key] = r.merged_into
        elif r.name:
            names[r.merchant_key] = r.name
    return names, merged


def _list(db: Session, owner: UUID, key: str | None = None, q: str | None = None, limit: int = 500) -> list[PayeeOut]:
    rows = db.execute(text("""
        WITH tx AS (
            SELECT t.merchant_key AS key, count(*) AS n, max(t.posted_on) AS last,
                   mode() WITHIN GROUP (ORDER BY t.merchant) AS seen
              FROM transactions t JOIN accounts a ON a.id = t.account_id
             WHERE a.owner_user_id = :u AND t.merchant_key IS NOT NULL
               AND (CAST(:k AS text) IS NULL OR t.merchant_key = CAST(:k AS text))
             GROUP BY t.merchant_key)
        SELECT tx.key, tx.n, tx.last, tx.seen, p.name, r.category, r.merchant AS rule_name,
               ARRAY(SELECT m.merchant_key FROM payees m WHERE m.user_id = :u AND m.merged_into = tx.key
                      ORDER BY m.merchant_key) AS merged
          FROM tx
          LEFT JOIN payees p ON p.user_id = :u AND p.merchant_key = tx.key
          LEFT JOIN merchant_rules r ON r.user_id = :u AND r.merchant_key = tx.key
         WHERE CAST(:q AS text) IS NULL OR tx.key ILIKE '%' || CAST(:q AS text) || '%'
               OR COALESCE(p.name, r.merchant, tx.seen) ILIKE '%' || CAST(:q AS text) || '%'
         ORDER BY tx.n DESC, tx.key LIMIT :l"""), {"u": owner, "k": key, "q": q, "l": limit}).all()
    return [PayeeOut(key=r.key, name=r.name or r.rule_name or r.seen or r.key.title(), renamed=bool(r.name),
                     category=r.category, count=r.n, last_date=r.last, merged=list(r.merged)) for r in rows]


def _one(db: Session, owner: UUID, key: str) -> PayeeOut:
    found = _list(db, owner, key=key)
    if not found:
        raise not_found("Payee not found")
    return found[0]


def _merged_into(db: Session, owner: UUID, key: str) -> str | None:
    return db.execute(text("SELECT merged_into FROM payees WHERE user_id = :u AND merchant_key = :k"),
                      {"u": owner, "k": key}).scalar()


def _apply_default(db: Session, owner: UUID, key: str, category: str) -> int:
    """A default category fills every line of this payee you haven't set by hand (same as "Always use this")."""
    return db.execute(text("""
        UPDATE transactions t SET category = :c, category_source = 'user_rule', category_confidence = 1,
               needs_review = false, ai_status = 'done'
          FROM accounts a
         WHERE a.id = t.account_id AND a.owner_user_id = :u AND t.merchant_key = :k
           AND t.category_source IS DISTINCT FROM 'user' AND t.refund_of IS NULL
           AND t.category IS DISTINCT FROM :c"""), {"c": category, "u": owner, "k": key}).rowcount


@router.get("/payees", response_model=list[PayeeOut])
def list_payees(user: User, db: DB, q: str | None = Query(None, max_length=100),
                limit: int = Query(500, ge=1, le=2000)):
    """Your payees, most used first."""
    return _list(db, user.id, q=(q or "").strip() or None, limit=limit)


@router.patch("/payees/{key}", response_model=PayeeChanged)
def update_payee(key: str, body: PayeeUpdate, user: User, db: DB):
    current = _one(db, user.id, key)
    if _merged_into(db, user.id, key):
        raise HTTPException(status.HTTP_409_CONFLICT, "This payee was merged into another one. Unmerge it first.")
    sent = body.model_fields_set
    changed = 0
    if "name" in sent:
        name = " ".join((body.name or "").split()) or None
        db.execute(text("""INSERT INTO payees (user_id, merchant_key, name) VALUES (:u, :k, :n)
                           ON CONFLICT (user_id, merchant_key) DO UPDATE SET name = EXCLUDED.name, updated_at = now()"""),
                   {"u": user.id, "k": key, "n": name})
        db.execute(text("UPDATE merchant_rules SET merchant = :n, updated_at = now() WHERE user_id = :u AND merchant_key = :k"),
                   {"n": name, "u": user.id, "k": key})
        if name:
            changed += db.execute(text("""UPDATE transactions t SET merchant = :n FROM accounts a
                                           WHERE a.id = t.account_id AND a.owner_user_id = :u AND t.merchant_key = :k
                                             AND t.merchant IS DISTINCT FROM :n"""),
                                  {"n": name, "u": user.id, "k": key}).rowcount
        else:   # back to what the statement and the built-in dictionary say
            for t in db.execute(text("""SELECT t.id, t.description, t.amount FROM transactions t JOIN accounts a ON a.id = t.account_id
                                         WHERE a.owner_user_id = :u AND t.merchant_key = :k"""), {"u": user.id, "k": key}).all():
                db.execute(text("UPDATE transactions SET merchant = :m WHERE id = :t"),
                           {"m": cat_rules.categorise(t.description, t.amount).merchant, "t": t.id})
                changed += 1
    if "category" in sent:
        if body.category:
            from app.categorise import custom
            if body.category not in custom.for_user(db):
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown category")
            name = db.execute(text("SELECT name FROM payees WHERE user_id = :u AND merchant_key = :k"), {"u": user.id, "k": key}).scalar()
            db.execute(text("""
                INSERT INTO merchant_rules (user_id, merchant_key, merchant, category) VALUES (:u, :k, :m, :c)
                ON CONFLICT (user_id, merchant_key) DO UPDATE SET category = EXCLUDED.category,
                    merchant = COALESCE(EXCLUDED.merchant, merchant_rules.merchant), updated_at = now()"""),
                {"u": user.id, "k": key, "m": name, "c": body.category})
            changed += _apply_default(db, user.id, key, body.category)
        else:
            db.execute(text("DELETE FROM merchant_rules WHERE user_id = :u AND merchant_key = :k"), {"u": user.id, "k": key})
    after = _one(db, user.id, key)
    audit.log(db, user.id, "payee.update", "payee",
              f"Payee {current.name}: " + ", ".join(
                  ([f"renamed to {after.name}"] if after.name != current.name else []) +
                  ([f"default category {after.category or 'none'}"] if after.category != current.category else [])
              ) if (after.name != current.name or after.category != current.category) else f"Payee {current.name} saved",
              before={"key": key, "name": current.name, "category": current.category},
              after={"key": key, "name": after.name, "category": after.category, "transactions": changed})
    return PayeeChanged(payee=after, updated=changed)


@router.post("/payees/merge", response_model=PayeeChanged)
def merge_payees(body: PayeeMerge, user: User, db: DB):
    """Merge payees into one, e.g. "amzn mktp" and "amazon prime" into "amazon". Future imports follow."""
    into = body.into
    keys = sorted({k for k in body.keys if k != into})
    if not keys:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Pick at least one other payee to merge")
    if _merged_into(db, user.id, into):
        raise HTTPException(status.HTTP_409_CONFLICT, "That payee was itself merged into another one")
    target = _one(db, user.id, into)
    sources = {k: _one(db, user.id, k) for k in keys}
    for k in keys:
        db.execute(text("""INSERT INTO payees (user_id, merchant_key, merged_into) VALUES (:u, :k, :i)
                           ON CONFLICT (user_id, merchant_key) DO UPDATE SET merged_into = EXCLUDED.merged_into,
                               name = NULL, updated_at = now()"""), {"u": user.id, "k": k, "i": into})
        db.execute(text("UPDATE payees SET merged_into = :i, updated_at = now() WHERE user_id = :u AND merged_into = :k"),
                   {"u": user.id, "k": k, "i": into})   # anything merged into k now points straight at the target
    accounts = [r[0] for r in db.execute(text("""
        UPDATE transactions t SET merchant_key = :i, merchant = :n FROM accounts a
         WHERE a.id = t.account_id AND a.owner_user_id = :u AND t.merchant_key = ANY(:ks)
        RETURNING t.account_id"""), {"i": into, "n": target.name, "u": user.id, "ks": keys}).all()]
    changed = len(accounts)
    # default category: the target's wins; otherwise take the first merged payee's
    rule = target.category or next((sources[k].category for k in keys if sources[k].category), None)
    db.execute(text("DELETE FROM merchant_rules WHERE user_id = :u AND merchant_key = ANY(:ks)"), {"u": user.id, "ks": keys})
    if rule:
        db.execute(text("""INSERT INTO merchant_rules (user_id, merchant_key, merchant, category) VALUES (:u, :k, :m, :c)
                           ON CONFLICT (user_id, merchant_key) DO NOTHING"""),
                   {"u": user.id, "k": into, "m": target.name if target.renamed else None, "c": rule})
        _apply_default(db, user.id, into, rule)
    # regular payments follow the merge; a series already on the target stays, a duplicate one goes unless a
    # subscription points at it
    for k in keys:   # one at a time, so two merged payees can't both claim the same slot
        db.execute(text("""
            UPDATE recurring_series rs SET merchant_key = :i, updated_at = now() FROM accounts a
             WHERE a.id = rs.account_id AND a.owner_user_id = :u AND rs.merchant_key = :k
               AND NOT EXISTS (SELECT 1 FROM recurring_series o WHERE o.account_id = rs.account_id
                                AND o.merchant_key = :i AND o.direction = rs.direction)"""),
                   {"i": into, "u": user.id, "k": k})
    db.execute(text("""
        DELETE FROM recurring_series rs USING accounts a
         WHERE a.id = rs.account_id AND a.owner_user_id = :u AND rs.merchant_key = ANY(:ks)
           AND NOT EXISTS (SELECT 1 FROM subscriptions s WHERE s.recurring_id = rs.id)"""), {"u": user.id, "ks": keys})
    from app.recurring import detect
    for aid in set(accounts):
        detect(db, user.id, aid)
    audit.log(db, user.id, "payee.merge", "payee",
              f"Merged {', '.join(sources[k].name for k in keys)} into {target.name}",
              before={"payees": [sources[k].model_dump(mode="json") for k in keys]},
              after={"into": into, "keys": keys, "transactions": changed})
    return PayeeChanged(payee=_one(db, user.id, into), updated=changed)


@router.post("/payees/{key}/unmerge", response_model=PayeeChanged)
def unmerge_payee(key: str, user: User, db: DB):
    """Undo a merge for one payee: its statement lines get their own payee back (recognised from the statement text)."""
    into = _merged_into(db, user.id, key)
    if not into:
        raise not_found("That payee isn't merged into another one")
    db.execute(text("DELETE FROM payees WHERE user_id = :u AND merchant_key = :k"), {"u": user.id, "k": key})
    changed, accounts = 0, set()
    for t in db.execute(text("""SELECT t.id, t.account_id, t.description, t.amount FROM transactions t
                                  JOIN accounts a ON a.id = t.account_id
                                 WHERE a.owner_user_id = :u AND t.merchant_key = :i"""), {"u": user.id, "i": into}).all():
        res = cat_rules.categorise(t.description, t.amount)
        if res.key == key:
            db.execute(text("UPDATE transactions SET merchant_key = :k, merchant = :m WHERE id = :t"),
                       {"k": key, "m": res.merchant, "t": t.id})
            changed += 1
            accounts.add(t.account_id)
    from app.recurring import detect
    for aid in accounts:
        detect(db, user.id, aid)
    audit.log(db, user.id, "payee.unmerge", "payee", f"Unmerged {key.title()} from {into.title()}",
              before={"key": key, "merged_into": into}, after={"key": key, "transactions": changed})
    if not changed:
        return PayeeChanged(payee=PayeeOut(key=key, name=key.title(), renamed=False, category=None, count=0, last_date=None),
                            updated=0)
    return PayeeChanged(payee=_one(db, user.id, key), updated=changed)
