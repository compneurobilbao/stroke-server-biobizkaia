---
name: qa
description: Guide for tests and test data (pytest, step reference tests, Vitest, Playwright, synthetic fixtures). Use when adding or changing tests.
---

# QA

- `docs/testing.md` lists the tests and how to run them. Backend/worker/executor/contract/fixture tests in `tests/` (`make test`); step SDK and step tests in `steps/` (`make test-steps`, own virtualenv); frontend tests with Vitest (`npm test`); PostgreSQL-marked tests run in CI.
- Test data: synthetic fixtures from `fixtures/` (`python -m fixtures.generate`, deterministic) or public de-identified data with a redistributable licence. Never patient data. End-to-end tests are the Playwright projects of `frontend/e2e/` (`mocked`, and `real-stack` against the Compose stack in CI; docs/testing.md).
- Test what has value: API flows and permission boundaries, validation, cancellation, failure and timeout paths, contract compliance, golden files for reports.
- Avoid fragile suites; tests must be deterministic (fixed seeds).
- CI is the source of truth; report real results only.
