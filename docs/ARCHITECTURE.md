# Guru Nanak Hospital HMS — System Architecture

A production-grade Django 5.2 modular monolith for palliative care, security-hardened for Protected Health Information (PHI) handling on a HostPinnacle / cPanel Python (Passenger WSGI) and Linux VPS deployment stack.

---

## 1. High-Level System Architecture (C4 Context & Containers)

```mermaid
graph TD
    Client["Browser / Mobile Client<br>(Doctor, Nurse, Pharmacist, Receptionist, Manager)"]
    Admin["System Administrator / Auditor"]
    
    subgraph PCMS["Guru Nanak Hospital HMS System Boundary"]
        ReverseProxy["Web Server / Passenger WSGI<br>(TLS 1.3, CSP Nonce Injection, Secure Headers)"]
        
        subgraph DjangoApp["Django Modular Monolith Core"]
            AuthMiddleware["Auth & Privileged MFA Middleware"]
            AuditEngine["Immutable Audit Event Logger (AuditEvent)"]
            
            subgraph DomainApps["Domain Apps (CQRS-lite)"]
                Core["apps.core (Canonical Policies & Helpers)"]
                Accounts["apps.accounts (Identity & Staff Roles)"]
                Patients["apps.patients (Patient Demographics & Photos)"]
                Referrals["apps.referrals (Intake & Conversion)"]
                Care["apps.care (Care Plans & Goals)"]
                Encounters["apps.encounters (Clinical Notes)"]
                Assessments["apps.assessments (Standardized Assessments)"]
                Symptoms["apps.symptoms (ESAS Distress Scoring)"]
                Medications["apps.medications (Prescriptions & Posology)"]
                Appointments["apps.appointments (Scheduling & Rota)"]
                Operations["apps.operations (Pharmacy Dispense & Invoices)"]
                Documents["apps.documents (Private Clinical Docs & Malware Scan)"]
                Notifications["apps.notifications (Alerts & Webhooks)"]
                Reporting["apps.reporting (Clinical & Ops Analytics)"]
            end
            
            REST_API["DRF API v1 (/api/v1/ - 8 ViewSets)"]
        end
        
        DB[("Relational Database<br>PostgreSQL / MariaDB / SQLite<br>(DB Triggers & Integrity Constraints)")]
        PrivateMedia[("Private Media Storage<br>/private_media/<br>(Authorized Streaming Endpoint Only)")]
        RedisCache[("Redis Cache & Celery Broker<br>(Rate Limiting & Session / Job Queue)")]
    end
    
    Client -->|HTTPS / Session Auth + MFA| ReverseProxy
    Admin -->|HTTPS / Admin Portal| ReverseProxy
    ReverseProxy --> AuthMiddleware
    AuthMiddleware --> AuditEngine
    AuditEngine --> DomainApps
    DomainApps --> DB
    DomainApps --> RedisCache
    DomainApps --> PrivateMedia
    DomainApps --> REST_API
```

---

## 2. Component Design & CQRS-Lite Pattern

Each domain application adheres strictly to the CQRS-lite three-file pattern:

| Layer | File | Responsibility |
| :--- | :--- | :--- |
| **Policies & RBAC** | `apps/core/policies.py` / `access.py` | Granular permission predicates (e.g. `can_access_clinical_phi`, `can_prescribe`). Pure functions; no side-effects. |
| **Query Engine (Read)** | `selectors.py` | QuerySet builders, filtering, PHI field stripping, and caseload scoping (`authorized_patient_queryset`). |
| **Mutation Engine (Write)** | `services.py` | Business invariant enforcement, atomic transactional writes, and immutable audit event emissions. |
| **Presentation (Glue)** | `views.py` / `api/v1/` | Thin views consuming selectors and services; handles HTMX swaps and DRF responses. |

---

## 3. Data Integrity & Database-Level Invariants

Critical clinical invariants are enforced directly within the database engine to protect against application-level bypass or manual batch updates:

```mermaid
sequenceDiagram
    autonumber
    actor Clinician as Doctor / Clinical Officer
    actor Pharmacist as Pharmacy Staff
    participant PCMS as PCMS Application Layer
    participant DB as Database Engine (Triggers)

    Clinician->>PCMS: Prescribes MedicationStatement for Patient A
    PCMS->>DB: INSERT into medications_medicationstatement (patient_id = A)
    DB-->>PCMS: OK (MedicationStatement UUID)

    Pharmacist->>PCMS: Dispenses StockItem to Patient B with Rx of Patient A (Tamper Attempt)
    PCMS->>DB: INSERT into operations_stockmovement (patient_id = B, rx_id = Rx_A)
    DB->>DB: Trigger: check_dispense_patient_rx_match
    Note over DB: Patient mismatch detected!<br>Rx_A.patient_id (A) != movement.patient_id (B)
    DB-->>PCMS: ABORT / RAISE EXCEPTION: 'Medication statement does not belong to the dispensed patient'
    PCMS-->>Pharmacist: 400 Bad Request / Transaction Rollback
```

---

## 4. Protected Health Information (PHI) Security Model

1. **Granular RBAC**: 6 operational and clinical roles:
   - `Doctor / Clinical Officer`
   - `Palliative Care Nurse`
   - `Social Worker / Counsellor`
   - `Pharmacist` (Restricted: Scoped to dispensing, no clinical diagnoses)
   - `Receptionist` (Restricted: Demographic intake only, clinical reasons scrubbed)
   - `Manager / Administrator` (Operational reporting, management dashboard)

2. **Zero Direct Web-Server Access to Private Media**:
   Patient photos and clinical documents live under `private_media/` outside the web root. Files are served exclusively via authorized streaming endpoints verifying user role and patient assignment with `Cache-Control: private, no-store` and `X-Content-Type-Options: nosniff`.

3. **MFA Key Decoupling**:
   MFA TOTP secrets are encrypted at rest using AES-128-CBC / Fernet. Decoupled via `PCMS_MFA_ENCRYPTION_KEY` / `MFA_FERNET_KEY` supporting graceful multi-key rotation without breaking existing user TOTP tokens when `DJANGO_SECRET_KEY` is rotated.

4. **Immutable Audit Trail**:
   All read and write access to clinical records produces immutable `AuditEvent` records tagged with per-request correlation UUIDs (`X-Request-ID`), client IP, user agent, and action classification.
