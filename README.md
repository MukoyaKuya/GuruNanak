# Guru Nanak Hospital Management System (HMS)

This is a web-based clinical Electronic Medical Record (EMR) and operational platform engineered for Guru Nanak Hospital built for the ImpactLab Hackathon by 6Man Group.

---

## 🏛️ System Overview & Architecture

Guru Nanak Hospital Management System is built as a **modular monolith** optimized for clinical reliability, data integrity, and strict Protected Health Information (PHI) governance on a cPanel Python (Passenger WSGI) and Linux VPS stack.

- **Backend**: Django 5.2 (Python 3.12+), Django REST Framework 3.15, django-filter
- **Frontend**: Django Server-Side Templates + HTMX + CSP-safe Vanilla JS + Precompiled Tailwind CSS (Vendored offline bundles)
- **Database**: PostgreSQL (Production), MariaDB/MySQL, SQLite (Dev/Test) with engine-level triggers for medication safety
- **Security & RBAC**: Custom User with MFA (AES encrypted), Per-Request CSP Nonces, Branded Fail-Closed Error Pages
- **Async Tasks**: Celery 5.4 + Redis 7 (Eager in dev, background retried webhooks in prod)
- **API Documentation**: OpenAPI 3 with `drf-spectacular` (Swagger & Redoc)

Detailed architectural documentation is available in:
- [System Architecture & C4 Design](docs/ARCHITECTURE.md)
- [Security & Compliance Specification](docs/SECURITY.md)
- [Deployment Runbook & Process Guide](docs/DEPLOYMENT.md)
- [Developer Contributing Guide](docs/CONTRIBUTING.md)
- [REST API Quickstart Guide](docs/API_QUICKSTART.md)
- [Architecture Decision Records (ADRs)](docs/adr/)

---

## Quick Start (Local Development)

```bash
# 1. Clone repository
git clone https://github.com/MukoyaKuya/nairobihospice.git
cd nairobihospice

# 2. Set up virtual environment and install dependencies
python -m venv .venv
.venv\Scripts\activate      # On Windows (or 'source .venv/bin/activate' on Linux/macOS)
pip install -e ".[dev]"

# 3. Initialize environment configuration
copy .env.example .env      # On Windows (or 'cp .env.example .env' on Linux/macOS)

# 4. Run database migrations
python manage.py migrate

# 5. Seed realistic Kenyan hospice clinical demo dataset
python manage.py seed_hospice_data

# 6. Start local development server
python manage.py runserver
```

---

## Quality Assurance & Testing

Run all automated quality checks before submitting PRs:

```bash
# Run pytest test suite (160+ unit & contract tests)
pytest -v

# Run linting with Ruff
ruff check .

# Run type checks with Mypy
mypy apps api config

# Check Django system & migrations
python manage.py check
python manage.py makemigrations --check --dry-run
```

---

## API & Interactive Schema Documentation

When running locally with staff authentication:
- **Swagger UI**: `http://127.0.0.1:8000/api/docs/`
- **Redoc UI**: `http://127.0.0.1:8000/api/redoc/`
- **OpenAPI 3 Raw YAML**: `http://127.0.0.1:8000/api/schema/`
