from collections import Counter, defaultdict
from datetime import timedelta
from decimal import Decimal
from typing import Any

from django.db.models import F, Q, Sum
from django.utils import timezone

from apps.encounters.models import Encounter
from apps.patients.models import Patient
from apps.reporting.charting import chart_json

from .models import (
    DeletionRequestStatusChoices,
    MovementTypeChoices,
    PatientDeletionRequest,
    ProcurementOrder,
    ProcurementStatusChoices,
    RestockEscalation,
    RestockEscalationStatusChoices,
    StockCategoryChoices,
    StockItem,
    StockMovement,
    Vendor,
    VendorStatusChoices,
)


def get_operations_dashboard_data():
    now = timezone.now()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    # 1. Vendors & Suppliers
    total_vendors = Vendor.objects.count()
    active_vendors = Vendor.objects.filter(status=VendorStatusChoices.ACTIVE).count()
    preferred_vendors = Vendor.objects.filter(status=VendorStatusChoices.PREFERRED).count()

    # 2. Inventory & Stock Valuation
    stock_items = StockItem.objects.select_related("preferred_vendor").all()
    total_stock_skus = stock_items.count()
    low_stock_items = [item for item in stock_items if item.is_low_stock]
    total_inventory_valuation = sum(item.total_valuation_kes for item in stock_items) or Decimal("0.00")
    controlled_items = stock_items.filter(is_controlled_substance=True)

    # Inventory Valuation by Category (for Doughnut Chart)
    inv_category_counts: Counter[str] = Counter()
    inv_category_valuation: defaultdict[str, float] = defaultdict(float)
    for item in stock_items:
        cat_label = str(item.get_category_display())
        inv_category_counts[cat_label] += item.quantity_on_hand
        inv_category_valuation[cat_label] += float(item.total_valuation_kes)

    inv_chart_labels = list(inv_category_valuation.keys())
    inv_chart_data = [round(v, 2) for v in inv_category_valuation.values()]

    # 3. Procurement Requisitions & 6-Month Spend Trend
    orders = ProcurementOrder.objects.select_related("vendor", "requested_by").all()
    total_orders_count = orders.count()
    orders_this_month = orders.filter(order_date__gte=month_start.date())
    spend_this_month = orders_this_month.exclude(status=ProcurementStatusChoices.CANCELLED).aggregate(
        total=Sum("total_amount_kes")
    )["total"] or Decimal("0.00")
    total_spend = orders.exclude(status=ProcurementStatusChoices.CANCELLED).aggregate(total=Sum("total_amount_kes"))[
        "total"
    ] or Decimal("0.00")
    pending_approval_orders = orders.filter(status=ProcurementStatusChoices.PENDING_APPROVAL)
    active_deliveries = orders.filter(
        status__in=[ProcurementStatusChoices.APPROVED, ProcurementStatusChoices.PARTIALLY_DELIVERED]
    )

    # 6-Month Historical Spend Data (real values only; months without
    # procurement activity report zero rather than simulated figures)
    spend_labels = []
    spend_amounts = []
    for i in range(5, -1, -1):
        target_date = now - timedelta(days=i * 30)
        m_label = target_date.strftime("%b %Y")
        m_start = target_date.replace(day=1, hour=0, minute=0, second=0, microsecond=0).date()
        if target_date.month == 12:
            m_end = target_date.replace(year=target_date.year + 1, month=1, day=1).date()
        else:
            m_end = target_date.replace(month=target_date.month + 1, day=1).date()

        m_spend = orders.filter(order_date__gte=m_start, order_date__lt=m_end).exclude(
            status=ProcurementStatusChoices.CANCELLED
        ).aggregate(total=Sum("total_amount_kes"))["total"] or Decimal("0.00")
        spend_labels.append(m_label)
        spend_amounts.append(float(m_spend))

    # 4. Stock Movements (Inflow / Outflow)
    recent_movements = StockMovement.objects.select_related("stock_item", "recorded_by").order_by("-created_at")[:10]

    # 5. Disease & Epidemiological Patterns (Live Patient Master Data)
    patients = Patient.objects.filter(status="ACTIVE")
    total_patients_count = patients.count()

    diagnosis_counts: Counter[str] = Counter()
    for p in patients:
        dx = (p.primary_diagnosis or "General Outpatient Consultation").strip()
        dx_key = dx[:38]
        diagnosis_counts[dx_key] += 1

    top_diseases = diagnosis_counts.most_common(6)
    top_diseases_data = [
        {
            "name": name,
            "count": count,
            "pct": round((count / total_patients_count * 100), 1) if total_patients_count > 0 else 0,
        }
        for name, count in top_diseases
    ]

    # 6. Service Modality Encounters (Month to date)
    encounters_month = Encounter.objects.filter(encounter_date__gte=month_start.date())
    total_encounters_month = encounters_month.count()
    home_visits_count = encounters_month.filter(encounter_type="HOME_VISIT").count()
    clinic_visits_count = encounters_month.filter(encounter_type="CLINIC_VISIT").count()
    community_visits_count = encounters_month.filter(encounter_type="COMMUNITY_VISIT").count()
    phone_consults_count = encounters_month.filter(encounter_type="TELEPHONE").count()

    modality_labels = ["Home Visits", "Clinic Rooms", "Community / Outreach", "Teleconsults"]
    modality_data = [home_visits_count, clinic_visits_count, community_visits_count, phone_consults_count]

    pending_deletions = (
        PatientDeletionRequest.objects.filter(status=DeletionRequestStatusChoices.PENDING)
        .select_related("requested_by")
        .order_by("-created_at")
    )

    return {
        "pending_deletions_count": pending_deletions.count(),
        "pending_deletions": pending_deletions[:5],
        "total_vendors": total_vendors,
        "active_vendors": active_vendors,
        "preferred_vendors": preferred_vendors,
        "total_stock_skus": total_stock_skus,
        "low_stock_items": low_stock_items,
        "low_stock_count": len(low_stock_items),
        "total_inventory_valuation": total_inventory_valuation,
        "controlled_items_count": controlled_items.count(),
        "total_orders_count": total_orders_count,
        "spend_this_month": spend_this_month,
        "total_spend": total_spend,
        "pending_approval_count": pending_approval_orders.count(),
        "active_deliveries_count": active_deliveries.count(),
        "recent_orders": orders[:6],
        "recent_movements": recent_movements,
        "top_diseases_data": top_diseases_data,
        "total_patients_count": total_patients_count,
        "total_encounters_month": total_encounters_month,
        "home_visits_count": home_visits_count,
        "clinic_visits_count": clinic_visits_count,
        "community_visits_count": community_visits_count,
        "phone_consults_count": phone_consults_count,
        # JSON serialized payloads for Chart.js
        "spend_labels_json": chart_json(spend_labels),
        "spend_amounts_json": chart_json(spend_amounts),
        "inv_chart_labels_json": chart_json(inv_chart_labels),
        "inv_chart_data_json": chart_json(inv_chart_data),
        "modality_labels_json": chart_json(modality_labels),
        "modality_data_json": chart_json(modality_data),
    }


def get_disease_analytics_data():
    patients = Patient.objects.all()
    total_patients = patients.count()
    active_patients = patients.filter(status="ACTIVE").count()

    # Diagnosis Frequency
    diagnosis_counts: Counter[str] = Counter()
    county_counts: Counter[str] = Counter()
    gender_counts: Counter[str] = Counter()
    age_groups = {"0 - 18 yrs": 0, "19 - 35 yrs": 0, "36 - 50 yrs": 0, "51 - 65 yrs": 0, "66+ yrs": 0, "Unknown": 0}
    category_counts = {
        "Cardiometabolic & Internal Med": 0,
        "Respiratory & Infectious": 0,
        "Maternity, OB/GYN & Paediatrics": 0,
        "Surgery, Ortho & Trauma": 0,
        "Eye, GI & General Outpatient": 0,
    }

    for p in patients:
        dx = (p.primary_diagnosis or "General Outpatient Consultation").strip()
        diagnosis_counts[dx] += 1

        # Classify into Guru Nanak Hospital multi-specialty clinical departments
        dx_lower = dx.lower()
        if any(
            k in dx_lower
            for k in [
                "hypertension",
                "diabetes",
                "heart",
                "cardiac",
                "fibrillation",
                "anemia",
                "kidney",
                "thyroid",
                "gout",
                "dyslipidemia",
                "sickle",
            ]
        ):
            category_counts["Cardiometabolic & Internal Med"] += 1
        elif any(
            k in dx_lower
            for k in [
                "pneumonia",
                "asthma",
                "respiratory",
                "urti",
                "bronchitis",
                "copd",
                "tonsillitis",
                "sinusitis",
                "rhinitis",
                "tuberculosis",
                "malaria",
                "typhoid",
                "enteric",
                "urinary",
                "uti",
                "infection",
                "febrile",
                "meningitis",
                "cellulitis",
            ]
        ):
            category_counts["Respiratory & Infectious"] += 1
        elif any(
            k in dx_lower
            for k in [
                "antenatal",
                "postnatal",
                "pregnancy",
                "pre-eclampsia",
                "gestational",
                "fibroid",
                "pelvic",
                "pcos",
                "ovary",
                "maternal",
                "paediatric",
                "pediatric",
                "otitis",
            ]
        ):
            category_counts["Maternity, OB/GYN & Paediatrics"] += 1
        elif any(
            k in dx_lower
            for k in [
                "appendicitis",
                "hernia",
                "fracture",
                "osteoarthritis",
                "lumbar",
                "sciatica",
                "trauma",
                "laceration",
                "calculi",
                "stones",
                "prostatic",
                "surgery",
                "post-op",
            ]
        ):
            category_counts["Surgery, Ortho & Trauma"] += 1
        else:
            category_counts["Eye, GI & General Outpatient"] += 1

        county = (p.county or "Nairobi").strip()
        county_counts[county] += 1

        gender_counts[p.get_sex_display()] += 1

        age = p.age
        if age is None:
            age_groups["Unknown"] += 1
        elif age <= 18:
            age_groups["0 - 18 yrs"] += 1
        elif age <= 35:
            age_groups["19 - 35 yrs"] += 1
        elif age <= 50:
            age_groups["36 - 50 yrs"] += 1
        elif age <= 65:
            age_groups["51 - 65 yrs"] += 1
        else:
            age_groups["66+ yrs"] += 1

    top_diagnoses_raw = diagnosis_counts.most_common(10)
    top_diagnoses = [
        {
            "diagnosis": name,
            "count": count,
            "percentage": round((count / total_patients * 100), 1) if total_patients else 0,
        }
        for name, count in top_diagnoses_raw
    ]

    top_counties_raw = county_counts.most_common(6)
    top_counties = [
        {
            "county": name,
            "count": count,
            "percentage": round((count / total_patients * 100), 1) if total_patients else 0,
        }
        for name, count in top_counties_raw
    ]

    age_groups_list = [{"label": k, "count": v} for k, v in age_groups.items()]

    # Chart datasets
    chart_dx_labels = [name[:25] for name, _ in top_diagnoses_raw]
    chart_dx_counts = [count for _, count in top_diagnoses_raw]

    chart_age_labels = list(age_groups.keys())
    chart_age_counts = list(age_groups.values())

    chart_gender_labels = list(gender_counts.keys())
    chart_gender_counts = list(gender_counts.values())

    chart_county_labels = [f"{name} County" for name, _ in top_counties_raw]
    chart_county_counts = [count for _, count in top_counties_raw]

    chart_category_labels = list(category_counts.keys())
    chart_category_counts = list(category_counts.values())

    return {
        "total_patients": total_patients,
        "active_patients": active_patients,
        "top_diagnoses": top_diagnoses,
        "top_counties": top_counties,
        "gender_counts": dict(gender_counts),
        "age_groups_list": age_groups_list,
        # JSON serialized chart data
        "chart_dx_labels_json": chart_json(chart_dx_labels),
        "chart_dx_counts_json": chart_json(chart_dx_counts),
        "chart_age_labels_json": chart_json(chart_age_labels),
        "chart_age_counts_json": chart_json(chart_age_counts),
        "chart_gender_labels_json": chart_json(chart_gender_labels),
        "chart_gender_counts_json": chart_json(chart_gender_counts),
        "chart_county_labels_json": chart_json(chart_county_labels),
        "chart_county_counts_json": chart_json(chart_county_counts),
        "chart_category_labels_json": chart_json(chart_category_labels),
        "chart_category_counts_json": chart_json(chart_category_counts),
    }


def get_pharmacy_analytics_data(*, search: str = "", category: str = "", stock_filter: str = "") -> dict:
    """
    Comprehensive Pharmacy Drug Inventory, Consumption, Depletion & Uptake Analytics
    for Pharmacists and Operations Management.
    """
    from apps.medications.models import MedicationStatement, MedicationStatusChoices

    now = timezone.now()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    thirty_days_ago = now - timedelta(days=30)

    all_items = list(StockItem.objects.select_related("preferred_vendor").order_by("name"))
    total_skus = len(all_items)
    total_units_on_hand = sum(item.quantity_on_hand for item in all_items)
    total_valuation_kes = sum(item.quantity_on_hand * item.unit_cost_kes for item in all_items)
    controlled_count = sum(1 for item in all_items if item.is_controlled_substance)

    dispense_30d_map: dict[Any, int] = {}
    for row in (
        StockMovement.objects.filter(
            movement_type=MovementTypeChoices.DISPENSE,
            created_at__gte=thirty_days_ago,
        )
        .values("stock_item_id")
        .annotate(qty=Sum("quantity"))
    ):
        dispense_30d_map[row["stock_item_id"]] = row["qty"] or 0

    dispense_all_map: dict[Any, int] = {}
    for row in (
        StockMovement.objects.filter(movement_type=MovementTypeChoices.DISPENSE)
        .values("stock_item_id")
        .annotate(qty=Sum("quantity"))
    ):
        dispense_all_map[row["stock_item_id"]] = row["qty"] or 0

    total_dispensed_units = sum(dispense_all_map.values())
    total_dispensed_30d = sum(dispense_30d_map.values())

    # Active restock escalations per stock_item (so Pharmacist sees PO Created / Acknowledged / Alert Sent)
    active_escalation_map: dict[Any, RestockEscalation] = {}
    for esc in (
        RestockEscalation.objects.filter(
            status__in=[
                RestockEscalationStatusChoices.OPEN,
                RestockEscalationStatusChoices.PO_CREATED,
                RestockEscalationStatusChoices.ACKNOWLEDGED,
            ]
        )
        .select_related("procurement_order")
        .order_by("-created_at")
    ):
        if esc.stock_item_id not in active_escalation_map:
            active_escalation_map[esc.stock_item_id] = esc

    depletion_alerts: list[dict[str, Any]] = []
    in_stock_count = 0
    critical_count = 0
    for item in all_items:
        d30 = dispense_30d_map.get(item.id, 0)
        daily_rate = d30 / 30.0 if d30 > 0 else 0.0
        est_days_left = int(item.quantity_on_hand / daily_rate) if daily_rate > 0 else None
        if item.quantity_on_hand <= item.minimum_reorder_level:
            ratio = item.quantity_on_hand / max(1, item.minimum_reorder_level)
            if item.quantity_on_hand == 0:
                severity = "OUT_OF_STOCK"
                critical_count += 1
            elif ratio < 0.5:
                severity = "CRITICAL"
                critical_count += 1
            else:
                severity = "LOW"
            shortfall = max(1, (item.minimum_reorder_level * 2) - item.quantity_on_hand)
            depletion_alerts.append(
                {
                    "item": item,
                    "severity": severity,
                    "ratio_pct": min(100, int(round(ratio * 100))),
                    "shortfall": shortfall,
                    "est_reorder_cost": shortfall * item.unit_cost_kes,
                    "dispensed_30d": d30,
                    "est_days_left": est_days_left,
                    "active_escalation": active_escalation_map.get(item.id),
                }
            )
        else:
            in_stock_count += 1

    depletion_alerts.sort(key=lambda x: (x["item"].quantity_on_hand / max(1, x["item"].minimum_reorder_level)))

    consumption_labels = []
    dispensed_series = []
    received_series = []
    for i in range(5, -1, -1):
        target_dt = month_start - timedelta(days=i * 30)
        m_start = target_dt.replace(day=1)
        m_end = (m_start + timedelta(days=32)).replace(day=1)
        consumption_labels.append(m_start.strftime("%b %Y"))
        d_sum = (
            StockMovement.objects.filter(
                movement_type=MovementTypeChoices.DISPENSE,
                created_at__gte=m_start,
                created_at__lt=m_end,
            ).aggregate(total=Sum("quantity"))["total"]
            or 0
        )
        r_sum = (
            StockMovement.objects.filter(
                movement_type=MovementTypeChoices.RECEIVE,
                created_at__gte=m_start,
                created_at__lt=m_end,
            ).aggregate(total=Sum("quantity"))["total"]
            or 0
        )
        dispensed_series.append(int(d_sum))
        received_series.append(int(r_sum))

    meds_qs = MedicationStatement.objects.all()
    total_rx_count = meds_qs.count()
    active_rx_count = meds_qs.filter(status=MedicationStatusChoices.ACTIVE).count()

    drug_rx_counter: Counter[str] = Counter()
    drug_active_counter: Counter[str] = Counter()
    drug_indication_map: dict[str, str] = {}
    drug_route_map: dict[str, str] = {}
    route_counter: Counter[str] = Counter()
    rx_status_counter: Counter[str] = Counter()
    indication_counter: Counter[str] = Counter()

    for m in meds_qs.only("medication_name", "status", "route", "indication"):
        name = (m.medication_name or "Unspecified").strip()
        drug_rx_counter[name] += 1
        if m.status == MedicationStatusChoices.ACTIVE:
            drug_active_counter[name] += 1
        if m.indication and name not in drug_indication_map:
            drug_indication_map[name] = m.indication
        if m.route and name not in drug_route_map:
            drug_route_map[name] = m.get_route_display()
        route_counter[m.get_route_display()] += 1
        rx_status_counter[m.get_status_display()] += 1
        if m.indication:
            indication_counter[m.indication.strip()] += 1

    dispensed_by_name: Counter[str] = Counter()
    for item in all_items:
        base_name = item.name.split(" (Batch")[0].strip()
        dispensed_by_name[base_name] += dispense_all_map.get(item.id, 0)

    top_drugs_raw = drug_rx_counter.most_common(10)
    top_drugs_table: list[dict[str, Any]] = []
    for name, rx_cnt in top_drugs_raw:
        disp_cnt = dispensed_by_name.get(name, 0)
        if disp_cnt == 0:
            key_prefix = name.split()[0].lower()
            disp_cnt = sum(v for k, v in dispensed_by_name.items() if key_prefix in k.lower())
        top_drugs_table.append(
            {
                "name": name,
                "total_rx": rx_cnt,
                "active_rx": drug_active_counter.get(name, 0),
                "dispensed_units": disp_cnt,
                "uptake_pct": round((rx_cnt / total_rx_count * 100), 1) if total_rx_count else 0,
                "indication": drug_indication_map.get(name, "General Clinical Therapy"),
                "route": drug_route_map.get(name, "Oral"),
            }
        )

    top_drugs_labels = [str(d["name"])[:28] for d in top_drugs_table]
    top_drugs_rx_counts = [d["total_rx"] for d in top_drugs_table]
    top_drugs_active_counts = [d["active_rx"] for d in top_drugs_table]

    cat_units: Counter[str] = Counter()
    for item in all_items:
        cat_units[item.get_category_display()] += item.quantity_on_hand

    cat_labels = list(cat_units.keys())
    cat_units_data = [cat_units[k] for k in cat_labels]

    route_labels = [k for k, _ in route_counter.most_common(6)]
    route_counts = [route_counter[k] for k in route_labels]
    rx_status_labels = list(rx_status_counter.keys())
    rx_status_counts = [rx_status_counter[k] for k in rx_status_labels]
    top_indications = [
        {
            "indication": ind,
            "count": cnt,
            "pct": round((cnt / total_rx_count * 100), 1) if total_rx_count else 0,
        }
        for ind, cnt in indication_counter.most_common(6)
    ]

    stock_qs = StockItem.objects.select_related("preferred_vendor").order_by("quantity_on_hand", "name")
    if search:
        stock_qs = stock_qs.filter(
            Q(name__icontains=search)
            | Q(item_code__icontains=search)
            | Q(location_bin__icontains=search)
            | Q(preferred_vendor__name__icontains=search)
        )
    if category:
        stock_qs = stock_qs.filter(category=category)
    if stock_filter == "low":
        stock_qs = stock_qs.filter(quantity_on_hand__lte=F("minimum_reorder_level"))
    elif stock_filter == "healthy":
        stock_qs = stock_qs.filter(quantity_on_hand__gt=F("minimum_reorder_level"))
    elif stock_filter == "controlled":
        stock_qs = stock_qs.filter(is_controlled_substance=True)

    return {
        "total_skus": total_skus,
        "in_stock_count": in_stock_count,
        "depleting_count": len(depletion_alerts),
        "critical_count": critical_count,
        "total_units_on_hand": total_units_on_hand,
        "total_valuation_kes": total_valuation_kes,
        "controlled_count": controlled_count,
        "total_dispensed_units": total_dispensed_units,
        "total_dispensed_30d": total_dispensed_30d,
        "total_rx_count": total_rx_count,
        "active_rx_count": active_rx_count,
        "depletion_alerts": depletion_alerts,
        "top_drugs_table": top_drugs_table,
        "top_indications": top_indications,
        "dispense_30d_map": dispense_30d_map,
        "active_escalation_map": active_escalation_map,
        "stock_items_qs": stock_qs,
        "categories": StockCategoryChoices.choices,
        "search_query": search,
        "selected_category": category,
        "selected_stock_filter": stock_filter,
        "consumption_labels_json": chart_json(consumption_labels),
        "dispensed_series_json": chart_json(dispensed_series),
        "received_series_json": chart_json(received_series),
        "top_drugs_labels_json": chart_json(top_drugs_labels),
        "top_drugs_rx_json": chart_json(top_drugs_rx_counts),
        "top_drugs_active_json": chart_json(top_drugs_active_counts),
        "cat_labels_json": chart_json(cat_labels),
        "cat_units_json": chart_json(cat_units_data),
        "route_labels_json": chart_json(route_labels),
        "route_counts_json": chart_json(route_counts),
        "rx_status_labels_json": chart_json(rx_status_labels),
        "rx_status_counts_json": chart_json(rx_status_counts),
    }
