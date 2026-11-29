"""System checks for Guru Nanak Hospital PCMS platform integrity and security invariants."""

import os

from django.conf import settings
from django.core.checks import Error, Tags, register


@register(Tags.security)
def check_legacy_sync_isolation(app_configs, **kwargs):
    """
    Ensure that when running under production settings (DEBUG=False),
    legacy sync scripts and development migration access mechanisms are strictly disabled.
    """
    errors = []
    settings_module = os.environ.get("DJANGO_SETTINGS_MODULE", "")
    is_prod_settings = "production" in settings_module.lower() or not getattr(settings, "DEBUG", True)

    if is_prod_settings:
        # Verify that ACCESS_SYNC_ALLOW_DEVELOPMENT is not accidentally left True in production
        if os.environ.get("ACCESS_SYNC_ALLOW_DEVELOPMENT", "").lower() in ("true", "1", "yes"):
            errors.append(
                Error(
                    "ACCESS_SYNC_ALLOW_DEVELOPMENT must NOT be enabled in production environments.",
                    hint="Unset or set ACCESS_SYNC_ALLOW_DEVELOPMENT=False in your production environment variables.",
                    id="pcms.security.E001",
                )
            )

    return errors
