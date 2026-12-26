"""Tenant-scoped baseline."""

from alembic import op

from backend.schema_v1 import metadata

revision = "0001"
down_revision = None


def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    metadata.create_all(op.get_bind(), checkfirst=False)
    for table in metadata.sorted_tables:
        key = "id" if table.name == "companies" else "company_id"
        predicate = f"{key} = NULLIF(current_setting('app.company_id', true), '')::uuid"
        op.execute(f"ALTER TABLE {table.name} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table.name} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY company_scope ON {table.name} "
                   f"USING ({predicate}) WITH CHECK ({predicate})")

    op.execute("""
        CREATE FUNCTION protect_version() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF OLD.status = 'draft' THEN
            IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
            RETURN NEW;
          END IF;
          IF TG_OP = 'UPDATE' AND OLD.status = 'published' AND NEW.status = 'retired'
             AND (OLD.effective_until IS NULL OR OLD.effective_until = NEW.effective_until)
             AND (to_jsonb(NEW) - 'status' - 'effective_until') =
                 (to_jsonb(OLD) - 'status' - 'effective_until') THEN
            RETURN NEW;
          END IF;
          RAISE EXCEPTION 'Published versions are immutable' USING ERRCODE = '23514';
        END $$;
    """)
    op.execute("""
        CREATE TRIGGER protect_version BEFORE UPDATE OR DELETE ON policy_versions
        FOR EACH ROW EXECUTE FUNCTION protect_version()
    """)
    op.execute("""
        CREATE FUNCTION capture_snapshot() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          SELECT to_jsonb(v) INTO STRICT NEW.policy_snapshot FROM policy_versions v
            WHERE v.company_id = NEW.company_id AND v.id = NEW.policy_version_id;
          RETURN NEW;
        END $$;
    """)
    op.execute("""
        CREATE TRIGGER capture_snapshot BEFORE INSERT ON replay_runs
        FOR EACH ROW EXECUTE FUNCTION capture_snapshot()
    """)
    op.execute("""
        CREATE FUNCTION verify_live_version() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF NOT EXISTS (
            SELECT 1 FROM events e JOIN policy_versions v
              ON v.company_id = e.company_id AND v.event_type = e.event_type
            WHERE e.company_id = NEW.company_id AND e.event_id = NEW.event_id
              AND v.id = NEW.policy_version_id AND v.status <> 'draft'
              AND e.occurred_at >= v.effective_from
              AND (v.effective_until IS NULL OR e.occurred_at < v.effective_until)
          ) THEN
            RAISE EXCEPTION 'No effective version for event' USING ERRCODE = '23514';
          END IF;
          RETURN NEW;
        END $$;
    """)
    op.execute("""
        CREATE TRIGGER verify_live_version BEFORE INSERT ON alerts
        FOR EACH ROW EXECUTE FUNCTION verify_live_version()
    """)


def downgrade():
    metadata.drop_all(op.get_bind(), checkfirst=False)
    op.execute("DROP FUNCTION capture_snapshot()")
    op.execute("DROP FUNCTION protect_version()")
    op.execute("DROP FUNCTION verify_live_version()")
    # btree_gist may already be shared by other schemas.
