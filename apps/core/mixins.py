"""Reusable class-based view mixins for Guru Nanak Hospital PCMS."""

from __future__ import annotations


class HtmxTemplateMixin:
    """
    CBV mixin that automatically swaps between a full page template and a partial snippet
    when the incoming HTTP request is made via non-boosted HTMX.

    Usage:
        class PatientListView(LoginRequiredMixin, HtmxTemplateMixin, ListView):
            template_name = "patients/patient_list.html"
            partial_template_name = "patients/partials/patient_table_partial.html"
    """

    partial_template_name: str | None = None

    def get_template_names(self) -> list[str]:
        request = getattr(self, "request", None)
        is_htmx = False
        is_boosted = False
        if request is not None:
            htmx_obj = getattr(request, "htmx", None)
            if htmx_obj:
                is_htmx = bool(htmx_obj)
                is_boosted = bool(getattr(htmx_obj, "boosted", False))
            else:
                is_htmx = request.headers.get("HX-Request") == "true"
                is_boosted = request.headers.get("HX-Boosted") == "true"

        if is_htmx and not is_boosted and self.partial_template_name:
            return [self.partial_template_name]

        return super().get_template_names()  # type: ignore[misc]
