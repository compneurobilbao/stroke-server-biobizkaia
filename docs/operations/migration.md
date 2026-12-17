# Moving the platform to a new server

This guide moves a whole deployment (the Docker Compose stack, its data and its reference bundles) to a new, bigger server. It relies on the scripts described in [backup-restore.md](backup-restore.md) (`scripts/ops/backup.sh`, `scripts/ops/restore.sh`) and does not repeat their options. The old server stays in service, read-only, until the new one is verified.

## 1. Prerequisites on the new server

- Docker Engine and the Docker Compose plugin (`docker compose version`), a user in the `docker` group, `git`, `curl`, `make`.
- A checkout of this repository at the commit in `manifest.json` of the backup, or a later one (`restore.sh` checks the database revision against the migrations of the checkout). The production instance follows the `main` branch: once the restore is verified, keep the new checkout on `main` (`docs/deployment.md`, "Branches and releases").
- **Disk.** Room for the data tree (cases, run work directories, outputs), the bundles (a normative functional connectivity bundle is several gigabytes, see [reference-data.md](../reference-data.md)), the pulled step images, the PostgreSQL volume, and a copy of the backup while it is restored. Keep the data on local, fast storage. Measure the old server (`du -sh data data/bundles`, `docker system df`) and add the headroom you want for growth.
- **CPU and RAM.** The default stack is light. The load is the step containers: each step has CPU and memory limits in its manifest, and `ORCHESTRATOR_WORKER_CONCURRENCY` (default `2`) is the number of runs in parallel ([deployment.md](../deployment.md)). Size RAM for the largest step times the concurrency you want, plus the services, and raise the concurrency only after checking the step manifests.
- **Network.** Outbound HTTPS to the image registry and, for the viewer template builder, to TemplateFlow. Inbound ports as on the old server. TLS and the reverse proxy configuration are not in the backup (section 3).

## 2. Steps

1. **Freeze the old server.** Take a final backup when no run is active, or stop `pipeline-worker` and `worker` around it (see "Behaviour" in [backup-restore.md](backup-restore.md)): `make ops-backup ARGS="--dest /backup/stroke"`. Add `--include-bundles` only if the bundle licences allow the archive to leave the server (check the `redistributable` column of `bundles.tsv`); otherwise copy or rebuild the bundles as in section 3.
2. **Transfer the backup** over an encrypted channel (for example `rsync` over SSH). It contains case data. On the new server, check it with `sha256sum -c SHA256SUMS` inside the backup directory.
3. **Prepare the new checkout.** Clone the repository, check out the commit from `manifest.json`, and copy the configuration by hand (section 3): `.env` and any Compose override that is not in the repository.
4. **Adapt `.env`** for the new server (section 5): at least `APP_PUBLIC_BASE_URL`, `CORS_ORIGINS` and `DOCKER_EXECUTOR_HOST_PATH_MAP` (the absolute path of `./data` on the new host); for the pipeline stack also `COMPOSE_PROFILES=pipelines`, `API_PIPELINES_DIR=/app/pipelines` and `API_STEP_MANIFESTS_DIR=/app/steps`. Keep the same `AUTH_SECRET_KEY`, so that existing tokens and share links stay valid.
5. **Restore** into the stopped, empty stack: `make ops-restore BACKUP=<backup directory>`. The checks, the refusals and the `--force` option are in [backup-restore.md](backup-restore.md).
6. **Bring back the bundles** (section 3), then `docker compose up -d` (the `pipelines` profile as in section 4). The api runs the migrations on start.
7. **Pull the step images** (section 3) and run the verification of section 6.

## 3. What is not in the backup

| Item | What to do on the new server |
|---|---|
| Reference bundle payloads (default backup) | Copy `data/bundles/<id>/<version>/` from the old server (list: `bundles.tsv`), or use a backup made with `--include-bundles`, or rebuild where a builder exists (below). Afterwards run `docker compose exec api python -m orchestrator.bundles --store db --root /app/data/bundles verify`. A bundle that cannot be redistributed may be copied only between servers that its terms cover. |
| Bundles built from the lab's own copies | The normative functional connectivity cohorts, the tract atlas, the coarse structural cache and the COGNET concept maps come from data and workflows that are not in the repository. Copy them, or rebuild with `steps/slnm-coarse/bundle/build_bundle.py` and `steps/cognet-stroke/bundle/build_bundle.py` as in [reference-data.md](../reference-data.md), then `python scripts/bundles/registry.py register <dir>`. |
| Bundles with public sources | `scripts/bundles/space_transform/build.sh WORK_DIR` builds `xfm-nlin6asym-to-nlin2009aasym` (needs `curl`, Python with nibabel, numpy and PyYAML, and ANTs `antsApplyTransforms` or an `ANTS_IMAGE`). `scripts/bundles/viewer_template/make_bundle.py` builds `mni152nlin6asym-t1w-2mm`, which is FSL-licensed and must be built on each server (commands in [reference-data.md](../reference-data.md), "The viewer-template bundle"). Register both as in that page. |
| Step images | Pinned by digest in `pipelines/<id>/registry.yaml`. The executor does not pull by default (`DOCKER_EXECUTOR_PULL_MISSING=false`), so run `docker pull <repository>@sha256:<digest>` for each image of the pipelines in use. Application images are rebuilt by `make rebuild` or `docker compose up -d --build`. |
| `.env` and secrets | Copy by hand over a secure channel (never through Git, chat or e-mail) and set permissions `600`. They include the database password, `AUTH_SECRET_KEY` and the mail settings. |
| TLS certificates, reverse proxy configuration | Install or reissue on the new server. |
| Compose overrides not in the repository | Copy by hand. |
| Redis | Not needed; the queue is transient. |
| Off-site backup jobs | Recreate the cron entry or systemd timer ([backup-restore.md](backup-restore.md), "Scheduling") and test one run. |

## 4. The `pipelines` profile and the deployment profile settings

Pipeline runs need the Compose profile `pipelines` (services `pipeline-worker`, `beat` and `docker-proxy`), set with `COMPOSE_PROFILES=pipelines` in `.env` or `docker compose --profile pipelines up -d --build` ([deployment.md](../deployment.md), "Pipeline runs"). Run exactly one `beat`.

The implementation and preset settings (which implementations are enabled for each slot) are rows in PostgreSQL, so a restore brings them back, including admin changes. Seeding is needed only on a database that was not restored from a backup, or after adding pipelines:

```sh
make seed-implementations PROFILE=deployment ARGS=--dry-run   # preview
make seed-implementations PROFILE=deployment
```

The command is safe to repeat and does not overwrite admin changes unless `ARGS=--reset` is given, which you should not use after a restore unless you mean to discard them. Its refusals (validation level, placeholder digests) are described in [deployment.md](../deployment.md).

## 5. DNS, URL and CORS

- Lower the TTL of the public DNS name a day before the move.
- In `.env` of the new server set `APP_PUBLIC_BASE_URL` (used in notification e-mails) and `CORS_ORIGINS` (origins allowed for browser calls) to the public URL ([configuration.md](../configuration.md)). Both must match the address users open; a wrong `CORS_ORIGINS` shows up as blocked browser requests.
- Test the new server before the switch with a hosts-file entry on your own machine, then change the DNS record. If another proxy terminates TLS, check that it passes the client address ([deployment.md](../deployment.md)).

## 6. Verification

Run these on the new server before the DNS change:

1. `docker compose ps`: the services of the stack, and of the `pipelines` profile, are running.
2. `make smoke` (calls `/api/health`).
3. `docker compose exec api python -m orchestrator.bundles --store db --root /app/data/bundles verify`, then `... list`: the bundles that the pipelines pin are present and verified.
4. Sign in, open a few cases and a finished run, and download a report. Compare the case and run counts with `manifest.json` of the backup.
5. Smoke run: if the deployment offers it, create a case with the synthetic example lesion ("Use the example lesion (synthetic)" in the Files step, see [user-guide/en.md](../user-guide/en.md)) and run the default pipeline. It is not patient data. Check that the run succeeds and that `GET /api/v1/runs/{id}/provenance` lists the expected image and bundle digests.
6. Check that e-mail links point to the new `APP_PUBLIC_BASE_URL`.

The restore test routine in [backup-restore.md](backup-restore.md) ("Testing a restore") also gives you the time each step takes.

## 7. Rollback

- Keep the old server running and **read-only** from the final backup until the new one is verified: no new uploads or runs, for example by stopping `api`, `pipeline-worker`, `worker` and `beat`. Anything created on the old server after the final backup is not on the new one.
- If verification fails, do not change DNS (or change it back), fix the new server and repeat the restore with `--force` as described in [backup-restore.md](backup-restore.md).
- If the new server was already in use and the move must be undone, take a backup there first and restore it on the old server. Never keep two writable servers with the same database lineage and `AUTH_SECRET_KEY`.
- Keep the old server and its backups for an agreed period (**Open decision** of the operator), then wipe the disks securely: they hold case data.
