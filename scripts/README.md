# Scripts

This folder contains small operation and validation scripts.

## Responsibility

- Make the repetitive commands used by the `Makefile` easier.
- Avoid error-prone manual instructions.
- Prepare basic checks for development and pre-commit.

## Scripts

- `start.sh`: starts services with `docker compose up -d`.
- `stop.sh`: stops services with `docker compose down`.
- `smoke.sh`: checks the healthcheck through the reverse proxy.
- `check-docs.sh`: validates that the mandatory minimum documentation exists.
- `check-no-secrets.sh`: blocks committed `.env*` files (except `*.example` templates), study data and simple secret patterns; runs `gitleaks` if installed.
- `backup.sh`: creates a local backup of PostgreSQL and `data/studies`; pauses `api`, refuses to run with active jobs and archives only studies registered in the DB.
- `restore.sh`: restores PostgreSQL and `data/studies` from a local backup with explicit confirmation, clearing Redis as transient state.
- `ops/backup.sh`, `ops/restore.sh`: deployment backup and restore (database, cases, runs, outputs, bundle registry; bundle payloads only with `--include-bundles`), see docs/operations/backup-restore.md; `ops/test_backup_restore.sh` is their destructive CI test.
- `seed.sh`: creates a local dummy file for manual tests.
- `dev/synthetic_stack.sh`: local stack on synthetic data with the published step images (`make synthetic-up`; docs/getting-started-synthetic.md). Writes a throwaway `.env`; never for a server.
- `dev/synthetic_smoke.py`: two analyses end to end through the HTTP API of that stack (`make synthetic-smoke`; standard library only).
- `e2e/real_stack.sh`: the CI variant used by the real-stack Playwright job, with step images built in the job.

## Relationship With The Makefile

The `Makefile` calls these scripts through commands such as `make smoke`, `make backup`, `make restore`, `make check-docs`, `make check-secrets` and `make seed`.

## Criteria

Scripts must remain simple, readable and safe. They must not delete real data unless the command clearly says so. The restore must keep a local copy of the previous state before replacing `data/studies`.
