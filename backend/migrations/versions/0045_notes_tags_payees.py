"""E26 (v0.2): notes and tags on transactions (F1-01, F1-02); payees you can rename and merge (F1-03).

A payee is the cleaned merchant key the categoriser already derives. `payees` holds what the account owner
chose for it: a display name, or that it was merged into another payee (future imports follow the merge).

Revision ID: 0045
"""
from alembic import op

revision = "0045"
down_revision = "0044"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    ALTER TABLE transactions
        ADD COLUMN note text CHECK (note IS NULL OR length(note) BETWEEN 1 AND 1000),
        ADD COLUMN tags text[] NOT NULL DEFAULT '{}' CHECK (cardinality(tags) <= 10);
    CREATE INDEX transactions_tags ON transactions USING gin (tags);

    CREATE TABLE payees (
        user_id      uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        merchant_key text NOT NULL CHECK (length(merchant_key) BETWEEN 1 AND 100),
        name         text CHECK (name IS NULL OR length(name) BETWEEN 1 AND 100),
        merged_into  text CHECK (merged_into IS NULL OR (length(merged_into) BETWEEN 1 AND 100 AND merged_into <> merchant_key)),
        updated_at   timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (user_id, merchant_key)
    );
    ALTER TABLE payees ENABLE ROW LEVEL SECURITY;
    ALTER TABLE payees FORCE ROW LEVEL SECURITY;
    CREATE POLICY payees_own ON payees FOR ALL USING (user_id = app_uid()) WITH CHECK (user_id = app_uid());
    GRANT SELECT, INSERT, UPDATE, DELETE ON payees TO ft_app;
    """)


def downgrade() -> None:
    op.execute("""
    DROP TABLE IF EXISTS payees;
    DROP INDEX IF EXISTS transactions_tags;
    ALTER TABLE transactions DROP COLUMN IF EXISTS note, DROP COLUMN IF EXISTS tags;
    """)
