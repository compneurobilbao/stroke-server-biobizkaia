# stroke-server

> "stroke-server" is the working name of this project; it is a placeholder and may change.

This repository contains a web platform for running neuroimaging analysis pipelines on stroke cases and producing research reports. It started as a master's thesis prototype ("Design and implementation of an MRI processing service for the automatic generation of clinical reports in neurorehabilitation") and is now the base for the platform described in `docs/plan/IMPLEMENTATION_PLAN.md`.

The platform lets researchers create pseudonymous cases from a web GUI, upload their inputs (today a lesion mask in MNI space, or a CT with its native lesion mask), and start pipeline runs. Runs are executed asynchronously by a pipeline orchestrator: every processing tool is an isolated step under a versioned contract, run in its own container (or on an HPC) through an executor. The platform stores states and provenance, sends internal/email notifications and offers the results and a research report (PDF) for download.

The results are for **research use only**. They are not a validated clinical report and must not be used for clinical decisions.

## Architecture Summary

```mermaid
flowchart LR
  GUI[React GUI] --> API[FastAPI /api/v1]
  API --> DB[(PostgreSQL)]
  API --> FS[(Filesystem data/)]
  API --> Redis[(Redis)]
  Redis --> PW[pipeline-worker: orchestrator]
  PW --> Exec[executor: docker / HPC]
  Exec --> Steps[Step containers]
  Steps --> Outputs[Artefacts and report]
  PW --> Notify[Internal notifications / SMTP]
  API --> Download[Result download]
  Proxy[Nginx] --> GUI
  Proxy --> API
```

The single-processor flow of the original prototype (`processor_adapter`, `compneuro-anatproc` or a dummy processor, Studies page, technical PDF) was only used for tests and was removed in LEGACY-01 (docs/data-model.md section 10). Architecture details: `docs/architecture.md` and `docs/processing-pipeline.md`.

## Requirements

- Docker and Docker Compose.
- Optionally Make for convenience commands.
- Initial use with anonymised data only.

## Quick Start

**New here?** To try the platform on synthetic data with real analyses, without any configuration, follow [docs/getting-started-synthetic.md](docs/getting-started-synthetic.md): `make synthetic-up` starts the whole stack with the published step images, synthetic reference data and an admin account.

A plain stack, configured by hand:

```bash
cp .env.example .env
sed -i "s/^AUTH_SECRET_KEY=.*/AUTH_SECRET_KEY=$(openssl rand -hex 32)/" .env  # the API refuses the placeholder key
make up
make create-admin EMAIL=admin@example.org
```

Open `http://localhost` for the GUI and `http://localhost/api/docs` for Swagger/OpenAPI.

## Branches

- `develop`: development. Branch from it and open pull requests against it.
- `main`: production, what the lab instance runs. A release merges `develop` into `main`.
- `old`: the historical master's thesis prototype (July 2026), kept for reference only.

Researchers using the web platform: see the user guide in [English](docs/user-guide/en.md) or [Spanish](docs/user-guide/es.md).

## Main Commands

```bash
make up       # start services (COMPOSE_PROFILES=pipelines adds the pipeline services)
make down     # stop services
make logs     # follow logs
make frontend-rebuild # rebuild/recreate only the Docker frontend
make rebuild  # rebuild/recreate all Docker services
make test     # run local Python tests
make lint     # ruff check
make format   # ruff format
make migrate  # apply migrations in the api container
make create-admin EMAIL=admin@example.org # create/update the initial admin
make backup   # back up PostgreSQL and the data tree (alias of make ops-backup)
make retention-dry-run DAYS=90  # list cases that are retention candidates without deleting
make restore BACKUP=backups/stroke-server-backup-<timestamp> # restore a backup (alias of make ops-restore)
make purge-legacy-cases  # dry run; ARGS=--yes deletes the legacy test cases (docs/deployment.md)
make seed     # create a local test file
make smoke    # check the healthcheck through the proxy
make clean    # delete local volumes and data
```

Parallel pipeline runs per `pipeline-worker` are set with `ORCHESTRATOR_WORKER_CONCURRENCY` (docs/deployment.md).

When the frontend is modified and the Docker/Nginx deployment is used, run `make frontend-rebuild` to regenerate the static bundle and recreate the container. `make down && make up` may reuse an old image; use `make clean` only if you want to delete local volumes and data.

## Functional Flow

1. The user logs in with a local account and lands on **Cases**.
2. The user creates a case and uploads its inputs; FastAPI checks permissions, storage quota and the file format, and stores the file in the case store.
3. The user chooses an analysis (a preset or a run plan) and starts a run; the API resolves the plan and enqueues the run on the `pipelines` queue.
4. The `pipeline-worker` drives the run with the orchestrator: each step runs through an executor, its outputs are checked against the contract and recorded as artefacts with provenance.
5. The worker records internal notifications and, if SMTP is configured, sends emails without attachments on success or failure.
6. The GUI shows the run timeline and logs, lets the user cancel or resume a run, and download results and the report.
7. The admin panel manages users, quotas, implementations and presets, and shows the operational dashboard.

## Notifications

The platform records internal notifications when a processing run finishes successfully or fails. By default Docker Compose starts Mailpit as a local SMTP server and emails are visible at `http://localhost:8025`; they do not leave the machine. In production the SMTP variables must be replaced with a real server. Emails contain only text and a link to the platform, never PDF, ZIP or heavy data.

Main variables:

```env
APP_PUBLIC_BASE_URL=http://<server-host>
NOTIFICATIONS_EMAIL_ENABLED=true
SMTP_HOST=mailpit
SMTP_PORT=1025
SMTP_USERNAME=
SMTP_PASSWORD=
SMTP_FROM_EMAIL=noreply@example.org
SMTP_USE_TLS=false
```

Each user can enable or disable emails for succeeded and failed runs from the GUI. Internal notifications are kept for diagnostics even if email is disabled or fails.

## Layout

```text
backend/              FastAPI API, models, migrations
frontend/             React/Vite GUI
worker/               Celery tasks and worker image
orchestrator/         pipeline orchestrator and executors
contracts/            step and pipeline contracts and validators
pipelines/            pipeline definitions
steps/                processing steps (one container each)
infra/reverse-proxy/  Nginx
docs/                 documentation and operations
scripts/              operations and validation scripts
tests/                basic tests
data/                 local storage ignored by Git
```

Each top-level folder includes its own `README.md` explaining what it is for and how its code or content is organised.

## Initial Limitations

- No integrated DICOM anonymisation.
- No formal clinical review; results can be marked as technical only, reviewed or validated for internal traceability.
- Initial data retention is handled via CLI/configuration, real deletion is disabled by default and there is no GUI screen for it in this version.
- Batch upload creates one case per file through the single-case API; there is no batch endpoint.
- No MinIO/S3 in this version.
- The research report is not a clinical report.

## Roadmap

The forward-looking plan is `docs/plan/IMPLEMENTATION_PLAN.md`. The older phase-based roadmap in `docs/roadmap.md` is superseded by it and kept for reference; its **Phase 6 — Notifications** already added internal notices and configurable SMTP without heavy attachments.

Left for later: Google/OIDC, ORCID, an advanced admin retention screen, configurable processing flows and institutional integration.
