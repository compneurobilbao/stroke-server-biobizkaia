from datetime import timedelta
from pathlib import Path
from uuid import UUID

import pytest

from app.cli import retention as retention_cli
from app.core.config import get_settings
from app.models._common import utcnow
from app.models.audit_event import AuditEvent
from app.models.case import Case
from app.models.notification import Notification
from app.models.user import User, UserRole
from app.schemas.admin import AdminServiceHealth
from app.services.auth import hash_password, normalize_email
from app.services.retention import apply_retention_policy
from app.services.storage import LocalStudyStorage
from tests.case_rows import make_case_rows


def test_healthcheck(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_login_returns_token_and_records_audit_event(client):
    create_test_user(
        client, "admin@example.org", "secret-pass", role=UserRole.admin.value
    )

    response = client.post(
        "/api/auth/login",
        json={"email": "admin@example.org", "password": "secret-pass"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["token_type"] == "bearer"
    assert payload["access_token"]
    assert payload["user"]["role"] == "admin"

    db = client.app.state.testing_session_local()
    event = (
        db.query(AuditEvent).filter(AuditEvent.event_type == "login_succeeded").one()
    )
    assert event.actor == "admin@example.org"
    assert event.actor_user_id is not None
    db.close()


def test_unauthenticated_request_returns_error_code(client):
    response = client.get("/api/auth/me")

    assert response.status_code == 401
    assert response.json() == {
        "detail": "Not authenticated",
        "code": "not_authenticated",
    }


def test_login_rejects_invalid_password(client):
    create_test_user(client, "researcher@example.org", "secret-pass")

    response = client.post(
        "/api/auth/login",
        json={"email": "researcher@example.org", "password": "bad-pass"},
    )

    assert response.status_code == 401
    assert response.json() == {
        "detail": "Invalid credentials",
        "code": "invalid_credentials",
    }


def test_retention_dry_run_does_not_delete_case(client):
    _, user_id = auth_headers(client, "researcher@example.org", "secret-pass")
    storage = LocalStudyStorage(Path(get_settings().storage_root))
    db = client.app.state.testing_session_local()
    rows = make_case_rows(db, user_id, storage.root, legacy=False)
    _age_case(db, rows.case_id, days=120)

    result = apply_retention_policy(db, storage, 90, dry_run=True)

    assert [candidate.id for candidate in result.candidates] == [rows.case_id]
    assert [candidate.status for candidate in result.candidates] == ["succeeded"]
    assert result.deleted == []
    assert db.get(Case, rows.case_id).deleted_at is None
    assert rows.case_dir.exists()
    db.close()


def test_retention_execute_deletes_only_expired_terminal_cases(client):
    _, user_id = auth_headers(client, "researcher@example.org", "secret-pass")
    storage = LocalStudyStorage(Path(get_settings().storage_root))
    db = client.app.state.testing_session_local()
    old = make_case_rows(db, user_id, storage.root, legacy=False)
    protected = make_case_rows(
        db, user_id, storage.root, legacy=False, keep_forever=True
    )
    active = make_case_rows(
        db, user_id, storage.root, legacy=False, run_status="running"
    )
    recent = make_case_rows(db, user_id, storage.root, legacy=False)
    for rows in (old, protected, active):
        _age_case(db, rows.case_id, days=120)

    result = apply_retention_policy(db, storage, 90, dry_run=False)

    assert [candidate.id for candidate in result.deleted] == [old.case_id]
    db.expire_all()
    assert db.get(Case, old.case_id).deleted_at is not None
    for rows in (protected, active, recent):
        assert db.get(Case, rows.case_id).deleted_at is None
        assert rows.case_dir.exists()
    assert not old.case_dir.exists()
    event = (
        db.query(AuditEvent)
        .filter(AuditEvent.event_type == "case_retention_deleted")
        .one()
    )
    assert event.case_id == old.case_id
    assert event.actor == "system/retention"
    db.close()


def test_retention_cli_blocks_execute_when_disabled(monkeypatch):
    monkeypatch.setattr("sys.argv", ["retention", "--execute"])

    try:
        retention_cli.main()
    except SystemExit as exc:
        assert "RETENTION_ENABLED=true" in str(exc)
    else:
        raise AssertionError("retention execute should require RETENTION_ENABLED=true")


def test_admin_can_create_researcher_user(client):
    admin_headers, _ = auth_headers(
        client, "admin@example.org", "secret-pass", role=UserRole.admin.value
    )

    response = client.post(
        "/api/users",
        json={
            "email": "new@example.org",
            "full_name": "New User",
            "password": "new-secret",
            "role": "researcher",
            "storage_quota_bytes": 2048,
        },
        headers=admin_headers,
    )

    assert response.status_code == 201
    assert response.json()["email"] == "new@example.org"
    assert response.json()["role"] == "researcher"
    assert response.json()["storage_quota_bytes"] == 2048


def test_admin_can_update_user_quota_and_delete_user_logically(client):
    admin_headers, _ = auth_headers(
        client, "admin@example.org", "secret-pass", role=UserRole.admin.value
    )
    user_id = create_test_user(client, "researcher@example.org", "secret-pass")

    updated = client.patch(
        f"/api/users/{user_id}",
        json={"storage_quota_bytes": 1024, "is_active": False},
        headers=admin_headers,
    )
    deleted = client.delete(f"/api/users/{user_id}", headers=admin_headers)
    listed = client.get("/api/users", headers=admin_headers)

    assert updated.status_code == 200
    assert updated.json()["storage_quota_bytes"] == 1024
    assert updated.json()["is_active"] is False
    assert deleted.status_code == 200
    assert deleted.json()["message"] == "User deleted"
    assert all(item["id"] != str(user_id) for item in listed.json())

    db = client.app.state.testing_session_local()
    user = db.get(User, user_id)
    event = db.query(AuditEvent).filter(AuditEvent.event_type == "user_deleted").one()
    assert user.deleted_at is not None
    assert user.is_active is False
    assert user.email.startswith("researcher+deleted-")
    assert event.actor == "admin@example.org"
    db.close()


def test_admin_can_create_clean_user_after_logical_delete(client):
    admin_headers, _ = auth_headers(
        client, "admin@example.org", "secret-pass", role=UserRole.admin.value
    )
    old_user_id = create_test_user(client, "researcher@example.org", "secret-pass")

    deleted = client.delete(f"/api/users/{old_user_id}", headers=admin_headers)
    recreated = client.post(
        "/api/users",
        json={
            "email": "researcher@example.org",
            "full_name": "New User",
            "password": "new-secret",
            "role": "researcher",
        },
        headers=admin_headers,
    )

    assert deleted.status_code == 200
    assert recreated.status_code == 201
    assert recreated.json()["email"] == "researcher@example.org"
    assert recreated.json()["id"] != str(old_user_id)

    db = client.app.state.testing_session_local()
    old_user = db.get(User, old_user_id)
    new_user = db.get(User, UUID(recreated.json()["id"]))
    assert old_user.deleted_at is not None
    assert old_user.email != "researcher@example.org"
    assert new_user.deleted_at is None
    assert new_user.email == "researcher@example.org"
    db.close()


def test_create_user_validation_error_returns_structured_detail(client):
    admin_headers, _ = auth_headers(
        client, "admin@example.org", "secret-pass", role=UserRole.admin.value
    )

    response = client.post(
        "/api/users",
        json={
            "email": "froga@froga.eus",
            "full_name": "Froga",
            "password": "short",
            "role": "researcher",
        },
        headers=admin_headers,
    )

    assert response.status_code == 422
    assert isinstance(response.json()["detail"], list)


def test_admin_cannot_delete_own_user(client):
    admin_headers, admin_id = auth_headers(
        client, "admin@example.org", "secret-pass", role=UserRole.admin.value
    )

    response = client.delete(f"/api/users/{admin_id}", headers=admin_headers)

    assert response.status_code == 409


def test_auth_me_includes_user_storage_quota_usage(client):
    headers, user_id = auth_headers(client, "researcher@example.org", "secret-pass")

    db = client.app.state.testing_session_local()
    user = db.get(User, user_id)
    user.storage_quota_bytes = 1024
    db.commit()
    # one input file of 9 bytes plus two artefacts of 9 and 2 bytes
    make_case_rows(db, user_id, Path(get_settings().storage_root), legacy=False)
    db.close()
    current = client.get("/api/auth/me", headers=headers)

    assert current.status_code == 200
    assert current.json()["storage_quota_bytes"] == 1024
    assert current.json()["storage_used_bytes"] == 20


def test_user_can_update_notification_preferences(client):
    headers, user_id = auth_headers(client, "researcher@example.org", "secret-pass")

    current = client.get("/api/me/notification-preferences", headers=headers)
    update = client.patch(
        "/api/me/notification-preferences",
        json={
            "notify_on_processing_completed": False,
            "notify_on_processing_failed": True,
        },
        headers=headers,
    )

    assert current.status_code == 200
    assert current.json()["notify_on_processing_completed"] is True
    assert update.status_code == 200
    assert update.json() == {
        "notify_on_processing_completed": False,
        "notify_on_processing_failed": True,
    }

    db = client.app.state.testing_session_local()
    user = db.get(User, user_id)
    assert user.notify_on_processing_completed is False
    db.close()


def test_user_lists_and_marks_own_notifications(client):
    headers, user_id = auth_headers(client, "researcher@example.org", "secret-pass")
    other_id = create_test_user(client, "other@example.org", "secret-pass")

    db = client.app.state.testing_session_local()
    own = Notification(
        recipient_user_id=user_id,
        event_type="processing_completed",
        title="Done",
        message="Your run finished",
        email_status="disabled",
    )
    other = Notification(
        recipient_user_id=other_id,
        event_type="processing_failed",
        title="Failed",
        message="Another run failed",
        email_status="disabled",
    )
    db.add_all([own, other])
    db.commit()
    own_id = own.id
    other_id = other.id
    db.close()

    listed = client.get("/api/notifications", headers=headers)
    marked = client.post(f"/api/notifications/{own_id}/read", headers=headers)
    forbidden = client.post(f"/api/notifications/{other_id}/read", headers=headers)

    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [str(own_id)]
    assert listed.json()[0]["case_id"] is None
    assert "study_id" not in listed.json()[0]
    assert marked.status_code == 200
    assert marked.json()["read_at"] is not None
    assert forbidden.status_code == 404


def test_researcher_cannot_create_users(client):
    headers, _ = auth_headers(client, "researcher@example.org", "secret-pass")

    response = client.post(
        "/api/users",
        json={
            "email": "new@example.org",
            "full_name": "New User",
            "password": "new-secret",
            "role": "researcher",
        },
        headers=headers,
    )

    assert response.status_code == 403


def test_admin_dashboard_returns_operational_summary(client, monkeypatch):
    import app.api.admin as routes

    monkeypatch.setattr(
        routes,
        "_redis_health",
        lambda settings: AdminServiceHealth(name="Redis", status="ok"),
    )
    monkeypatch.setattr(
        routes,
        "_inspect_worker_stats",
        lambda: (
            {
                "celery@worker-1": {"pool": {"max-concurrency": 1}},
                "celery@worker-2": {"pool": {"max-concurrency": 1}},
            },
            None,
        ),
    )
    _, researcher_id = auth_headers(client, "researcher@example.org", "secret-pass")
    admin_headers, _ = auth_headers(
        client, "admin@example.org", "secret-pass", role=UserRole.admin.value
    )
    root = Path(get_settings().storage_root)
    db = client.app.state.testing_session_local()
    make_case_rows(db, researcher_id, root, legacy=False, run_status="queued")
    failed = make_case_rows(db, researcher_id, root, legacy=False, run_status="failed")
    db.add(Case(owner_user_id=researcher_id, deployment_profile="research-public"))
    db.commit()
    db.close()

    response = client.get("/api/admin/dashboard", headers=admin_headers)

    assert response.status_code == 200
    payload = response.json()
    # each case with a run has a failed first attempt and a second one with the run's status
    assert payload["step_runs_by_status"] == {"failed": 3, "queued": 1}
    assert payload["queue"]["queued"] == 1
    assert payload["queue"]["failed"] == 3
    assert payload["queue"]["active"] == 1
    assert payload["queue"]["worker_replicas"] == 2
    assert payload["queue"]["worker_concurrency"] == 1
    assert payload["queue"]["processing_capacity"] == 2
    assert payload["queue"]["processing_available"] == 2
    assert payload["cases_by_status"] == {"queued": 1, "failed": 1, "no_run": 1}
    # The migrated schema (PostgreSQL run) also holds the system user of migration 0004.
    db = client.app.state.testing_session_local()
    expected_admins = (
        db.query(User)
        .filter(User.role == UserRole.admin.value, User.deleted_at.is_(None))
        .count()
    )
    db.close()
    assert payload["users"]["admins"] == expected_admins
    assert payload["users"]["researchers"] == 1
    assert payload["storage"]["exists"] is True
    assert payload["storage"]["used_bytes"] == 40
    recent = payload["recent_failed_steps"]
    assert len(recent) == 3
    assert str(failed.case_id) in {item["case_id"] for item in recent}
    assert {item["slot"] for item in recent} == {"normalise"}
    assert "3 failed step attempt(s) require review" in payload["alerts"]
    for removed in ("studies_by_status", "jobs_by_status", "recent_failed_jobs"):
        assert removed not in payload
    assert "Deprecation" not in response.headers


def test_researcher_cannot_access_admin_dashboard(client):
    headers, _ = auth_headers(client, "researcher@example.org", "secret-pass")

    response = client.get("/api/admin/dashboard", headers=headers)

    assert response.status_code == 403


def create_test_user(
    client, email: str, password: str, role: str = UserRole.researcher.value
):
    db = client.app.state.testing_session_local()
    user = User(
        email=normalize_email(email),
        full_name="Test User",
        hashed_password=hash_password(password),
        role=role,
        is_active=True,
    )
    db.add(user)
    db.commit()
    user_id = user.id
    db.close()
    return user_id


def auth_headers(
    client, email: str, password: str, role: str = UserRole.researcher.value
):
    user_id = create_test_user(client, email, password, role=role)
    response = client.post(
        "/api/auth/login", json={"email": email, "password": password}
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}, user_id


def _age_case(db, case_id, *, days: int) -> None:
    case = db.get(Case, case_id)
    case.created_at = utcnow() - timedelta(days=days)
    db.commit()


@pytest.mark.parametrize(
    "method,path",
    [
        ("get", "/api/studies"),
        ("post", "/api/studies/upload"),
        ("get", "/api/studies/00000000-0000-0000-0000-000000000000"),
        ("get", "/api/studies/00000000-0000-0000-0000-000000000000/download"),
        ("post", "/api/studies/00000000-0000-0000-0000-000000000000/share-links"),
        ("get", "/api/share/some-token/pdf"),
    ],
)
def test_legacy_endpoints_are_removed(client, method, path):
    """The legacy studies API and its share links are gone (LEGACY-01); /api/v1 replaces
    them. Nothing announces a deprecation any more."""
    headers, _ = auth_headers(client, "researcher@example.org", "secret-pass")

    response = getattr(client, method)(path, headers=headers)

    assert response.status_code in (404, 405)
    assert "Deprecation" not in response.headers
    paths = client.get("/api/openapi.json").json()["paths"]
    assert not [p for p in paths if p.startswith(("/api/studies", "/api/share"))]
