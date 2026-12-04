"""Batch upload support (card UPLOAD-01).

The web UI turns every file of a batch into its own case through the single-case calls
(create, upload, run). The API side is small: ``GET /config`` publishes the most files
one batch may hold (``BATCH_UPLOAD_MAX_FILES``), and runs are enqueued with a fair
priority so that a batch of one user does not hold back the runs of the others. Files
are synthetic bytes.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.api.v1 import deps
from app.core.config import Settings, get_settings
from app.models import AuditEvent, PipelineRun
from orchestrator.queue_order import PRIORITY_LEVELS as QUEUE_PRIORITY_LEVELS
from tests.test_api_v1 import V1Env


@pytest.fixture()
def v1(client):
    yield V1Env(client)


def mni_case(env: V1Env, headers=None) -> str:
    case_id = env.new_case(headers)
    assert env.upload(case_id, "lesion_mni", headers).status_code == 201
    return case_id


# ------------------------------------------------------------------- GET /config


def test_config_publishes_the_batch_limit(v1, monkeypatch):
    r = v1.client.get("/api/v1/config", headers=v1.alice)
    assert r.status_code == 200, r.text
    assert r.json()["batch_upload_max_files"] == 20

    monkeypatch.setenv("BATCH_UPLOAD_MAX_FILES", "5")
    get_settings.cache_clear()
    assert (
        v1.client.get("/api/v1/config", headers=v1.alice).json()[
            "batch_upload_max_files"
        ]
        == 5
    )


@pytest.mark.parametrize("value", ["0", "201", "many"])
def test_batch_limit_out_of_range_is_refused(monkeypatch, value):
    monkeypatch.setenv("BATCH_UPLOAD_MAX_FILES", value)
    with pytest.raises(ValueError):
        Settings()


def test_empty_batch_limit_means_the_default(monkeypatch):
    monkeypatch.setenv("BATCH_UPLOAD_MAX_FILES", "")
    assert Settings().batch_upload_max_files == 20


# ------------------------------------------------------------------ batch flow


def test_batch_of_cases_through_the_single_case_calls(v1):
    """What the batch page does for each file: one case, one upload, one run; each step
    audited as for a single case, and no file name stored anywhere."""
    v1.enable_all()
    names = ["patient-a.nii.gz", "patient-b.nii.gz", "patient-c.nii.gz"]
    runs = []
    for name in names:
        case_id = v1.new_case()
        up = v1.upload(case_id, "lesion_mni", name=name)
        assert up.status_code == 201, up.text
        r = v1.start(case_id)
        assert r.status_code == 201, r.text
        runs.append(r.json()["id"])
    assert len(set(runs)) == 3
    with v1.Session() as db:
        events = [e.event_type for e in db.scalars(select(AuditEvent))]
        details = " ".join(e.details or "" for e in db.scalars(select(AuditEvent)))
    for kind in ("case_created", "input_uploaded", "run_created"):
        assert events.count(kind) == 3
    assert "patient-" not in details


def test_a_bad_file_does_not_block_the_other_cases(v1):
    v1.enable_all()
    good = mni_case(v1)
    bad = v1.new_case()
    refused = v1.upload(bad, "lesion_mni", data=b"not a nifti")
    assert refused.status_code == 422
    assert refused.json()["code"] == "invalid_input_file"
    assert v1.start(good).status_code == 201
    # The case of the refused file has no input: no run can start on it.
    assert v1.start(bad).json()["code"] == "no_inputs"


# -------------------------------------------------------------- fair queue order


def test_runs_are_enqueued_with_a_fair_priority(v1):
    """Priority = the creator's other active runs: alice's batch gets 0, 1, 2; bob's
    first run gets 0 and is served before alice's second and third."""
    v1.enable_all()
    for _ in range(3):
        assert v1.start(mni_case(v1)).status_code == 201
    assert v1.queue.priorities == [0, 1, 2]

    assert v1.start(mni_case(v1, v1.bob), v1.bob).status_code == 201
    assert v1.queue.priorities[-1] == 0

    # A run that is no longer active does not count: alice's next run moves up by one.
    first = v1.queue.enqueued[0]
    r = v1.client.post(f"/api/v1/runs/{first}/cancel", headers=v1.alice)
    assert r.status_code in (200, 202), r.text
    with v1.Session() as db:
        assert db.get(PipelineRun, first).status == "canceled"
    assert v1.start(mni_case(v1)).status_code == 201
    assert v1.queue.priorities[-1] == 2


def test_fair_priority_is_capped_at_the_lowest_level(v1):
    v1.enable_all()
    for _ in range(QUEUE_PRIORITY_LEVELS + 1):
        assert v1.start(mni_case(v1)).status_code == 201
    assert v1.queue.priorities[-2:] == [
        QUEUE_PRIORITY_LEVELS - 1,
        QUEUE_PRIORITY_LEVELS - 1,
    ]


def test_celery_queue_sends_the_priority(monkeypatch):
    sent = {}

    class Result:
        id = "task-1"

    def apply_async(*, args, priority):
        sent.update(args=args, priority=priority)
        return Result()

    from worker import tasks

    monkeypatch.setattr(tasks.run_pipeline, "apply_async", apply_async)
    run_id = "00000000-0000-0000-0000-000000000001"
    assert deps.CeleryRunQueue().enqueue(run_id, priority=3) == "task-1"
    assert sent == {"args": [run_id], "priority": 3}


def test_celery_has_one_list_per_priority_level():
    from worker.celery_app import PIPELINE_PRIORITY_LEVELS, celery_app

    assert PIPELINE_PRIORITY_LEVELS == QUEUE_PRIORITY_LEVELS
    assert celery_app.conf.broker_transport_options["priority_steps"] == list(
        range(QUEUE_PRIORITY_LEVELS)
    )


# ------------------------------------------------------------- crash recovery


def _age_runs(env: V1Env, seconds: int, status: str | None = None) -> None:
    from datetime import timedelta

    from app.models._common import utcnow

    with env.Session() as db:
        for run in db.scalars(select(PipelineRun)):
            run.updated_at = utcnow() - timedelta(seconds=seconds)
            if status is not None:
                run.status = status
        db.commit()


def _recover(env: V1Env, sent: list, **limits):
    from orchestrator.queue_order import recover

    with env.Session() as db:
        return recover(
            db,
            lambda run_id, priority, task_id: sent.append((run_id, priority, task_id)),
            lease_seconds=limits.get("lease", 600),
            queued_recovery_seconds=limits.get("queued", 3600),
        )


def test_recovery_keeps_a_queued_batch_behind_another_users_first_run(v1):
    """Runs waiting in the queue for hours are not "stale drivers": when the recovery
    re-enqueues them (lost message), each keeps its fair level and the creation order,
    so alice's batch stays behind bob's first run, and nothing is re-enqueued twice."""
    v1.enable_all()
    alice = [v1.start(mni_case(v1)).json()["id"] for _ in range(3)]
    bob = v1.start(mni_case(v1, v1.bob), v1.bob).json()["id"]
    _age_runs(v1, 2 * 3600)

    sent: list = []
    _recover(v1, sent)
    assert [str(run_id) for run_id, _p, _t in sent] == [*alice, bob]
    assert [p for _r, p, _t in sent] == [0, 1, 2, 0]
    # What Redis serves first: lowest level, then first in.
    served = [
        str(run_id)
        for _i, (run_id, _p, _t) in sorted(enumerate(sent), key=lambda x: (x[1][1], x[0]))
    ]
    assert served == [alice[0], bob, alice[1], alice[2]]

    # The new message owns the lease; the run is not re-enqueued again at once.
    with v1.Session() as db:
        owners = {str(r.id): r.orchestrator_task_id for r in db.scalars(select(PipelineRun))}
    assert all(owners[str(run_id)] == task for run_id, _p, task in sent)
    again: list = []
    _recover(v1, again)
    assert again == []


def test_recovery_leaves_runs_that_are_just_waiting_in_the_queue(v1):
    v1.enable_all()
    v1.start(mni_case(v1))
    _age_runs(v1, 20 * 60)  # older than the lease, younger than the queued limit
    sent: list = []
    assert _recover(v1, sent) == []


def test_recovery_restarts_a_running_run_without_driver_at_once(v1):
    v1.enable_all()
    run_id = v1.start(mni_case(v1)).json()["id"]
    _age_runs(v1, 11 * 60, status="running")
    sent: list = []
    _recover(v1, sent)
    assert [(str(r), p, t) for r, p, t in sent] == [(run_id, None, None)]


def test_recovery_task_sends_priority_and_task_id(v1, monkeypatch):
    from worker import tasks

    v1.enable_all()
    v1.start(mni_case(v1))
    v1.start(mni_case(v1))
    _age_runs(v1, 2 * 3600)
    calls = []
    monkeypatch.setattr(tasks, "SessionLocal", v1.Session)
    monkeypatch.setattr(
        tasks.run_pipeline, "apply_async", lambda **kw: calls.append(kw)
    )
    assert tasks.recover_pipeline_runs() == 2
    assert [c["priority"] for c in calls] == [0, 1]
    assert all(c["task_id"] for c in calls)
