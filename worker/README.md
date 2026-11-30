# Worker

This folder contains the Celery application and its tasks. Long work never runs inside the HTTP request-response cycle.

## Responsibility

- Consume tasks from Redis.
- Drive pipeline runs with the orchestrator (`orchestrator/`): resolve inputs, submit each step through an executor, check outputs against the contract, record artefacts, provenance and states.
- Recover runs whose task was lost.
- Record internal notifications and send optional emails when a run ends.

## Code Layout

- `celery_app.py`: creates the Celery application using `CELERY_BROKER_URL` and `CELERY_RESULT_BACKEND`, routes the pipeline tasks to the `pipelines` queue and schedules the recovery pass for `beat`.
- `tasks.py`: `run_pipeline(run_id)` and `recover_pipeline_runs()`.
- `Dockerfile`: the only worker image (slim Python, platform code, no processor), used by the `worker`, `pipeline-worker` and `beat` services.

The legacy `process_study` task, its recovery and the `compneuro-anatproc` image (`Dockerfile.compneuro`) were removed in LEGACY-01 (docs/data-model.md section 10).

## Critical Limit

The worker must not implement image analysis or medical interpretation. It only coordinates execution, states, logs and persistence. Processing tools enter only as steps under the step contract (docs/processing-pipeline.md).
