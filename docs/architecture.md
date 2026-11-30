# Architecture

The system uses a decoupled architecture so that the web API does not depend on any processing algorithm. Processing tools are steps under a versioned contract ([docs/contracts/](contracts/)), composed into declarative pipelines and run by the platform's own orchestrator through executors (docker, subprocess, HPC). When a run ends, the orchestrator records internal notifications and optionally sends emails over SMTP without attaching results.

```mermaid
flowchart TB
  subgraph Client
    Browser[Web GUI, English and Spanish]
  end
  subgraph DockerHost[Single Docker Compose server]
    Proxy[Nginx reverse-proxy]
    Frontend[frontend React]
    API[api FastAPI]
    DB[(PostgreSQL)]
    Redis[(Redis broker)]
    Worker[worker, default queue]
    PW[pipeline-worker: orchestrator]
    Beat[beat: run recovery]
    DProxy[docker-proxy]
    Steps[step containers]
    Notify[Internal notifications / SMTP]
    Storage[(case store under STORAGE_ROOT)]
  end
  Browser --> Proxy
  Proxy --> Frontend
  Proxy --> API
  API --> DB
  API --> Storage
  API --> Redis
  Redis --> Worker
  Redis --> PW
  Beat --> Redis
  PW --> DB
  PW --> Storage
  PW --> DProxy
  DProxy --> Steps
  Steps --> Storage
  PW --> Notify
  Notify --> DB
```

The pipeline services (`pipeline-worker`, `beat`, `docker-proxy`) belong to the Compose profile `pipelines` (docs/deployment.md). Details of runs, steps, executors and the orchestrator: [processing-pipeline.md](processing-pipeline.md). Tables and state machines: [data-model.md](data-model.md). Design decisions: [adr/](adr/).

The original prototype ran a single external processor (`compneuro-anatproc` or a development dummy) through `processor_adapter/` inside a worker image derived from that processor, and produced a technical PDF per uploaded study. That flow was only used for tests and was removed in LEGACY-01 ([data-model.md section 10](data-model.md#10-the-legacy-studies-model-historical)).

## Components

- `frontend`: interface for cases, runs, results, notifications and administration.
- `api`: authentication and permissions, cases and input uploads, run creation (plan resolution), results and reports, notifications and preferences, admin dashboard; OpenAPI at `/api/docs` and `/api/v1/docs`.
- `worker`: Celery worker on the default queue, built from `worker/Dockerfile`.
- `pipeline-worker`: Celery worker on the `pipelines` queue; drives runs with the orchestrator and is the only service that reaches the `docker-proxy`.
- `beat`: schedules the recovery of runs whose task was lost.
- `docker-proxy`: restricted Docker socket proxy used by the docker executor.
- `postgres`: relational persistence.
- `redis`: task queue.
- `filesystem`: case store (inputs, run derivatives, provenance) and reference bundles.
- `reverse-proxy`: HTTP entry point.

## Multi-User Architecture

The API applies authentication and authorisation before operating on cases. The workers know nothing about sessions or roles: they receive run ids already validated by the API.

- `admin` sees all cases, creates users, soft-deletes users, defines per-user storage quotas, manages implementations and presets and views the administrative dashboard.
- `researcher` creates cases and runs, sees only their own cases, checks their quota and downloads their own results and reports.
- `reviewer` and `coordinator` are reserved for later cards; `service` is refused everywhere. Full matrix: [data-model.md section 9](data-model.md).
- The owner receives internal notifications when a run succeeds or fails; active admins receive an internal notice on failures.
- Emails use a local Mailpit by default in Docker Compose or a real SMTP server through configuration; they never attach results or logs.
- Users are created by an admin; there is no open public registration. The initial admin is created with `make create-admin EMAIL=...`.

Later evolution: Google/OIDC and ORCID must be linked to existing or provisioned internal users, without replacing the platform's own permission model. Backups, restore and retention are CLI operations; an advanced admin retention screen is left for a later phase.

## Architecture Decisions

- The API does not run neuroimaging processing; it validates, stores inputs, records the run and enqueues it.
- Celery runs long work outside the HTTP cycle; pipeline runs have their own queue so they never block other tasks.
- Every processing tool is a step in its own container under the step contract; no tool is wired into the API or the worker.
- Results are for research use only and are not a clinical report.
