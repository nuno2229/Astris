"""v0.2.0: account icons/logos, merchant logos, and a second look for rows the AI skipped.

- accounts.icon: an emoji you picked; accounts.logo: a small picture you uploaded (owner sets, members see).
- payees.logo: your own logo for a payee (e.g. your gym).
- merchant_logos: server-wide cache of well-known shops' logos, fetched from the shop's own website only when a
  household owner turned on "Merchant logos" (Uses internet). Keyed by a built-in brand slug, never by user text.
- household_settings.merchant_logos: that switch, off by default.
- Rows on accounts that weren't shared anywhere were marked 'skipped' by the AI and never looked at again: queue them
  once more (the AI now also covers your unshared accounts with the AI you set up yourself).

Revision ID: 0046
"""
from alembic import op

revision = "0046"
down_revision = "0045"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    ALTER TABLE accounts
        ADD COLUMN icon text CHECK (icon IS NULL OR length(icon) BETWEEN 1 AND 16),
        ADD COLUMN logo bytea CHECK (logo IS NULL OR octet_length(logo) <= 262144),
        ADD COLUMN logo_type text CHECK (logo_type IS NULL OR logo_type IN ('image/png', 'image/jpeg', 'image/webp', 'image/gif')),
        ADD COLUMN logo_at timestamptz;
    ALTER TABLE payees
        ADD COLUMN logo bytea CHECK (logo IS NULL OR octet_length(logo) <= 262144),
        ADD COLUMN logo_type text CHECK (logo_type IS NULL OR logo_type IN ('image/png', 'image/jpeg', 'image/webp', 'image/gif'));
    ALTER TABLE household_settings ADD COLUMN merchant_logos boolean NOT NULL DEFAULT false;

    CREATE TABLE merchant_logos (
        brand        text PRIMARY KEY CHECK (brand ~ '^[a-z0-9-]{1,40}$'),
        image        bytea CHECK (image IS NULL OR octet_length(image) <= 262144),
        content_type text,
        fetched_at   timestamptz NOT NULL DEFAULT now()
    );
    -- not personal data (a fixed list of public shop logos); readable/writable by the app role
    GRANT SELECT, INSERT, UPDATE, DELETE ON merchant_logos TO ft_app;

    UPDATE transactions SET ai_status = 'pending'
     WHERE ai_status = 'skipped'
       AND category_source IS DISTINCT FROM 'user' AND category_source IS DISTINCT FROM 'user_rule';
    """)


def downgrade() -> None:
    op.execute("""
    DROP TABLE IF EXISTS merchant_logos;
    ALTER TABLE household_settings DROP COLUMN IF EXISTS merchant_logos;
    ALTER TABLE payees DROP COLUMN IF EXISTS logo, DROP COLUMN IF EXISTS logo_type;
    ALTER TABLE accounts DROP COLUMN IF EXISTS icon, DROP COLUMN IF EXISTS logo, DROP COLUMN IF EXISTS logo_type,
        DROP COLUMN IF EXISTS logo_at;
    """)
