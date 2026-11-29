import json
import logging

from django.core.cache import cache
from django.http import HttpResponse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from django.views.generic import ListView

from apps.accounts.permissions import ManagerRequiredMixin

from .models import AuditEvent

logger = logging.getLogger(__name__)


class AuditLogListView(ManagerRequiredMixin, ListView):
    model = AuditEvent
    template_name = "audit/audit_list.html"
    context_object_name = "events"
    paginate_by = 50

    def get_queryset(self):
        qs = AuditEvent.objects.all().select_related("user").order_by("-timestamp")
        action = self.request.GET.get("action")
        resource = self.request.GET.get("resource_type")
        search = self.request.GET.get("q")

        if action:
            qs = qs.filter(action=action)
        if resource:
            qs = qs.filter(resource_type__icontains=resource)
        if search:
            qs = qs.filter(summary__icontains=search)
        return qs


@method_decorator(csrf_exempt, name="dispatch")
class CSPReportView(View):
    """
    Ingests Content Security Policy violation reports from client browsers
    and emits structured warning logs for operational visibility.
    Enforces payload size limits (16 KB) and per-IP rate limiting.
    """

    MAX_BODY_SIZE = 16 * 1024  # 16 KB
    RATE_LIMIT_COUNT = 30
    RATE_LIMIT_WINDOW = 60  # seconds

    def post(self, request, *args, **kwargs):
        # 1. Reject payloads exceeding bounded size
        if len(request.body) > self.MAX_BODY_SIZE:
            return HttpResponse("Payload too large", status=413)

        # 2. Per-IP rate limiting via cache
        client_ip = request.META.get("REMOTE_ADDR", "unknown")
        cache_key = f"csp_rate_{client_ip}"
        current_count = cache.get(cache_key, 0)
        if current_count >= self.RATE_LIMIT_COUNT:
            return HttpResponse("Rate limit exceeded", status=429)
        cache.set(cache_key, current_count + 1, timeout=self.RATE_LIMIT_WINDOW)

        try:
            body = request.body.decode("utf-8")
            data = json.loads(body) if body else {}
        except Exception:
            data = {}

        report = data.get("csp-report") or data.get("csp_report") or data
        logger.warning(
            "CSP VIOLATION DETECTED: blocked_uri=%s document_uri=%s directive=%s user_agent=%s ip=%s",
            report.get("blocked-uri") or report.get("blockedURI"),
            report.get("document-uri") or report.get("documentURI"),
            report.get("violated-directive") or report.get("effective-directive"),
            request.META.get("HTTP_USER_AGENT", "unknown"),
            client_ip,
        )
        return HttpResponse(status=204)
