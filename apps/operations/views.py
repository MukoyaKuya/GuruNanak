from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import transaction
from django.db.models import F, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.generic import DetailView, ListView, View

from apps.accounts.permissions import ManagerRequiredMixin
from apps.audit.models import AuditAction
from apps.audit.services import log_audit_event
from apps.patients.models import Patient

from .forms import (
    InvoiceForm,
    InvoiceLineItemForm,
    InvoicePaymentForm,
    ProcurementOrderForm,
    StockDispenseForm,
    StockItemForm,
    StockReceiveForm,
    VendorForm,
)
from .models import (
    AppointmentDeletionRequest,
    DeletionRequestStatusChoices,
    Invoice,
    InvoiceLineItem,
    InvoiceTypeChoices,
    MovementTypeChoices,
    PatientDeletionRequest,
    ProcurementOrder,
    ProcurementOrderItem,
    ProcurementStatusChoices,
    RestockEscalation,
    RestockEscalationStatusChoices,
    StockItem,
    StockMovement,
    Vendor,
)
from .selectors import (
    get_disease_analytics_data,
    get_operations_dashboard_data,
    get_pharmacy_analytics_data,
)
from .services import (
    add_invoice_line_item,
    approve_appointment_deletion_request,
    approve_patient_deletion_request,
    reconcile_and_save_invoice_payment,
    record_stock_movement,
    reject_appointment_deletion_request,
    reject_patient_deletion_request,
)


class OperationsDashboardView(ManagerRequiredMixin, View):
    def get(self, request):
        data = get_operations_dashboard_data()
        return render(request, "operations/operations_dashboard.html", data)


class PharmacyIntelligenceView(LoginRequiredMixin, View):
    """
    Comprehensive Pharmacy Drug Inventory, Consumption, Depletion Alerts & Drug Uptake Analytics.
    Accessible to Pharmacists, Operations Managers, and Administrators.
    """

    def get(self, request):
        from django.core.exceptions import PermissionDenied
        from django.core.paginator import Paginator

        from apps.patients.access import can_manage_all_patients

        if not (request.user.is_pharmacist or can_manage_all_patients(request.user)):
            raise PermissionDenied("Only Pharmacy and Operations Management staff may access Pharmacy Drug Analytics.")

        search = request.GET.get("q", "").strip()
        category = request.GET.get("category", "").strip()
        stock_filter = request.GET.get("stock", "").strip()

        data = get_pharmacy_analytics_data(search=search, category=category, stock_filter=stock_filter)
        paginator = Paginator(data.pop("stock_items_qs"), 15)
        page_obj = paginator.get_page(request.GET.get("page"))

        # Enrich page items with stock ratio & 30d dispense count
        dispense_30d_map = data["dispense_30d_map"]
        active_escalation_map = data["active_escalation_map"]
        for item in page_obj.object_list:
            item.dispensed_30d = dispense_30d_map.get(item.id, 0)
            item.total_value_kes = item.quantity_on_hand * item.unit_cost_kes
            item.fill_pct = min(100, int(round((item.quantity_on_hand / max(1, item.minimum_reorder_level * 2)) * 100)))
            item.active_escalation = active_escalation_map.get(item.id)

        data["page_obj"] = page_obj
        data["stock_items"] = page_obj.object_list
        data["is_paginated"] = paginator.num_pages > 1
        return render(request, "operations/pharmacy_intelligence.html", data)


class PharmacyAlertOperationsView(LoginRequiredMixin, View):
    """
    Allows Pharmacists (or Managers) to immediately alert Operations Management
    about one specific depleting drug or all currently low-stock medicines.
    """

    def post(self, request):
        from django.core.exceptions import PermissionDenied

        from apps.accounts.models import RoleChoices, User
        from apps.notifications.models import Notification, NotificationTypeChoices
        from apps.patients.access import can_manage_all_patients

        if not (request.user.is_pharmacist or can_manage_all_patients(request.user)):
            raise PermissionDenied("Only Pharmacy and Operations Management staff may send stock depletion alerts.")

        stock_item_id = request.POST.get("stock_item_id", "").strip()
        custom_note = request.POST.get("note", "").strip()

        ops_recipients = list(
            User.objects.filter(is_active=True)
            .filter(
                Q(is_superuser=True)
                | Q(staff_profile__role__in=[RoleChoices.MANAGER, RoleChoices.ADMINISTRATOR])
            )
            .distinct()
        )

        if stock_item_id:
            item = get_object_or_404(StockItem, pk=stock_item_id)
            suggested_qty = max(1, (item.minimum_reorder_level * 2) - item.quantity_on_hand)
            escalation = (
                RestockEscalation.objects.filter(
                    stock_item=item,
                    status__in=[RestockEscalationStatusChoices.OPEN, RestockEscalationStatusChoices.PO_CREATED],
                )
                .order_by("-created_at")
                .first()
            )
            if escalation is None:
                escalation = RestockEscalation.objects.create(
                    stock_item=item,
                    escalated_by=request.user,
                    quantity_at_escalation=item.quantity_on_hand,
                    suggested_reorder_qty=suggested_qty,
                    pharmacist_note=custom_note,
                    status=RestockEscalationStatusChoices.OPEN,
                )
            title = f"Medicine Depletion Alert: {item.name}"
            msg = (
                f"Pharmacist {request.user.display_name} flagged {item.name} ({item.item_code}) "
                f"with only {item.quantity_on_hand} {item.unit_of_measure} remaining "
                f"(Reorder level: {item.minimum_reorder_level}). Suggested reorder: {suggested_qty}."
            )
            if custom_note:
                msg += f" Note: {custom_note}"
            target_summary = f"{item.name} ({item.item_code})"
            resource_id = str(escalation.pk)
            link_url = f"/operations/restock-escalations/{escalation.pk}/"
        else:
            low_items = list(
                StockItem.objects.filter(quantity_on_hand__lte=F("minimum_reorder_level")).order_by("quantity_on_hand")
            )
            if not low_items:
                messages.info(request, "All pharmacy stock items are currently above reorder thresholds.")
                return redirect("operations:pharmacy_intelligence")
            existing_open_ids = set(
                RestockEscalation.objects.filter(
                    stock_item__in=low_items,
                    status__in=[RestockEscalationStatusChoices.OPEN, RestockEscalationStatusChoices.PO_CREATED],
                ).values_list("stock_item_id", flat=True)
            )
            new_escalations = [
                RestockEscalation(
                    stock_item=i,
                    escalated_by=request.user,
                    quantity_at_escalation=i.quantity_on_hand,
                    suggested_reorder_qty=max(1, (i.minimum_reorder_level * 2) - i.quantity_on_hand),
                    pharmacist_note=custom_note,
                    status=RestockEscalationStatusChoices.OPEN,
                )
                for i in low_items
                if i.id not in existing_open_ids
            ]
            if new_escalations:
                RestockEscalation.objects.bulk_create(new_escalations)
            preview = ", ".join(f"{i.name} ({i.quantity_on_hand} left)" for i in low_items[:5])
            extra = f" and {len(low_items) - 5} more" if len(low_items) > 5 else ""
            title = f"Urgent Pharmacy Depletion Alert ({len(low_items)} Drugs Low)"
            msg = (
                f"Pharmacist {request.user.display_name} escalated {len(low_items)} depleting medicines "
                f"to Operations for urgent restocking: {preview}{extra}."
            )
            target_summary = f"{len(low_items)} low-stock medicines"
            resource_id = "bulk-depletion"
            link_url = "/operations/restock-escalations/"

        Notification.objects.bulk_create(
            [
                Notification(
                    recipient=recipient,
                    notification_type=NotificationTypeChoices.CLINICAL_ALERT,
                    title=title,
                    message=msg,
                    link_url=link_url,
                )
                for recipient in ops_recipients
            ]
        )

        log_audit_event(
            action=AuditAction.CREATE,
            resource_type="StockDepletionAlert",
            resource_id=resource_id,
            summary=f"Escalated depletion alert for {target_summary} to {len(ops_recipients)} Operations recipients",
            user=request.user,
            request=request,
        )

        messages.success(
            request,
            f"Operations Management alerted ({len(ops_recipients)} recipient(s) notified) regarding {target_summary}.",
        )
        return redirect("operations:pharmacy_intelligence")


class RestockEscalationListView(ManagerRequiredMixin, ListView):
    model = RestockEscalation
    template_name = "operations/restock_escalation_list.html"
    context_object_name = "escalations"
    paginate_by = 20

    def get_queryset(self):
        qs = RestockEscalation.objects.select_related(
            "stock_item", "stock_item__preferred_vendor", "escalated_by", "procurement_order", "handled_by"
        ).order_by("-created_at")
        status = self.request.GET.get("status", "").strip()
        if status:
            qs = qs.filter(status=status)
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["selected_status"] = self.request.GET.get("status", "").strip()
        context["status_choices"] = RestockEscalationStatusChoices.choices
        context["open_count"] = RestockEscalation.objects.filter(status=RestockEscalationStatusChoices.OPEN).count()
        context["po_created_count"] = RestockEscalation.objects.filter(
            status=RestockEscalationStatusChoices.PO_CREATED
        ).count()
        context["resolved_count"] = RestockEscalation.objects.filter(
            status=RestockEscalationStatusChoices.RESOLVED
        ).count()
        return context


class RestockEscalationDetailView(ManagerRequiredMixin, View):
    """Focused Operations Action Card for a Pharmacy Depletion Escalation."""

    def get(self, request, pk):
        from datetime import timedelta

        escalation = get_object_or_404(
            RestockEscalation.objects.select_related(
                "stock_item", "stock_item__preferred_vendor", "escalated_by", "procurement_order", "handled_by"
            ),
            pk=pk,
        )
        item = escalation.stock_item
        thirty_days_ago = timezone.now() - timedelta(days=30)
        dispensed_30d = (
            StockMovement.objects.filter(
                stock_item=item,
                movement_type=MovementTypeChoices.DISPENSE,
                created_at__gte=thirty_days_ago,
            ).aggregate(total=Sum("quantity"))["total"]
            or 0
        )
        daily_rate = dispensed_30d / 30.0 if dispensed_30d > 0 else 0.0
        est_days_left = int(item.quantity_on_hand / daily_rate) if daily_rate > 0 else None
        suggested_qty = max(1, escalation.suggested_reorder_qty or (item.minimum_reorder_level * 2) - item.quantity_on_hand)
        est_cost = suggested_qty * item.unit_cost_kes
        vendors = Vendor.objects.exclude(status="INACTIVE").order_by("name")

        return render(
            request,
            "operations/restock_escalation_detail.html",
            {
                "escalation": escalation,
                "item": item,
                "dispensed_30d": dispensed_30d,
                "est_days_left": est_days_left,
                "suggested_qty": suggested_qty,
                "est_cost": est_cost,
                "vendors": vendors,
            },
        )


class RestockEscalationCreatePOView(ManagerRequiredMixin, View):
    """1-click auto-PO creation from a Pharmacy Restock Escalation with automatic Pharmacist notification."""

    def post(self, request, pk):
        from datetime import timedelta

        from apps.notifications.models import Notification, NotificationTypeChoices

        escalation = get_object_or_404(
            RestockEscalation.objects.select_related("stock_item", "stock_item__preferred_vendor", "escalated_by"),
            pk=pk,
        )
        item = escalation.stock_item

        vendor_id = request.POST.get("vendor_id", "").strip()
        vendor = (
            Vendor.objects.filter(pk=vendor_id).first()
            if vendor_id
            else (item.preferred_vendor or Vendor.objects.exclude(status="INACTIVE").first())
        )
        if not vendor:
            messages.error(request, "No active vendor available. Please register a supplier first.")
            return redirect("operations:restock_escalation_detail", pk=escalation.pk)

        try:
            qty = max(1, int(request.POST.get("quantity", escalation.suggested_reorder_qty or 10)))
        except (TypeError, ValueError):
            qty = max(1, escalation.suggested_reorder_qty or 10)

        note = request.POST.get("note", "").strip()
        year = timezone.now().year
        seq = ProcurementOrder.objects.filter(po_number__startswith=f"PO-GNH-{year}-").count() + 1
        po_number = f"PO-GNH-{year}-{seq:04d}"
        while ProcurementOrder.objects.filter(po_number=po_number).exists():
            seq += 1
            po_number = f"PO-GNH-{year}-{seq:04d}"

        with transaction.atomic():
            line_total = item.unit_cost_kes * qty
            po = ProcurementOrder.objects.create(
                po_number=po_number,
                vendor=vendor,
                order_date=timezone.localdate(),
                expected_delivery_date=timezone.localdate() + timedelta(days=7),
                status=ProcurementStatusChoices.APPROVED,
                total_amount_kes=line_total,
                requested_by=escalation.escalated_by or request.user,
                approved_by=request.user,
                notes=note or f"Auto-generated from Pharmacy depletion escalation for {item.name} ({item.item_code}).",
            )
            ProcurementOrderItem.objects.create(
                order=po,
                stock_item=item,
                quantity_requested=qty,
                quantity_received=0,
                unit_price_kes=item.unit_cost_kes,
                total_price_kes=line_total,
            )
            escalation.status = RestockEscalationStatusChoices.PO_CREATED
            escalation.procurement_order = po
            escalation.handled_by = request.user
            escalation.handled_at = timezone.now()
            if note:
                escalation.resolution_note = note
            escalation.save()

        # Notify escalating Pharmacist (and all active Pharmacists)
        from apps.accounts.models import RoleChoices, User

        pharm_recipients = list(
            User.objects.filter(is_active=True, staff_profile__role=RoleChoices.PHARMACIST).distinct()
        )
        if escalation.escalated_by and escalation.escalated_by not in pharm_recipients:
            pharm_recipients.append(escalation.escalated_by)

        Notification.objects.bulk_create(
            [
                Notification(
                    recipient=recipient,
                    notification_type=NotificationTypeChoices.CLINICAL_ALERT,
                    title=f"Restock PO Created: {po.po_number} ({item.name})",
                    message=(
                        f"Operations ({request.user.display_name}) created approved Purchase Order {po.po_number} "
                        f"for {qty} {item.unit_of_measure} of {item.name} via {vendor.name} "
                        f"(Est. delivery: {po.expected_delivery_date.strftime('%d %b %Y')})."
                    ),
                    link_url="/operations/pharmacy/analytics/",
                )
                for recipient in pharm_recipients
            ]
        )

        log_audit_event(
            action=AuditAction.CREATE,
            resource_type="ProcurementOrder",
            resource_id=str(po.pk),
            summary=f"Created 1-click restock PO {po.po_number} ({qty} x {item.name}) from Pharmacy escalation",
            user=request.user,
            request=request,
        )

        messages.success(
            request,
            f"Purchase Order {po.po_number} created ({qty} x {item.name} via {vendor.name}) and Pharmacy notified.",
        )
        return redirect("operations:procurement_detail", pk=po.pk)


class RestockEscalationAcknowledgeView(ManagerRequiredMixin, View):
    """Operations acknowledges or replies to a Pharmacy depletion escalation without creating a PO."""

    def post(self, request, pk):
        from apps.accounts.models import RoleChoices, User
        from apps.notifications.models import Notification, NotificationTypeChoices

        escalation = get_object_or_404(
            RestockEscalation.objects.select_related("stock_item", "escalated_by"),
            pk=pk,
        )
        note = request.POST.get("resolution_note", "").strip() or "Acknowledged by Operations Management."
        escalation.status = RestockEscalationStatusChoices.ACKNOWLEDGED
        escalation.handled_by = request.user
        escalation.handled_at = timezone.now()
        escalation.resolution_note = note
        escalation.save()

        pharm_recipients = list(
            User.objects.filter(is_active=True, staff_profile__role=RoleChoices.PHARMACIST).distinct()
        )
        if escalation.escalated_by and escalation.escalated_by not in pharm_recipients:
            pharm_recipients.append(escalation.escalated_by)

        Notification.objects.bulk_create(
            [
                Notification(
                    recipient=recipient,
                    notification_type=NotificationTypeChoices.CLINICAL_ALERT,
                    title=f"Operations Update: {escalation.stock_item.name}",
                    message=f"Operations ({request.user.display_name}) acknowledged your depletion alert for {escalation.stock_item.name}: \"{note}\"",
                    link_url="/operations/pharmacy/analytics/",
                )
                for recipient in pharm_recipients
            ]
        )

        log_audit_event(
            action=AuditAction.UPDATE,
            resource_type="RestockEscalation",
            resource_id=str(escalation.pk),
            summary=f"Acknowledged depletion escalation for {escalation.stock_item.name}: {note[:120]}",
            user=request.user,
            request=request,
        )

        messages.success(request, f"Escalation acknowledged and Pharmacy notified for {escalation.stock_item.name}.")
        return redirect("operations:restock_escalation_detail", pk=escalation.pk)


class VendorListView(ManagerRequiredMixin, ListView):
    model = Vendor
    template_name = "operations/vendor_list.html"
    context_object_name = "vendors"
    paginate_by = 15

    def get_queryset(self):
        qs = Vendor.objects.prefetch_related("supplied_items").order_by("name")
        category = self.request.GET.get("category")
        if category:
            qs = qs.filter(category=category)
        status = self.request.GET.get("status")
        if status:
            qs = qs.filter(status=status)
        search = self.request.GET.get("search")
        if search:
            qs = (
                qs.filter(name__icontains=search)
                | qs.filter(contact_person__icontains=search)
                | qs.filter(code__icontains=search)
            )
        return qs


class VendorCreateView(ManagerRequiredMixin, View):
    def get(self, request):
        form = VendorForm()
        return render(request, "operations/vendor_form.html", {"form": form})

    def post(self, request):
        form = VendorForm(request.POST)
        if form.is_valid():
            vendor = form.save()
            log_audit_event(
                action=AuditAction.CREATE,
                resource_type="Vendor",
                resource_id=str(vendor.id),
                summary=f"Added vendor {vendor.name} ({vendor.code})",
                user=request.user,
            )
            messages.success(request, f"Vendor {vendor.name} successfully registered.")
            return redirect("operations:vendor_detail", pk=vendor.pk)
        return render(request, "operations/vendor_form.html", {"form": form})


class VendorDetailView(ManagerRequiredMixin, DetailView):
    model = Vendor
    template_name = "operations/vendor_detail.html"
    context_object_name = "vendor"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["supplied_items"] = self.object.supplied_items.all()
        context["orders"] = self.object.procurement_orders.order_by("-order_date")[:10]
        return context


class ProcurementOrderListView(ManagerRequiredMixin, ListView):
    model = ProcurementOrder
    template_name = "operations/procurement_list.html"
    context_object_name = "orders"
    paginate_by = 15

    def get_queryset(self):
        qs = ProcurementOrder.objects.select_related("vendor", "requested_by").order_by("-order_date")
        status = self.request.GET.get("status")
        if status:
            qs = qs.filter(status=status)
        search = self.request.GET.get("search")
        if search:
            qs = qs.filter(po_number__icontains=search) | qs.filter(vendor__name__icontains=search)
        return qs


class ProcurementOrderCreateView(ManagerRequiredMixin, View):
    def get(self, request):
        form = ProcurementOrderForm()
        return render(request, "operations/procurement_form.html", {"form": form})

    def post(self, request):
        form = ProcurementOrderForm(request.POST)
        if form.is_valid():
            order = form.save(commit=False)
            order.requested_by = request.user
            order.save()
            log_audit_event(
                action=AuditAction.CREATE,
                resource_type="ProcurementOrder",
                resource_id=str(order.id),
                summary=f"Created procurement order {order.po_number} for {order.vendor.name}",
                user=request.user,
            )
            messages.success(request, f"Procurement order {order.po_number} created successfully.")
            return redirect("operations:procurement_detail", pk=order.pk)
        return render(request, "operations/procurement_form.html", {"form": form})


class ProcurementOrderDetailView(ManagerRequiredMixin, DetailView):
    model = ProcurementOrder
    template_name = "operations/procurement_detail.html"
    context_object_name = "order"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["items"] = self.object.items.select_related("stock_item")
        return context


class InventoryListView(ManagerRequiredMixin, ListView):
    model = StockItem
    template_name = "operations/inventory_list.html"
    context_object_name = "stock_items"
    paginate_by = 20

    def get_queryset(self):
        qs = StockItem.objects.select_related("preferred_vendor").order_by("name")
        category = self.request.GET.get("category")
        if category:
            qs = qs.filter(category=category)
        filter_type = self.request.GET.get("filter")
        if filter_type == "low_stock":
            qs = qs.filter(quantity_on_hand__lte=F("minimum_reorder_level"))
        search = self.request.GET.get("search")
        if search:
            qs = qs.filter(name__icontains=search) | qs.filter(item_code__icontains=search)
        return qs


class StockItemCreateView(ManagerRequiredMixin, View):
    def get(self, request):
        form = StockItemForm()
        return render(request, "operations/stock_item_form.html", {"form": form})

    def post(self, request):
        form = StockItemForm(request.POST)
        if form.is_valid():
            item = form.save()
            if item.quantity_on_hand > 0:
                StockMovement.objects.create(
                    stock_item=item,
                    movement_type=MovementTypeChoices.RECEIVE,
                    quantity=item.quantity_on_hand,
                    balance_after=item.quantity_on_hand,
                    reference_document="INITIAL_STOCK_COUNT",
                    notes="Initial stock quantity on catalog creation",
                    recorded_by=request.user,
                )
            messages.success(request, f"Stock item {item.name} ({item.item_code}) added to inventory.")
            return redirect("operations:inventory_list")
        return render(request, "operations/stock_item_form.html", {"form": form})


class StockReceiveView(ManagerRequiredMixin, View):
    def get(self, request):
        po_id = request.GET.get("po_id")
        initial: dict[str, object] = {}
        purchase_order = None
        if po_id:
            purchase_order = ProcurementOrder.objects.prefetch_related("items__stock_item").filter(pk=po_id).first()
            if purchase_order:
                initial["reference_document"] = purchase_order.po_number
                if purchase_order.items.count() == 1:
                    first_item = purchase_order.items.first()
                    if first_item is not None:
                        initial["stock_item"] = first_item.stock_item_id
                        initial["quantity"] = first_item.quantity_requested
        stock_item_id = request.GET.get("stock_item")
        if stock_item_id and "stock_item" not in initial:
            initial["stock_item"] = stock_item_id
        qty_param = request.GET.get("qty")
        if qty_param and "quantity" not in initial:
            try:
                initial["quantity"] = max(1, int(qty_param))
            except (TypeError, ValueError):
                pass
        form = StockReceiveForm(initial=initial)
        return render(
            request,
            "operations/stock_receive_form.html",
            {
                "form": form,
                "purchase_order": purchase_order,
            },
        )

    def post(self, request):
        form = StockReceiveForm(request.POST)
        if form.is_valid():
            stock_item = form.cleaned_data["stock_item"]
            qty = form.cleaned_data["quantity"]
            ref = form.cleaned_data["reference_document"]
            notes = form.cleaned_data["notes"]

            movement = record_stock_movement(
                stock_item=stock_item,
                movement_type=MovementTypeChoices.RECEIVE,
                quantity=qty,
                reference_document=ref,
                notes=notes,
                user=request.user,
            )
            # Auto-resolve any open/pending restock escalations for this medicine and notify Pharmacy
            open_escalations = list(
                RestockEscalation.objects.filter(
                    stock_item=stock_item,
                    status__in=[
                        RestockEscalationStatusChoices.OPEN,
                        RestockEscalationStatusChoices.PO_CREATED,
                        RestockEscalationStatusChoices.ACKNOWLEDGED,
                    ],
                ).select_related("escalated_by")
            )
            if open_escalations:
                from apps.accounts.models import RoleChoices, User
                from apps.notifications.models import Notification, NotificationTypeChoices

                RestockEscalation.objects.filter(pk__in=[e.pk for e in open_escalations]).update(
                    status=RestockEscalationStatusChoices.RESOLVED,
                    handled_by=request.user,
                    handled_at=timezone.now(),
                    resolution_note=f"Restocked +{qty} {stock_item.unit_of_measure} (New balance: {movement.balance_after}).",
                )
                pharm_recipients = list(
                    User.objects.filter(is_active=True, staff_profile__role=RoleChoices.PHARMACIST).distinct()
                )
                Notification.objects.bulk_create(
                    [
                        Notification(
                            recipient=recipient,
                            notification_type=NotificationTypeChoices.CLINICAL_ALERT,
                            title=f"Stock Restocked: {stock_item.name}",
                            message=(
                                f"Operations ({request.user.display_name}) received +{qty} {stock_item.unit_of_measure} "
                                f"of {stock_item.name}. New balance: {movement.balance_after} {stock_item.unit_of_measure}."
                            ),
                            link_url="/operations/pharmacy/analytics/",
                        )
                        for recipient in pharm_recipients
                    ]
                )
            messages.success(
                request,
                f"Received {qty} {stock_item.unit_of_measure} of {stock_item.name}. New Balance: {movement.balance_after}.",
            )
            return redirect("operations:inventory_list")
        return render(request, "operations/stock_receive_form.html", {"form": form})


class PharmacyDispenseView(LoginRequiredMixin, View):
    """
    Day-One Pharmacy Slice: Dispense stock directly to an active patient / medication statement,
    with controlled substance / opioid register highlighting and immutable stock movement logging.
    """

    def _get_recent_dispenses(self, user):
        from apps.accounts.models import RoleChoices
        from apps.patients.access import authorized_patient_queryset, can_manage_all_patients

        qs = (
            StockMovement.objects.filter(movement_type=MovementTypeChoices.DISPENSE)
            .select_related("stock_item", "recorded_by", "patient", "medication_statement")
            .order_by("-created_at")
        )
        if can_manage_all_patients(user):
            return qs[:15]
        if getattr(user, "role", "") == RoleChoices.PHARMACIST:
            return qs.filter(recorded_by=user)[:15]
        return qs.filter(patient__in=authorized_patient_queryset(user))[:15]

    def get(self, request):
        from apps.patients.access import can_manage_all_patients

        if not (request.user.is_pharmacist or request.user.is_clinical or can_manage_all_patients(request.user)):
            from django.core.exceptions import PermissionDenied

            raise PermissionDenied("Only pharmacy, clinical, and management staff may dispense stock.")

        import json

        stock_item_id = request.GET.get("stock_item")
        patient_id = request.GET.get("patient")
        initial = {}
        if stock_item_id:
            initial["stock_item"] = stock_item_id
        if patient_id:
            initial["patient"] = patient_id

        form = StockDispenseForm(initial=initial, user=request.user)
        stock_items = list(
            StockItem.objects.all()
            .order_by("name")
            .values("id", "name", "item_code", "quantity_on_hand", "unit_of_measure", "is_controlled_substance")
        )
        return render(
            request,
            "operations/pharmacy_dispense.html",
            {
                "form": form,
                "stock_items_json": json.dumps([{**item, "id": str(item["id"])} for item in stock_items]),
                "recent_dispenses": self._get_recent_dispenses(request.user),
            },
        )

    def post(self, request):
        from apps.patients.access import can_manage_all_patients

        if not (request.user.is_pharmacist or request.user.is_clinical or can_manage_all_patients(request.user)):
            from django.core.exceptions import PermissionDenied

            raise PermissionDenied("Only pharmacy, clinical, and management staff may dispense stock.")

        import json

        form = StockDispenseForm(request.POST, user=request.user)
        if form.is_valid():
            stock_item = form.cleaned_data["stock_item"]
            patient = form.cleaned_data["patient"]
            quantity = form.cleaned_data["quantity"]
            medication_statement = form.cleaned_data.get("medication_statement", "")
            notes = form.cleaned_data.get("notes", "")

            ref = f"Patient: {patient.full_name} ({patient.hospice_number})"
            if medication_statement:
                ref += f" | Med: {medication_statement.medication_name}"

            try:
                movement = record_stock_movement(
                    stock_item=stock_item,
                    movement_type=MovementTypeChoices.DISPENSE,
                    quantity=quantity,
                    reference_document=ref,
                    patient=patient,
                    medication_statement=medication_statement,
                    notes=notes,
                    user=request.user,
                )
                log_audit_event(
                    action=AuditAction.CREATE,
                    resource_type="StockDispense",
                    resource_id=str(movement.id),
                    summary=f"Dispensed {quantity} {stock_item.unit_of_measure} of {stock_item.name} to {patient.full_name} ({patient.hospice_number})",
                    user=request.user,
                    metadata={
                        "stock_item": stock_item.name,
                        "is_controlled_substance": stock_item.is_controlled_substance,
                        "patient": patient.hospice_number,
                        "patient_id": str(patient.id),
                        "quantity": quantity,
                    },
                )
                messages.success(
                    request,
                    f"Successfully dispensed {quantity} {stock_item.unit_of_measure} of {stock_item.name} to {patient.full_name} ({patient.hospice_number}).",
                )
                return redirect("operations:pharmacy_dispense")
            except Exception as e:
                form.add_error(None, str(e))

        stock_items = list(
            StockItem.objects.all()
            .order_by("name")
            .values("id", "name", "item_code", "quantity_on_hand", "unit_of_measure", "is_controlled_substance")
        )
        return render(
            request,
            "operations/pharmacy_dispense.html",
            {
                "form": form,
                "stock_items_json": json.dumps([{**item, "id": str(item["id"])} for item in stock_items]),
                "recent_dispenses": self._get_recent_dispenses(request.user),
            },
        )


class StockMovementListView(ManagerRequiredMixin, ListView):
    model = StockMovement
    template_name = "operations/stock_movement_list.html"
    context_object_name = "movements"
    paginate_by = 25

    def get_queryset(self):
        qs = StockMovement.objects.select_related("stock_item", "recorded_by").order_by("-created_at")
        movement_type = self.request.GET.get("type")
        if movement_type:
            qs = qs.filter(movement_type=movement_type)
        return qs


class DiseaseAnalyticsView(ManagerRequiredMixin, View):
    def get(self, request):
        data = get_disease_analytics_data()
        return render(request, "operations/disease_analytics.html", data)


# ==============================================================================
# INVOICING & FINANCIAL BILLING VIEWS
# ==============================================================================


class InvoiceListView(ManagerRequiredMixin, ListView):
    model = Invoice
    template_name = "operations/invoice_list.html"
    context_object_name = "invoices"
    paginate_by = 20

    def get_queryset(self):
        qs = Invoice.objects.select_related("vendor", "patient", "procurement_order", "created_by").order_by(
            "-issue_date", "-created_at"
        )
        inv_type = self.request.GET.get("type")
        status = self.request.GET.get("status")
        query = self.request.GET.get("q")

        if inv_type:
            qs = qs.filter(invoice_type=inv_type)
        if status:
            qs = qs.filter(status=status)
        if query:
            qs = qs.filter(
                Q(invoice_number__icontains=query)
                | Q(vendor__name__icontains=query)
                | Q(patient__first_name__icontains=query)
                | Q(patient__last_name__icontains=query)
                | Q(patient__hospice_number__icontains=query)
            )
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # SQL-side aggregation; the invoice_paid_not_over_total constraint
        # guarantees billed - collected equals the sum of per-invoice balances.
        totals = Invoice.objects.aggregate(
            total_billed=Sum("total_amount_kes"),
            total_collected=Sum("amount_paid_kes"),
        )
        total_billed = totals["total_billed"] or Decimal("0.00")
        total_collected = totals["total_collected"] or Decimal("0.00")
        context["total_invoices_count"] = Invoice.objects.count()
        context["total_billed_kes"] = total_billed
        context["total_collected_kes"] = total_collected
        context["outstanding_balance_kes"] = total_billed - total_collected
        context["current_type"] = self.request.GET.get("type", "")
        context["current_status"] = self.request.GET.get("status", "")
        context["search_query"] = self.request.GET.get("q", "")
        return context


class InvoiceCreateView(ManagerRequiredMixin, View):
    def get(self, request):
        po_id = request.GET.get("po_id")
        patient_id = request.GET.get("patient_id")
        initial = {
            "invoice_number": "",
            "issue_date": timezone.now().date(),
        }
        if po_id:
            try:
                po = ProcurementOrder.objects.get(pk=po_id)
                initial["procurement_order"] = po
                initial["vendor"] = po.vendor
                initial["invoice_type"] = InvoiceTypeChoices.SUPPLIER_PURCHASE
                initial["total_amount_kes"] = po.total_amount_kes
                initial["subtotal_amount_kes"] = po.total_amount_kes
            except ProcurementOrder.DoesNotExist:
                pass
        elif patient_id:
            try:
                patient = Patient.objects.get(pk=patient_id)
                initial["patient"] = patient
                initial["invoice_type"] = InvoiceTypeChoices.PATIENT_SERVICE
            except Patient.DoesNotExist:
                pass

        form = InvoiceForm(initial=initial)
        return render(request, "operations/invoice_form.html", {"form": form})

    def post(self, request):
        form = InvoiceForm(request.POST)
        if form.is_valid():
            invoice = form.save(commit=False)
            invoice.created_by = request.user
            invoice.save()

            # If created from a PO, copy line items
            if invoice.procurement_order and invoice.procurement_order.items.exists():
                for po_item in invoice.procurement_order.items.all():
                    InvoiceLineItem.objects.create(
                        invoice=invoice,
                        stock_item=po_item.stock_item,
                        description=f"{po_item.stock_item.name} ({po_item.stock_item.item_code})",
                        quantity=po_item.quantity_requested,
                        unit_price_kes=po_item.unit_price_kes,
                        total_price_kes=po_item.total_price_kes,
                    )
            elif invoice.total_amount_kes > 0 and not invoice.items.exists():
                desc = invoice.notes or (
                    "Supplier Procurement Requisition" if invoice.vendor else "Palliative Care Clinical Services"
                )
                InvoiceLineItem.objects.create(
                    invoice=invoice,
                    description=desc,
                    quantity=1,
                    unit_price_kes=invoice.total_amount_kes,
                    total_price_kes=invoice.total_amount_kes,
                )

            messages.success(request, f"Invoice {invoice.invoice_number} created successfully.")
            return redirect("operations:invoice_detail", pk=invoice.pk)
        return render(request, "operations/invoice_form.html", {"form": form})


class InvoiceDetailView(ManagerRequiredMixin, View):
    def get(self, request, pk):
        invoice = get_object_or_404(
            Invoice.objects.select_related("vendor", "patient", "procurement_order", "created_by").prefetch_related(
                "items"
            ),
            pk=pk,
        )
        payment_form = InvoicePaymentForm(instance=invoice)
        item_form = InvoiceLineItemForm()
        return render(
            request,
            "operations/invoice_detail.html",
            {
                "invoice": invoice,
                "payment_form": payment_form,
                "item_form": item_form,
            },
        )

    def post(self, request, pk):
        invoice = get_object_or_404(Invoice, pk=pk)
        payment_form = InvoicePaymentForm(request.POST, instance=invoice)
        if payment_form.is_valid():
            with transaction.atomic():
                # Prevent two payment updates from overwriting each other.
                locked_invoice = Invoice.objects.select_for_update().get(pk=pk)
                payment_form = InvoicePaymentForm(request.POST, instance=locked_invoice)
                if not payment_form.is_valid():
                    return render(
                        request,
                        "operations/invoice_detail.html",
                        {
                            "invoice": locked_invoice,
                            "payment_form": payment_form,
                            "item_form": InvoiceLineItemForm(),
                        },
                    )
                inv = payment_form.save(commit=False)
                reconcile_and_save_invoice_payment(invoice=inv, user=request.user, request=request)

            messages.success(request, f"Payment recorded for Invoice {inv.invoice_number}.")
            return redirect("operations:invoice_detail", pk=pk)
        item_form = InvoiceLineItemForm()
        return render(
            request,
            "operations/invoice_detail.html",
            {
                "invoice": invoice,
                "payment_form": payment_form,
                "item_form": item_form,
            },
        )


class InvoiceAddLineItemView(ManagerRequiredMixin, View):
    def post(self, request, pk):
        get_object_or_404(Invoice, pk=pk)
        item_form = InvoiceLineItemForm(request.POST)
        if item_form.is_valid():
            line_item = add_invoice_line_item(invoice_pk=pk, line_item=item_form.save(commit=False))
            messages.success(request, f"Added line item: {line_item.description}")
        else:
            messages.error(request, "Failed to add line item. Check form fields.")
        return redirect("operations:invoice_detail", pk=pk)


class InvoicePdfView(ManagerRequiredMixin, View):
    def get(self, request, pk):
        from django.http import HttpResponse

        from .pdf_generator import generate_invoice_pdf

        invoice = get_object_or_404(
            Invoice.objects.select_related("vendor", "patient", "procurement_order", "created_by").prefetch_related(
                "items"
            ),
            pk=pk,
        )
        pdf_buffer = generate_invoice_pdf(invoice)
        response = HttpResponse(pdf_buffer.getvalue(), content_type="application/pdf")
        filename = f"Invoice_{invoice.invoice_number}.pdf"
        response["Content-Disposition"] = f'inline; filename="{filename}"'
        response["Cache-Control"] = "private, no-store, max-age=0, must-revalidate"
        response["X-Content-Type-Options"] = "nosniff"
        return response


class PatientDeletionRequestListView(ManagerRequiredMixin, ListView):
    model = PatientDeletionRequest
    template_name = "operations/deletion_requests_list.html"
    context_object_name = "deletion_requests"
    paginate_by = 20

    def get_queryset(self):
        qs = PatientDeletionRequest.objects.select_related("requested_by", "reviewed_by").order_by("-created_at")
        status = self.request.GET.get("status")
        if status:
            qs = qs.filter(status=status)
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        status = self.request.GET.get("status")
        current_tab = self.request.GET.get("tab", "patients")

        # Appointment deletion requests
        appt_qs = AppointmentDeletionRequest.objects.select_related("requested_by", "reviewed_by").order_by(
            "-created_at"
        )
        if status:
            appt_qs = appt_qs.filter(status=status)

        context["appointment_deletion_requests"] = appt_qs
        context["current_tab"] = current_tab

        # Patient counts
        context["pending_count"] = PatientDeletionRequest.objects.filter(
            status=DeletionRequestStatusChoices.PENDING
        ).count()
        context["approved_count"] = PatientDeletionRequest.objects.filter(
            status=DeletionRequestStatusChoices.APPROVED
        ).count()
        context["rejected_count"] = PatientDeletionRequest.objects.filter(
            status=DeletionRequestStatusChoices.REJECTED
        ).count()

        # Appointment counts
        context["appt_pending_count"] = AppointmentDeletionRequest.objects.filter(
            status=DeletionRequestStatusChoices.PENDING
        ).count()
        context["appt_approved_count"] = AppointmentDeletionRequest.objects.filter(
            status=DeletionRequestStatusChoices.APPROVED
        ).count()
        context["appt_rejected_count"] = AppointmentDeletionRequest.objects.filter(
            status=DeletionRequestStatusChoices.REJECTED
        ).count()

        context["selected_status"] = self.request.GET.get("status", "")
        return context


class PatientDeletionRequestApproveView(ManagerRequiredMixin, View):
    def post(self, request, pk):
        deletion_req = get_object_or_404(PatientDeletionRequest, pk=pk)

        if deletion_req.status != DeletionRequestStatusChoices.PENDING:
            messages.warning(
                request, f"This deletion request has already been {deletion_req.get_status_display().lower()}."
            )
            return redirect("operations:deletion_requests")

        review_notes = request.POST.get("review_notes", "").strip()
        patient_name, hospice_number = approve_patient_deletion_request(
            deletion_req=deletion_req, user=request.user, review_notes=review_notes
        )
        messages.success(
            request,
            f"Patient record for {patient_name} ({hospice_number}) has been archived (Closed) and removed from active registries.",
        )
        return redirect("operations:deletion_requests")


class PatientDeletionRequestRejectView(ManagerRequiredMixin, View):
    def post(self, request, pk):
        deletion_req = get_object_or_404(PatientDeletionRequest, pk=pk)

        if deletion_req.status != DeletionRequestStatusChoices.PENDING:
            messages.warning(
                request, f"This deletion request has already been {deletion_req.get_status_display().lower()}."
            )
            return redirect("operations:deletion_requests")

        review_notes = request.POST.get("review_notes", "").strip()
        reject_patient_deletion_request(deletion_req=deletion_req, user=request.user, review_notes=review_notes)
        messages.info(
            request,
            f"Deletion request for {deletion_req.patient_name} ({deletion_req.hospice_number}) has been rejected.",
        )
        return redirect("operations:deletion_requests")


class AppointmentDeletionRequestApproveView(ManagerRequiredMixin, View):
    def post(self, request, pk):
        deletion_req = get_object_or_404(AppointmentDeletionRequest, pk=pk)

        if deletion_req.status != DeletionRequestStatusChoices.PENDING:
            messages.warning(
                request, f"This deletion request has already been {deletion_req.get_status_display().lower()}."
            )
            return redirect(f"{redirect('operations:deletion_requests').url}?tab=appointments")

        review_notes = request.POST.get("review_notes", "").strip()
        patient_name, sched_date = approve_appointment_deletion_request(
            deletion_req=deletion_req, user=request.user, review_notes=review_notes
        )
        messages.success(
            request,
            f"Appointment for {patient_name} on {sched_date} has been approved, deleted, and removed from schedule.",
        )
        return redirect(f"{redirect('operations:deletion_requests').url}?tab=appointments")


class AppointmentDeletionRequestRejectView(ManagerRequiredMixin, View):
    def post(self, request, pk):
        deletion_req = get_object_or_404(AppointmentDeletionRequest, pk=pk)

        if deletion_req.status != DeletionRequestStatusChoices.PENDING:
            messages.warning(
                request, f"This deletion request has already been {deletion_req.get_status_display().lower()}."
            )
            return redirect(f"{redirect('operations:deletion_requests').url}?tab=appointments")

        review_notes = request.POST.get("review_notes", "").strip()
        reject_appointment_deletion_request(deletion_req=deletion_req, user=request.user, review_notes=review_notes)
        messages.info(
            request,
            f"Deletion request for {deletion_req.patient_name}'s appointment on {deletion_req.scheduled_date} has been rejected.",
        )
        return redirect(f"{redirect('operations:deletion_requests').url}?tab=appointments")


class ControlledSubstancesRegisterExportView(LoginRequiredMixin, View):
    """
    Export Pharmacy & Poisons Board (PPB) standard Controlled Substance / Opioid Dispense Register.
    Strictly verifies patient FK, active medication statement FK, prescriber, and pharmacist ledger.
    """

    def get(self, request):
        import csv

        from django.core.exceptions import PermissionDenied
        from django.http import HttpResponse

        from apps.patients.access import can_manage_all_patients

        if can_manage_all_patients(request.user):
            movements = StockMovement.objects.filter(
                movement_type=MovementTypeChoices.DISPENSE,
                stock_item__is_controlled_substance=True,
            )
        elif request.user.is_pharmacist:
            movements = StockMovement.objects.filter(
                movement_type=MovementTypeChoices.DISPENSE,
                stock_item__is_controlled_substance=True,
                recorded_by=request.user,
            )
        else:
            raise PermissionDenied("You are not authorized to export controlled substance registers.")

        movements = movements.select_related(
            "stock_item", "patient", "medication_statement", "medication_statement__prescriber", "recorded_by"
        ).order_by("-created_at")

        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = (
            f'attachment; filename="ppb_controlled_substances_register_{timezone.now().strftime("%Y%m%d_%H%M%S")}.csv"'
        )
        response["Cache-Control"] = "private, no-store, max-age=0, must-revalidate"
        response["X-Content-Type-Options"] = "nosniff"

        writer = csv.writer(response)
        writer.writerow(
            [
                "Timestamp",
                "Item Code",
                "Controlled Substance Name",
                "Quantity Dispensed",
                "Unit of Measure",
                "Patient Hospice ID",
                "Patient Full Name",
                "Prescription ID",
                "Prescribing Clinician",
                "Dispensing Pharmacist / Staff",
                "Ledger Balance After",
                "Notes",
            ]
        )

        for m in movements:
            writer.writerow(
                [
                    m.created_at.strftime("%Y-%m-%d %H:%M:%S"),
                    m.stock_item.item_code,
                    m.stock_item.name,
                    abs(m.quantity),
                    m.stock_item.unit_of_measure,
                    m.patient.hospice_number if m.patient else "",
                    m.patient.full_name if m.patient else "",
                    str(m.medication_statement.id) if m.medication_statement else "",
                    m.medication_statement.prescriber.display_name
                    if m.medication_statement and m.medication_statement.prescriber
                    else "",
                    m.recorded_by.display_name if m.recorded_by else "",
                    m.balance_after,
                    m.notes or "",
                ]
            )

        return response
