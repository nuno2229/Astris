"""Categorisation pipeline (E05). Order: the user's own learned rules -> built-in dictionary -> local LLM
(background, only for what rules couldn't place confidently). Everything runs as the account owner, so
Postgres RLS scopes every read/write."""
import logging
from collections import defaultdict
from decimal import Decimal
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.categorise import rules
from app.categorise.llm import LlmError, label_batch

log = logging.getLogger("astris.categorise")
BATCH = 20


def apply_rules(db: Session, owner: UUID, batch_id: UUID | None = None) -> int:
    """Categorise the owner's not-yet-categorised rows with learned rules + dictionary. Fast, offline."""
    learned = {r.merchant_key: r for r in db.execute(
        text("SELECT merchant_key, merchant, category FROM merchant_rules WHERE user_id = :u"), {"u": owner})}
    from app.routers.payees import overrides
    names, merged = overrides(db, owner)   # payees you renamed or merged (E26-03)
    rows = db.execute(text("""
        SELECT t.id, t.description, t.amount, t.bank_category FROM transactions t JOIN accounts a ON a.id = t.account_id
         WHERE a.owner_user_id = :u AND t.category_source IS NULL AND NOT t.rules_checked
           AND (CAST(:b AS uuid) IS NULL OR t.import_batch_id = CAST(:b AS uuid))"""),
        {"u": owner, "b": str(batch_id) if batch_id else None}).all()
    for r in rows:
        res = rules.categorise(r.description, Decimal(r.amount))
        res.key = merged.get(res.key, res.key)
        rule = learned.get(res.key)
        if rule:
            vals = dict(cat=rule.category, m=rule.merchant or res.merchant, src="user_rule", conf=Decimal(1), st="done")
        elif res.category:
            vals = dict(cat=res.category, m=res.merchant, src="rule", conf=res.confidence,
                        st="done" if res.confidence >= rules.CONFIDENT else "pending")
        elif r.amount < 0 and rules.from_bank_category(r.bank_category):
            # the bank's own label (e.g. AMEX "Entertainment-Restaurants"): good enough not to nag, AI may refine
            vals = dict(cat=rules.from_bank_category(r.bank_category), m=res.merchant, src="rule", conf=Decimal("0.75"), st="pending")
        else:
            vals = dict(cat=None, m=None, src=None, conf=None, st="pending")
        if res.key in names:
            vals["m"] = names[res.key]
        db.execute(text("""
            UPDATE transactions SET category = :cat, merchant = :m, merchant_key = :k,
                   category_source = CAST(:src AS category_source), category_confidence = CAST(:conf AS numeric),
                   needs_review = (CAST(:conf AS numeric) IS NULL OR CAST(:conf AS numeric) < :rev), ai_status = :st,
                   rules_checked = true
             WHERE id = :id"""), {**vals, "k": res.key, "rev": rules.REVIEW_BELOW, "id": r.id})
    return len(rows)


def run_ai_for_owner(db: Session, owner: UUID, limit: int = 60, budget_s: float = 120) -> int:
    """Background pass for one owner (caller has bound app.user_id = owner). Bounded per round (rows and
    wall-clock budget) so one slow LLM endpoint can't starve other households; leftovers stay pending."""
    import time
    started = time.monotonic()
    apply_rules(db, owner)
    rows = db.execute(text("""
        SELECT t.id, t.account_id, t.description, t.amount, t.category_confidence
          FROM transactions t JOIN accounts a ON a.id = t.account_id
         WHERE a.owner_user_id = :u AND t.ai_status = 'pending'
         ORDER BY t.posted_on DESC LIMIT :l
         FOR UPDATE OF t SKIP LOCKED"""), {"u": owner, "l": limit}).all()
    if not rows:
        return 0
    # LLM config (G-14): the household the account owner picked; "automatic" = first household (by share date) the
    # account is shared into with AI turned on; "off" = never sent to any AI.
    cfg_rows = db.execute(text("""
        SELECT DISTINCT ON (ha.account_id) ha.account_id, ha.household_id, hs.llm_base_url, hs.llm_model, hs.llm_allow_internet
          FROM household_accounts ha
          JOIN accounts a ON a.id = ha.account_id AND NOT a.ai_off
               AND (a.ai_household_id IS NULL OR a.ai_household_id = ha.household_id)
          JOIN household_settings hs ON hs.household_id = ha.household_id
               AND hs.llm_enabled AND hs.llm_base_url IS NOT NULL
         WHERE ha.account_id = ANY(:ids)
         ORDER BY ha.account_id, ha.shared_at"""), {"ids": list({r.account_id for r in rows})}).all()
    cfg = {c.account_id: (c.llm_base_url, c.llm_model, c.llm_allow_internet, c.household_id) for c in cfg_rows}
    # An account you haven't shared anywhere still gets the AI you set up yourself (2026-11-29): the first household
    # you own whose AI settings you saved. Never someone else's endpoint for a private account, never if AI is off.
    unshared = [a for a in {r.account_id for r in rows} if a not in cfg]
    if unshared:
        own = db.execute(text("""
            SELECT hs.household_id, hs.llm_base_url, hs.llm_model, hs.llm_allow_internet
              FROM memberships m JOIN household_settings hs ON hs.household_id = m.household_id
                   AND hs.llm_enabled AND hs.llm_base_url IS NOT NULL AND hs.updated_by = :u
             WHERE m.user_id = :u AND m.role = 'owner' ORDER BY m.joined_at LIMIT 1"""), {"u": owner}).first()
        if own:
            eligible = db.execute(text("""
                SELECT a.id FROM accounts a WHERE a.id = ANY(:ids) AND NOT a.ai_off AND a.ai_household_id IS NULL
                   AND NOT EXISTS (SELECT 1 FROM household_accounts ha WHERE ha.account_id = a.id)"""),
                {"ids": unshared}).scalars().all()
            for a in eligible:
                cfg[a] = (own.llm_base_url, own.llm_model, own.llm_allow_internet, own.household_id)

    groups: dict[tuple, list] = defaultdict(list)
    for r in rows:
        groups[cfg.get(r.account_id)].append(r)
    for conf, items in groups.items():
        ids = [r.id for r in items]
        if conf is None:  # no LLM available: keep the rules result
            db.execute(text("UPDATE transactions SET ai_status = 'skipped' WHERE id = ANY(:ids)"), {"ids": ids})
            continue
        base, model, allow, hid = conf
        from app.categorise import custom
        cats = custom.for_household(db, hid)
        for k in range(0, len(items), BATCH):
            chunk = items[k:k + BATCH]
            if time.monotonic() - started > budget_s:
                break  # rest stays 'pending' for the next round
            from app import ai_log
            try:
                with ai_log.capturing() as calls:
                    labels = label_batch(base, model, allow, [(r.description, Decimal(r.amount)) for r in chunk], categories=cats)
            except LlmError as e:
                log.warning("LLM batch failed for owner %s: %s", owner, e)
                ai_log.save(db, "categorise", f"Tried to categorise {len(chunk)} transactions (failed: {e})", calls,
                            household_id=hid, user_id=owner)
                db.execute(text("UPDATE transactions SET ai_status = 'failed' WHERE id = ANY(:ids)"),
                           {"ids": [r.id for r in chunk]})
                continue
            for i, r in enumerate(chunk):
                lab = labels.get(i)
                if lab and (r.category_confidence is None or lab.confidence > Decimal(r.category_confidence)):
                    db.execute(text("""
                        UPDATE transactions SET category = :c,
                               merchant = COALESCE((SELECT p.name FROM payees p WHERE p.user_id = :u
                                                       AND p.merchant_key = transactions.merchant_key), :m, merchant),
                               category_source = 'llm', category_confidence = :conf,
                               needs_review = (:conf < :rev), ai_status = 'done'
                         WHERE id = :id AND category_source IS DISTINCT FROM 'user'"""),
                        {"c": lab.category, "m": lab.merchant, "conf": lab.confidence, "u": owner,
                         "rev": rules.REVIEW_BELOW, "id": r.id})
                else:
                    db.execute(text("UPDATE transactions SET ai_status = 'done' WHERE id = :id"), {"id": r.id})
            applied = [{"description": r.description[:80], "amount": str(r.amount), "category": labels[i].category,
                        "merchant": labels[i].merchant, "confidence": str(labels[i].confidence),
                        "used": r.category_confidence is None or labels[i].confidence > Decimal(r.category_confidence)}
                       for i, r in enumerate(chunk) if i in labels]
            used = sum(1 for a in applied if a["used"])
            ai_log.save(db, "categorise", f"Categorised {used} of {len(chunk)} transactions", calls,
                        household_id=hid, user_id=owner, result={"transactions": applied,
                                                                 "unanswered": len(chunk) - len(applied)})
    return len(rows)


def requeue_account(db: Session, account_id: UUID) -> int:
    """Let the AI look again at rows it skipped (no AI was reachable for this account then) or failed on, e.g. after
    the account is shared into a household with AI on. Your own choices are never touched."""
    n = db.execute(text("""UPDATE transactions SET ai_status = 'pending'
                            WHERE account_id = :a AND ai_status IN ('skipped', 'failed')
                              AND category_source IS DISTINCT FROM 'user' AND category_source IS DISTINCT FROM 'user_rule'"""),
                   {"a": account_id}).rowcount
    if n:
        from app.categorise.worker import worker
        worker.wake()
    return n


def correct(db: Session, owner: UUID, tx_id: UUID, category: str, merchant: str | None, remember: bool) -> int:
    """User correction (always wins). With remember=True it becomes a personal rule and is applied to the
    owner's other transactions from the same merchant that the user hasn't set by hand. Returns that count."""
    row = db.execute(text("""UPDATE transactions SET category = :c, merchant = COALESCE(:m, merchant),
                                    category_source = 'user', category_confidence = 1, needs_review = false,
                                    ai_status = 'done'
                              WHERE id = :id RETURNING merchant_key, merchant"""),
                     {"c": category, "m": merchant, "id": tx_id}).first()
    if not row or not remember or not row.merchant_key:
        return 0
    db.execute(text("""
        INSERT INTO merchant_rules (user_id, merchant_key, merchant, category) VALUES (:u, :k, :m, :c)
        ON CONFLICT (user_id, merchant_key) DO UPDATE SET merchant = EXCLUDED.merchant, category = EXCLUDED.category,
            updated_at = now()"""), {"u": owner, "k": row.merchant_key, "m": row.merchant, "c": category})
    return db.execute(text("""
        UPDATE transactions t SET category = :c, merchant = COALESCE(:m, t.merchant), category_source = 'user_rule',
               category_confidence = 1, needs_review = false, ai_status = 'done'
          FROM accounts a
         WHERE a.id = t.account_id AND a.owner_user_id = :u AND t.merchant_key = :k AND t.id <> :id
           AND t.category_source IS DISTINCT FROM 'user'"""),
        {"c": category, "m": row.merchant, "u": owner, "k": row.merchant_key, "id": tx_id}).rowcount
