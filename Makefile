.PHONY: up down logs test test-steps lint format migrate seed clean smoke check-docs check-secrets frontend-rebuild rebuild create-admin backup restore ops-backup ops-restore retention-dry-run retention-execute seed-implementations purge-legacy-cases synthetic-up synthetic-down synthetic-status synthetic-logs synthetic-clean synthetic-smoke

DAYS ?= 90

up:
	docker compose up -d

frontend-rebuild:
	docker compose up -d --build --force-recreate frontend

rebuild:
	docker compose up -d --build --force-recreate

down:
	docker compose down

logs:
	docker compose logs -f

test:
	PYTHONPATH=.:backend pytest tests

# Step SDK and template step unit tests. They need the SDK's own pinned dependencies
# (steps/sdk/requirements-image.txt, differing from backend/requirements.txt) and the SDK
# installed, so run them in a separate virtualenv:
#   pip install -r steps/sdk/requirements-image.txt pytest==8.3.3 && pip install --no-deps -e steps/sdk
test-steps:
	python -m pytest steps -q

lint:
	ruff check backend worker orchestrator tests

format:
	ruff format backend worker orchestrator tests

migrate:
	docker compose exec api alembic upgrade head

create-admin:
	test -n "$(EMAIL)" || (echo "Usage: make create-admin EMAIL=admin@example.org"; exit 1)
	docker compose exec api python -m app.cli.create_admin --email "$(EMAIL)"

retention-dry-run:
	docker compose exec api python -m app.cli.retention --days "$(DAYS)"

retention-execute:
	docker compose exec api python -m app.cli.retention --days "$(DAYS)" --execute

# Fill slot_implementation_settings from pipelines/<id>/registry.yaml (card F0-30a).
# PROFILE=deployment|ci; add ARGS=--dry-run to preview, ARGS=--reset to overwrite admin changes.
PROFILE ?= deployment
seed-implementations:
	docker compose exec api python -m app.cli.seed_implementations --profile "$(PROFILE)" $(ARGS)

# The old studies-only backup/restore scripts are removed (LEGACY-01); `make backup` and
# `make restore` now run the deployment backup and restore below.
backup: ops-backup

restore: ops-restore

# Deployment backup and restore (card OPS-01, docs/operations/backup-restore.md): runs while the
# application runs, covers cases, runs and outputs, leaves the reference bundle payloads out unless
# ARGS=--include-bundles. Options go in ARGS, e.g. ARGS="--dest /srv/backups --keep 14".
ops-backup:
	bash ./scripts/ops/backup.sh $(ARGS)

# Into a stopped, empty deployment: make ops-restore BACKUP=<dir> [ARGS=--force]
ops-restore:
	test -n "$(BACKUP)" || (echo "Usage: make ops-restore BACKUP=backups/stroke-server-backup-<timestamp> [ARGS=--force]"; exit 1)
	bash ./scripts/ops/restore.sh $(ARGS) "$(BACKUP)"

# Delete the cases that came from the removed legacy studies flow (LEGACY-01,
# docs/deployment.md). Dry run by default; ARGS=--yes deletes. Take a backup first.
purge-legacy-cases:
	docker compose exec api python -m app.cli.purge_legacy_cases $(ARGS)

seed:
	./scripts/seed.sh

clean:
	docker compose down -v
	rm -rf data/studies/*
	touch data/studies/.gitkeep

smoke:
	./scripts/smoke.sh

check-docs:
	./scripts/check-docs.sh

check-secrets:
	./scripts/check-no-secrets.sh

# Local stack on synthetic data only, with the published step images (card DOCS-03,
# docs/getting-started-synthetic.md). Never for a deployment: it writes a throwaway .env.
synthetic-up:
	bash ./scripts/dev/synthetic_stack.sh up

synthetic-down:
	bash ./scripts/dev/synthetic_stack.sh down

synthetic-status:
	bash ./scripts/dev/synthetic_stack.sh status

synthetic-logs:
	bash ./scripts/dev/synthetic_stack.sh logs

# Deletes the database, the case files and data/synthetic (asks first; YES=1 to skip).
synthetic-clean:
	bash ./scripts/dev/synthetic_stack.sh clean

# Two analyses end to end through the API: ADMIN_PASSWORD=<printed by synthetic-up> make synthetic-smoke
synthetic-smoke:
	python3 ./scripts/dev/synthetic_smoke.py
