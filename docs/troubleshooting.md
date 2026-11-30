# Troubleshooting

## The GUI Does Not Load

Check `docker compose ps` and the logs of `reverse-proxy` and `frontend`.

## The API Does Not Respond

Check `/api/health`, migrations and the connection to PostgreSQL.

## The Run Stays Queued

Pipeline runs are driven by `pipeline-worker`, which only starts with the Compose profile `pipelines` (`COMPOSE_PROFILES=pipelines`, see `docs/deployment.md`). Check that `pipeline-worker` and `redis` are up: `docker compose ps` and `docker compose logs pipeline-worker`.

## A Step Fails

Open the run page and read the log of the failed step (also `GET /api/v1/runs/{run_id}/steps/{step_run_id}/log`). Then check the `pipeline-worker` logs and the executor settings (`ORCHESTRATOR_EXECUTOR`, `DOCKER_EXECUTOR_*`, `docs/configuration.md`, "Pipeline runs").

## No Report

The report is produced by the `report` step of the pipeline. If the run finished without one, check whether the selected plan includes the report (a preset may leave it `not_requested`) and the log of the `report` step.

## Settings Of Removed Features

The legacy studies flow and its processor settings (`PROCESSOR_*`, `COMPNEURO_*`, `WORKER_DOCKERFILE`, `GENERATE_*`, `NIFTI_*`) were removed in LEGACY-01. A `.env` that still sets them keeps working (unknown variables are ignored); they have no effect and can be deleted.
