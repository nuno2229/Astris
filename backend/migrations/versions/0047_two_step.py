"""v0.3.0 P-17: two-step sign-in with an authenticator app (TOTP), with one-time recovery codes.

The secret is encrypted with ASTRIS_KEY when one is set (app.crypto). Wrong codes are counted; after 5 in a row the
second step is locked for 5 minutes. Only the user themselves can read or change their row (RLS).

Revision ID: 0047
"""
from alembic import op

revision = "0047"
down_revision = "0046"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE user_totp (
        user_id        uuid PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
        secret         text NOT NULL,
        enabled_at     timestamptz,                  -- NULL while being set up (code not confirmed yet)
        recovery       text[] NOT NULL DEFAULT '{}', -- sha256 of unused recovery codes
        last_step      bigint,                       -- a code can't be used twice
        failures       int NOT NULL DEFAULT 0,
        locked_until   timestamptz,
        created_at     timestamptz NOT NULL DEFAULT now()
    );
    ALTER TABLE user_totp ENABLE ROW LEVEL SECURITY;
    ALTER TABLE user_totp FORCE ROW LEVEL SECURITY;
    CREATE POLICY user_totp_own ON user_totp FOR ALL USING (user_id = app_uid()) WITH CHECK (user_id = app_uid());
    GRANT SELECT, INSERT, UPDATE, DELETE ON user_totp TO ft_app;
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS user_totp")
