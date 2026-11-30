"""Accounts are owned by a user (§3.5) and shared into households with an attribution.
Attribution only changes household rollups — never access."""
from uuid import UUID

from typing import Annotated

from fastapi import APIRouter, File, HTTPException, Response, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import text

from app import audit
from app.deps import DB, User, not_found
from app.routers.households import my_role
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field

from app.schemas import AccountIn, AccountOut, AccountUpdate, HouseholdAccountOut, ShareIn

router = APIRouter(prefix="/api", tags=["accounts"])

# Latest running balance from statements when the account has them (cards, loans and mortgages as money owed,
# so negative); otherwise the starting balance plus every entry since its date (cash wallets E08, savings, and since
# v0.4.0 any account given a starting balance).
_ACCOUNT_SELECT = """
SELECT a.id, a.name, a.type, a.currency, a.owner_user_id, u.display_name AS owner_name, a.icon, a.logo_at,
       (a.owner_user_id = :u) AS is_mine,
       -- owner-only settings; and for a former member's kept history (G-9), just the label
       CASE WHEN a.owner_user_id = :u OR a.id IN (SELECT app_visible_account_ids()) THEN a.institution END AS institution,
       CASE WHEN a.owner_user_id = :u OR a.id IN (SELECT app_visible_account_ids()) THEN a.opening_balance ELSE 0 END AS opening_balance,
       CASE WHEN a.owner_user_id = :u OR a.id IN (SELECT app_visible_account_ids()) THEN a.opening_date END AS opening_date,
       CASE WHEN a.owner_user_id = :u THEN a.ai_household_id END AS ai_household_id,
       (a.owner_user_id = :u AND a.ai_off) AS ai_off,
       CASE WHEN (a.owner_user_id = :u OR a.id IN (SELECT app_visible_account_ids())) THEN a.credit_limit END AS credit_limit,
       CASE WHEN (a.owner_user_id = :u OR a.id IN (SELECT app_visible_account_ids())) THEN a.statement_day END AS statement_day,
       CASE WHEN (a.owner_user_id = :u OR a.id IN (SELECT app_visible_account_ids())) THEN a.due_day END AS due_day,
       CASE WHEN (a.owner_user_id = :u OR a.id IN (SELECT app_visible_account_ids())) THEN a.pays_in_full END AS pays_in_full,
       CASE WHEN (a.owner_user_id = :u OR a.id IN (SELECT app_visible_account_ids())) THEN a.interest_rate END AS interest_rate,
       CASE WHEN a.type IN ('cash', 'savings') AND NOT (a.owner_user_id = :u OR a.id IN (SELECT app_visible_account_ids())) THEN NULL
            WHEN a.type IN ('cash', 'savings') THEN
            a.opening_balance + COALESCE((SELECT sum(t.amount) FROM transactions t WHERE t.account_id = a.id
                                           AND (a.opening_date IS NULL OR t.posted_on >= a.opening_date)), 0)
            WHEN EXISTS (SELECT 1 FROM transactions t WHERE t.account_id = a.id AND t.running_balance IS NOT NULL) THEN
              (SELECT CASE WHEN a.type IN ('card', 'loan', 'mortgage') THEN -abs(t.running_balance) ELSE t.running_balance END
                 FROM transactions t WHERE t.account_id = a.id AND t.running_balance IS NOT NULL
                ORDER BY t.posted_on DESC, t.created_at DESC LIMIT 1)
            WHEN NOT (a.owner_user_id = :u OR a.id IN (SELECT app_visible_account_ids())) OR (a.opening_date IS NULL AND a.opening_balance = 0) THEN NULL
            ELSE a.opening_balance + COALESCE((SELECT sum(t.amount) FROM transactions t WHERE t.account_id = a.id
                                           AND (a.opening_date IS NULL OR t.posted_on >= a.opening_date)), 0)
       END AS balance
  FROM accounts a JOIN users u ON u.id = a.owner_user_id
"""


def _out(db, row, cls=AccountOut):
    acc = cls(**row._mapping)
    if acc.type == "card" and acc.balance is not None:
        from app.cards import summary
        acc.card = summary(db, acc)
    return acc


def get_account(db: DB, user: User, aid: UUID) -> AccountOut:
    row = db.execute(text(_ACCOUNT_SELECT + " WHERE a.id = :a"), {"u": user.id, "a": aid}).first()
    if row is None:
        raise not_found("Account not found")
    return _out(db, row)


def require_own_account(db: DB, user: User, aid: UUID) -> AccountOut:
    acc = get_account(db, user, aid)
    if not acc.is_mine:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the account owner can do this")
    return acc


@router.post("/accounts", response_model=AccountOut, status_code=201)
def create_account(body: AccountIn, user: User, db: DB):
    aid = db.execute(text("""INSERT INTO accounts (owner_user_id, name, type, currency, institution, credit_limit,
                                                   statement_day, due_day, pays_in_full, interest_rate)
                             VALUES (:u, :n, :t, :c, :i, :cl, :sd, :dd, :pf, :ir) RETURNING id"""),
                     {"u": user.id, "n": body.name.strip(), "t": body.type, "c": body.currency,
                      "i": body.institution, "cl": body.credit_limit, "sd": body.statement_day, "dd": body.due_day,
                      "pf": body.pays_in_full, "ir": body.interest_rate}).scalar_one()
    return get_account(db, user, aid)


@router.get("/accounts", response_model=list[AccountOut])
def list_my_accounts(user: User, db: DB):
    """Per-account view: my own accounts, regardless of household attribution (§3.5)."""
    rows = db.execute(text(_ACCOUNT_SELECT + " WHERE a.owner_user_id = :u ORDER BY a.created_at"), {"u": user.id})
    return [_out(db, r) for r in rows]


@router.get("/accounts/{aid}", response_model=AccountOut)
def read_account(aid: UUID, user: User, db: DB):
    return get_account(db, user, aid)


@router.patch("/accounts/{aid}", response_model=AccountOut)
def update_account(aid: UUID, body: AccountUpdate, user: User, db: DB):
    """Rename an account, change its bank or its icon (owner only)."""
    acc = require_own_account(db, user, aid)
    fields = body.model_dump(exclude_unset=True)
    for k in ("name", "type"):
        if k in fields and fields[k] is None:
            fields.pop(k)               # a name or type can't be removed, only changed
    if fields:
        sets = ", ".join(f"{k} = :{k}" for k in fields)  # keys from schema only
        db.execute(text(f"UPDATE accounts SET {sets} WHERE id = :a"), {**fields, "a": aid})
        before = {k: getattr(acc, k) for k in fields}
        what = f"Renamed {acc.name} to {fields['name']}" if "name" in fields and fields["name"] != acc.name else f"Updated {acc.name}"
        audit.log(db, user.id, "account.update", "account", what, entity_id=aid, account_id=aid, before=before, after=fields)
    return get_account(db, user, aid)


@router.delete("/accounts/{aid}", status_code=204)
def delete_account(aid: UUID, user: User, db: DB):
    """Delete an account and everything imported into it (owner only). Households it was shared with lose it too."""
    acc = require_own_account(db, user, aid)
    n = db.execute(text("SELECT count(*) FROM transactions WHERE account_id = :a"), {"a": aid}).scalar_one()
    audit.log(db, user.id, "account.delete", "account", f"Deleted account {acc.name} ({n} transactions)",
              entity_id=aid, before={"name": acc.name, "type": acc.type, "transactions": n})
    db.execute(text("DELETE FROM accounts WHERE id = :a"), {"a": aid})


@router.put("/accounts/{aid}/logo", response_model=AccountOut)
async def set_account_logo(aid: UUID, user: User, db: DB, file: Annotated[UploadFile, File()]):
    """Upload a logo for the account (e.g. your bank's). Re-drawn as a small PNG."""
    require_own_account(db, user, aid)
    from app.logos import MAX_UPLOAD, from_upload
    png = await run_in_threadpool(from_upload, await file.read(MAX_UPLOAD + 1))
    db.execute(text("UPDATE accounts SET logo = :l, logo_type = 'image/png', logo_at = clock_timestamp() WHERE id = :a"),
               {"l": png, "a": aid})
    return get_account(db, user, aid)


@router.delete("/accounts/{aid}/logo", response_model=AccountOut)
def remove_account_logo(aid: UUID, user: User, db: DB):
    require_own_account(db, user, aid)
    db.execute(text("UPDATE accounts SET logo = NULL, logo_type = NULL, logo_at = NULL WHERE id = :a"), {"a": aid})
    return get_account(db, user, aid)


@router.get("/accounts/{aid}/logo")
def account_logo(aid: UUID, user: User, db: DB):
    r = db.execute(text("SELECT logo, logo_type FROM accounts WHERE id = :a AND logo IS NOT NULL"), {"a": aid}).first()
    if r is None:
        raise not_found("No logo")
    return Response(bytes(r.logo), media_type=r.logo_type or "image/png",
                    headers={"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"})


@router.get("/households/{hid}/accounts", response_model=list[HouseholdAccountOut])
def household_accounts(hid: UUID, user: User, db: DB):
    my_role(db, hid)
    rows = db.execute(text(f"""
        SELECT x.*, ha.attribution, ha.until FROM ({_ACCOUNT_SELECT}) x
          JOIN household_accounts ha ON ha.account_id = x.id AND ha.household_id = :h
          JOIN household_people ow ON ow.household_id = :h AND ow.user_id = x.owner_user_id
         ORDER BY x.owner_name, x.name"""), {"u": user.id, "h": hid})
    return [_out(db, r, HouseholdAccountOut) for r in rows]


@router.put("/households/{hid}/accounts/{aid}", response_model=HouseholdAccountOut)
def share_account(hid: UUID, aid: UUID, body: ShareIn, user: User, db: DB):
    """Share my account into a household (or change its attribution). Attribution must be chosen (G-11)."""
    my_role(db, hid)
    acc = require_own_account(db, user, aid)
    db.execute(text("""INSERT INTO household_accounts (household_id, account_id, attribution)
                       VALUES (:h, :a, :at)
                       ON CONFLICT (household_id, account_id) DO UPDATE SET attribution = EXCLUDED.attribution"""),
               {"h": hid, "a": aid, "at": body.attribution})
    from app.categorise.service import requeue_account
    requeue_account(db, aid)   # that household's AI can now label what was skipped before
    return HouseholdAccountOut(**acc.model_dump(), attribution=body.attribution)


@router.delete("/households/{hid}/accounts/{aid}", status_code=204)
def unshare_account(hid: UUID, aid: UUID, user: User, db: DB):
    my_role(db, hid)
    require_own_account(db, user, aid)
    n = db.execute(text("DELETE FROM household_accounts WHERE household_id = :h AND account_id = :a"),
                   {"h": hid, "a": aid}).rowcount
    if not n:
        raise not_found("Account is not shared into this household")


class OpeningIn(BaseModel):
    balance: Decimal = Field(gt=Decimal("-1e14"), lt=Decimal("1e14"), decimal_places=2)
    date: date


class CashCountIn(BaseModel):
    counted: Decimal = Field(ge=0, lt=Decimal("1e14"), decimal_places=2)
    date: date


class CashCountOut(BaseModel):
    expected: Decimal
    counted: Decimal
    adjustment: Decimal      # counted - expected; recorded as an 'adjustment' entry when not zero
    account: AccountOut


@router.put("/accounts/{aid}/opening", response_model=AccountOut)
def set_opening(aid: UUID, body: OpeningIn, user: User, db: DB):
    """Starting balance (E08-02). For a cash wallet, the balance is this plus every entry since the date."""
    acc = require_own_account(db, user, aid)
    db.execute(text("UPDATE accounts SET opening_balance = :b, opening_date = :d WHERE id = :a"),
               {"b": body.balance, "d": body.date, "a": aid})
    audit.log(db, user.id, "account.opening", "account", f"{acc.name}: starting balance set to {body.balance}",
              entity_id=aid, account_id=aid, before={"balance": acc.opening_balance, "date": acc.opening_date},
              after={"balance": body.balance, "date": body.date})
    return get_account(db, user, aid)


@router.post("/accounts/{aid}/cash-count", response_model=CashCountOut)
def cash_count(aid: UUID, body: CashCountIn, user: User, db: DB):
    """Count the cash in your wallet (closing balance, E08-02). Any gap becomes an adjustment entry so the
    wallet matches reality; spending you forgot to log shows up here."""
    acc = require_own_account(db, user, aid)
    if acc.type != "cash":
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Cash counts are for cash wallets")
    expected = db.execute(text("""
        SELECT a.opening_balance + COALESCE((SELECT sum(t.amount) FROM transactions t WHERE t.account_id = a.id
               AND (a.opening_date IS NULL OR t.posted_on >= a.opening_date) AND t.posted_on <= :d), 0)
          FROM accounts a WHERE a.id = :a"""), {"a": aid, "d": body.date}).scalar_one()
    adj = (body.counted - Decimal(expected)).quantize(Decimal("0.01"))
    if adj != 0:
        import uuid
        adj_id = uuid.uuid4()
        db.execute(text("""
            INSERT INTO transactions (id, account_id, posted_on, amount, currency, description, category, category_source,
                                      category_confidence, needs_review, ai_status, fingerprint, source, created_by)
            VALUES (:id, :a, :d, :amt, :c, :desc, 'Cash', 'user', 1, false, 'done', :fp, 'adjustment', :u)"""),
            {"id": adj_id, "a": aid, "d": body.date, "amt": adj, "c": acc.currency,
             "desc": "Cash count: unrecorded spending" if adj < 0 else "Cash count: extra cash found",
             "fp": f"adjust:{uuid.uuid4()}", "u": user.id})
        audit.log(db, user.id, "cash.count", "account", f"{acc.name}: counted {body.counted}, adjusted {adj}",
                  entity_id=aid, account_id=aid, after={"adjustment_id": adj_id, "counted": body.counted, "adjustment": adj})
    return CashCountOut(expected=expected, counted=body.counted, adjustment=adj, account=get_account(db, user, aid))


# ---------- which household's AI labels this account (G-14) ----------

class AiOption(BaseModel):
    household_id: UUID
    name: str
    ai_on: bool


class AiChoice(BaseModel):
    mode: str                      # "auto" | "household" | "off"
    household_id: UUID | None = None
    options: list[AiOption] = []


class AiChoiceIn(BaseModel):
    mode: str = Field(pattern="^(auto|household|off)$")
    household_id: UUID | None = None


def _ai_choice(db: DB, aid: UUID) -> AiChoice:
    a = db.execute(text("SELECT ai_household_id, ai_off FROM accounts WHERE id = :a"), {"a": aid}).one()
    opts = [AiOption(**r._mapping) for r in db.execute(text("""
        SELECT h.id AS household_id, h.name, coalesce(hs.llm_enabled AND hs.llm_base_url IS NOT NULL, false) AS ai_on
          FROM household_accounts ha JOIN households h ON h.id = ha.household_id
          LEFT JOIN household_settings hs ON hs.household_id = h.id
         WHERE ha.account_id = :a ORDER BY ha.shared_at"""), {"a": aid})]
    mode = "off" if a.ai_off else "household" if a.ai_household_id else "auto"
    return AiChoice(mode=mode, household_id=a.ai_household_id, options=opts)


@router.get("/accounts/{aid}/ai", response_model=AiChoice)
def get_ai_choice(aid: UUID, user: User, db: DB):
    require_own_account(db, user, aid)
    return _ai_choice(db, aid)


@router.put("/accounts/{aid}/ai", response_model=AiChoice)
def set_ai_choice(aid: UUID, body: AiChoiceIn, user: User, db: DB):
    acc = require_own_account(db, user, aid)
    hid = None
    if body.mode == "household":
        if not body.household_id or not db.execute(text("SELECT 1 FROM household_accounts WHERE account_id = :a AND household_id = :h"),
                                                   {"a": aid, "h": body.household_id}).first():
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Share the account into that household first")
        hid = body.household_id
    db.execute(text("UPDATE accounts SET ai_household_id = :h, ai_off = :off WHERE id = :a"),
               {"h": hid, "off": body.mode == "off", "a": aid})
    if body.mode != "off":
        from app.categorise.service import requeue_account
        requeue_account(db, aid)
    out = _ai_choice(db, aid)
    label = {"auto": "automatic", "off": "off"}.get(body.mode) or next((o.name for o in out.options if o.household_id == hid), "a household")
    audit.log(db, user.id, "account.ai", "account", f"AI labelling for {acc.name}: {label}", entity_id=aid, account_id=aid)
    return out


# ---------- history left with households you've left (G-9) ----------

class KeptShare(BaseModel):
    household_id: UUID
    household: str | None
    until: date


@router.get("/accounts/{aid}/kept-history", response_model=list[KeptShare])
def kept_history(aid: UUID, user: User, db: DB):
    require_own_account(db, user, aid)
    rows = db.execute(text("""SELECT ha.household_id, f.household_name AS household, ha.until FROM household_accounts ha
                               LEFT JOIN former_members f ON f.household_id = ha.household_id AND f.user_id = :u
                               WHERE ha.account_id = :a AND ha.frozen_at IS NOT NULL ORDER BY ha.until"""),
                       {"a": aid, "u": user.id}).all()
    return [KeptShare(**r._mapping) for r in rows]


@router.delete("/accounts/{aid}/kept-history/{hid}", status_code=204)
def withdraw_history(aid: UUID, hid: UUID, user: User, db: DB):
    """Take your past transactions back from a household you left."""
    acc = require_own_account(db, user, aid)
    if not db.execute(text("DELETE FROM household_accounts WHERE account_id = :a AND household_id = :h AND frozen_at IS NOT NULL"),
                      {"a": aid, "h": hid}).rowcount:
        raise not_found("Nothing kept there")
    # nothing of yours left there: you're no longer listed as a former member (your name stops being shown)
    db.execute(text("""DELETE FROM former_members f WHERE f.household_id = :h AND f.user_id = :u AND NOT EXISTS (
                         SELECT 1 FROM household_accounts ha JOIN accounts a ON a.id = ha.account_id
                          WHERE ha.household_id = :h AND a.owner_user_id = :u AND ha.frozen_at IS NOT NULL)"""),
               {"h": hid, "u": user.id})
    audit.log(db, user.id, "account.withdraw_history", "account", f"Took {acc.name}'s history back from a household you left",
              entity_id=aid, account_id=aid)
