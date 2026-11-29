from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.audit.models import AuditAction
from apps.audit.services import log_audit_event

from .models import (
    AppointmentDeletionRequest,
    DeletionRequestStatusChoices,
    Invoice,
    InvoiceLineItem,
    MovementTypeChoices,
    PatientDeletionRequest,
    PaymentStatusChoices,
    StockItem,
    StockMovement,
)


@transaction.atomic
def record_stock_movement(
    *,
    stock_item: StockItem,
    movement_type: str,
    quantity: int,
    reference_document: str = "",
    notes: str = "",
    user=None,
    patient=None,
    medication_statement=None,
) -> StockMovement:
    """
    Adjusts stock quantity on hand and records an immutable ledger entry.
    """
    if quantity <= 0:
        raise ValidationError("Stock movement quantity must be greater than zero.")
    if movement_type not in MovementTypeChoices.values:
        raise ValidationError(f"Unsupported stock movement type: {movement_type}")

    # Lock the row so concurrent receipts/dispenses cannot overwrite each other's balance.
    stock_item = StockItem.objects.select_for_update().get(pk=stock_item.pk)

    if movement_type == MovementTypeChoices.RECEIVE:
        stock_item.quantity_on_hand += quantity
    elif movement_type in [MovementTypeChoices.DISPENSE, MovementTypeChoices.TRANSFER, MovementTypeChoices.WASTAGE]:
        if quantity > stock_item.quantity_on_hand:
            raise ValidationError(
                f"Insufficient stock for {stock_item.name}: "
                f"{stock_item.quantity_on_hand} available, {quantity} requested."
            )
        if movement_type == MovementTypeChoices.DISPENSE:
            if patient is None:
                raise ValidationError("A patient is required for all medication dispenses.")
            if medication_statement is None:
                raise ValidationError("A linked active medication statement is required for all patient dispenses.")
            if medication_statement.patient_id != patient.id:
                raise ValidationError("The selected prescription does not belong to the dispensed patient.")
        stock_item.quantity_on_hand -= quantity
    elif movement_type == MovementTypeChoices.ADJUSTMENT:
        stock_item.quantity_on_hand = quantity

    stock_item.save(update_fields=["quantity_on_hand", "updated_at"])

    movement = StockMovement.objects.create(
        stock_item=stock_item,
        movement_type=movement_type,
        quantity=quantity,
        balance_after=stock_item.quantity_on_hand,
        reference_document=reference_document,
        patient=patient,
        medication_statement=medication_statement,
        notes=notes,
        recorded_by=user,
    )
    return movement


@transaction.atomic
def add_invoice_line_item(*, invoice_pk, line_item: InvoiceLineItem) -> InvoiceLineItem:
    """Attach a line item to an invoice under row lock and recalculate totals."""
    invoice = Invoice.objects.select_for_update().get(pk=invoice_pk)
    line_item.invoice = invoice
    line_item.save()

    items_total = sum((i.total_price_kes for i in invoice.items.all()), Decimal("0.00"))
    invoice.subtotal_amount_kes = items_total
    invoice.total_amount_kes = max(Decimal("0.00"), items_total + invoice.tax_amount_kes - invoice.discount_amount_kes)
    invoice.save(update_fields=["subtotal_amount_kes", "total_amount_kes", "updated_at"])
    return line_item


@transaction.atomic
def reconcile_and_save_invoice_payment(*, invoice: Invoice, user, request=None) -> Invoice:
    """Reconcile invoice payment status against total amount, persist, and audit."""
    if invoice.status == PaymentStatusChoices.PAID and invoice.total_amount_kes > 0:
        invoice.amount_paid_kes = invoice.total_amount_kes
    if invoice.amount_paid_kes >= invoice.total_amount_kes and invoice.total_amount_kes > 0:
        invoice.status = PaymentStatusChoices.PAID
    elif invoice.amount_paid_kes > 0:
        invoice.status = PaymentStatusChoices.PARTIALLY_PAID
    invoice.save()

    log_audit_event(
        user=user,
        action=AuditAction.UPDATE,
        resource_type="Invoice Payment",
        resource_id=str(invoice.pk),
        summary=(
            f"Recorded payment of KES {invoice.amount_paid_kes:,.2f} for Invoice "
            f"{invoice.invoice_number} via {invoice.payment_method} (Ref: {invoice.payment_reference or 'N/A'})"
        ),
        metadata={
            "invoice_number": invoice.invoice_number,
            "amount_paid_kes": str(invoice.amount_paid_kes),
            "payment_method": invoice.payment_method,
            "payment_reference": invoice.payment_reference,
            "status": invoice.status,
        },
        request=request,
    )
    return invoice


def approve_patient_deletion_request(
    *, deletion_req: PatientDeletionRequest, user, review_notes: str = ""
) -> tuple[str, str]:
    """Approve a patient deletion request, safely archive the patient, audit, and notify requester."""
    with transaction.atomic():
        patient = deletion_req.patient
        patient_name = deletion_req.patient_name
        hospice_number = deletion_req.hospice_number

        deletion_req.status = DeletionRequestStatusChoices.APPROVED
        deletion_req.reviewed_by = user
        deletion_req.reviewed_at = timezone.now()
        deletion_req.review_notes = review_notes
        deletion_req.save()

        if patient:
            from apps.patients.models import PatientStatusChoices

            patient_pk = str(patient.pk)
            patient.status = PatientStatusChoices.CLOSED
            patient.file_closed = "Yes"
            if not patient.closure_date:
                patient.closure_date = timezone.localdate()
            archive_note = (
                f"\n[ARCHIVED] Deletion request approved by {user.display_name}. "
                f"Reason: {deletion_req.reason}. Notes: {review_notes}"
            )
            patient.notes = (patient.notes or "") + archive_note
            patient.save(update_fields=["status", "file_closed", "closure_date", "notes", "updated_at"])

            log_audit_event(
                action=AuditAction.UPDATE,
                resource_type="Patient",
                resource_id=patient_pk,
                summary=(
                    f"Approved deletion request and safely archived patient record for {patient_name} ({hospice_number}) "
                    f"preserving clinical and medication history. Justification: {deletion_req.reason}. "
                    f"Reviewer notes: {review_notes}"
                ),
                user=user,
            )

    from apps.notifications.services import notify_requester_of_deletion_resolution

    notify_requester_of_deletion_resolution(deletion_req=deletion_req, approved=True, request_type="patient")
    return patient_name, hospice_number


def reject_patient_deletion_request(
    *, deletion_req: PatientDeletionRequest, user, review_notes: str = ""
) -> PatientDeletionRequest:
    """Reject a patient deletion request, audit, and notify requester."""
    deletion_req.status = DeletionRequestStatusChoices.REJECTED
    deletion_req.reviewed_by = user
    deletion_req.reviewed_at = timezone.now()
    deletion_req.review_notes = review_notes
    deletion_req.save()

    log_audit_event(
        action=AuditAction.UPDATE,
        resource_type="PatientDeletionRequest",
        resource_id=str(deletion_req.id),
        summary=(
            f"Rejected deletion request for patient {deletion_req.patient_name} "
            f"({deletion_req.hospice_number}). Reason: {review_notes}"
        ),
        user=user,
    )

    from apps.notifications.services import notify_requester_of_deletion_resolution

    notify_requester_of_deletion_resolution(deletion_req=deletion_req, approved=False, request_type="patient")
    return deletion_req


def approve_appointment_deletion_request(
    *, deletion_req: AppointmentDeletionRequest, user, review_notes: str = ""
) -> tuple[str, object]:
    """Approve an appointment deletion request, purge appointment, audit, and notify requester."""
    with transaction.atomic():
        appt = deletion_req.appointment
        patient_name = deletion_req.patient_name
        sched_date = deletion_req.scheduled_date

        deletion_req.status = DeletionRequestStatusChoices.APPROVED
        deletion_req.reviewed_by = user
        deletion_req.reviewed_at = timezone.now()
        deletion_req.review_notes = review_notes
        deletion_req.appointment = None
        deletion_req.save()

        if appt:
            appt_pk = str(appt.pk)
            appt.delete()

            log_audit_event(
                action=AuditAction.DELETE,
                resource_type="Appointment",
                resource_id=appt_pk,
                summary=(
                    f"Approved deletion request and purged appointment for {patient_name} scheduled on {sched_date}. "
                    f"Justification: {deletion_req.reason}. Reviewer notes: {review_notes}"
                ),
                user=user,
            )

    from apps.notifications.services import notify_requester_of_deletion_resolution

    notify_requester_of_deletion_resolution(deletion_req=deletion_req, approved=True, request_type="appointment")
    return patient_name, sched_date


def reject_appointment_deletion_request(
    *, deletion_req: AppointmentDeletionRequest, user, review_notes: str = ""
) -> AppointmentDeletionRequest:
    """Reject an appointment deletion request, audit, and notify requester."""
    deletion_req.status = DeletionRequestStatusChoices.REJECTED
    deletion_req.reviewed_by = user
    deletion_req.reviewed_at = timezone.now()
    deletion_req.review_notes = review_notes
    deletion_req.save()

    log_audit_event(
        action=AuditAction.UPDATE,
        resource_type="AppointmentDeletionRequest",
        resource_id=str(deletion_req.id),
        summary=(
            f"Rejected appointment deletion request for {deletion_req.patient_name} "
            f"on {deletion_req.scheduled_date}. Reason: {review_notes}"
        ),
        user=user,
    )

    from apps.notifications.services import notify_requester_of_deletion_resolution

    notify_requester_of_deletion_resolution(deletion_req=deletion_req, approved=False, request_type="appointment")
    return deletion_req
