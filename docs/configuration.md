# Configuration

Local configuration is defined by copying `.env.example` to `.env` and adjusting its values before starting the services.

```bash
cp .env.example .env
```

The `.env` file must not be committed. It may contain passwords, local paths or environment-specific commands.

## Main Variables

| Variable | Purpose | Default value |
| --- | --- | --- |
| `ENVIRONMENT` | Name of the runtime environment. | `development` |
| `POSTGRES_DB` | Database created by the PostgreSQL container. | `neuroimagen` |
| `POSTGRES_USER` | PostgreSQL user. | `neuroimagen` |
| `POSTGRES_PASSWORD` | PostgreSQL password. Must be changed outside development. | `neuroimagen` |
| `DATABASE_URL` | URL used by the API and the worker to connect to PostgreSQL. | `postgresql+psycopg://neuroimagen:neuroimagen@postgres:5432/neuroimagen` |
| `CELERY_BROKER_URL` | Redis broker used by Celery to enqueue tasks. | `redis://redis:6379/0` |
| `CELERY_RESULT_BACKEND` | Redis backend used by Celery for technical results. | `redis://redis:6379/1` |
| `REDIS_PASSWORD` | Optional Redis password. When set, Compose starts Redis with `requirepass` and the API and workers add it to the two Redis URLs above (unless a URL already has credentials). Empty = Redis without a password. | empty |
| `STORAGE_ROOT` | Internal path where case inputs, run outputs and logs are stored. The directory name is kept for compatibility with existing deployments. | `/app/data/studies` |
| `MAX_UPLOAD_SIZE_MB` | Maximum allowed file size, in MB. | `1024` |
| `BATCH_UPLOAD_MAX_FILES` | Most lesion files the web UI accepts in one batch upload (1 to 200; empty = default). Each file is still uploaded and checked as a single case, so `MAX_UPLOAD_SIZE_MB` and the storage quota apply per file. Published to the UI by `GET /api/v1/config`. | `20` |
| `CORS_ORIGINS` | Origins allowed for browser calls. | `http://localhost,http://localhost:5173` |
| `AUTH_SECRET_KEY` | HMAC key used to sign JWT tokens. At least 32 characters; the API refuses the placeholder and shorter keys in every environment. Generate one with `openssl rand -hex 32`. | `change-me-in-production` (refused) |
| `ALLOW_INSECURE_DEV_KEY` | `1` lets the API start with the placeholder or a short `AUTH_SECRET_KEY`. Local development and tests only. | empty |
| `AUTH_ACCESS_TOKEN_EXPIRE_MINUTES` | Lifetime of the local access token. | `480` |
| `LOGIN_MAX_FAILED_ATTEMPTS` | Failed logins allowed per e-mail address and client address within the window before further attempts from that address get `429 too_many_login_attempts`. `0` disables this limit. | `5` |
| `LOGIN_MAX_FAILED_ATTEMPTS_PER_ACCOUNT` | Ceiling of failed logins per e-mail address over all client addresses within the window; over it the account is throttled for every address. `0` disables this limit (both `0` = no throttle). | `50` |
| `LOGIN_FAILURE_WINDOW_MINUTES` | Window of the login throttle. | `15` |
| `FORWARDED_ALLOW_IPS` | Addresses or networks from which the API trusts `X-Forwarded-For` (uvicorn `--forwarded-allow-ips`). Empty = the Compose network the API container is attached to. Never `*`. | empty |
| `RETENTION_ENABLED` | Allows real deletion by retention. The dry run does not require it to be enabled. | `false` |
| `RETENTION_DAYS` | Minimum days of retention used by the retention CLI. | `90` |
| `APP_PUBLIC_BASE_URL` | Public URL included in notification emails. | a private address in the shipped example; use `http://<server-host>` |
| `NOTIFICATIONS_EMAIL_ENABLED` | Enables the SMTP delivery attempt in addition to internal notifications. | `true` in Docker Compose |
| `SMTP_HOST` | SMTP server used by the worker to send emails. | `mailpit` |
| `SMTP_PORT` | SMTP port. | `1025` |
| `SMTP_USERNAME` | SMTP user if the relay requires authentication. | empty |
| `SMTP_PASSWORD` | SMTP password or API key. Do not commit. | empty |
| `SMTP_FROM_EMAIL` | Sender authorised by the SMTP server. | `noreply@<sender-domain>` |
| `SMTP_USE_TLS` | Use STARTTLS before authenticating. | `false` with Mailpit |

## Pipeline runs

Only used when the Compose profile `pipelines` is enabled (see `docs/deployment.md`). Without the profile these variables have no effect.

| Variable | Purpose | Default value |
| --- | --- | --- |
| `COMPOSE_PROFILES` | Set to `pipelines` to start `pipeline-worker`, `beat` and `docker-proxy` with `make up`. | unset |
| `PIPELINES_DIR` | Directory scanned for `pipeline.yaml` inside the pipeline worker. | `/app/pipelines` |
| `STEP_MANIFESTS_DIR` | Directory scanned for `step.yaml`. | `/app/steps` |
| `BUNDLE_ROOT` | Reference bundle root. | `/app/data/bundles` |
| `ORCHESTRATOR_EXECUTOR` | Default step executor: `docker` or `subprocess`. | `docker` |
| `ORCHESTRATOR_STEP_EXECUTORS` | Per-step overrides, `step-name=executor,...`. | empty |
| `ORCHESTRATOR_POLL_SECONDS` | Poll interval of running attempts. | `5` |
| `ORCHESTRATOR_MAX_ATTEMPTS` | Attempts per slot per start or resume. | `2` |
| `ORCHESTRATOR_LEASE_SECONDS` | Heartbeat age after which another task may take a run over. | `600` |
| `ORCHESTRATOR_QUEUED_RECOVERY_SECONDS` | How long a run may stay `queued` (never claimed by a worker) before the recovery task assumes its queue message was lost and re-enqueues it, at its fair priority. Runs that simply wait behind others are left alone until then. | `3600` |
| `ORCHESTRATOR_WORKER_CONCURRENCY` | Pipeline runs one `pipeline-worker` drives at once; also the worker concurrency the admin dashboard shows when no worker answers. | `2` |
| `PLATFORM_VERSION` | Platform version recorded on new runs. | `0.0.0-dev` |
| `DOCKER_PROXY_URL` | Base URL of the socket proxy. | `http://docker-proxy:2375` |
| `DOCKER_EXECUTOR_HOST_PATH_MAP` | `worker_path=host_path[,...]`; required, see "Host path mapping" in `docs/deployment.md`. | empty |
| `DOCKER_EXECUTOR_USER` | Numeric non-root user of step containers. | worker UID:GID |
| `DOCKER_EXECUTOR_PIDS_LIMIT` | Maximum processes per step container. | `512` |
| `DOCKER_EXECUTOR_PULL_MISSING` | Pull allow-listed images missing on the host. | `false` |
| `DOCKER_EXECUTOR_ALLOW_GPUS` | Grant GPUs to step containers. | `false` |
| `DOCKER_EXECUTOR_API_VERSION` | Docker Engine API version used by the docker executor, e.g. `v1.45`. `auto` asks the daemon (`GET /version`, allowed by the socket proxy) and uses its version, never below v1.41; recent engines refuse older client versions. | `auto` |
| `API_PIPELINES_DIR` | `PIPELINES_DIR` of the `api` service (compose only). Set to `/app/pipelines` to let the API list pipelines; unset, the API lists none. | unset (`/app/pipelines-disabled`) |
| `API_STEP_MANIFESTS_DIR` | `STEP_MANIFESTS_DIR` of the `api` service. Set to `/app/steps` together with the previous one. | unset (`/app/steps-disabled`) |
| `DEPLOYMENT_PROFILE` | Profile recorded on new cases by the API: `research-public`, `mask-only` or `on-premise`. Any other value stops the whole application at startup (since F1-21). | `research-public` |
| `RUN_PLAN_POLICY` | Who may start a run in free mode (outputs chosen by the user instead of a reviewed preset): `presets_only` (nobody), `free_for_admins` or `free_for_researchers`. Fixed to `presets_only` on `research-public` and `mask-only` (any other value stops the whole application at start); an unknown value stops it on every profile; unset on `on-premise` means `free_for_researchers`. Set `DEPLOYMENT_PROFILE=on-premise` first (`docs/deployment.md`, "Enabling free mode on an on-premise (lab) instance"). Development and CI that need free mode set `DEPLOYMENT_PROFILE=on-premise`. | empty (profile default) |
| `MIN_IMPLEMENTATION_VALIDATION` | Lowest validation level of an implementation that may be enabled (admin `PUT /api/v1/admin/implementations/...` and `seed_implementations`; refused with `implementation_not_validated`): `unvalidated`, `reference-tested` or `validated`. Fixed to `validated` on `research-public` and `mask-only` (a lower value stops the whole application at start); unset on `on-premise` means `reference-tested`, shown as experimental; `unvalidated` is for CI and demo deployments. The level of each implementation is `validation.status` in the pipeline's `registry.yaml` (read from `PIPELINES_DIR`); an implementation without registry data or without a status counts as `unvalidated` (nothing is validated implicitly; every real step is currently `reference-tested`, so the public profiles enable none). Plans, run creation and the slot listings treat an implementation below the minimum as not enabled. | empty (profile default) |
| `PRESETS_DIR` | Directory scanned by the API for `presets/<id>.yaml` files, next to the pipelines. Unset or empty: the value of `PIPELINES_DIR`. `python -m app.cli.seed_implementations` resolves it the same way, so the seeded `preset_settings` rows and the offered presets come from the same files. A preset file must be named `<id>.yaml` after its `id`. The Compose file forwards it to `api` (where `make seed-implementations` runs the seeding command) with an empty default, so leaving it unset changes nothing. | unset |

The `api` also reads `BUNDLE_ROOT` and `PLATFORM_VERSION`; a missing directory means an empty pipeline list or no bundles, never a start-up failure. Implementation settings are seeded with `make seed-implementations` (`PROFILE=deployment|ci`, `ARGS=--dry-run` or `--reset`), see `docs/deployment.md`.

## Synthetic example inputs

Off by default. When `EXAMPLE_INPUTS_DIR` is set, the API offers synthetic example files so that a new user can start a case without having a file (`GET /api/v1/example-inputs`, `POST /api/v1/cases/{id}/inputs/{role}/example`, see `docs/api.md`) and the case wizard shows a "Use the example lesion (synthetic)" button in the MNI-mask mode.

| Variable | Purpose | Default value |
| --- | --- | --- |
| `EXAMPLE_INPUTS_DIR` | Directory (inside the `api` container) with `manifest.json` and the example files it lists. Empty: the feature is off, the list is empty and attaching an example is refused with 404. | empty |

The `api` image already contains two synthetic MNI152NLin6Asym 2 mm lesion masks (CC0-1.0, copied from `fixtures/data/mni_masks/` at build time) and their manifest in `/app/backend/example_inputs`. To enable the examples on a staging instance, put `EXAMPLE_INPUTS_DIR=/app/backend/example_inputs` in its `.env` and recreate the `api` service (`docker compose up -d api`). Do not set it on the live instance. To offer other synthetic files, mount a directory read-only into the `api` container and point the variable at it.

Manifest format (`version` 1): `examples` is a list of objects with `id` (`[A-Za-z0-9._+-]{1,64}`), `role` (an input role such as `lesion_mni`), `label`, `description`, `licence` and `file` (a file name in the same directory; symbolic links and paths are refused). Entries that do not validate are skipped and logged. Only synthetic or public data whose licence allows redistribution may be listed; never patient data.

An attached example is stored as a normal input, through the same checks, locks and quota as an upload, with the reserved declared origin `{"kind": "external-tool", "tool": "stroke-server-example", "version": "<example id>"}`. The run page and the report show it as a synthetic example. The tool name is reserved: uploads and origin changes that declare it are refused, the origin of an example cannot be edited, and a case never mixes example inputs with user files.

## Initial Admin User

There is no open public registration. After applying migrations, create or update the first admin with:

```bash
make create-admin EMAIL=admin@example.org
```

The command asks for the password on the console and runs `python -m app.cli.create_admin` inside the `api` container.

Local authentication uses a JWT signed with `AUTH_SECRET_KEY`. Set your own key of at least 32 characters (`openssl rand -hex 32`) and do not commit it. The API refuses to start with the shipped placeholder or a shorter key whatever `ENVIRONMENT` says; for local development only, `ALLOW_INSECURE_DEV_KEY=1` accepts it (the test suite sets it).

Failed logins are throttled in two ways within `LOGIN_FAILURE_WINDOW_MINUTES`: `LOGIN_MAX_FAILED_ATTEMPTS` per e-mail address and client address, and the much higher `LOGIN_MAX_FAILED_ATTEMPTS_PER_ACCOUNT` per e-mail address over all client addresses. Over either, the API answers `429` with a `Retry-After` header until the oldest counted failure leaves the window, even for the right password; a successful login resets the count. Keying the first limit on the client address keeps a known user from being locked out by someone failing on purpose from elsewhere; the per-account ceiling stops guessing spread over many addresses, at the price of locking that account for everyone when it is reached. Setting both to `0` disables the throttle. On PostgreSQL concurrent attempts for one address are serialised with a transaction-scoped advisory lock, so they cannot overshoot the limits. The count is taken from the `login_failed` audit events, so it is shared by all API processes and survives restarts; refused attempts are audited as `login_throttled` and do not extend the lock. Unknown addresses are counted the same way and cost the same password hashing as known ones, so neither the status nor the response time tells whether an account exists. The reverse proxy adds a per-address rate limit on `/api/auth/login`.

The retention policy is configured with `RETENTION_DAYS` and applied via CLI. Real execution is disabled by default with `RETENTION_ENABLED=false`; the command without `--execute` works as a dry run and lets you review candidates without deleting data:

```bash
make retention-dry-run DAYS=90
make retention-execute DAYS=90
```

`make retention-execute` only deletes if `RETENTION_ENABLED=true` is set in the environment of the `api` container.

Retention only affects non-deleted cases created before the cut-off, without `keep_forever` and without an active run. Deletion is a soft delete of the case plus removal of its files below `STORAGE_ROOT`, audited as `case_retention_deleted`. The CLI lists each candidate's case id, the status of its latest run (`no_run` if none) and `created_at`.

## SMTP Notifications

In development Docker Compose uses Mailpit by default. Mailpit captures emails at `http://localhost:8025` but does not deliver messages to the Internet. To send to Gmail or other real mailboxes you must use an authenticated SMTP relay or a domain with correct SPF/DKIM.

The `.env.example` file includes the Brevo SMTP configuration prepared for this deployment, with `SMTP_PASSWORD` empty. The real SMTP key must be added only in the local `.env` and must never be committed.

Example configuration with Brevo:

```env
NOTIFICATIONS_EMAIL_ENABLED=true
SMTP_HOST=smtp-relay.brevo.com
SMTP_PORT=587
SMTP_USERNAME=brevo-smtp-user
SMTP_PASSWORD=smtp-key-generated-in-brevo
SMTP_FROM_EMAIL=sender-verified-in-brevo
SMTP_USE_TLS=true
```

`SMTP_FROM_EMAIL` must be a sender verified in Brevo or belong to a domain verified there. Do not use a sender address whose domain is not authorised with SPF/DKIM at the provider.

Sending is performed by the `pipeline-worker` service when a pipeline run reaches a final state. If the SMTP configuration changes, recreate `api` and the worker services; restarting only the API does not update the process that sends the emails.

## Processing Tools

The legacy processor configuration (`PROCESSOR_*`, `COMPNEURO_*`, `WORKER_DOCKERFILE`, the technical PDF/PNG/ZIP variables and `.env.compneuro.example`) was removed in LEGACY-01, together with the legacy studies flow. A `.env` that still sets those variables keeps working: unknown variables are ignored. Processing tools enter only as contract steps (`docs/contracts/`, `steps/`) run by `pipeline-worker`; see "Pipeline runs" above and `docs/processing-pipeline.md`.

## Operational Security

- Do not commit `.env`.
- Do not put real secrets in `.env.example`.
- Change `POSTGRES_PASSWORD` outside local development.
- Do not use real identifying or sensitive data in tests or examples.
- Review `MAX_UPLOAD_SIZE_MB` according to disk capacity and operational policy.
- If a worker image or the step configuration changes, rebuild or recreate the affected services.

## Relationship With Docker Compose

`docker-compose.yml` reads these variables and applies default values if they are not defined. In local development, creating `.env` from `.env.example` is usually enough; in real deployments, passwords, paths, CORS and the pipeline settings must be reviewed before starting services.

There is no Celery worker in the default stack: the only worker is `pipeline-worker`, in the `pipelines` profile (`docs/deployment.md`). Without the profile the API, `/api/health` and the rest of the application work, but no pipeline run executes.

## Removed settings

Existing installations may still have these keys in `.env`. They are ignored (unknown keys are not an error), have no effect and can be deleted:

- Legacy processor and studies flow (removed in LEGACY-01): `PROCESSOR_BACKEND`, `PROCESSOR_NAME`, `PROCESSOR_VERSION`, `PROCESSOR_COMMAND`, `PROCESSOR_ENV_PASSTHROUGH`, `COMPNEURO_CONTAINER_IMAGE`, `COMPNEURO_PROJECT_MOUNT`, `COMPNEURO_COMMAND`, `COMPNEURO_ANATPROC_REF`, `WORKER_DOCKERFILE`, `PROCESSING_TIMEOUT_SECONDS`, `ALLOWED_EXTENSIONS`, `GENERATE_OUTPUT_ZIP`, `GENERATE_TECHNICAL_PDF`, `GENERATE_RENDERED_PNG`, `NIFTI_RENDERER`, `NIFTI_RENDER_MAX_FILES`, `NIFTI_RENDER_TIMEOUT_SECONDS`, `TECHNICAL_REPORT_FILENAME`, `BIDS_VALIDATE`.
- Default-queue `worker` service (removed in OPS-02): `WORKER_REPLICAS` and `MAX_CONCURRENT_PROCESSING_JOBS`. `make up` and `make rebuild` no longer scale a `worker`. The admin dashboard now uses `ORCHESTRATOR_WORKER_CONCURRENCY` as its fallback concurrency.
