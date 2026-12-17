# Developer Manual

## Local Environment

The quickest way to a working stack with real analyses on synthetic data is `make synthetic-up` ([getting-started-synthetic.md](getting-started-synthetic.md)). A plain stack configured by hand:

```bash
cp .env.example .env
sed -i "s/^AUTH_SECRET_KEY=.*/AUTH_SECRET_KEY=$(openssl rand -hex 32)/" .env  # the API refuses the placeholder key
make up
make test
```

The meaning of each `.env` variable is documented in `docs/configuration.md`.

## Branches

- `develop` is the development branch: branch from it (one branch per card) and open pull requests against it.
- `main` is production: the lab instance runs it. A release merges `develop` into `main` (after CI is green and with the owner's approval); nothing else lands on `main`.
- `old` holds the historical master's thesis prototype. It is not maintained.

CI (`.github/workflows/ci.yml` and the other workflows) runs on pull requests and on pushes to both `develop` and `main`.

## Backend

- FastAPI in `backend/app`.
- Models in `backend/app/models`.
- Pydantic schemas in `backend/app/schemas`.
- Alembic migrations in `backend/alembic`.
- The `GET /api/admin/dashboard` endpoint aggregates operational state for admins without touching the processing flow.

## Worker

- Celery in `worker/`; the pipeline orchestrator and executors in `orchestrator/` (docs/processing-pipeline.md).
- Do not add image analysis or medical interpretation to the worker or the API: processing tools are steps under the step contract (`docs/contracts/`, `steps/`).
- `worker/Dockerfile` is the only worker image (slim, no processor). The legacy `processor_adapter/`, `external_processor/` and `worker/Dockerfile.compneuro` were removed in LEGACY-01.

## Case Store (BIDS)

- `backend/app/services/bids.py` implements the case store: BIDS raw dataset per case, one derivative dataset per step and run, run provenance and checksums.
- The BIDS subject label is the platform-generated `Case.subject_label`; no user-chosen file name is stored.

## Frontend

- React/Vite in `frontend/`.
- Simple, clear UI in English and Spanish (`src/i18n/`) with no medical review flows that are not implemented.
- Install dependencies with `npm install` from `frontend/`; `package-lock.json` pins the resolved versions for reproducibility.
- Validate frontend changes with `npm run lint`; the configuration lives in `frontend/eslint.config.js` and uses the ESLint 9 flat config format.
- If deployed with Docker/Nginx and the frontend changes, rebuild the container with `make frontend-rebuild`.

## Conventions

- Conventional Commits.
- Update tests on functional changes.
- Update docs if architecture, API, deployment or processing flow change.
- Document frontend tooling changes when they affect installation, lint or component structure.

## Basic Multi-User Support

The platform includes local login with JWT, `admin`/`researcher` roles, a per-case owner and lists filtered by permissions.

Main points:

- `backend/app/models/user.py`: `User` model, roles and the `system` user.
- `backend/app/services/auth.py`: PBKDF2 hashing, JWT, current-user and admin dependencies.
- `backend/app/cli/create_admin.py`: creation or update of the initial admin.
- `backend/app/cli/retention.py`: dry run and explicit execution of case retention.
- `backend/app/cli/purge_legacy_cases.py`: dry run and explicit deletion of the cases left by the removed legacy studies flow (docs/deployment.md).
- `backend/alembic/versions/0004_multiuser_auth.py`: `users` table, `owner_user_id` and `actor_user_id`.
- `frontend/src/features/`: login, cases and runs, notifications and administration.

Create the first admin:

```bash
make create-admin EMAIL=admin@example.org
```

Runs can be canceled and resumed; step logs are available per attempt. The admin dashboard shows the queue of step attempts, storage, services, users and cases by status. Backup and restore, notifications, per-user quotas and retention via CLI are available. Batch upload (one case per file) is available in the web interface (UPLOAD-01, docs/api.md).

Minimum expected permissions:

- `admin`: can see all cases, manage users and access the administrative view.
- `researcher`: can create, list, view and download only their own cases.
- Unauthenticated user: cannot access sensitive endpoints.

Outside the current implementation:

- Google/OIDC.
- ORCID.
- Complete `viewer` role.
- Advanced institutional email.
- Automatic retention.
- 2FA.
- Formal clinical review with reviewer, date, comments and validated external criteria.

## How To Make Changes

Use this table before modifying the system. The idea is to change the minimum that is correct and keep code, tests and docs aligned.

| Change | Review | Validate |
| --- | --- | --- |
| API endpoint, permissions or JSON response | `backend/app/api/` (`v1/` for cases and runs), `backend/app/schemas/`, `docs/api.md`, `docs/api/openapi-v1.json`, tests in `tests/test_api.py` and `tests/test_api_v1*.py` | `make test`, `make lint` |
| Persistent model | `backend/app/models/`, Alembic migration, `docs/data-model.md`, `tests/test_migrations_postgres.py` | `make test`, `make lint` |
| Worker, orchestrator or run states | `worker/tasks.py`, `orchestrator/`, `docs/processing-pipeline.md`, `docs/operations-manual.md` | `make test`, `make lint` |
| Processing tool | a step under `steps/` (or an external repository), `pipelines/`, `docs/contracts/` | `make test-steps`, step CI |
| Frontend | `frontend/src/`, both i18n catalogues, `frontend/README.md`, user manual if the flow changes | `npm run lint` from `frontend/` |
| Configuration or `.env` variables | `.env.example`, `docker-compose.yml`, `backend/app/core/config.py`, `docs/configuration.md` | `make check-secrets`, `make check-docs` |
| Documentation only | affected README/doc and cross-links | `make check-docs` |

Do not read or paste `.env` in conversations or commits. Do not use real identifying data in fixtures, examples or screenshots.
