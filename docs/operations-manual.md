# Operations Manual

## Commands

- `make up`: start services.
- `make down`: stop services.
- `make logs`: inspect logs.
- `make smoke`: check the healthcheck.
- `make migrate`: apply Alembic migrations in the `api` container.
- `make create-admin EMAIL=admin@example.org`: create or update the initial admin.
- `make ops-backup` (alias `make backup`): back up the database, cases, runs, outputs and the bundle registry.
- `make ops-restore BACKUP=<dir>` (alias `make restore`): restore a backup into a stopped, empty deployment.
- `make purge-legacy-cases`: list the cases back-filled from the removed legacy studies flow; `ARGS=--yes` deletes them.
- `make frontend-rebuild`: rebuild and recreate only the Docker frontend.
- `make up`: start the default stack (add `COMPOSE_PROFILES=pipelines` to `.env` for the pipeline worker).
- `make rebuild`: rebuild and recreate all Docker services.
- `make clean`: delete local volumes and the contents of `data/studies` (all cases and runs).

## Users

After starting the services, apply migrations before creating the first admin user:

```bash
make up
make migrate
```

Then create or update the initial admin:

```bash
make create-admin EMAIL=admin@example.org
```

The command asks for the password on the console. There is no open public registration; the other users are created from the GUI with an admin account.

## Data And Backups

Use `make ops-backup` / `make ops-restore` (`make backup` / `make restore` are aliases), described in [operations/backup-restore.md](operations/backup-restore.md): they cover the database, cases, runs, outputs and the bundle registry, run while the application runs and are tested in CI. To move the whole platform to another server, follow [operations/migration.md](operations/migration.md). The older studies-only `scripts/backup.sh` / `scripts/restore.sh` were removed in LEGACY-01.

- PostgreSQL stores metadata, states and audit records.
- `data/studies/<case id>/` stores the case inputs (`rawdata/`) and its runs (`runs/<run id>/`: step derivatives, provenance and checksums). The directory name `studies` is kept for compatibility.
- Back up PostgreSQL and `data/`; both are needed to rebuild traceability. Restoring only one of them can leave cases without files, files without metadata or incomplete audit records.
- Redis is not backed up: the Celery queue is transient state.
- `backups/` is ignored by Git; it must be copied off the server if real protection against disk loss is needed.

Case retention is applied explicitly from the `api` container:

- `make retention-dry-run DAYS=90` shows candidates (case id, status of the latest run or `no_run`, `created_at`) without deleting data.
- `make retention-execute DAYS=90` soft-deletes the candidate cases, removes their folders and records `case_retention_deleted` audit events, only if `RETENTION_ENABLED=true`.
- Candidates are non-deleted cases created at least `DAYS` ago, without an active run and not marked `keep_forever`.
- Keep `RETENTION_ENABLED=false` except during a controlled operational window; run the dry run first and review candidates before using `retention-execute`.

Cases back-filled from the removed legacy studies flow (deployment profile `legacy`) stay until the operator runs `make purge-legacy-cases` (dry run) and then `make purge-legacy-cases ARGS=--yes`. Take a backup first; the full sequence is in `docs/deployment.md`.

## Admin Dashboard

The GUI shows an operational dashboard only for `admin` with:

- queue state (counts of step attempts) and recent failed steps.
- simultaneous processing capacity detected from Celery.
- PostgreSQL, Redis and Worker healthchecks.
- disk usage and bytes used in storage.
- users, cases by the status of their latest run (`no_run` if none) and step runs by status.
- basic alerts that do not block processing.

If Redis or Worker appear as `warning` or `down`, check `docker compose ps` and `make logs` before relaunching runs.

In the GUI, a queued or running run can be cancelled from its run page; a cancelled or failed run can be resumed or retried. The admin panel exposes neither cancel nor retry so that pipelines are not run from administration.

Pipeline runs are driven by `pipeline-worker` (Compose profile `pipelines`); `ORCHESTRATOR_WORKER_CONCURRENCY` sets how many runs one pipeline worker drives at once (`docs/configuration.md`, "Pipeline runs"). The admin dashboard shows active workers, total capacity and available slots.

## Maintenance

- Semantic versioning is used: `MAJOR.MINOR.PATCH`.
- The production instance runs the `main` branch; a release merges `develop` into `main`, and the server is updated from `main` only (`docs/deployment.md`, "Updating the production instance"). `develop` is for development and is not deployed; the branch `old` is the historical thesis prototype.
- Update `CHANGELOG.md` on each release.
- Every change to a persistent model requires an Alembic migration.
- If a step or pipeline changes, follow `docs/contracts/versioning.md` and recreate the affected services.

Recommended future retention:

- Initial policy of 90 days for unprotected cases.
- `keep_forever` flag to exclude specific cases.
- Dry-run mode before physical deletion.
- Audit of every automatic or manual deletion.
- Disk usage alert in the admin dashboard before implementing automatic retention and advanced storage policies.

The recommended deletion combines soft delete in the database with controlled physical deletion of the case inputs, run outputs and logs, keeping a minimal audit record.

## Logs

- Container logs: `docker compose logs` (the pipeline worker: `docker compose logs pipeline-worker`).
- Step attempt logs: shown on the run page and served by `GET /api/v1/runs/{run_id}/steps/{step_run_id}/log`.
- Run outputs: `data/studies/<case id>/runs/<run id>/derivatives/<step>-<version>/`, with `provenance.json` and `checksums.json` next to `derivatives/`.

## Incidents

First check the run state in the GUI, then the failed step's log, then the `pipeline-worker` logs. `docs/troubleshooting.md` lists common problems.

## Retry And Rerun

Retrying or resuming a failed or cancelled run is exposed on the run page; it keeps the previous step attempts for traceability. Cancellation of queued and running runs is recorded on the run and propagated by the orchestrator to the step executor (`docs/data-model.md`, section 7.3).
