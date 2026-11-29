"""v0.3.0 ledger tools (E26-04..08): saved filters, bulk edit, category groups and rename/merge, the rule engine
(with preview and learned rules), and reconciling an account against a statement."""
import json
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import text

from app import audit
from app.deps import DB, User, not_found
from app.routers.households import my_role
from app.rules_engine import Actions, Conditions, apply, changes, dumps, matches

router = APIRouter(prefix="/api", tags=["ledger-tools"])


# ---------- E26-04 saved filters ----------

class FilterIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    params: dict[str, Any]


ALLOWED_FILTER_KEYS = {"q", "category", "tag", "payee", "date_from", "date_to", "amount_min", "amount_max", "direction",
                       "account", "uncategorised", "review"}


@router.get("/households/{hid}/saved-filters")
def saved_filters(hid: UUID, user: User, db: DB) -> list[dict]:
    my_role(db, hid)
    return [dict(r._mapping) for r in db.execute(text(
        "SELECT id, name, params FROM saved_filters WHERE household_id = :h ORDER BY lower(name)"), {"h": hid})]


@router.post("/households/{hid}/saved-filters", status_code=201)
def save_filter(hid: UUID, body: FilterIn, user: User, db: DB) -> dict:
    my_role(db, hid)
    params = {k: v for k, v in body.params.items() if k in ALLOWED_FILTER_KEYS and v not in (None, "", False)}
    if not params:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Set at least one filter before saving")
    if any(len(str(v)) > 100 for v in params.values()):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "A filter value is too long")
    name = " ".join(body.name.split())
    r = db.execute(text("""INSERT INTO saved_filters (household_id, name, params) VALUES (:h, :n, CAST(:p AS jsonb))
                           ON CONFLICT (user_id, household_id, lower(name)) DO UPDATE SET params = EXCLUDED.params
                           RETURNING id"""), {"h": hid, "n": name, "p": json.dumps(params)}).scalar_one()
    return {"id": r, "name": name, "params": params}


@router.delete("/saved-filters/{fid}", status_code=204)
def delete_filter(fid: UUID, user: User, db: DB):
    if not db.execute(text("DELETE FROM saved_filters WHERE id = :f"), {"f": fid}).rowcount:
        raise not_found()


# ---------- E26-05 bulk edit ----------

class BulkIn(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=500)
    category: str | None = Field(default=None, max_length=50)
    payee: str | None = Field(default=None, max_length=60)
    add_tag: str | None = Field(default=None, max_length=30)
    remove_tag: str | None = Field(default=None, max_length=30)
    reason: str | None = Field(default=None, max_length=300)


@router.post("/transactions/bulk")
def bulk_edit(body: BulkIn, user: User, db: DB) -> dict:
    """Set a category, payee or tag on many lines at once. Only your own accounts' lines change; others are counted."""
    from app.categorise import custom
    if not (body.category or body.payee or body.add_tag or body.remove_tag):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Pick something to change")
    if body.category and body.category not in custom.for_user(db):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown category")
    rows = db.execute(text("""SELECT t.id, t.category, t.merchant, t.tags, t.account_id, (a.owner_user_id = app_uid()) AS mine
                                FROM transactions t JOIN accounts a ON a.id = t.account_id WHERE t.id = ANY(:ids)"""),
                      {"ids": list(dict.fromkeys(body.ids))}).all()
    mine = [r for r in rows if r.mine]
    if not mine:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "None of these are on your accounts. Only the account owner can change them.")
    from app.routers.ledger import clean_tags
    before = []
    for r in mine:
        sets, p = [], {"id": r.id}
        if body.category:
            sets += ["category = :c", "category_source = 'user'", "category_confidence = 1", "needs_review = false", "ai_status = 'done'"]
            p["c"] = body.category
        if body.payee:
            sets.append("merchant = :m")
            p["m"] = " ".join(body.payee.split())
        tags = list(r.tags or [])
        if body.add_tag:
            tags = clean_tags(tags + [body.add_tag])
        if body.remove_tag:
            tags = [t for t in tags if t.lower() != body.remove_tag.strip().lower()]
        if tags != list(r.tags or []):
            sets.append("tags = CAST(:g AS text[])")
            p["g"] = tags
        if sets:
            db.execute(text(f"UPDATE transactions SET {', '.join(sets)} WHERE id = :id"), p)
            before.append({"id": str(r.id), "category": r.category, "merchant": r.merchant, "tags": list(r.tags or [])})
    what = ", ".join(x for x in (f"category {body.category}" if body.category else "", f"payee {body.payee}" if body.payee else "",
                                 f"tag {body.add_tag}" if body.add_tag else "", f"removed tag {body.remove_tag}" if body.remove_tag else "") if x)
    audit.log(db, user.id, "tx.bulk", "transaction", f"Changed {len(before)} transactions: {what}", reason=body.reason,
              before=before[:500], after={"category": body.category, "payee": body.payee, "add_tag": body.add_tag,
                                          "remove_tag": body.remove_tag})
    return {"updated": len(before), "not_yours": len(rows) - len(mine), "not_found": len(set(body.ids)) - len(rows)}


# ---------- E26-06 category groups, rename and merge ----------

class GroupIn(BaseModel):
    category: str = Field(min_length=1, max_length=50)
    group: str | None = Field(default=None, max_length=40)


class RenameIn(BaseModel):
    source: str = Field(min_length=1, max_length=50, alias="from")
    to: str = Field(min_length=1, max_length=40)


@router.get("/households/{hid}/category-groups")
def category_groups(hid: UUID, user: User, db: DB) -> dict[str, str]:
    my_role(db, hid)
    return {r.category: r.group_name for r in db.execute(
        text("SELECT category, group_name FROM category_groups WHERE household_id = :h"), {"h": hid})}


@router.put("/households/{hid}/category-groups")
def set_group(hid: UUID, body: GroupIn, user: User, db: DB) -> dict[str, str]:
    if my_role(db, hid) not in ("owner", "admin"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only an owner or admin can group categories")
    from app.categorise import custom
    if body.category not in custom.for_household(db, hid):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown category")
    g = " ".join((body.group or "").split())
    if g:
        db.execute(text("""INSERT INTO category_groups (household_id, category, group_name) VALUES (:h, :c, :g)
                           ON CONFLICT (household_id, category) DO UPDATE SET group_name = EXCLUDED.group_name"""),
                   {"h": hid, "c": body.category, "g": g})
    else:
        db.execute(text("DELETE FROM category_groups WHERE household_id = :h AND category = :c"), {"h": hid, "c": body.category})
    return category_groups(hid, user, db)


@router.post("/households/{hid}/categories/rename")
def rename_category(hid: UUID, body: RenameIn, user: User, db: DB) -> dict:
    """Rename a category, or merge it into another, across this household's history: lines on accounts shared into the
    household, their splits, budgets, groups, and your own learned rules and unshared accounts. Owners and admins."""
    import re
    from app.categorise import custom
    from app.categorise.rules import CATEGORIES
    if my_role(db, hid) not in ("owner", "admin"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only an owner or admin can rename categories")
    src, dst = body.source, " ".join(body.to.split())
    cats = custom.for_household(db, hid)
    if src not in cats:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown category")
    existing = next((c for c in cats if c.lower() == dst.lower()), None)
    if existing == src:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "That's the same name")
    created = False
    if existing is None:                                   # a rename: the new name becomes one of the household's categories
        if not re.fullmatch(r"[\w &'()/,.+-]{1,40}", dst) or "_" in dst:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Use letters, numbers, spaces and & ' ( ) / , . + - only")
        db.execute(text("INSERT INTO household_categories (household_id, name) VALUES (:h, :n)"), {"h": hid, "n": dst})
        created = True
    else:
        dst = existing
    n = db.execute(text("SELECT app_rename_category(:h, :f, :t)"), {"h": hid, "f": src, "t": dst}).scalar_one()
    n += db.execute(text("""UPDATE transactions t SET category = :t FROM accounts a
                             WHERE a.id = t.account_id AND a.owner_user_id = app_uid() AND t.category = :f"""),
                    {"f": src, "t": dst}).rowcount
    db.execute(text("UPDATE merchant_rules SET category = :t WHERE user_id = app_uid() AND category = :f"), {"f": src, "t": dst})
    removed = False
    if src not in CATEGORIES:
        removed = bool(db.execute(text("DELETE FROM household_categories WHERE household_id = :h AND name = :f"),
                                  {"h": hid, "f": src}).rowcount)
    audit.log(db, user.id, "category.rename", "household",
              f"{'Renamed' if created else 'Merged'} category {src} {'to' if created else 'into'} {dst} ({n} lines)", household_id=hid,
              before={"category": src}, after={"category": dst, "lines": n})
    return {"lines": n, "to": dst, "merged": not created,
            "kept_built_in": src in CATEGORIES and not removed}


# ---------- E26-07 rules ----------

class RuleIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    conditions: Conditions
    actions: Actions
    enabled: bool = True
    position: int = Field(default=0, ge=0, le=10000)


class PreviewIn(BaseModel):
    conditions: Conditions
    actions: Actions
    keep_manual: bool = True


def _check_category(db, a: Actions) -> None:
    from app.categorise import custom
    if a.category and a.category not in custom.for_user(db):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown category")


def _rule_out(r) -> dict:
    return {"id": r.id, "name": r.name, "enabled": r.enabled, "position": r.position, "conditions": r.conditions,
            "actions": r.actions, "applied_count": r.applied_count, "last_applied_at": r.last_applied_at}


@router.get("/me/rules")
def list_rules(user: User, db: DB) -> dict:
    rules = [_rule_out(r) for r in db.execute(text("SELECT * FROM tx_rules ORDER BY position, created_at"))]
    learned = [dict(r._mapping) for r in db.execute(text("""
        SELECT r.merchant_key, coalesce(r.merchant, initcap(r.merchant_key)) AS merchant, r.category, r.updated_at,
               (SELECT count(*) FROM transactions t JOIN accounts a ON a.id = t.account_id
                 WHERE a.owner_user_id = app_uid() AND t.merchant_key = r.merchant_key) AS lines
          FROM merchant_rules r WHERE r.user_id = app_uid() ORDER BY lower(coalesce(r.merchant, r.merchant_key))"""))]
    return {"rules": rules, "learned": learned}


@router.post("/me/rules/preview")
def preview(body: PreviewIn, user: User, db: DB) -> dict:
    _check_category(db, body.actions)
    rows = matches(db, body.conditions, limit=2000)
    out, n = [], 0
    for r in rows:
        ch = changes(r, body.actions, body.keep_manual)
        if ch:
            n += 1
            if len(out) < 50:
                out.append({"id": r.id, "posted_on": r.posted_on, "description": r.description, "merchant": r.merchant,
                            "amount": r.amount, "currency": r.currency, "changes": ch})
    return {"matching": len(rows), "would_change": n, "sample": out, "capped": len(rows) == 2000}


@router.post("/me/rules", status_code=201)
def create_rule(body: RuleIn, user: User, db: DB) -> dict:
    _check_category(db, body.actions)
    r = db.execute(text("""INSERT INTO tx_rules (name, position, enabled, conditions, actions)
                           VALUES (:n, :p, :e, CAST(:c AS jsonb), CAST(:a AS jsonb)) RETURNING *"""),
                   {"n": " ".join(body.name.split()), "p": body.position, "e": body.enabled,
                    "c": dumps(body.conditions), "a": dumps(body.actions)}).one()
    audit.log(db, user.id, "rule.add", "rule", f"New rule: {r.name}", entity_id=r.id)
    return _rule_out(r)


@router.put("/me/rules/{rid}")
def update_rule(rid: UUID, body: RuleIn, user: User, db: DB) -> dict:
    _check_category(db, body.actions)
    r = db.execute(text("""UPDATE tx_rules SET name = :n, position = :p, enabled = :e, conditions = CAST(:c AS jsonb),
                                  actions = CAST(:a AS jsonb), updated_at = now() WHERE id = :i RETURNING *"""),
                   {"i": rid, "n": " ".join(body.name.split()), "p": body.position, "e": body.enabled,
                    "c": dumps(body.conditions), "a": dumps(body.actions)}).first()
    if r is None:
        raise not_found("Rule not found")
    return _rule_out(r)


@router.delete("/me/rules/{rid}", status_code=204)
def delete_rule(rid: UUID, user: User, db: DB):
    name = db.execute(text("DELETE FROM tx_rules WHERE id = :i RETURNING name"), {"i": rid}).scalar()
    if name is None:
        raise not_found("Rule not found")
    audit.log(db, user.id, "rule.delete", "rule", f"Deleted rule: {name}", entity_id=rid)


@router.post("/me/rules/{rid}/apply")
def apply_rule(rid: UUID, user: User, db: DB, keep_manual: bool = True) -> dict:
    """Run a saved rule over your past lines (preview first: POST /me/rules/preview)."""
    r = db.execute(text("SELECT * FROM tx_rules WHERE id = :i"), {"i": rid}).first()
    if r is None:
        raise not_found("Rule not found")
    n = apply(db, Conditions(**r.conditions), Actions(**r.actions), keep_manual=keep_manual)
    db.execute(text("UPDATE tx_rules SET applied_count = applied_count + :n, last_applied_at = now() WHERE id = :i"), {"n": n, "i": rid})
    audit.log(db, user.id, "rule.apply", "rule", f"Applied rule {r.name} to {n} past transactions", entity_id=rid)
    return {"changed": n}


class LearnedIn(BaseModel):
    category: str = Field(min_length=1, max_length=50)


@router.put("/me/learned-rules/{key}")
def edit_learned(key: str, body: LearnedIn, user: User, db: DB) -> dict:
    from app.categorise import custom
    if body.category not in custom.for_user(db):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown category")
    if not db.execute(text("UPDATE merchant_rules SET category = :c, updated_at = now() WHERE user_id = app_uid() AND merchant_key = :k"),
                      {"c": body.category, "k": key}).rowcount:
        raise not_found("Rule not found")
    n = db.execute(text("""UPDATE transactions t SET category = :c FROM accounts a
                            WHERE a.id = t.account_id AND a.owner_user_id = app_uid() AND t.merchant_key = :k
                              AND t.category_source = 'user_rule'"""), {"c": body.category, "k": key}).rowcount
    audit.log(db, user.id, "rule.learned", "rule", f"Learned rule for {key}: now {body.category} ({n} lines)")
    return {"changed": n}


@router.delete("/me/learned-rules/{key}", status_code=204)
def forget_learned(key: str, user: User, db: DB):
    if not db.execute(text("DELETE FROM merchant_rules WHERE user_id = app_uid() AND merchant_key = :k"), {"k": key}).rowcount:
        raise not_found("Rule not found")
    audit.log(db, user.id, "rule.learned", "rule", f"Forgot the learned rule for {key}")


@router.post("/me/learned-rules/{key}/to-rule", status_code=201)
def learned_to_rule(key: str, user: User, db: DB) -> dict:
    """Turn a learned 'this shop is always X' into a full rule you can extend (amount, account, tags...)."""
    r = db.execute(text("SELECT merchant_key, merchant, category FROM merchant_rules WHERE user_id = app_uid() AND merchant_key = :k"),
                   {"k": key}).first()
    if r is None:
        raise not_found("Rule not found")
    body = RuleIn(name=f"{r.merchant or r.merchant_key.title()} is {r.category}"[:60],
                  conditions=Conditions(payee=r.merchant_key), actions=Actions(category=r.category))
    out = create_rule(body, user, db)
    db.execute(text("DELETE FROM merchant_rules WHERE user_id = app_uid() AND merchant_key = :k"), {"k": key})
    return out


# ---------- E26-08 reconcile ----------

class ClearIn(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=1000)
    cleared: bool = True


class ReconcileIn(BaseModel):
    statement_date: date
    statement_balance: Decimal = Field(gt=Decimal("-1e12"), lt=Decimal("1e12"), decimal_places=2)


def _own_account(db, aid: UUID):
    a = db.execute(text("SELECT id, name, currency, opening_balance, opening_date, owner_user_id FROM accounts WHERE id = :a"),
                   {"a": aid}).first()
    if a is None:
        raise not_found("Account not found")
    if a.owner_user_id != db.execute(text("SELECT app_uid()")).scalar():
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the account owner can reconcile it")
    return a


def _state(db, a, on: date | None = None) -> dict:
    last = db.execute(text("""SELECT id, statement_date, statement_balance, created_at FROM reconciliations
                               WHERE account_id = :a AND undone_at IS NULL ORDER BY created_at DESC LIMIT 1"""), {"a": a.id}).first()
    start = Decimal(last.statement_balance) if last else Decimal(a.opening_balance or 0)
    on = on or date.today()
    sums = db.execute(text("""
        SELECT coalesce(sum(amount) FILTER (WHERE cleared AND reconciled_at IS NULL AND posted_on <= :d), 0) AS cleared_sum,
               count(*) FILTER (WHERE cleared AND reconciled_at IS NULL AND posted_on <= :d) AS cleared_n,
               count(*) FILTER (WHERE NOT cleared AND reconciled_at IS NULL) AS open_n
          FROM transactions WHERE account_id = :a AND (CAST(:od AS date) IS NULL OR posted_on >= CAST(:od AS date) OR :has_last)"""),
        {"a": a.id, "d": on, "od": a.opening_date, "has_last": last is not None}).one()
    return {"account": a.name, "currency": a.currency, "starting_balance": start,
            "starting_from": "last reconciliation" if last else "opening balance",
            "last_reconciled": last.statement_date if last else None, "last_id": last.id if last else None,
            "cleared_balance": start + Decimal(sums.cleared_sum), "cleared_count": sums.cleared_n, "uncleared_count": sums.open_n}


@router.get("/accounts/{aid}/reconcile")
def reconcile_state(aid: UUID, user: User, db: DB, on: date | None = None) -> dict:
    return _state(db, _own_account(db, aid), on)


@router.post("/accounts/{aid}/cleared")
def set_cleared(aid: UUID, body: ClearIn, user: User, db: DB) -> dict:
    _own_account(db, aid)
    n = db.execute(text("""UPDATE transactions SET cleared = :c WHERE account_id = :a AND id = ANY(:ids) AND reconciled_at IS NULL"""),
                   {"c": body.cleared, "a": aid, "ids": body.ids}).rowcount
    return {"changed": n}


@router.post("/accounts/{aid}/reconcile")
def reconcile(aid: UUID, body: ReconcileIn, user: User, db: DB) -> dict:
    """Lock the cleared lines up to the statement date, if their balance matches the statement exactly."""
    a = _own_account(db, aid)
    st = _state(db, a, body.statement_date)
    diff = (body.statement_balance - st["cleared_balance"]).quantize(Decimal("0.01"))
    if diff != 0:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"Cleared lines come to {st['cleared_balance']:.2f}, the statement says {body.statement_balance:.2f} "
                            f"(difference {diff:+.2f}). Tick or untick lines until the difference is 0.00.")
    n = db.execute(text("""UPDATE transactions SET reconciled_at = now()
                            WHERE account_id = :a AND cleared AND reconciled_at IS NULL AND posted_on <= :d"""),
                   {"a": aid, "d": body.statement_date}).rowcount
    rid = db.execute(text("""INSERT INTO reconciliations (account_id, statement_date, statement_balance, locked)
                             VALUES (:a, :d, :b, :n) RETURNING id"""),
                     {"a": aid, "d": body.statement_date, "b": body.statement_balance, "n": n}).scalar_one()
    audit.log(db, user.id, "account.reconcile", "account",
              f"Reconciled {a.name} to {body.statement_balance:.2f} on {body.statement_date.isoformat()} ({n} lines locked)",
              entity_id=rid, account_id=aid)
    return {"locked": n, **_state(db, a)}


@router.post("/accounts/{aid}/reconcile/undo")
def undo_reconcile(aid: UUID, user: User, db: DB) -> dict:
    a = _own_account(db, aid)
    last = db.execute(text("""SELECT id, created_at, statement_date FROM reconciliations WHERE account_id = :a AND undone_at IS NULL
                               ORDER BY created_at DESC LIMIT 1"""), {"a": aid}).first()
    if last is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Nothing to undo")
    n = db.execute(text("UPDATE transactions SET reconciled_at = NULL WHERE account_id = :a AND reconciled_at = :t"),
                   {"a": aid, "t": last.created_at}).rowcount
    db.execute(text("UPDATE reconciliations SET undone_at = now() WHERE id = :i"), {"i": last.id})
    audit.log(db, user.id, "account.reconcile.undo", "account", f"Undid the {last.statement_date.isoformat()} reconciliation of {a.name}",
              entity_id=last.id, account_id=aid)
    return {"unlocked": n, **_state(db, a)}
