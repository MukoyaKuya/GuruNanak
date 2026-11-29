# Contributing to Guru Nanak Hospital HMS

Welcome! This guide explains how to set up the development environment, run automated quality checks, and submit code changes.

---

## 1. Prerequisites

- **Python**: Version `3.12+`
- **Package & Environment Manager**: `uv` or standard virtual environment (`python -m venv .venv`)
- **Node.js**: Version `20+` (Required only for Playwright E2E browser tests)
- **Database**: SQLite (default for development/testing) or PostgreSQL

---

## 2. Local Environment Setup

```bash
# Clone the repository
git clone https://github.com/MukoyaKuya/nairobihospice.git
cd nairobihospice

# Create virtual environment and install dependencies with development tools
python -m venv .venv
.venv\Scripts\activate          # On Windows
# source .venv/bin/activate     # On Linux / macOS

# Install dependencies in editable mode
pip install -e ".[dev]"

# Set up local environment variables
copy .env.example .env          # On Windows
# cp .env.example .env          # On Linux / macOS

# Apply database migrations
python manage.py migrate

# Seed realistic Kenyan hospice demo data
python manage.py seed_hospice_data

# Start local development server
python manage.py runserver
```

---

## 3. Running Quality Assurance Gates

All commits and pull requests must satisfy the automated quality gates before merge:

### A. Run Automated Unit & Integration Tests
```bash
pytest -v
```

### B. Run Test Coverage Check (75% minimum threshold)
```bash
pytest --cov=apps --cov=api --cov-report=term-missing --cov-fail-under=75
```

### C. Run Code Linter (Ruff)
```bash
ruff check .
```

### D. Run Type Checker (Mypy)
```bash
mypy apps api config
```

### E. Run Django System & Migration Checks
```bash
python manage.py check
python manage.py makemigrations --check --dry-run
```

### F. Validate OpenAPI Schema
```bash
python manage.py spectacular --file schema.yml --validate
```

---

## 4. End-to-End (E2E) Browser Testing with Playwright

```bash
cd e2e
npm install
npx playwright install --with-deps chromium
npx playwright test
```

---

## 5. Coding & Security Guidelines

- **Never bypass `authorized_patient_queryset(user)`**: All patient data retrieval in clinical views must be scoped to the authenticated user's assigned caseload.
- **Never expose `private_media/` directly**: Photos and clinical documents must be streamed through authenticated Django views with non-cacheable security headers.
- **Maintain CQRS-Lite separation**:
  - Pure queries in `selectors.py`
  - Atomic mutations and audit logs in `services.py`
  - Canonical permission checks in `apps.core.policies` or `access.py`
- **Do not commit raw secrets**: All production configuration is driven by environment variables with fail-closed startup validation.
