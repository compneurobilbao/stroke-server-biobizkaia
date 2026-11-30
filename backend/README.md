# Backend

This folder contains the system's HTTP API. It is implemented with FastAPI and is responsible for authenticating users, managing cases, inputs and runs, recording metadata in PostgreSQL, enqueueing Celery tasks and serving results according to permissions.

## Responsibility

- Expose REST endpoints under `/api` (auth, users, notifications, admin) and the versioned case and run API under `/api/v1` (docs/api.md).
- Publish OpenAPI documentation at `/api/docs` and `/api/v1/docs`.
- Authenticate users with local login and JWT.
- Apply roles and per-case ownership (docs/data-model.md section 9).
- Validate uploaded inputs (size, format) and store them in the case store under `STORAGE_ROOT`.
- Create cases, input files, runs and audit events; enqueue pipeline runs.
- Serve artefacts, step logs and reports.
- Create users from the admin panel, edit quotas, soft-delete users and allow the initial admin to be created via CLI.
- Expose an admin dashboard with aggregated metrics, healthchecks and basic alerts.
- Manage notification preferences and internal notifications.

## Code Layout

- `app/main.py`: creates the FastAPI application, configures CORS and registers the routes.
- `app/api/`: HTTP routers by area (`auth.py`, `users.py`, `notifications.py`, `admin.py`) and `v1/` (cases, runs, results, implementations, presets).
- `app/cli/`: administrative commands (`create_admin`, `retention`, `seed_implementations`, `purge_legacy_cases`, ...).
- `app/core/config.py`: centralises environment-variable configuration using `pydantic-settings`; unknown variables are ignored.
- `app/db/`: SQLAlchemy base, engine and session.
- `app/models/`: the persistent tables (docs/data-model.md).
- `app/schemas/`: Pydantic models for HTTP requests and responses.
- `app/services/`: storage, auditing, quota, retention, notifications and authentication.
- `alembic/`: database migrations.
- `requirements.txt`: Python dependencies shared by the API and the worker.
- `Dockerfile`: image used by `api`.

## Main Models

- `User`: local users with their role.
- `Case`, `InputFile`: a pseudonymous case and its uploaded inputs.
- `PipelineRun`, `RunSlot`, `StepRun`: a run of a pipeline, its slots and the step attempts.
- `Artifact`, `Report`: recorded outputs and reports of a run.
- `AuditEvent`: records relevant events for traceability.
- `Notification`: internal notices and email delivery status.

The legacy `Study` and `ProcessingJob` models, the `/api/studies` endpoints and the public PDF share links were removed in LEGACY-01 (docs/data-model.md section 10). Cases left from that flow are deleted with `python -m app.cli.purge_legacy_cases` (docs/deployment.md).

## Admin Dashboard

- `GET /api/admin/dashboard`: global summary, `admin` only.
- Aggregates the queue of step attempts, step attempts and cases by status, users, storage, healthchecks and alerts.
- It does not run processing; it only queries the DB, Redis, the worker and the filesystem.

## Architectural Limits

The API must not import or know the internal details of processing tools. Runs are delegated to the worker, which runs steps through executors under the step contract.
