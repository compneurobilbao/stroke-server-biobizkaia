# Testing

Current tests (the main areas; every file is under `tests/`):

- API healthcheck, correct and incorrect login, the error code of unauthenticated requests and endpoint protection for unauthenticated users (`test_api.py`, `test_api_v1.py`).
- `admin`/`researcher` permissions, user creation, quota edits and soft deletion of users, notification preferences, listing and marking of one's own notifications, and the audit of login with the acting user (`test_api.py`).
- admin dashboard over cases and runs (`cases_by_status`, `step_runs_by_status`, `recent_failed_steps`, storage) and its blocking for `researcher` (`test_api.py`).
- retention dry run and execution over cases, and the CLI refusing `--execute` while retention is disabled (`test_api.py`).
- the removed legacy endpoints (`/api/studies...`, `/api/share/{token}/pdf`) are gone from the routes and the OpenAPI schema and send no deprecation headers (`test_api.py`).
- the v1 case and run API: case lifecycle and metadata privacy, input upload, replacement, download and validation, upload size limit, per-user quota over inputs and artefacts, run creation and its refusals, one active run per case, cancellation of queued and running runs, resume and retry, step logs, owner-only access (`test_api_v1*.py`, `test_run_plans.py`).
- the orchestrator and the executors: slot order, conditional branches, failures and resume, contract violations, cancellation, leases and crash recovery, bundle resolution; the subprocess executor's timeout, cancellation of the whole process group and clean environment (`test_orchestrator.py`, `test_executors.py`, `test_docker_executor*.py`).
- the case store and BIDS layout of inputs and step derivatives, checksums and safe deletion (`test_bids.py`).
- SMTP with STARTTLS before authentication (`test_notifications.py`).
- sign-in throttling, the signing-key check and the deployment hardening of Compose, Redis and the reverse proxy (`test_security_hardening.py`, `test_deploy_wiring.py`).
- `python -m app.cli.purge_legacy_cases` (`test_purge_legacy_cases.py`): the dry run lists and changes nothing, `--yes` deletes the cases back-filled from the removed legacy studies flow (and any case with a legacy run) with their rows and files and keeps v1 cases, a second pass is idempotent, and a directory that cannot be removed does not stop the others, is reported (exit status 1) and is removed by a rerun.
- migrations on PostgreSQL (`test_migrations_postgres.py`): upgrade, downgrade and re-upgrade of the whole chain, a single head, the back-fills of 0011 to 0013, and migration 0014 (`0014_drop_legacy`): it drops the legacy tables and columns, keeps the back-filled cases, redacts upload file names in legacy audit events and notification texts, its downgrade recreates the empty structure, and the purge command works on a database migrated to it.
- run provenance as W3C PROV (`tests/test_prov_export.py`): PROV-O mapping of the contract's example run records, every digest of the record as an entity identifier, bundle licence and citation from the registry, access rules of `GET /api/v1/runs/{id}/provenance/prov` (docs/provenance.md).
- citation metadata (`tests/test_citation_metadata.py`): `CITATION.cff` and `codemeta.json` valid against the offline subset schemas in `tests/schemas/`, version equal to the platform version (`backend/app/main.py`, `frontend/package.json`), the lab as the only author.
- COGNET concepts to Cognitive Atlas (`tests/test_cognitive_atlas_mapping.py`): the optional mapping table lists every concept and maps only by exact name.

Run:

```bash
make test
```

Python lint:

```bash
make lint
```

Frontend validation:

```bash
cd frontend
npm install
npm run lint
```

The frontend lint uses `frontend/eslint.config.js`, compatible with ESLint 9. `package-lock.json` must be kept up to date when frontend dependencies change.

The build is not run automatically by project decision. If the frontend bundle needs to be checked manually, use `npm run build` from `frontend/`; if Docker/Nginx is used, rebuild with `make frontend-rebuild`.

## Continuous integration

GitHub Actions (`.github/workflows/ci.yml`) runs on every pull request and on pushes to `develop` and `main`. The jobs are:

- `backend`: `make lint` (ruff) and `make test` (pytest). The suite uses SQLite and in-memory Celery, so no Postgres or Redis service is needed (the PostgreSQL runs are the `tests-postgres` job).
- `migrations-postgres`: starts a `postgres:16-alpine` service container (same major version as `docker-compose.yml`), runs `alembic upgrade head`, `alembic downgrade base` and `alembic upgrade head` again from `backend/`, publishes the output in the job summary, then runs `pytest tests -m postgres`. Tests that need PostgreSQL carry the `postgres` marker and read the connection URL from `TEST_POSTGRES_URL`; without that variable they are skipped, so `make test` stays SQLite-only. New migration tests go in `tests/test_migrations_postgres.py` (or other tests with the marker) and run in this job. To run locally, start any PostgreSQL 16 instance and `export TEST_POSTGRES_URL=postgresql+psycopg://user:pass@localhost:5432/db`; the tests reset the `public` schema, so use a scratch database.
- `tests-postgres`: runs `tests/test_api_v1.py`, `tests/test_api_v1_hardening.py`, `tests/test_api_v1_origin.py`, `tests/test_api_v1_batch.py`, `tests/test_api_v1_plans.py`, `tests/test_orchestrator.py`, `tests/test_api.py`, `tests/test_security_hardening.py`, `tests/test_purge_legacy_cases.py`, `tests/test_data_model.py`, `tests/test_bundles.py`, `tests/test_seed_implementations.py` and `tests/test_postgres_concurrency.py` against a `postgres:16-alpine` service with `TEST_DB=postgres`. The same files run on SQLite in `make test` (fast path); only the database behind them changes. See "Running the suites on PostgreSQL" below.
- `bids-validator`: `tests/test_bids.py` writes a synthetic case tree (raw inputs from `fixtures/`, two step derivatives, run provenance) to `BIDS_TREE_EXPORT`; the job then runs the pinned BIDS validator (JSR `@bids/validator`, version in the job's `BIDS_VALIDATOR_VERSION`, run with a pinned Deno) on the raw dataset and on every derivative dataset. The standard has no CT datatype and no `statmap`, `qc` or `report` suffixes, so the case store lists such files in each dataset's `.bidsignore` (card F0-17, `backend/app/services/bids.py`); everything else is validated. Locally: `BIDS_TREE_EXPORT=/tmp/bids PYTHONPATH=.:backend pytest tests/test_bids.py -k test_export_tree_for_bids_validator`, then `deno run -A jsr:@bids/validator@<version> <dataset>`.
- `frontend`: `npm ci`, `npm run lint` and `npm run build` in `frontend/`.
- `frontend-e2e` ("Frontend Playwright (mocked API)"): the Playwright `mocked` project of `frontend/e2e/mocked/` against the built frontend, with every `/api` request answered in the browser (seconds, no backend). See "Frontend end-to-end tests" below.
- `repo-checks`: `make check-docs` and `make check-secrets`.
- `gitleaks`: scan of the full git history with a pinned gitleaks release binary (checksum verified) and `.gitleaks.toml`.
- `docker-build`: builds the backend, frontend and worker images without pushing.

The step SDK and template tests (`steps/`) are not part of `make test`: they use their own pinned dependencies (`steps/sdk/requirements-image.txt`, e.g. a different numpy pin than `backend/requirements.txt`) and need the SDK installed. Run them with `make test-steps` in a separate virtualenv; CI runs them in `.github/workflows/steps.yml`. Synthetic fixtures are already checked by `tests/test_fixtures.py`, which `make test` collects.

`.github/workflows/synthetic-stack.yml` (job `synthetic-stack`; pull requests that touch `scripts/dev/`, `docs/getting-started-synthetic.md`, the `Makefile`, the Compose files or `scripts/e2e/real_stack.sh`, a weekly schedule and manual runs) starts the local synthetic stack of [getting-started-synthetic.md](getting-started-synthetic.md) from a clean checkout with `scripts/dev/synthetic_stack.sh up` (published step images, nothing built for the steps), runs `scripts/dev/synthetic_smoke.py` (two analyses through the HTTP API, each must succeed with a report PDF), checks that a second `up` is idempotent, then `down` and `clean`.

All of these can be reproduced locally with the make targets above. Third-party actions are pinned to exact versions.

## Running the suites on PostgreSQL

SQLite does not enforce foreign keys or `SELECT ... FOR UPDATE`, so a suite that passes there can still hide an insert-order bug or a missing lock. Tests that need a database build it through `tests/pgdb.py` (`new_engine(tmp_path, name)`), which has two modes:

- default: a SQLite file under `tmp_path`, built with `Base.metadata.create_all` (fast, no services);
- `TEST_DB=postgres` with `TEST_POSTGRES_URL` pointing at a server where the user may create databases: the first call of the pytest process creates a template database and runs `alembic upgrade head` on it, so the schema is the production one (constraints, partial unique indexes, foreign keys); every test then gets its own database cloned with `CREATE DATABASE ... TEMPLATE`, and `tests/conftest.py` drops it after the test and the template at the end of the session. Commits made by the code under test therefore never leak between tests, and several sessions can work on the same database.

Locally (any PostgreSQL 16, for example `docker run --rm -e POSTGRES_PASSWORD=p -p 5432:5432 postgres:16-alpine`):

```bash
export TEST_DB=postgres TEST_POSTGRES_URL=postgresql+psycopg://postgres:p@localhost:5432/postgres
PYTHONPATH=.:backend pytest tests/test_api_v1.py tests/test_api_v1_hardening.py tests/test_api_v1_origin.py tests/test_api_v1_batch.py tests/test_api_v1_plans.py tests/test_orchestrator.py   tests/test_api.py tests/test_security_hardening.py tests/test_purge_legacy_cases.py tests/test_data_model.py tests/test_bundles.py   tests/test_seed_implementations.py tests/test_postgres_concurrency.py
```

New tests that open their own engine should use `pgdb.new_engine` rather than `create_engine("sqlite:///...")` so they can run in both modes; add their file to the `tests-postgres` job when the behaviour depends on constraints or locks. Do not rely in a test on SQLite leniency (random foreign key values, ids of rows that do not exist).

`tests/test_postgres_concurrency.py` (skipped unless `TEST_DB=postgres`) runs real concurrent requests against the v1 locks (`lock_case`, `lock_user`): a gate pauses the first request right after it took its row lock, the second request is started and must block on it (checked through `pg_stat_activity`), then both outcomes are asserted. Scenarios: upload vs run creation (both orders), delete vs run creation (both orders), two uploads of one owner against the quota (gated and ungated), the lock itself with `lock_timeout`, and an audit-row check of every v1 write (each `audit_events` row references rows that exist, which PostgreSQL enforces and SQLite does not).

## Frontend end-to-end tests (Playwright)

`frontend/e2e/` holds the browser tests of the case wizard and the run page (cards F0-31 and F0-31a); `@playwright/test` is pinned in `frontend/package.json` and the lockfile. `frontend/playwright.config.ts` defines two projects:

- `mocked` (`e2e/mocked/`): the API is mocked in the browser from `docs/api/openapi-v1.json`; the job `frontend-e2e` of `ci.yml` runs it on every pull request. It stays a separate, fast job because it needs no images and no stack, and it checks things the real stack cannot produce on demand (failed, canceled and retried runs, slot states, request bodies). Locally: `cd frontend && npm ci && npx playwright install chromium && npm run build && npx playwright test --project=mocked`.
- `real-stack` (`e2e/real/`, only when `E2E_REAL_STACK=1`): the same wizard against the real Docker Compose stack, nothing mocked. The workflow `.github/workflows/e2e-real-stack.yml` (job `e2e-real-stack`; runs on pull requests and pushes that touch the frontend, backend, workers, orchestrator, pipelines, steps, contracts, fixtures, infra, Compose files or `scripts/e2e/`) builds the steps as `e2e-stroke-lnm.yml` does (this repository's steps and the external ones at the commits pinned in `pipelines/stroke-lnm/registry.yaml`, pushed to a throwaway registry for digests), mounts the materialised pipeline, the step manifests read from the images and the toy bundles through `./data/e2e`, starts `docker compose --profile pipelines up` (postgres, redis, api, frontend, reverse proxy, pipeline-worker, beat and the socket proxy, with the docker executor and `DOCKER_EXECUTOR_HOST_PATH_MAP`), registers the bundles, runs `seed_implementations --profile ci`, creates a throwaway admin and researcher with credentials generated in the job (masked, never committed), and runs Playwright through the reverse proxy, logging in through the form. The helper steps are in `scripts/e2e/real_stack.sh` (test only; it overwrites `.env`).

What the real-stack specs assert:

- MNI-mask mode, default implementations: the slot selector shows the `ci` defaults (functional disconnection is the stub), the run reaches `succeeded`, normalisation is skipped, every other slot succeeded, the artefact list holds the tract table, the synthetic functional-disconnection map and the report, the PDF report downloads and starts with `%PDF-`, and a step log is readable.
- MNI-mask mode with `report` set to `research-report-es`: only that choice is sent, the run records it as chosen by the user, and it succeeds.
- CT mode: the CT reference case (built in the job from a public head CT template, never committed) runs through the real normalisation step (`ct-lesion-to-mni152`, mounted in the `ci` and `deployment` profiles) and the same steps as above to a finished run; the normalisation slot is `succeeded` and not a stub.

On failure the job uploads the Playwright report and traces (they contain what the browser typed; the credentials exist only on that runner) and the Compose logs. A run of the real steps takes a few minutes on top of the image builds, which dominate the job time; the Docker layers are not cached between runs.
