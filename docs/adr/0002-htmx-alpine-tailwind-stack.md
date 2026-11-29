# ADR 0002: Server-Driven Frontend with HTMX, CSP-Safe Vanilla JS, and Precompiled Tailwind CSS

## Status
Accepted (Updated: Precompiled Tailwind, Alpine.js Removed & Zero 'unsafe-eval' / Nonce-Only CSP)

## Context
A clinical Electronic Medical Record (EMR) needs rich interactivity (instant typeahead patient searching, partial table sorting, real-time unread badges, modal workflows) without the fragility, heavy bundle size, and build complexity of a separate JavaScript Single Page Application (SPA). Furthermore, handling Protected Health Information (PHI) requires eliminating runtime JavaScript JIT compilers, expression evaluators, and `'unsafe-eval'` from Content Security Policy headers.

## Decision
We adopted **Server-Side Django Templates + HTMX + CSP-Safe Vanilla JS + Precompiled Static Tailwind CSS**:

1. **HTMX**: Handles partial page updates (e.g. searching patients swaps table rows without full page reload) while retaining server-side Django template rendering and RBAC field filtering.
2. **CSP-Safe Vanilla JS Event Delegation**: Micro-interactivity (modals, dropdowns, flash dismissal, confirmations, notification polling) is handled via delegated `data-*` listeners in `static/js/pcms-ui.js` rather than Alpine.js expression evaluation.
3. **Precompiled Static Tailwind CSS**: Tailwind is precompiled into a minified static bundle (`static/css/tailwind.min.css`, ~86 KB) scanning all Django templates. The runtime Play JIT compiler script and Alpine.js bundle have been completely removed.
4. **Zero 'unsafe-eval' CSP**: Dropped `'unsafe-eval'` completely from `script-src`, strictly enforcing per-request cryptographic nonces and CSP violation telemetry (`/api/v1/csp-report/`).
5. **Vendored Offline Assets**: All frontend bundles (`htmx-1.9.12.min.js`, `chartjs-4.4.9.umd.min.js`, `lucide-0.454.0.umd.min.js`) are vendored locally in `static/vendor/` to eliminate runtime third-party CDN dependencies.

## Consequences
- **Positive**: Hardened XSS immunity, zero `'unsafe-eval'` permissions, smaller network footprint (86 KB CSS vs 451 KB JS JIT), no Node.js runtime required in production.
- **Negative**: Template styling changes require running the Tailwind build step (`npx tailwindcss -i static/css/input.css -o static/css/tailwind.min.css --minify`).
