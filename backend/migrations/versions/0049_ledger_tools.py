"""v0.3.0 ledger tools (E26-04..08) and Cookidoo (E20-01).

- saved_filters: a person's saved Activity filters (own rows only).
- category_groups: a household groups its categories (e.g. "Bills": Utilities, Phone, Insurance). Members read,
  owners and admins change.
- app_rename_category(): an owner/admin renames or merges a category across the household's history (lines on
  accounts shared into it, their splits, its budgets and its own category list). Runs as definer because those
  lines belong to several people; it checks the caller's role itself.
- tx_rules: the rule engine (conditions -> actions), own rows only.
- Reconcile: transactions.cleared + reconciled_at, and a reconciliations log per account.
- household_settings: Cookidoo sign-in (password encrypted with ASTRIS_KEY) and the unofficial-API acknowledgement.

Revision ID: 0049
"""
from alembic import op

revision = "0049"
down_revision = "0048"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(r"""
    CREATE TABLE saved_filters (
        id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        user_id       uuid NOT NULL DEFAULT app_uid() REFERENCES users(id) ON DELETE CASCADE,
        household_id  uuid NOT NULL REFERENCES households(id) ON DELETE CASCADE,
        name          text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 40),
        params        jsonb NOT NULL,
        created_at    timestamptz NOT NULL DEFAULT now()
    );
    CREATE UNIQUE INDEX saved_filters_name ON saved_filters (user_id, household_id, lower(name));
    ALTER TABLE saved_filters ENABLE ROW LEVEL SECURITY;
    ALTER TABLE saved_filters FORCE ROW LEVEL SECURITY;
    CREATE POLICY saved_filters_own ON saved_filters FOR ALL USING (user_id = app_uid())
        WITH CHECK (user_id = app_uid() AND household_id IN (SELECT app_my_household_ids()));
    GRANT SELECT, INSERT, UPDATE, DELETE ON saved_filters TO ft_app;

    CREATE TABLE category_groups (
        household_id  uuid NOT NULL REFERENCES households(id) ON DELETE CASCADE,
        category      text NOT NULL CHECK (length(category) BETWEEN 1 AND 50),
        group_name    text NOT NULL CHECK (length(btrim(group_name)) BETWEEN 1 AND 40),
        PRIMARY KEY (household_id, category)
    );
    ALTER TABLE category_groups ENABLE ROW LEVEL SECURITY;
    ALTER TABLE category_groups FORCE ROW LEVEL SECURITY;
    CREATE POLICY cg_select ON category_groups FOR SELECT USING (household_id IN (SELECT app_my_household_ids()));
    CREATE POLICY cg_write ON category_groups FOR ALL USING (app_my_role(household_id) IN ('owner', 'admin'))
        WITH CHECK (app_my_role(household_id) IN ('owner', 'admin'));
    GRANT SELECT, INSERT, UPDATE, DELETE ON category_groups TO ft_app;

    CREATE FUNCTION app_rename_category(p_household uuid, p_from text, p_to text) RETURNS int
    LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    DECLARE n int; m int;
    BEGIN
        IF app_my_role(p_household) IS NULL OR app_my_role(p_household) NOT IN ('owner', 'admin') THEN
            RAISE EXCEPTION 'only an owner or admin can rename categories' USING ERRCODE = '42501';
        END IF;
        UPDATE transactions t SET category = p_to
          FROM household_accounts ha
         WHERE ha.household_id = p_household AND ha.account_id = t.account_id AND ha.frozen_at IS NULL
           AND t.category = p_from;
        GET DIAGNOSTICS n = ROW_COUNT;
        UPDATE transaction_splits s SET category = p_to
          FROM transactions t JOIN household_accounts ha ON ha.account_id = t.account_id
         WHERE s.transaction_id = t.id AND ha.household_id = p_household AND ha.frozen_at IS NULL AND s.category = p_from;
        GET DIAGNOSTICS m = ROW_COUNT;
        UPDATE budgets SET category = p_to WHERE household_id = p_household AND kind = 'category' AND category = p_from;
        DELETE FROM category_groups WHERE household_id = p_household AND category = p_from
           AND EXISTS (SELECT 1 FROM category_groups WHERE household_id = p_household AND category = p_to);
        UPDATE category_groups SET category = p_to WHERE household_id = p_household AND category = p_from;
        RETURN n + m;
    END $$;
    REVOKE ALL ON FUNCTION app_rename_category(uuid, text, text) FROM PUBLIC;
    GRANT EXECUTE ON FUNCTION app_rename_category(uuid, text, text) TO ft_app;

    CREATE TABLE tx_rules (
        id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        user_id         uuid NOT NULL DEFAULT app_uid() REFERENCES users(id) ON DELETE CASCADE,
        name            text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 60),
        position        int NOT NULL DEFAULT 0,
        enabled         boolean NOT NULL DEFAULT true,
        conditions      jsonb NOT NULL,
        actions         jsonb NOT NULL,
        applied_count   int NOT NULL DEFAULT 0,
        last_applied_at timestamptz,
        created_at      timestamptz NOT NULL DEFAULT now(),
        updated_at      timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX tx_rules_user ON tx_rules (user_id, position);
    ALTER TABLE tx_rules ENABLE ROW LEVEL SECURITY;
    ALTER TABLE tx_rules FORCE ROW LEVEL SECURITY;
    CREATE POLICY tx_rules_own ON tx_rules FOR ALL USING (user_id = app_uid()) WITH CHECK (user_id = app_uid());
    GRANT SELECT, INSERT, UPDATE, DELETE ON tx_rules TO ft_app;

    ALTER TABLE transactions ADD COLUMN cleared boolean NOT NULL DEFAULT false,
                             ADD COLUMN reconciled_at timestamptz;
    CREATE TABLE reconciliations (
        id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        account_id        uuid NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
        statement_date    date NOT NULL,
        statement_balance numeric(18,4) NOT NULL,
        locked            int NOT NULL,
        by_user           uuid NOT NULL DEFAULT app_uid() REFERENCES users(id),
        created_at        timestamptz NOT NULL DEFAULT now(),
        undone_at         timestamptz
    );
    CREATE INDEX reconciliations_account ON reconciliations (account_id, created_at DESC);
    ALTER TABLE reconciliations ENABLE ROW LEVEL SECURITY;
    ALTER TABLE reconciliations FORCE ROW LEVEL SECURITY;
    CREATE POLICY rec_select ON reconciliations FOR SELECT USING (account_id IN (SELECT app_visible_account_ids()));
    CREATE POLICY rec_write ON reconciliations FOR ALL
        USING (account_id IN (SELECT id FROM accounts WHERE owner_user_id = app_uid()))
        WITH CHECK (account_id IN (SELECT id FROM accounts WHERE owner_user_id = app_uid()));
    GRANT SELECT, INSERT, UPDATE ON reconciliations TO ft_app;

    ALTER TABLE household_settings
        ADD COLUMN cookidoo_email text CHECK (cookidoo_email IS NULL OR length(cookidoo_email) <= 200),
        ADD COLUMN cookidoo_password text CHECK (cookidoo_password IS NULL OR length(cookidoo_password) <= 2000),
        ADD COLUMN cookidoo_country text CHECK (cookidoo_country IS NULL OR cookidoo_country ~ '^[a-z]{2}$'),
        ADD COLUMN cookidoo_language text CHECK (cookidoo_language IS NULL OR cookidoo_language ~ '^[a-z]{2}(-[A-Z]{2})?$'),
        ADD COLUMN cookidoo_ack_at timestamptz;
    """)


def downgrade() -> None:
    op.execute("""
    ALTER TABLE household_settings DROP COLUMN IF EXISTS cookidoo_email, DROP COLUMN IF EXISTS cookidoo_password,
        DROP COLUMN IF EXISTS cookidoo_country, DROP COLUMN IF EXISTS cookidoo_language, DROP COLUMN IF EXISTS cookidoo_ack_at;
    DROP TABLE IF EXISTS reconciliations;
    ALTER TABLE transactions DROP COLUMN IF EXISTS cleared, DROP COLUMN IF EXISTS reconciled_at;
    DROP TABLE IF EXISTS tx_rules;
    DROP FUNCTION IF EXISTS app_rename_category(uuid, text, text);
    DROP TABLE IF EXISTS category_groups;
    DROP TABLE IF EXISTS saved_filters;
    """)
