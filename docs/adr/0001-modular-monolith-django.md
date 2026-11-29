# ADR 0001: Modular Monolith Architecture on Django

## Status
Accepted

## Context
Guru Nanak Hospital is a specialized palliative care organization serving patients across Nairobi and surrounding counties with an active multidisciplinary team of ~50 clinicians, nurses, social workers, pharmacists, and administrative staff. The application requires high operational reliability, strict Protected Health Information (PHI) governance, low operational overhead on cPanel/Passenger WSGI hosting, and transactional consistency across clinical and inventory domains.

## Decision
We chose a **Modular Monolith architecture built on Django 5.2** rather than microservices or distributed systems.

1. **Single Deployment Unit**: Runs cleanly on standard HostPinnacle / cPanel Python or VPS environments without requiring Kubernetes or container orchestration.
2. **Domain Boundaries**: Organized into 15 focused domain applications with CQRS-lite layers (`selectors.py`, `services.py`, `access.py`).
3. **Transactional Guarantees**: Allows atomic cross-domain transactions (e.g. creating encounters, updating care plans, and recording pharmacy stock deductions in a single database transaction).

## Consequences
- **Positive**: Low deployment complexity, zero distributed latency, simplified database backups and restores, strong referential integrity.
- **Negative**: Requires shared kernel (`apps/core`) discipline to avoid tight coupling and circular dependencies between domain applications.
