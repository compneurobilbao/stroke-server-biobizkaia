# Tests

This folder contains the automated tests of the API, the orchestrator, the executors, the case store and the deployment wiring. `docs/testing.md` lists what they cover and how CI runs them.

## Responsibility

- Verify local authentication, roles and per-owner permissions.
- Verify the v1 case and run API: input upload and validation, quotas, run creation, cancellation, resume and retry, logs and downloads.
- Verify the admin dashboard over cases and runs and its blocking for `researcher`.
- Verify notifications, notification preferences and retention.
- Verify the orchestrator and the executors (success, rejection, failure, timeout, cancellation, recovery) without real neuroimaging tools.
- Verify the case store and BIDS layout.
- Verify the migrations on PostgreSQL and the purge of cases left by the removed legacy studies flow.

## Code Layout

- `conftest.py`: configures pytest fixtures, a temporary SQLite database and the FastAPI client.
- `pgdb.py`: builds the test database (SQLite by default, PostgreSQL with `TEST_DB=postgres`).
- `case_rows.py`: helper that inserts case, run and step rows for tests.
- `test_api.py`: tests auth, users, quotas, notifications, the admin dashboard, retention and that the legacy endpoints are gone.
- `test_api_v1*.py`, `test_run_plans.py`: test the versioned case and run API.
- `test_orchestrator.py`, `test_executors.py`, `test_docker_executor*.py`: test the orchestrator and the executors.
- `test_bids.py`: tests the case store, BIDS layout and safe deletion.
- `test_notifications.py`: tests SMTP delivery details, including STARTTLS before authentication.
- `test_migrations_postgres.py`: tests the migrations on PostgreSQL, including `0014_drop_legacy`.
- `test_purge_legacy_cases.py`: tests `python -m app.cli.purge_legacy_cases`.

## Running

```bash
make test
```

If run outside a container, first install the dependencies from `backend/requirements.txt`.
