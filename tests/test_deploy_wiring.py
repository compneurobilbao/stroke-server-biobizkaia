"""Deployment wiring of pipeline runs (card F0-15a): task routing and Compose config."""

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from worker.celery_app import PIPELINE_QUEUE, celery_app

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = ROOT / "docker-compose.yml"


def _queue(task_name: str) -> str:
    route = celery_app.amqp.router.route({}, task_name)
    return route["queue"].name


def test_pipeline_tasks_route_to_pipelines_queue():
    assert PIPELINE_QUEUE == "pipelines"
    assert _queue("worker.tasks.run_pipeline") == "pipelines"
    assert _queue("worker.tasks.recover_pipeline_runs") == "pipelines"


def test_only_pipeline_tasks_are_registered():
    """The legacy ``process_study`` and ``recover_legacy_runs`` tasks are gone (LEGACY-01)."""
    import worker.tasks  # noqa: F401  (registers the tasks)

    names = {name for name in celery_app.tasks if name.startswith("worker.")}
    assert names == {"worker.tasks.run_pipeline", "worker.tasks.recover_pipeline_runs"}
    assert set(celery_app.conf.beat_schedule) == {"recover-pipeline-runs"}


def test_beat_schedules_recovery_task_that_is_routed():
    entry = celery_app.conf.beat_schedule["recover-pipeline-runs"]
    assert entry["task"] == "worker.tasks.recover_pipeline_runs"
    assert _queue(entry["task"]) == "pipelines"


def test_no_explicit_queue_list_so_default_worker_keeps_only_default_queue():
    # task_queues would make a worker without -Q consume every declared queue.
    assert not celery_app.conf.task_queues or [
        q.name for q in celery_app.conf.task_queues
    ] == [celery_app.conf.task_default_queue]


@pytest.fixture(scope="module")
def compose():
    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]


def test_pipeline_services_are_behind_the_pipelines_profile(compose):
    for name in ("pipeline-worker", "beat", "docker-proxy"):
        assert "pipelines" in compose[name]["profiles"], name
    for name, svc in compose.items():
        if name not in ("pipeline-worker", "beat", "docker-proxy"):
            assert "profiles" not in svc, f"{name} must stay in the default stack"


def test_default_stack_has_no_celery_worker(compose):
    """Nothing is sent to the default queue: the only worker is pipeline-worker (profile)."""
    assert "worker" not in compose
    for name, svc in compose.items():
        if "profiles" not in svc:
            assert "celery" not in str(svc.get("command", "")), name
    assert "worker" not in compose["api"].get("depends_on", {})


def test_no_legacy_processor_settings_in_compose_or_env_example(compose):
    """The legacy processor (dummy / compneuro-anatproc) and its settings are removed."""
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    for service in compose.values():
        for key in service.get("environment") or {}:
            assert not key.startswith(("PROCESSOR_", "COMPNEURO_")), key
    for key in ("PROCESSOR_", "COMPNEURO_", "WORKER_DOCKERFILE"):
        assert key not in example, key


def test_pipeline_worker_consumes_only_pipelines_queue(compose):
    pw = compose["pipeline-worker"]
    assert "-Q pipelines" in pw["command"]
    assert pw["build"]["dockerfile"] == "worker/Dockerfile"
    assert set(pw["networks"]) == {"default", "executor-net"}
    assert "docker-proxy" in pw["depends_on"]
    env = pw["environment"]
    for key in (
        "DOCKER_PROXY_URL",
        "DOCKER_EXECUTOR_HOST_PATH_MAP",
        "BUNDLE_ROOT",
        "PIPELINES_DIR",
        "STEP_MANIFESTS_DIR",
        "ORCHESTRATOR_EXECUTOR",
        "ORCHESTRATOR_MAX_ATTEMPTS",
    ):
        assert key in env, key


def test_api_forwards_presets_dir_with_an_empty_default(compose):
    """PRESETS_DIR reaches the API (and `make seed`, which execs in it); unset means empty,
    which resolve_presets_dir treats as the pipelines directory."""
    assert compose["api"]["environment"]["PRESETS_DIR"] == "${PRESETS_DIR:-}"
    keys = {
        line.split("=", 1)[0].lstrip("# ").strip()
        for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
        if "=" in line
    }
    assert "PRESETS_DIR" in keys


def test_only_proxy_and_pipeline_worker_join_executor_net(compose):
    members = {n for n, s in compose.items() if "executor-net" in s.get("networks", [])}
    assert members == {"docker-proxy", "pipeline-worker"}


def test_beat_is_single_instance_without_a_worker_role(compose):
    beat = compose["beat"]
    assert " beat " in beat["command"]
    assert "worker " not in beat["command"].split("celery", 1)[1].replace(
        "worker.celery_app", ""
    )
    assert "deploy" not in beat and "scale" not in beat
    assert "executor-net" not in beat.get("networks", [])


def test_env_example_declares_pipeline_variables():
    keys = {
        line.split("=", 1)[0].lstrip("# ").strip()
        for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
        if "=" in line
    }
    for key in (
        "DOCKER_PROXY_URL",
        "DOCKER_EXECUTOR_HOST_PATH_MAP",
        "BUNDLE_ROOT",
        "PIPELINES_DIR",
        "STEP_MANIFESTS_DIR",
        "ORCHESTRATOR_EXECUTOR",
        "ORCHESTRATOR_WORKER_CONCURRENCY",
    ):
        assert key in keys, key


@pytest.mark.skipif(shutil.which("docker") is None, reason="docker CLI not available")
@pytest.mark.parametrize("profile_args", [[], ["--profile", "pipelines"]])
def test_compose_config_is_valid(profile_args):
    result = subprocess.run(
        ["docker", "compose", *profile_args, "config", "-q"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_pipeline_worker_receives_its_concurrency_and_smtp_settings(compose):
    # The command reads ORCHESTRATOR_WORKER_CONCURRENCY inside the container, so the variable
    # must be passed in; the run notifications need the same SMTP settings as the other services.
    env = compose["pipeline-worker"]["environment"]
    assert env["ORCHESTRATOR_WORKER_CONCURRENCY"] == "${ORCHESTRATOR_WORKER_CONCURRENCY:-2}"
    assert "ORCHESTRATOR_WORKER_CONCURRENCY" in compose["pipeline-worker"]["command"]
    for key in ("APP_PUBLIC_BASE_URL", "NOTIFICATIONS_EMAIL_ENABLED", "SMTP_HOST", "SMTP_PORT",
                "SMTP_USERNAME", "SMTP_PASSWORD", "SMTP_FROM_EMAIL", "SMTP_USE_TLS"):
        assert env[key] == compose["api"]["environment"][key], key


def test_settings_tolerate_leftover_legacy_keys_in_env_file(tmp_path, monkeypatch):
    """An existing .env may still set variables of the removed legacy processor."""
    from app.core.config import Settings

    env_file = tmp_path / ".env"
    env_file.write_text(
        "PROCESSOR_BACKEND=compneuro\n"
        "COMPNEURO_COMMAND=bash /app/src/apreproc_launcher.sh\n"
        "WORKER_DOCKERFILE=worker/Dockerfile.compneuro\n"
        "ALLOWED_EXTENSIONS=.nii.gz\n"
        "MAX_UPLOAD_SIZE_MB=7\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("SHARE_LINK_EXPIRE_HOURS", "72")
    settings = Settings(_env_file=env_file)
    assert settings.max_upload_size_mb == 7
    assert not hasattr(settings, "processor_backend")
