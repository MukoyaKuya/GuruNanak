# Guru Nanak Hospital HMS — API Quickstart Guide

The REST API provides clinical and operational endpoints under `/api/v1/` documented interactively via OpenAPI / Swagger.

---

## 1. Authentication & Session Initialization

The API uses secure Django Session Authentication with CSRF protection and role-based access scoping.

### Authenticating via HTTP Client
```bash
# 1. Fetch CSRF token and login cookie
curl -i -c cookies.txt -X POST http://localhost:8000/accounts/login/ \
  -H "Content-Type: application/x-www-form-urlencoded" \
  -d "username=doctor@gurunanakhospital.org&password=YourSecurePassword123!&csrfmiddlewaretoken=..."
```

---

## 2. API Endpoints Overview (API v1)

| Resource | Route | Supported Methods | Description |
| :--- | :--- | :--- | :--- |
| **Patients** | `/api/v1/patients/` | `GET`, `POST`, `PATCH` | Patient directory, demographics, and clinical summary. |
| **Referrals** | `/api/v1/referrals/` | `GET`, `POST`, `PATCH` | Intake referrals and conversion to active hospice cases. |
| **Care Plans** | `/api/v1/care-plans/` | `GET`, `POST`, `PATCH` | Multidisciplinary palliative care plans and goals. |
| **Encounters** | `/api/v1/encounters/` | `GET`, `POST` | Clinical visits (Home Visit, Daycare, Hospital, Inpatient). |
| **Assessments** | `/api/v1/assessments/` | `GET`, `POST`, `PATCH` | Comprehensive palliative assessments and ECOG scoring. |
| **Symptoms** | `/api/v1/symptoms/` | `GET`, `POST` | Edmonton Symptom Assessment System (ESAS) distress scoring. |
| **Medications** | `/api/v1/medications/` | `GET`, `POST`, `PATCH` | Prescriptions, posology, instructions, and holds. |
| **Appointments** | `/api/v1/appointments/` | `GET`, `POST`, `PATCH` | Clinical consultations and follow-up schedules. |

---

## 3. Worked Example (Python `requests`)

```python
import requests

BASE_URL = "http://localhost:8000"
session = requests.Session()

# 1. Obtain CSRF Cookie
session.get(f"{BASE_URL}/accounts/login/")
csrf_token = session.cookies.get("csrftoken")

# 2. Authenticate
login_resp = session.post(
    f"{BASE_URL}/accounts/login/",
    data={
        "username": "doctor@gurunanakhospital.org",
        "password": "DoctorPassword123!",
        "csrfmiddlewaretoken": csrf_token,
    },
    headers={"Referer": f"{BASE_URL}/accounts/login/"},
)

# 3. Query Authorized Patients
patients_resp = session.get(f"{BASE_URL}/api/v1/patients/")
patients = patients_resp.json()
print("Patients in Doctor Caseload:", [p["full_name"] for p in patients["results"]])

# 4. Record a Clinical Encounter
first_patient_id = patients["results"][0]["id"]
encounter_resp = session.post(
    f"{BASE_URL}/api/v1/encounters/",
    json={
        "patient": first_patient_id,
        "encounter_type": "HOME_VISIT",
        "clinical_notes": "Patient reports improved pain control on oral morphine. Wound dressings changed.",
        "plan": "Continue current regimen; review in 7 days.",
    },
    headers={"X-CSRFToken": session.cookies.get("csrftoken")},
)
print("Encounter Created:", encounter_resp.status_code, encounter_resp.json())
```

---

## 4. Interactive OpenAPI Documentation

When logged in as an authorized staff member:
- **Swagger UI**: `/api/docs/`
- **Redoc**: `/api/redoc/`
- **Raw OpenAPI 3 Schema**: `/api/schema/`
