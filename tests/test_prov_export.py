"""W3C PROV (PROV-O, JSON-LD) export of run provenance (card FAIR-01, docs/provenance.md).

Unit tests map the contract's worked example records; API tests drive a synthetic run with
the case and run API helpers and check access, headers and that every digest of the stored
run record appears in the export.
"""

from __future__ import annotations

import copy
import json
import uuid
from pathlib import Path

import pytest

from app.api.v1.deps import case_file, storage_for
from app.core.config import get_settings
from app.models.pipeline_run import PipelineRun
from app.models.reference_bundle import ReferenceBundle
from app.services.prov_export import (
    MEDIA_TYPE,
    agent_id,
    digest_id,
    image_id,
    run_to_prov,
    step_activity_id,
)
from tests.test_api_v1 import V1Env

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "contracts" / "examples"


def load(name: str) -> dict:
    return json.loads((EXAMPLES / name).read_text(encoding="utf-8"))


def nodes(doc: dict) -> dict[str, dict]:
    return {n["@id"]: n for n in doc["@graph"]}


def types(node: dict) -> set[str]:
    t = node["@type"]
    return {t} if isinstance(t, str) else set(t)


def as_list(value) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def record_digests(record: dict) -> set[str]:
    """Every content digest of a run record: inputs, step inputs and outputs, bundles,
    images and the pipeline definition."""
    out = {record["pipeline"]["sha256"]}
    out |= {i["sha256"] for i in record.get("inputs", [])}
    for slot in record.get("slots", []):
        impl = slot.get("implementation") or {}
        if "@sha256:" in (impl.get("image") or ""):
            out.add(impl["image"].rsplit("@sha256:", 1)[1])
        out |= {b["content_digest"].split(":", 1)[1] for b in slot.get("bundles") or []}
    for step in record.get("steps", []):
        prov = step.get("provenance") or {}
        for key in ("inputs", "outputs"):
            out |= {i["sha256"] for i in prov.get(key) or []}
        if step["execution"].get("sif_sha256"):
            out.add(step["execution"]["sif_sha256"])
    return out


# ----------------------------------------------------------------------- mapping


def test_context_and_core_prov_types():
    record = load("provenance-run.json")
    doc = run_to_prov(record)
    assert doc["@context"]["prov"] == "http://www.w3.org/ns/prov#"
    graph = nodes(doc)
    run = graph[f"urn:uuid:{record['run_id']}"]
    assert "prov:Activity" in types(run)
    assert run["prov:endedAtTime"] == record["finished_at"]
    pipeline = graph[digest_id(record["pipeline"]["sha256"])]
    assert {"prov:Entity", "prov:Plan"} <= types(pipeline)
    assert run["prov:qualifiedAssociation"]["prov:hadPlan"] == pipeline["@id"]
    platform = graph[run["prov:qualifiedAssociation"]["prov:agent"]]
    assert "prov:SoftwareAgent" in types(platform)
    assert platform["schema:softwareVersion"] == record["platform"]["version"]


def test_one_activity_per_step_attempt_with_times_agent_and_image():
    record = load("provenance-run.json")
    graph = nodes(run_to_prov(record))
    slots = {s["slot"]: s for s in record["slots"]}
    for step in record["steps"]:
        execution = step["execution"]
        act = graph[
            step_activity_id(record["run_id"], step["slot"], execution["attempt"])
        ]
        assert "prov:Activity" in types(act)
        assert act["prov:startedAtTime"] == execution["started_at"]
        assert act["prov:endedAtTime"] == execution["finished_at"]
        assert act["dcterms:isPartOf"] == f"urn:uuid:{record['run_id']}"
        impl = slots[step["slot"]]["implementation"]
        agent = agent_id(impl["step"]["name"], impl["step"]["version"])
        assert agent in as_list(act["prov:wasAssociatedWith"])
        assert "prov:SoftwareAgent" in types(graph[agent])
        image = graph[image_id(execution["image"])]
        assert image["schema:identifier"] == execution["image"]
        assert image["@id"] in as_list(act["prov:used"])
        assert graph[agent]["ss:image"] == image["@id"]
        assert act["ss:parameters"] == step["provenance"]["parameters"]


def test_inputs_outputs_and_lineage():
    record = load("provenance-run.json")
    run_id = record["run_id"]
    graph = nodes(run_to_prov(record))
    for step in record["steps"]:
        act_id = step_activity_id(run_id, step["slot"], step["execution"]["attempt"])
        for item in step["provenance"]["outputs"]:
            entity = graph[digest_id(item["sha256"])]
            assert act_id in as_list(entity["prov:wasGeneratedBy"])
            assert entity["schema:contentSize"] == item["size_bytes"]
        for item in step["provenance"]["inputs"]:
            assert digest_id(item["sha256"]) in as_list(graph[act_id]["prov:used"])
    # The tract step used the lesion mask the intake step generated.
    tracts = graph[step_activity_id(run_id, "tract-disconnection", 1)]
    assert step_activity_id(run_id, "lesion-intake", 1) in as_list(
        tracts["prov:wasInformedBy"]
    )
    run = graph[f"urn:uuid:{run_id}"]
    for item in record["inputs"]:
        assert digest_id(item["sha256"]) in as_list(run["prov:used"])


def test_every_digest_of_the_record_is_an_entity_identifier():
    for name in ("provenance-run.json", "provenance-run-plan.json"):
        record = load(name)
        graph = nodes(run_to_prov(record))
        for digest in record_digests(record):
            assert f"urn:sha256:{digest}" in graph, (name, digest)
            assert "prov:Entity" in types(graph[f"urn:sha256:{digest}"])


def test_bundles_carry_licence_and_citation_when_registered():
    record = load("provenance-run.json")
    bundle = record["slots"][3]["bundles"][0]
    info = {
        (bundle["id"], bundle["version"]): {
            "title": "Tract atlas",
            "licence_spdx": "LicenseRef-Example",
            "citation": "Example citation.",
        }
    }
    graph = nodes(run_to_prov(record, info))
    node = graph[digest_id(bundle["content_digest"])]
    assert node["schema:identifier"] == bundle["content_digest"]
    assert node["schema:license"] == "LicenseRef-Example"
    assert node["schema:citation"] == "Example citation."
    tracts = graph[step_activity_id(record["run_id"], "tract-disconnection", 1)]
    assert node["@id"] in as_list(tracts["prov:used"])
    # Without registry information the bundle is still there, without licence fields.
    plain = nodes(run_to_prov(record))[node["@id"]]
    assert "schema:license" not in plain


def test_declared_origin_upstream_and_no_accounting():
    record = load("provenance-run-plan.json")
    doc = run_to_prov(record)
    graph = nodes(doc)
    entity = graph[digest_id(record["inputs"][0]["sha256"])]
    assert entity["ss:declaredOrigin"] == record["inputs"][0]["origin"]
    assert graph[f"urn:uuid:{record['run_id']}"]["ss:runPlan"] == record["plan"]
    text = json.dumps(doc)
    accounting = record["accounting"]
    assert accounting["submitted_by"] not in text
    assert accounting["billing_account"] not in text


def test_failed_step_without_provenance_is_an_activity_without_outputs():
    record = copy.deepcopy(load("provenance-run.json"))
    record["steps"][1]["provenance"] = None
    record["steps"][1]["execution"]["outcome"] = "failed"
    graph = nodes(run_to_prov(record))
    act = graph[step_activity_id(record["run_id"], "tract-disconnection", 1)]
    assert act["ss:outcome"] == "failed"
    assert "ss:parameters" not in act


def test_identifiers():
    hex_ = "a" * 64
    assert digest_id(hex_) == digest_id(f"sha256:{hex_}") == f"urn:sha256:{hex_}"
    with pytest.raises(ValueError):
        digest_id("sha256:xyz")
    assert image_id(f"docker.io/x/y@sha256:{hex_}") == f"urn:sha256:{hex_}"
    assert image_id("local/stub:dev").startswith("urn:stroke-server:image:")


def test_expands_as_json_ld_when_pyld_is_available():
    jsonld = pytest.importorskip("pyld.jsonld")
    doc = run_to_prov(load("provenance-run.json"))
    quads = jsonld.to_rdf(doc, {"format": "application/n-quads"})
    assert "<http://www.w3.org/ns/prov#wasGeneratedBy>" in quads


# ---------------------------------------------------------------------------- API


@pytest.fixture()
def v1(client):
    yield V1Env(client)


def test_api_export_matches_the_stored_run_record(v1):
    c = v1.client
    _case_id, run_id = v1.finished_run()
    record = c.get(f"/api/v1/runs/{run_id}/provenance", headers=v1.alice).json()
    r = c.get(f"/api/v1/runs/{run_id}/provenance/prov", headers=v1.alice)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith(MEDIA_TYPE)
    assert "attachment" in r.headers["content-disposition"]
    assert f"run-{run_id}.prov.jsonld" in r.headers["content-disposition"]
    graph = nodes(r.json())
    assert f"urn:uuid:{run_id}" in graph
    digests = record_digests(record)
    assert digests and all(f"urn:sha256:{d}" in graph for d in digests)
    for step in record["steps"]:
        act = graph[
            step_activity_id(run_id, step["slot"], step["execution"]["attempt"])
        ]
        assert act["prov:startedAtTime"] == step["execution"]["started_at"]


def test_api_export_access_follows_the_run(v1):
    c = v1.client
    _case_id, run_id = v1.finished_run()
    url = f"/api/v1/runs/{run_id}/provenance/prov"
    assert c.get(url).status_code == 401
    r = c.get(url, headers=v1.bob)
    assert r.status_code == 404 and r.json()["code"] == "run_not_found"
    assert c.get(url, headers=v1.admin).status_code == 200
    missing = c.get(f"/api/v1/runs/{uuid.uuid4()}/provenance/prov", headers=v1.alice)
    assert missing.json()["code"] == "run_not_found"


def test_api_export_reads_bundle_licence_from_the_registry(v1):
    c = v1.client
    _case_id, run_id = v1.finished_run()
    digest = "sha256:" + "b" * 64
    with v1.Session() as db:
        run = db.get(PipelineRun, uuid.UUID(run_id))
        path = case_file(storage_for(get_settings()), run.case_id, run.provenance_path)
        db.add(
            ReferenceBundle(
                bundle_id="toy-atlas",
                version="1.0.0",
                bundle_type="tract-atlas",
                title="Toy atlas",
                content_digest=digest,
                manifest_sha256="c" * 64,
                synthetic=True,
                licence_spdx="CC0-1.0",
                redistributable=True,
                citation="Synthetic atlas for tests.",
                storage_path="toy-atlas/1.0.0",
            )
        )
        db.commit()
    record = json.loads(path.read_text(encoding="utf-8"))
    selected = next(s for s in record["slots"] if s["status"] == "selected")
    selected["bundles"] = [
        {
            "name": "atlas",
            "id": "toy-atlas",
            "version": "1.0.0",
            "content_digest": digest,
        }
    ]
    path.write_text(json.dumps(record), encoding="utf-8")
    graph = nodes(
        c.get(f"/api/v1/runs/{run_id}/provenance/prov", headers=v1.alice).json()
    )
    node = graph[digest_id(digest)]
    assert node["schema:license"] == "CC0-1.0"
    assert node["schema:citation"] == "Synthetic atlas for tests."
