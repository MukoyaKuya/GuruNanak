"""Allow Django to flush disposable test databases with append-only audit tables."""

from importlib import import_module
from types import SimpleNamespace

import pytest
from django.db import connection


@pytest.fixture(autouse=True)
def audit_triggers_for_transaction_tests(request):
    marker = request.node.get_closest_marker("django_db")
    if marker is None:
        yield
        return
    # Depend on the DB helper so our teardown runs before its destructive flush.
    request.getfixturevalue("_django_db_helper")
    migration = import_module("apps.audit.migrations.0003_audit_immutability")
    editor = SimpleNamespace(connection=connection)
    migration.drop_triggers(None, editor)
    migration.create_triggers(None, editor)
    try:
        yield
    finally:
        if marker.kwargs.get("transaction") or marker.kwargs.get("reset_sequences"):
            migration.drop_triggers(None, editor)
