from django import forms

from apps.accounts.models import StaffProfile

from .models import LeaveRequest, ShiftAssignment, ShiftTemplate, StaffCredential

HOSPITAL_DEPARTMENTS = [
    ("Emergency & Trauma (24/7)", "Emergency & Trauma (24/7)"),
    ("Outpatient & General Clinic", "Outpatient & General Clinic"),
    ("Internal Medicine & Cardiology", "Internal Medicine & Cardiology"),
    ("Maternity, Obstetrics & Gynaecology", "Maternity, Obstetrics & Gynaecology"),
    ("Paediatrics & Child Health", "Paediatrics & Child Health"),
    ("Surgery & Orthopaedics Ward", "Surgery & Orthopaedics Ward"),
    ("Hospital Pharmacy & Dispensary", "Hospital Pharmacy & Dispensary"),
    ("Reception & Patient Intake", "Reception & Patient Intake"),
    ("Psychosocial & Counselling Unit", "Psychosocial & Counselling Unit"),
    ("Operations & Administration", "Operations & Administration"),
]

INPUT_CLS = (
    "w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 "
    "focus:border-[#0528E3] focus:bg-white focus:outline-none transition"
)


class ShiftAssignmentForm(forms.ModelForm):
    department = forms.ChoiceField(choices=HOSPITAL_DEPARTMENTS, widget=forms.Select(attrs={"class": INPUT_CLS}))

    class Meta:
        model = ShiftAssignment
        fields = ["staff_profile", "shift_template", "shift_date", "department", "notes"]
        widgets = {
            "staff_profile": forms.Select(attrs={"class": INPUT_CLS}),
            "shift_template": forms.Select(attrs={"class": INPUT_CLS}),
            "shift_date": forms.DateInput(attrs={"type": "date", "class": INPUT_CLS}),
            "notes": forms.Textarea(attrs={"rows": 2, "class": INPUT_CLS, "placeholder": "Optional duty handover note..."}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["staff_profile"].queryset = StaffProfile.objects.select_related("user").filter(user__is_active=True)
        self.fields["shift_template"].queryset = ShiftTemplate.objects.filter(is_active=True)


class LeaveRequestForm(forms.ModelForm):
    class Meta:
        model = LeaveRequest
        fields = ["leave_type", "start_date", "end_date", "relief_staff", "reason"]
        widgets = {
            "leave_type": forms.Select(attrs={"class": INPUT_CLS}),
            "start_date": forms.DateInput(attrs={"type": "date", "class": INPUT_CLS}),
            "end_date": forms.DateInput(attrs={"type": "date", "class": INPUT_CLS}),
            "relief_staff": forms.Select(attrs={"class": INPUT_CLS}),
            "reason": forms.Textarea(
                attrs={"rows": 3, "class": INPUT_CLS, "placeholder": "State reason for leave and any handover details..."}
            ),
        }

    def __init__(self, *args, current_staff_profile=None, **kwargs):
        super().__init__(*args, **kwargs)
        qs = StaffProfile.objects.select_related("user").filter(user__is_active=True)
        if current_staff_profile is not None:
            qs = qs.exclude(id=current_staff_profile.id)
        self.fields["relief_staff"].queryset = qs
        self.fields["relief_staff"].required = False
        self.fields["relief_staff"].empty_label = "— Optional relief colleague —"


class StaffCredentialForm(forms.ModelForm):
    class Meta:
        model = StaffCredential
        fields = ["staff_profile", "credential_type", "issuing_body", "license_number", "issue_date", "expiry_date", "notes"]
        widgets = {
            "staff_profile": forms.Select(attrs={"class": INPUT_CLS}),
            "credential_type": forms.Select(attrs={"class": INPUT_CLS}),
            "issuing_body": forms.TextInput(
                attrs={"class": INPUT_CLS, "placeholder": "e.g. KMPDC, Nursing Council of Kenya, PPB"}
            ),
            "license_number": forms.TextInput(attrs={"class": INPUT_CLS, "placeholder": "e.g. KMPDC/2026/08412"}),
            "issue_date": forms.DateInput(attrs={"type": "date", "class": INPUT_CLS}),
            "expiry_date": forms.DateInput(attrs={"type": "date", "class": INPUT_CLS}),
            "notes": forms.Textarea(attrs={"rows": 2, "class": INPUT_CLS, "placeholder": "Renewal status or remarks..."}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["staff_profile"].queryset = StaffProfile.objects.select_related("user").filter(user__is_active=True)
