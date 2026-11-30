"""``python -m app.cli.purge_legacy_cases`` (card LEGACY-01).

Runs on SQLite (create_all) and, with TEST_DB=postgres, on a database migrated to head.
The same command on a database migrated 0012 -> 0013 -> 0015 -> 0014 with back-filled
legacy studies is tested in tests/test_migrations_postgres.py.
"""

import json

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.cli import purge_legacy_cases as cli
from app.models import (
    Artifact,
    AuditEvent,
    Case,
    InputFile,
    Notification,
    PipelineRun,
    Report,
    RunInput,
    RunSlot,
    ShareLink,
    StepRun,
    User,
)
from app.services.storage import LocalStudyStorage
from tests import pgdb
from tests.case_rows import make_case_rows

TABLES = (
    Case,
    InputFile,
    PipelineRun,
    RunInput,
    RunSlot,
    StepRun,
    Artifact,
    Report,
    ShareLink,
    Notification,
)


@pytest.fixture()
def db(tmp_path):
    engine = pgdb.new_engine(tmp_path, "purge.db")
    with Session(engine) as session:
        yield session
    engine.dispose()


@pytest.fixture()
def storage(tmp_path):
    root = tmp_path / "studies"
    root.mkdir()
    return LocalStudyStorage(root)


@pytest.fixture()
def world(db, storage):
    owner = User(email="owner@example.org", full_name="Owner", role="researcher")
    db.add(owner)
    db.commit()
    legacy = [
        make_case_rows(db, owner.id, storage.root, legacy=True),
        make_case_rows(
            db,
            owner.id,
            storage.root,
            legacy=True,
            run_status="failed",
            keep_forever=True,
        ),
        make_case_rows(db, owner.id, storage.root, legacy=True, run_status="running"),
    ]
    v1 = [
        make_case_rows(db, owner.id, storage.root, legacy=False),
        make_case_rows(db, owner.id, storage.root, legacy=False, run_status="failed"),
    ]
    return legacy, v1


def counts(db) -> dict[str, int]:
    return {
        model.__tablename__: db.scalar(select(func.count()).select_from(model))
        for model in TABLES
    }


def test_dry_run_lists_and_changes_nothing(db, storage, world):
    legacy, v1 = world
    before = counts(db)

    report = cli.purge_legacy_cases(db, storage, execute=False)

    assert report["dry_run"] is True
    assert sorted(report["case_ids"]) == sorted(str(rows.case_id) for rows in legacy)
    assert report["counts"] == {
        "cases": 3,
        "cases_keep_forever": 1,
        "cases_deleted_at": 0,
        "pipeline_runs": 3,
        "pipeline_runs_active": 1,
        "step_runs": 6,
        "run_slots": 3,
        "run_inputs": 3,
        "input_files": 3,
        "artifacts": 3,
        "reports": 3,
        "share_links": 3,
        "notifications": 3,
        "audit_events_detached": 3,
        "case_directories": 3,
    }
    db.expire_all()
    assert counts(db) == before
    assert all(rows.case_dir.exists() for rows in legacy + v1)
    assert (
        db.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(AuditEvent.event_type == cli.AUDIT_EVENT)
        )
        == 0
    )


def test_yes_deletes_legacy_rows_and_files_and_keeps_v1_cases(db, storage, world):
    legacy, v1 = world

    report = cli.purge_legacy_cases(db, storage, execute=True)

    assert report["dry_run"] is False
    assert report["counts"]["cases"] == 3
    assert report["case_directories_removed"] == 3
    assert report["directory_failures"] == []
    db.expire_all()
    legacy_ids = [rows.case_id for rows in legacy]
    legacy_runs = [rows.run_id for rows in legacy]
    assert (
        db.scalar(select(func.count()).select_from(Case).where(Case.id.in_(legacy_ids)))
        == 0
    )
    for model in (PipelineRun, RunSlot, StepRun, RunInput):
        assert (
            db.scalar(
                select(func.count())
                .select_from(model)
                .where(
                    (model.id if model is PipelineRun else model.pipeline_run_id).in_(
                        legacy_runs
                    )
                )
            )
            == 0
        ), model.__tablename__
    for model in (InputFile, Artifact, Report, ShareLink, Notification):
        assert (
            db.scalar(
                select(func.count())
                .select_from(model)
                .where(model.case_id.in_(legacy_ids))
            )
            == 0
        ), model.__tablename__
    assert not any(rows.case_dir.exists() for rows in legacy)

    # audit events are kept, detached, and the purge itself is recorded
    for rows in legacy:
        event = db.get(AuditEvent, rows.audit_event_id)
        assert event is not None
        assert event.case_id is None and event.pipeline_run_id is None
    purge = db.scalars(
        select(AuditEvent).where(AuditEvent.event_type == cli.AUDIT_EVENT)
    ).one()
    assert purge.actor == cli.AUDIT_ACTOR
    details = json.loads(purge.details)
    assert sorted(details["case_ids"]) == sorted(str(i) for i in legacy_ids)
    assert details["counts"]["cases"] == 3

    # every row and file of the v1 cases is untouched
    for rows in v1:
        assert db.get(Case, rows.case_id) is not None
        assert db.get(PipelineRun, rows.run_id) is not None
        assert all(db.get(StepRun, step) is not None for step in rows.step_ids)
        assert db.get(Report, rows.report_id) is not None
        assert db.get(ShareLink, rows.share_link_id) is not None
        assert db.get(Notification, rows.notification_id) is not None
        assert db.get(AuditEvent, rows.audit_event_id).case_id == rows.case_id
        assert rows.case_dir.exists()
    assert counts(db) == {
        "cases": 2,
        "input_files": 2,
        "pipeline_runs": 2,
        "run_inputs": 2,
        "run_slots": 2,
        "step_runs": 4,
        "artifacts": 4,
        "reports": 2,
        "share_links": 2,
        "notifications": 2,
    }


def test_purge_is_idempotent(db, storage, world):
    cli.purge_legacy_cases(db, storage, execute=True)
    db.expire_all()
    before = counts(db)

    again = cli.purge_legacy_cases(db, storage, execute=True)

    assert again["case_ids"] == []
    assert set(again["counts"].values()) == {0}
    assert again["leftover_directories"] == []
    assert again["case_directories_removed"] == 0
    assert again["directory_failures"] == []
    db.expire_all()
    assert counts(db) == before
    assert (
        db.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(AuditEvent.event_type == cli.AUDIT_EVENT)
        )
        == 1
    )


def test_a_case_with_a_legacy_run_is_legacy_whatever_its_profile(db, storage, world):
    legacy, v1 = world
    # Defensive second marker: a run of the legacy pipeline marks its case.
    case = db.get(Case, legacy[0].case_id)
    case.deployment_profile = "on-premise"
    db.commit()

    ids = cli.legacy_case_ids(db)

    assert legacy[0].case_id in ids
    assert not {rows.case_id for rows in v1} & set(ids)


def test_a_failing_directory_does_not_stop_the_others_and_a_rerun_cleans_it(
    db, storage, world, monkeypatch
):
    legacy, v1 = world
    stuck = legacy[1].case_id
    real_remove = storage.remove_case_store

    def flaky(case_id):
        if case_id == stuck:
            raise OSError("disk error")
        return real_remove(case_id)

    monkeypatch.setattr(storage, "remove_case_store", flaky)
    report = cli.purge_legacy_cases(db, storage, execute=True)

    # rows are committed, the other directories are gone, the failure is reported
    assert report["case_directories_removed"] == 2
    assert report["directory_failures"] == [
        {"case_id": str(stuck), "error": "disk error"}
    ]
    db.expire_all()
    assert cli.legacy_case_ids(db) == []
    assert legacy[1].case_dir.exists()
    assert not legacy[0].case_dir.exists() and not legacy[2].case_dir.exists()
    assert all(rows.case_dir.exists() for rows in v1)

    # the purge audit event is the marker of the leftover directory
    dry = cli.purge_legacy_cases(db, storage, execute=False)
    assert dry["case_ids"] == [] and dry["leftover_directories"] == [str(stuck)]
    assert legacy[1].case_dir.exists()

    monkeypatch.setattr(storage, "remove_case_store", real_remove)
    again = cli.purge_legacy_cases(db, storage, execute=True)
    assert again["case_directories_removed"] == 1
    assert again["directory_failures"] == []
    assert not legacy[1].case_dir.exists()
    assert all(rows.case_dir.exists() for rows in v1)
    assert cli.purge_legacy_cases(db, storage, execute=False)[
        "leftover_directories"
    ] == []


def test_main_exits_non_zero_when_a_directory_failed(monkeypatch, capsys, tmp_path):
    def fake(db, storage, *, execute):
        return {
            "dry_run": False,
            "counts": {"cases": 1},
            "case_ids": ["x"],
            "directory_failures": [{"case_id": "x", "error": "disk error"}],
        }

    monkeypatch.setattr(cli, "purge_legacy_cases", fake)
    monkeypatch.setenv("STORAGE_ROOT", str(tmp_path))
    assert cli.main(["--yes"]) == 1
    assert json.loads(capsys.readouterr().out)["directory_failures"]


def test_main_defaults_to_dry_run_and_prints_json(monkeypatch, capsys, tmp_path):
    calls = []

    def fake(db, storage, *, execute):
        calls.append(execute)
        return {"dry_run": not execute, "counts": {"cases": 0}, "case_ids": []}

    monkeypatch.setattr(cli, "purge_legacy_cases", fake)
    monkeypatch.setenv("STORAGE_ROOT", str(tmp_path))

    assert cli.main([]) == 0
    assert json.loads(capsys.readouterr().out)["dry_run"] is True
    assert cli.main(["--dry-run"]) == 0
    capsys.readouterr()
    assert cli.main(["--yes"]) == 0
    assert json.loads(capsys.readouterr().out)["dry_run"] is False
    assert calls == [False, False, True]
    with pytest.raises(SystemExit):
        cli.main(["--yes", "--dry-run"])
