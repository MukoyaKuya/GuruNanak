import re
from pathlib import Path

import pytest
from django.test import override_settings


@pytest.mark.django_db
def test_private_media_is_not_served_by_urlpatterns(client, settings):
    settings.DEBUG = False
    response = client.get("/media/clinical_documents/example.pdf")
    assert response.status_code == 404


@override_settings(
    CONTENT_SECURITY_POLICY="default-src 'self'; object-src 'none'",
    SECURE_CONTENT_TYPE_NOSNIFF=True,
    X_FRAME_OPTIONS="DENY",
)
def test_security_headers_are_present(client):
    response = client.get("/health/live/")
    assert response.status_code == 200
    assert response["X-Content-Type-Options"] == "nosniff"
    assert response["X-Frame-Options"] == "DENY"
    assert response["Content-Security-Policy"] == "default-src 'self'; object-src 'none'"


def test_private_storage_has_no_public_base_url(settings):
    from apps.documents.storage import private_document_storage
    from apps.patients.storage import private_patient_photo_storage

    with pytest.raises(ValueError):
        private_document_storage.url("example.pdf")
    with pytest.raises(ValueError):
        private_patient_photo_storage.url("example.jpg")
    assert Path(settings.PRIVATE_MEDIA_ROOT).name == "private_media"


def test_csp_nonce_is_injected_and_script_unsafe_inline_is_absent(client):
    """Default application CSP header must use per-request script nonce without unsafe-inline or unsafe-eval."""
    response = client.get("/health/live/")
    assert response.status_code == 200
    csp = response["Content-Security-Policy"]
    assert "nonce-" in csp
    # script-src should NOT contain 'unsafe-inline' or 'unsafe-eval'
    script_part = [part for part in csp.split(";") if "script-src" in part][0]
    assert "'unsafe-inline'" not in script_part
    assert "'unsafe-eval'" not in script_part


def test_csp_script_src_excludes_third_party_script_cdns(client):
    """script-src must not allow Tailwind CDN or unpkg after error pages were localized."""
    response = client.get("/health/live/")
    assert response.status_code == 200
    script_part = [part for part in response["Content-Security-Policy"].split(";") if "script-src" in part][0]
    assert "cdn.tailwindcss.com" not in script_part
    assert "unpkg.com" not in script_part


def test_csp_reporting_endpoint_receives_reports(client):
    """CSP reporting endpoint must accept JSON violation reports and return HTTP 204 No Content."""
    payload = {
        "csp-report": {
            "document-uri": "https://nairobihospice.or.ke/patients/",
            "referrer": "",
            "violated-directive": "script-src",
            "effective-directive": "script-src",
            "original-policy": "default-src 'self'",
            "disposition": "enforce",
            "blocked-uri": "https://malicious.example.com/evil.js",
            "status-code": 200,
        }
    }
    response = client.post(
        "/api/v1/csp-report/",
        data=payload,
        content_type="application/json",
    )
    assert response.status_code == 204


def test_csp_reporting_endpoint_rejects_oversized_payload(client):
    """CSP reporting endpoint must reject payloads exceeding 16 KB with 413 Payload Too Large."""
    huge_data = "x" * (20 * 1024)
    response = client.post(
        "/api/v1/csp-report/",
        data=huge_data,
        content_type="application/json",
    )
    assert response.status_code == 413


def test_csp_reporting_endpoint_rate_limits(client):
    """CSP reporting endpoint must rate limit excessive requests per IP with 429."""
    from django.core.cache import cache

    cache.clear()
    payload = {"csp-report": {"blocked-uri": "https://example.com/test"}}
    for _ in range(30):
        resp = client.post(
            "/api/v1/csp-report/",
            data=payload,
            content_type="application/json",
            REMOTE_ADDR="198.51.100.55",
        )
        assert resp.status_code == 204

    # 31st request should be rate-limited
    rate_limited_resp = client.post(
        "/api/v1/csp-report/",
        data=payload,
        content_type="application/json",
        REMOTE_ADDR="198.51.100.55",
    )
    assert rate_limited_resp.status_code == 429


def test_error_and_admin_templates_do_not_load_third_party_script_cdns():
    from django.conf import settings

    templates = [
        settings.BASE_DIR / "templates" / "403.html",
        settings.BASE_DIR / "templates" / "404.html",
        settings.BASE_DIR / "templates" / "500.html",
        settings.BASE_DIR / "templates" / "admin" / "login.html",
    ]
    for path in templates:
        text = path.read_text(encoding="utf-8")
        assert "cdn.tailwindcss.com" not in text, path
        assert "unpkg.com" not in text, path
        assert "{% static 'css/custom.css' %}" in text or '{% static "css/custom.css" %}' in text


def test_base_template_has_skip_to_content_link():
    from django.conf import settings

    text = (settings.BASE_DIR / "templates" / "base.html").read_text(encoding="utf-8")
    assert 'href="#main"' in text
    assert "Skip to content" in text
    assert 'id="main"' in text
    assert "tailwind-play" not in text
    assert "{% static 'css/tailwind.min.css' %}" in text or '{% static "css/tailwind.min.css" %}' in text


def test_templates_have_zero_alpine_directives_inline_handlers_or_nonceless_scripts():
    """All HTML templates must be strictly CSP-safe (no Alpine/eval, no inline on* handlers, nonced inline scripts)."""
    from django.conf import settings

    alpine_re = re.compile(
        r"(?:alpine-3\.14|alpinejs|\bx-(?:data|show|on|model|bind|if|for|text|html|init|transition|cloak|ref)\b"
        r"|\s@(?:click|change|submit|input|focus|blur|keydown|keyup|mousedown|mouseenter|mouseleave)\b"
        r"|\s:(?:class|disabled|action|value|selected|checked|href|src|style|key)=)",
        re.IGNORECASE,
    )
    inline_handler_re = re.compile(
        r"\bon(?:click|change|submit|input|keyup|keydown|focus|blur|load)\s*=",
        re.IGNORECASE,
    )
    script_open_re = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>", re.IGNORECASE)

    violations: list[str] = []
    templates_dir = settings.BASE_DIR / "templates"
    for path in sorted(templates_dir.rglob("*.html")):
        rel = path.relative_to(settings.BASE_DIR).as_posix()
        text = path.read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), start=1):
            if m := alpine_re.search(line):
                violations.append(f"{rel}:{lineno}: Alpine directive/ref '{m.group(0).strip()}'")
            if m := inline_handler_re.search(line):
                violations.append(f"{rel}:{lineno}: inline handler '{m.group(0).strip()}'")
            for sm in script_open_re.finditer(line):
                if "nonce=" not in sm.group(0).lower():
                    violations.append(f"{rel}:{lineno}: inline <script> missing nonce")

    assert not violations, "CSP template violations found:\n" + "\n".join(violations)


def test_unused_alpine_and_tailwind_play_removed_and_pcms_ui_loaded():
    from django.conf import settings

    base_dir = settings.BASE_DIR
    assert not (base_dir / "static" / "vendor" / "alpine-3.14.8.min.js").exists()
    assert not (base_dir / "static" / "vendor" / "tailwind-play-3.4.16.js").exists()
    assert (base_dir / "static" / "js" / "pcms-ui.js").exists()

    base_html = (base_dir / "templates" / "base.html").read_text(encoding="utf-8")
    assert "{% static 'js/pcms-ui.js' %}" in base_html
    assert 'nonce="{{ csp_nonce }}" src="{% static \'js/pcms-ui.js\' %}"' in base_html
