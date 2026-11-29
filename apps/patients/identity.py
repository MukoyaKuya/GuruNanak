"""
Patient identity safety: look-alike name detection and positive identification.

Problem: two patients with the same (or near-identical) name, possibly on the same
ward, can have records written against the wrong person. This module:

* finds other live patients whose names look or sound alike (order-insensitive,
  accent-insensitive, tolerant of common spelling variants such as
  Mohamed/Mohammed or Atieno/Atienoh),
* explains how two look-alike patients differ (hospital number, age, bed, ...),
* verifies a positive-identification token (hospital no., IP/OP no. or DOB)
  before a clinical record is written for a patient who has look-alikes.

Look-alikes are searched across all live patients (a safety warning must not be
hidden by care-team scoping), but callers must only expose clinical details of the
*other* patient when the viewer is authorised for that patient.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from difflib import SequenceMatcher

from django.db.models import Q

from .models import Patient, PatientStatusChoices

LOOKALIKE_THRESHOLD = 0.85
LIVE_STATUSES = (PatientStatusChoices.ACTIVE, PatientStatusChoices.INACTIVE)

_DIGRAPHS = (
    ("ph", "f"),
    ("ck", "k"),
    ("dh", "d"),
    ("th", "t"),
    ("kh", "k"),
    ("gh", "g"),
    ("q", "k"),
    ("z", "s"),
    ("y", "i"),
)


def normalize(text: str) -> str:
    """Lowercase, strip accents and anything that is not a letter or space."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^a-z\s]", " ", text.lower())
    return re.sub(r"\s+", " ", text).strip()


def name_tokens(*parts: str) -> list[str]:
    tokens: list[str] = []
    for part in parts:
        tokens.extend(t for t in normalize(part).split(" ") if t)
    return tokens


def sound_key(token: str) -> str:
    """
    Coarse phonetic key: first letter + consonant skeleton.

    Handles common transliteration variants (Mohamed/Muhammed/Mohammed,
    Atieno/Atienoh, Philip/Filip, Catherine/Katherine).
    """
    t = normalize(token).replace(" ", "")
    if not t:
        return ""
    t = t.replace("ch", "\x00")
    for src, dst in _DIGRAPHS:
        t = t.replace(src, dst)
    t = t.replace("c", "k").replace("\x00", "ch")
    if len(t) > 1 and t.endswith("h"):
        t = t[:-1]
    t = re.sub(r"(.)\1+", r"\1", t)
    head, tail = t[0], re.sub(r"[aeiou]", "", t[1:])
    if head in "aeiou":
        head = "a"
    return head + tail


def token_similarity(a: str, b: str) -> float:
    if a == b:
        return 1.0
    ratio = SequenceMatcher(None, a, b).ratio()
    if ratio >= 0.6 and sound_key(a) == sound_key(b):
        return max(ratio, 0.92)
    return ratio


def _core_match(core: list[str], other_tokens: list[str]) -> float:
    if not core or not other_tokens:
        return 0.0
    return sum(max(token_similarity(c, o) for o in other_tokens) for c in core) / len(core)


def name_similarity(a: Patient, b: Patient) -> float:
    """0..1 similarity between two patients' names, insensitive to name order."""
    tokens_a = name_tokens(a.first_name, a.middle_name, a.last_name)
    tokens_b = name_tokens(b.first_name, b.middle_name, b.last_name)
    if not tokens_a or not tokens_b:
        return 0.0
    full = SequenceMatcher(None, " ".join(sorted(tokens_a)), " ".join(sorted(tokens_b))).ratio()
    core_a = name_tokens(a.first_name, a.last_name)
    core_b = name_tokens(b.first_name, b.last_name)
    core = max(_core_match(core_a, tokens_b), _core_match(core_b, tokens_a))
    return round(max(full, core), 3)


@dataclass
class Difference:
    label: str
    this_value: str
    other_value: str


@dataclass
class LookalikeMatch:
    patient: Patient
    score: float
    same_ward: bool
    can_view_clinical: bool = False
    differences: list[Difference] = field(default_factory=list)

    @property
    def exact_name(self) -> bool:
        return self.score >= 0.999


def _fmt_age(p: Patient) -> str:
    parts = []
    if p.age is not None:
        parts.append(f"{p.age} yrs")
    if p.sex:
        parts.append(p.get_sex_display())
    return " · ".join(parts) or "—"


def _fmt_location(p: Patient) -> str:
    if not p.hospital_ward:
        return "Not admitted"
    bed = f", Bed {p.bed_number}" if p.bed_number else ""
    return f"{p.get_hospital_ward_display()}{bed}"


def _phone_tail(p: Patient) -> str:
    digits = re.sub(r"\D", "", p.phone_number or "")
    return f"…{digits[-4:]}" if len(digits) >= 4 else "—"


def distinguishing_fields(this: Patient, other: Patient, *, include_clinical: bool) -> list[Difference]:
    """Side-by-side identifiers staff can use to tell the two patients apart."""
    rows = [
        Difference("Hospital No.", this.hospice_number, other.hospice_number),
        Difference("IP/OP No.", this.ip_op_number or "—", other.ip_op_number or "—"),
        Difference(
            "Date of birth",
            this.date_of_birth.strftime("%d/%m/%Y") if this.date_of_birth else "—",
            other.date_of_birth.strftime("%d/%m/%Y") if other.date_of_birth else "—",
        ),
        Difference("Age / Sex", _fmt_age(this), _fmt_age(other)),
        Difference("Ward / Bed", _fmt_location(this), _fmt_location(other)),
        Difference("Phone", _phone_tail(this), _phone_tail(other)),
    ]
    if include_clinical:
        rows.append(Difference("Diagnosis", this.primary_diagnosis or "—", other.primary_diagnosis or "—"))
    return rows


def _candidate_queryset(patient: Patient):
    initials: set[str] = set()
    for token in name_tokens(patient.first_name, patient.last_name, patient.middle_name):
        initials.add(token[0])
        if token[0] in "ck":
            initials.update({"c", "k"})
        if token[0] in "fp":
            initials.update({"f", "p"})
    if not initials:
        return Patient.objects.none()
    q = Q()
    for ch in initials:
        q |= Q(first_name__istartswith=ch) | Q(last_name__istartswith=ch)
    return Patient.objects.filter(q, status__in=LIVE_STATUSES).exclude(pk=patient.pk)


def find_lookalikes(patient: Patient, *, user=None, ward_only: bool = False) -> list[LookalikeMatch]:
    """
    Return live patients whose names look or sound like `patient`'s, most similar first.

    Same-ward matches are always ranked above others because they are the highest risk.
    Clinical differences (diagnosis) are only included for patients `user` may access.
    """
    candidates = _candidate_queryset(patient)
    if ward_only:
        if not patient.hospital_ward:
            return []
        candidates = candidates.filter(hospital_ward=patient.hospital_ward)

    accessible_ids: set = set()
    if user is not None:
        from .access import authorized_patient_queryset, can_access_clinical_phi

        if can_access_clinical_phi(user):
            accessible_ids = set(authorized_patient_queryset(user).values_list("pk", flat=True))
            # The patient being viewed has already been access-checked by the caller.
            accessible_ids.add(patient.pk)
    include_this_clinical = patient.pk in accessible_ids

    matches: list[LookalikeMatch] = []
    for other in candidates:
        score = name_similarity(patient, other)
        if score < LOOKALIKE_THRESHOLD:
            continue
        can_view = other.pk in accessible_ids
        matches.append(
            LookalikeMatch(
                patient=other,
                score=score,
                same_ward=bool(patient.hospital_ward) and other.hospital_ward == patient.hospital_ward,
                can_view_clinical=can_view,
                differences=distinguishing_fields(patient, other, include_clinical=include_this_clinical and can_view),
            )
        )
    matches.sort(key=lambda m: (not m.same_ward, -m.score, m.patient.hospice_number))
    return matches


def lookalike_counts(patients) -> dict:
    """Map patient pk -> number of live look-alikes (for list badges)."""
    return {p.pk: len(find_lookalikes(p)) for p in patients}


# --- Positive identification --------------------------------------------------------------

IDENTITY_FIELD = "identity_check"
_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y")


def _parse_date(value: str) -> date | None:
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    return None


def _norm_id(value: str) -> str:
    return re.sub(r"[\s\-/]", "", value or "").upper()


def verify_identity_token(patient: Patient, token: str) -> bool:
    """True if `token` is the patient's hospital number, IP/OP number or exact date of birth."""
    token = (token or "").strip()
    if not token:
        return False
    norm = _norm_id(token)
    for ident in (patient.hospice_number, patient.ip_op_number):
        if ident and norm == _norm_id(ident):
            return True
    parsed = _parse_date(token)
    return bool(parsed and patient.date_of_birth and parsed == patient.date_of_birth)


def check_identity_gate(request, patient: Patient, lookalikes: list[LookalikeMatch]) -> str | None:
    """
    Enforce positive identification on POST when `patient` has look-alikes.

    Returns an error message, or None if the write may proceed. A successful confirmation
    is recorded in the immutable audit trail.
    """
    if not lookalikes:
        return None
    token = request.POST.get(IDENTITY_FIELD, "")
    if not verify_identity_token(patient, token):
        return (
            f"Positive identification required: {len(lookalikes)} other patient(s) have a similar name. "
            "Enter this patient's Hospital No., IP/OP No. or date of birth (DD/MM/YYYY) from their wristband."
        )
    from apps.audit.models import AuditAction
    from apps.audit.services import log_audit_event

    log_audit_event(
        action=AuditAction.VIEW,
        resource_type="PatientIdentityConfirmation",
        resource_id=str(patient.pk),
        summary=f"Positive ID confirmed for {patient.hospice_number} before writing record "
        f"({len(lookalikes)} look-alike patient(s))",
        user=request.user,
        request=request,
        metadata={"path": request.path, "lookalikes": [m.patient.hospice_number for m in lookalikes]},
    )
    return None


def identity_context(patient: Patient, user, *, lookalikes=None, error: str | None = None) -> dict:
    """Template context for `patients/partials/identity_gate.html`."""
    if lookalikes is None:
        lookalikes = find_lookalikes(patient, user=user)
    return {
        "lookalikes": lookalikes,
        "same_ward_lookalikes": [m for m in lookalikes if m.same_ward],
        "identity_error": error,
    }
