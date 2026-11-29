"""Protect audit history even when callers bypass model methods."""

from django.db import migrations


def create_triggers(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    with schema_editor.connection.cursor() as cursor:
        if vendor == "postgresql":
            cursor.execute("""
                CREATE FUNCTION pcms_reject_audit_mutation() RETURNS trigger AS $$
                BEGIN
                    RAISE EXCEPTION 'Audit events are immutable';
                END;
                $$ LANGUAGE plpgsql;
            """)
            cursor.execute("""
                CREATE TRIGGER pcms_audit_immutable
                BEFORE UPDATE OR DELETE ON audit_auditevent
                FOR EACH ROW EXECUTE FUNCTION pcms_reject_audit_mutation();
            """)
            cursor.execute("""
                CREATE TRIGGER pcms_audit_no_truncate
                BEFORE TRUNCATE ON audit_auditevent
                FOR EACH STATEMENT EXECUTE FUNCTION pcms_reject_audit_mutation();
            """)
        elif vendor in ("sqlite", "mysql"):
            for operation in ("UPDATE", "DELETE"):
                name = f"pcms_audit_no_{operation.lower()}"
                if vendor == "sqlite":
                    cursor.execute(f"""
                        CREATE TRIGGER {name} BEFORE {operation} ON audit_auditevent
                        FOR EACH ROW BEGIN
                            SELECT RAISE(ABORT, 'Audit events are immutable');
                        END;
                    """)
                else:
                    cursor.execute(f"""
                        CREATE TRIGGER {name} BEFORE {operation} ON audit_auditevent
                        FOR EACH ROW SIGNAL SQLSTATE '45000'
                        SET MESSAGE_TEXT = 'Audit events are immutable';
                    """)
        else:
            raise RuntimeError(f"Audit immutability is not implemented for {vendor}")


def drop_triggers(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    with schema_editor.connection.cursor() as cursor:
        if vendor == "postgresql":
            cursor.execute("DROP TRIGGER IF EXISTS pcms_audit_immutable ON audit_auditevent")
            cursor.execute("DROP TRIGGER IF EXISTS pcms_audit_no_truncate ON audit_auditevent")
            cursor.execute("DROP FUNCTION IF EXISTS pcms_reject_audit_mutation()")
        else:
            cursor.execute("DROP TRIGGER IF EXISTS pcms_audit_no_update")
            cursor.execute("DROP TRIGGER IF EXISTS pcms_audit_no_delete")


class Migration(migrations.Migration):
    dependencies = [("audit", "0002_alter_auditevent_action")]
    operations = [migrations.RunPython(create_triggers, reverse_code=drop_triggers)]
