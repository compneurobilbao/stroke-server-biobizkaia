"""End-to-end check of a local synthetic stack through the HTTP API (card DOCS-03).

Runs analyses on synthetic lesion masks against a stack started with
``scripts/dev/synthetic_stack.sh up`` and checks that every run succeeds and has a research
report PDF. Standard library only, so it runs with any Python 3.9+ on the host.

    ADMIN_EMAIL=... ADMIN_PASSWORD=... python3 scripts/dev/synthetic_smoke.py [options]

Two runs by default, started together:

1. upload: ``fixtures/data/mni_masks/lesion_left_medium.nii.gz`` uploaded as ``lesion_mni``,
   the preset ``mni-mask-analysis`` with the deployment defaults (in the ``ci`` profile the
   functional disconnection default is the stub);
2. example: the synthetic example lesion of the deployment (``EXAMPLE_INPUTS_DIR``), the same
   preset with the real flnm-fast step on the synthetic normative cohort
   (``functional-disconnection=flnm-fast-synthetic``).

Environment: ``BASE_URL`` (default ``http://localhost``), ``ADMIN_EMAIL`` (default
``synthetic-admin@example.org``) and ``ADMIN_PASSWORD`` (required). ``--out DIR`` keeps the
PDF reports and the provenance records. Nothing here is patient data.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DEFAULT_MASK = REPO / "fixtures" / "data" / "mni_masks" / "lesion_left_medium.nii.gz"
PIPELINE = "stroke-lnm"
FINISHED = {"succeeded", "failed", "canceled"}


class ApiError(RuntimeError):
    pass


class Client:
    def __init__(self, base_url: str) -> None:
        self.base = base_url.rstrip("/")
        self.token: str | None = None

    def request(
        self,
        method: str,
        path: str,
        body=None,
        *,
        raw: bytes | None = None,
        content_type: str | None = None,
        expect=(200, 201),
    ) -> bytes:
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        data = raw
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            content_type = "application/json"
        if content_type:
            headers["Content-Type"] = content_type
        req = urllib.request.Request(
            self.base + path, data=data, method=method, headers=headers
        )
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                status, payload = resp.status, resp.read()
        except urllib.error.HTTPError as exc:
            status, payload = exc.code, exc.read()
        except urllib.error.URLError as exc:
            raise ApiError(
                f"{method} {self.base}{path}: {exc.reason} (is the stack up?)"
            ) from None
        if status not in expect:
            raise ApiError(
                f"{method} {path}: HTTP {status}: {payload[:500].decode('utf-8', 'replace')}"
            )
        return payload

    def json(self, method: str, path: str, body=None, **kw):
        return json.loads(self.request(method, path, body, **kw) or b"null")

    def upload(self, path: str, field: str, filename: str, content: bytes):
        boundary = uuid.uuid4().hex
        head = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
            "Content-Type: application/gzip\r\n\r\n"
        ).encode("utf-8")
        raw = head + content + f"\r\n--{boundary}--\r\n".encode("utf-8")
        return json.loads(
            self.request(
                "PUT",
                path,
                raw=raw,
                content_type=f"multipart/form-data; boundary={boundary}",
            )
        )


def log(message: str) -> None:
    print(message, flush=True)


def login(api: Client, email: str, secret: str) -> None:
    answer = api.json("POST", "/api/auth/login", {"email": email, "password": secret})
    api.token = answer["access_token"]
    log(f"signed in as {answer['user']['email']} ({answer['user']['role']})")


def pipeline_version(api: Client) -> str:
    pipelines = api.json("GET", "/api/v1/pipelines")
    versions = [p["version"] for p in pipelines if p["id"] == PIPELINE]
    if not versions:
        raise ApiError(
            f"pipeline {PIPELINE} is not loaded: is the layout step done (synthetic_stack.sh layout)?"
        )
    version = max(versions, key=lambda v: tuple(int(x) for x in v.split(".")))
    log(f"pipeline {PIPELINE} {version}")
    return version


def check_preset(api: Client, version: str, preset: str) -> None:
    presets = api.json(
        "GET", f"/api/v1/pipelines/{PIPELINE}/versions/{version}/presets"
    )
    found = {p["id"]: p for p in presets}
    if preset not in found:
        raise ApiError(
            f"preset {preset} is not enabled (enabled: {sorted(found)}): run synthetic_stack.sh seed"
        )
    log(
        f"preset {preset} {found[preset]['version']}: available={found[preset]['available']}"
    )


def start_run(
    api: Client,
    version: str,
    label: str,
    preset: str,
    *,
    mask: Path | None,
    example: str | None,
    implementations: dict[str, str],
) -> str:
    case = api.json("POST", "/api/v1/cases", {})
    case_id = case["id"]
    if example:
        api.json(
            "POST",
            f"/api/v1/cases/{case_id}/inputs/lesion_mni/example",
            {"example_id": example},
        )
        source = f"example {example}"
    else:
        # The original file name never matters: the API stores a generated BIDS name.
        api.upload(
            f"/api/v1/cases/{case_id}/inputs/lesion_mni",
            "file",
            "lesion_mask.nii.gz",
            mask.read_bytes(),
        )
        source = f"upload {mask.name}"
    request = {
        "input_roles": ["lesion_mni"],
        "preset": {"id": preset},
        "implementations": implementations,
    }
    plan = api.json(
        "POST", f"/api/v1/pipelines/{PIPELINE}/versions/{version}/plan", request
    )
    if not plan["feasible"]:
        raise ApiError(f"{label}: plan not feasible: {json.dumps(plan['reasons'])}")
    selected = [s["name"] for s in plan["slots"] if s["status"] == "selected"]
    run = api.json(
        "POST",
        f"/api/v1/cases/{case_id}/runs",
        {
            "pipeline_id": PIPELINE,
            "pipeline_version": version,
            "preset": {"id": preset},
            "implementations": implementations,
        },
    )
    log(
        f"[{label}] case {case['subject_label']} ({source}), run {run['id']} queued; slots: {', '.join(selected)}"
    )
    return run["id"]


def wait(api: Client, runs: dict[str, str], timeout: float) -> dict[str, dict]:
    deadline = time.monotonic() + timeout
    seen: dict[tuple[str, str], str] = {}
    done: dict[str, dict] = {}
    while len(done) < len(runs):
        if time.monotonic() > deadline:
            raise ApiError(
                f"runs not finished after {timeout:.0f} s: {sorted(set(runs) - set(done))}"
            )
        for label, run_id in runs.items():
            if label in done:
                continue
            run = api.json("GET", f"/api/v1/runs/{run_id}")
            for step in run["steps"]:
                key = (label, step["id"])
                if seen.get(key) != step["status"]:
                    seen[key] = step["status"]
                    log(f"[{label}] {step['slot']}: {step['status']}")
            if run["status"] in FINISHED:
                log(f"[{label}] run {run['status']}")
                done[label] = run
        time.sleep(5)
    return done


def check_run(api: Client, label: str, run: dict, out: Path | None) -> list[str]:
    problems = []
    if run["status"] != "succeeded":
        problems.append(
            f"[{label}] run {run['id']} {run['status']}: {run.get('failure_code')} {run.get('failure_message')}"
        )
        for step in run["steps"]:
            if step["status"] == "failed" and step.get("log_available"):
                tail = api.request(
                    "GET",
                    f"/api/v1/runs/{run['id']}/steps/{step['id']}/log?tail_bytes=4000",
                )
                log(
                    f"[{label}] log of {step['slot']}:\n{tail.decode('utf-8', 'replace')}"
                )
        return problems
    reports = api.json("GET", f"/api/v1/runs/{run['id']}/reports")
    if not reports:
        return [f"[{label}] run {run['id']} succeeded without a report"]
    pdf = api.request("GET", f"/api/v1/runs/{run['id']}/reports/{reports[0]['id']}/pdf")
    if not pdf.startswith(b"%PDF-"):
        problems.append(f"[{label}] report {reports[0]['id']} is not a PDF")
    provenance = api.json("GET", f"/api/v1/runs/{run['id']}/provenance")
    artifacts = api.json("GET", f"/api/v1/runs/{run['id']}/artifacts")
    log(
        f"[{label}] report PDF {len(pdf)} bytes ({reports[0]['language']}), {len(artifacts)} artefacts, provenance ok"
    )
    if out:
        out.mkdir(parents=True, exist_ok=True)
        (out / f"{label}-report.pdf").write_bytes(pdf)
        (out / f"{label}-provenance.json").write_text(
            json.dumps(provenance, indent=2), encoding="utf-8"
        )
    return problems


def parse_implementations(items: list[str]) -> dict[str, str]:
    out = {}
    for item in items:
        slot, sep, impl = item.partition("=")
        if not sep:
            raise SystemExit(
                f"--implementation needs slot=implementation, got {item!r}"
            )
        out[slot] = impl
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--preset", default="mni-mask-analysis")
    ap.add_argument(
        "--mask", type=Path, default=DEFAULT_MASK, help="lesion mask for the upload run"
    )
    ap.add_argument(
        "--implementation",
        action="append",
        default=[],
        metavar="SLOT=ID",
        help="implementation for the upload run (repeatable)",
    )
    ap.add_argument(
        "--example-implementation",
        action="append",
        metavar="SLOT=ID",
        help="implementation for the example run (default functional-disconnection=flnm-fast-synthetic)",
    )
    ap.add_argument(
        "--no-example", action="store_true", help="skip the run on the example input"
    )
    ap.add_argument(
        "--timeout", type=float, default=1800, help="seconds to wait for the runs"
    )
    ap.add_argument(
        "--out", type=Path, help="keep the reports and provenance records here"
    )
    args = ap.parse_args(argv)

    secret = os.environ.get("ADMIN_PASSWORD")
    if not secret:
        print(
            "ADMIN_PASSWORD is not set (the password printed by synthetic_stack.sh admin)",
            file=sys.stderr,
        )
        return 2
    api = Client(os.environ.get("BASE_URL", "http://localhost"))
    try:
        login(api, os.environ.get("ADMIN_EMAIL", "synthetic-admin@example.org"), secret)
        version = pipeline_version(api)
        check_preset(api, version, args.preset)
        runs = {
            "upload": start_run(
                api,
                version,
                "upload",
                args.preset,
                mask=args.mask,
                example=None,
                implementations=parse_implementations(args.implementation),
            )
        }
        if not args.no_example:
            examples = api.json("GET", "/api/v1/example-inputs")
            lesion = [e for e in examples if e["role"] == "lesion_mni"]
            if not lesion:
                raise ApiError(
                    "no example input offered: is EXAMPLE_INPUTS_DIR set in .env?"
                )
            impl = parse_implementations(
                args.example_implementation
                or ["functional-disconnection=flnm-fast-synthetic"]
            )
            runs["example"] = start_run(
                api,
                version,
                "example",
                args.preset,
                mask=None,
                example=lesion[-1]["id"],
                implementations=impl,
            )
        finished = wait(api, runs, args.timeout)
        problems = [
            p
            for label, run in finished.items()
            for p in check_run(api, label, run, args.out)
        ]
    except ApiError as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 1
    if problems:
        print("FAILED:\n" + "\n".join(problems), file=sys.stderr)
        return 1
    log("OK: every run succeeded and has a research report PDF")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
