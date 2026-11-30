"""v0.4.0. Credit cards and more account types (PO 2026-11-29, modelled on Firefly III and Actual Budget): loans,
mortgages and investments, plus a card's credit limit, statement day, payment due day, whether it's paid in full,
and an optional interest rate. Cards, loans and mortgages are money owed.

E28-04: the server admin can see every user and household and delete one. Those reads and deletes go through
SECURITY DEFINER functions that check the caller is the server admin; everything else stays behind RLS.
Deleting a user (by the admin, or themselves) now also clears the per-user tables added since 0030.

Revision ID: 0050
"""
from alembic import op

revision = "0050"
down_revision = "0049"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for t in ("loan", "mortgage", "investment"):
        op.execute(f"ALTER TYPE account_type ADD VALUE IF NOT EXISTS '{t}'")
    op.execute(r"""
    ALTER TABLE accounts
      ADD COLUMN credit_limit  numeric(14,2) CHECK (credit_limit IS NULL OR credit_limit >= 0),
      ADD COLUMN statement_day smallint CHECK (statement_day BETWEEN 1 AND 31),
      ADD COLUMN due_day       smallint CHECK (due_day BETWEEN 1 AND 31),
      ADD COLUMN pays_in_full  boolean,
      ADD COLUMN interest_rate numeric(6,3) CHECK (interest_rate IS NULL OR (interest_rate >= 0 AND interest_rate < 1000));

    -- everything a user leaves behind; called by delete_my_account() and admin_delete_user(). Not granted to the app.
    CREATE OR REPLACE FUNCTION app_erase_user(uid uuid) RETURNS TABLE (household_id uuid, new_owner uuid)
    LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = public, pg_temp AS
    $$
    DECLARE h uuid; heir uuid;
    BEGIN
      FOR h IN SELECT m.household_id FROM memberships m WHERE m.user_id = uid AND m.role = 'owner' LOOP
        heir := NULL;
        SELECT m.user_id INTO heir FROM memberships m WHERE m.household_id = h AND m.user_id <> uid
         ORDER BY (m.role = 'admin') DESC, m.joined_at LIMIT 1;
        IF heir IS NULL THEN
          DELETE FROM households WHERE id = h;
        ELSE
          UPDATE memberships SET role = 'member' WHERE memberships.household_id = h AND user_id = uid;
          UPDATE memberships SET role = 'owner' WHERE memberships.household_id = h AND user_id = heir;
          household_id := h; new_owner := heir; RETURN NEXT;
        END IF;
      END LOOP;
      DELETE FROM memberships WHERE user_id = uid;
      DELETE FROM former_members WHERE user_id = uid;
      DELETE FROM accounts WHERE owner_user_id = uid;            -- transactions, imports, shares cascade
      DELETE FROM documents WHERE owner_user_id = uid;
      DELETE FROM goal_contributions WHERE user_id = uid;
      DELETE FROM goal_rules WHERE user_id = uid;
      DELETE FROM budgets WHERE owner_user_id = uid;
      DELETE FROM shopping_lists WHERE owner_user_id = uid;
      DELETE FROM favourites WHERE user_id = uid;
      DELETE FROM merchant_rules WHERE user_id = uid;
      DELETE FROM notification_channels WHERE user_id = uid;
      DELETE FROM notification_prefs WHERE user_id = uid;
      DELETE FROM notification_log WHERE user_id = uid;
      DELETE FROM import_previews WHERE user_id = uid;
      DELETE FROM import_runs WHERE user_id = uid;
      DELETE FROM import_profiles WHERE user_id = uid;
      DELETE FROM copilot_actions WHERE user_id = uid;
      DELETE FROM transfer_dismissals WHERE user_id = uid;
      DELETE FROM payees WHERE user_id = uid;
      DELETE FROM user_totp WHERE user_id = uid;
      DELETE FROM ai_log WHERE user_id = uid;
      DELETE FROM saved_filters WHERE user_id = uid;
      DELETE FROM tx_rules WHERE user_id = uid;
      DELETE FROM sessions WHERE user_id = uid;
      UPDATE invitations SET revoked_at = now() WHERE created_by = uid AND accepted_at IS NULL AND revoked_at IS NULL;
      UPDATE users SET email = 'deleted-' || id || '@invalid', display_name = 'Former member', password_hash = '!',
                       is_server_admin = false, deleted_at = now()
       WHERE id = uid;
    END $$;
    REVOKE ALL ON FUNCTION app_erase_user(uuid) FROM PUBLIC;

    CREATE OR REPLACE FUNCTION delete_my_account() RETURNS TABLE (household_id uuid, new_owner uuid)
    LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = public, pg_temp AS
    $$
    DECLARE uid uuid := app_uid();
    BEGIN
      IF uid IS NULL THEN RAISE EXCEPTION 'not signed in' USING ERRCODE = '42501'; END IF;
      IF (SELECT is_server_admin FROM users WHERE id = uid)
         AND NOT EXISTS (SELECT 1 FROM users WHERE is_server_admin AND id <> uid AND deleted_at IS NULL)
         AND EXISTS (SELECT 1 FROM users WHERE id <> uid AND deleted_at IS NULL) THEN
        RAISE EXCEPTION 'last server admin' USING ERRCODE = '42501';
      END IF;
      RETURN QUERY SELECT * FROM app_erase_user(uid);
    END $$;

    CREATE FUNCTION app_require_server_admin() RETURNS uuid
    LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS
    $$
    DECLARE uid uuid := app_uid();
    BEGIN
      IF uid IS NULL OR NOT coalesce((SELECT is_server_admin FROM users WHERE id = uid AND deleted_at IS NULL), false) THEN
        RAISE EXCEPTION 'server admin only' USING ERRCODE = '42501';
      END IF;
      RETURN uid;
    END $$;
    REVOKE ALL ON FUNCTION app_require_server_admin() FROM PUBLIC;

    -- E28-04: counts only, never anyone's transactions or amounts
    CREATE FUNCTION admin_users() RETURNS TABLE (id uuid, email text, display_name text, is_server_admin boolean,
        created_at timestamptz, last_seen_at timestamptz, two_step boolean, households bigint, accounts bigint, transactions bigint)
    LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS
    $$
    BEGIN
      PERFORM app_require_server_admin();
      RETURN QUERY
        SELECT u.id, u.email::text, u.display_name::text, u.is_server_admin, u.created_at,
               (SELECT max(s.last_seen_at) FROM sessions s WHERE s.user_id = u.id),
               EXISTS (SELECT 1 FROM user_totp t WHERE t.user_id = u.id AND t.enabled_at IS NOT NULL),
               (SELECT count(*) FROM memberships m WHERE m.user_id = u.id),
               (SELECT count(*) FROM accounts a WHERE a.owner_user_id = u.id),
               (SELECT count(*) FROM transactions t JOIN accounts a ON a.id = t.account_id WHERE a.owner_user_id = u.id)
          FROM users u WHERE u.deleted_at IS NULL ORDER BY u.created_at;
    END $$;

    CREATE FUNCTION admin_households() RETURNS TABLE (id uuid, name text, created_at timestamptz, owner_name text,
        owner_id uuid, members bigint, accounts bigint, member_names text[])
    LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS
    $$
    BEGIN
      PERFORM app_require_server_admin();
      RETURN QUERY
        SELECT h.id, h.name::text, h.created_at,
               (SELECT u.display_name::text FROM memberships m JOIN users u ON u.id = m.user_id
                 WHERE m.household_id = h.id AND m.role = 'owner' LIMIT 1),
               (SELECT m.user_id FROM memberships m WHERE m.household_id = h.id AND m.role = 'owner' LIMIT 1),
               (SELECT count(*) FROM memberships m WHERE m.household_id = h.id),
               (SELECT count(*) FROM household_accounts ha WHERE ha.household_id = h.id),
               ARRAY(SELECT u.display_name::text FROM memberships m JOIN users u ON u.id = m.user_id
                      WHERE m.household_id = h.id ORDER BY m.joined_at)
          FROM households h ORDER BY h.created_at;
    END $$;

    CREATE FUNCTION admin_delete_user(target uuid) RETURNS TABLE (household_id uuid, new_owner uuid)
    LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = public, pg_temp AS
    $$
    DECLARE me uuid := app_require_server_admin();
    BEGIN
      IF target = me THEN RAISE EXCEPTION 'use delete_my_account for yourself' USING ERRCODE = '22023'; END IF;
      IF NOT EXISTS (SELECT 1 FROM users WHERE id = target AND deleted_at IS NULL) THEN
        RAISE EXCEPTION 'no such user' USING ERRCODE = 'P0002';
      END IF;
      RETURN QUERY SELECT * FROM app_erase_user(target);
    END $$;

    CREATE FUNCTION admin_delete_household(target uuid) RETURNS void
    LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = public, pg_temp AS
    $$
    BEGIN
      PERFORM app_require_server_admin();
      DELETE FROM households WHERE id = target;    -- members' own accounts and transactions stay with them
      IF NOT FOUND THEN RAISE EXCEPTION 'no such household' USING ERRCODE = 'P0002'; END IF;
    END $$;

    REVOKE ALL ON FUNCTION admin_users(), admin_households(), admin_delete_user(uuid), admin_delete_household(uuid) FROM PUBLIC;
    GRANT EXECUTE ON FUNCTION admin_users(), admin_households(), admin_delete_user(uuid), admin_delete_household(uuid) TO ft_app;
    """)


def downgrade() -> None:
    op.execute("""
    DROP FUNCTION IF EXISTS admin_users(); DROP FUNCTION IF EXISTS admin_households();
    DROP FUNCTION IF EXISTS admin_delete_user(uuid); DROP FUNCTION IF EXISTS admin_delete_household(uuid);
    DROP FUNCTION IF EXISTS app_require_server_admin();
    ALTER TABLE accounts DROP COLUMN IF EXISTS credit_limit, DROP COLUMN IF EXISTS statement_day,
      DROP COLUMN IF EXISTS due_day, DROP COLUMN IF EXISTS pays_in_full, DROP COLUMN IF EXISTS interest_rate;
    """)
    # delete_my_account() keeps calling app_erase_user(); 0030's downgrade drops the original
