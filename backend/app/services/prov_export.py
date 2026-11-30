"""W3C PROV (PROV-O, JSON-LD) view of a run provenance record (card FAIR-01).

The run record (``RunProvenance``, docs/contracts/provenance.md) stays the source of
truth; this module only re-expresses it with the PROV-O vocabulary so generic provenance
tools can read it. Mapping (docs/provenance.md):

* the run and every step attempt are ``prov:Activity`` (``startedAtTime``/``endedAtTime``);
* run inputs, step inputs and outputs, reference bundles, container images and the
  pipeline definition are ``prov:Entity``, identified by their content digest
  (``urn:sha256:<hex>``), so the output of one step and the input of the next are the
  same node;
* each step implementation is a ``prov:SoftwareAgent`` (``urn:stroke-server:step:<name>:<version>``)
  and the platform is the agent of the run, with the pipeline as its ``prov:Plan``;
* ``prov:used``, ``prov:wasGeneratedBy``, ``prov:wasAssociatedWith`` and
  ``prov:wasInformedBy`` link them.

Nothing is inferred: values come from the record, plus the licence, citation and title
of registered reference bundles when the caller passes them. The accounting block (who
submitted the run, billing account) is left out.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

PROV_CONTEXT: dict[str, Any] = {
    "prov": "http://www.w3.org/ns/prov#",
    "xsd": "http://www.w3.org/2001/XMLSchema#",
    "schema": "https://schema.org/",
    "dcterms": "http://purl.org/dc/terms/",
    "ss": "urn:stroke-server:terms:",
    "prov:startedAtTime": {"@type": "xsd:dateTime"},
    "prov:endedAtTime": {"@type": "xsd:dateTime"},
    "prov:used": {"@type": "@id"},
    "prov:wasGeneratedBy": {"@type": "@id"},
    "prov:wasAssociatedWith": {"@type": "@id"},
    "prov:wasInformedBy": {"@type": "@id"},
    "prov:agent": {"@type": "@id"},
    "prov:hadPlan": {"@type": "@id"},
    "dcterms:isPartOf": {"@type": "@id"},
    "ss:image": {"@type": "@id"},
    "ss:parameters": {"@type": "@json"},
    "ss:declaredOrigin": {"@type": "@json"},
    "ss:upstream": {"@type": "@json"},
    "ss:runPlan": {"@type": "@json"},
    "ss:software": {"@type": "@json"},
}
MEDIA_TYPE = "application/ld+json"
_HEX = re.compile(r"^[0-9a-f]{64}$")
_IMAGE_DIGEST = re.compile(r"@sha256:([0-9a-f]{64})$")

BundleInfo = Mapping[tuple[str, str], Mapping[str, Any]]


def digest_id(digest: str) -> str:
    """``urn:sha256:<hex>`` for a bare SHA-256 hex or a ``sha256:<hex>`` digest."""
    hex_ = digest.split(":", 1)[1] if digest.startswith("sha256:") else digest
    if not _HEX.match(hex_):
        raise ValueError(f"not a SHA-256 digest: {digest!r}")
    return f"urn:sha256:{hex_}"


def image_id(image: str) -> str:
    match = _IMAGE_DIGEST.search(image)
    if match:
        return f"urn:sha256:{match.group(1)}"
    # An image without a digest (development stubs) is identified by its reference.
    return "urn:stroke-server:image:" + re.sub(r"[^A-Za-z0-9._:/@-]", "_", image)


def run_id_iri(run_id: str) -> str:
    return f"urn:uuid:{run_id}"


def step_activity_id(run_id: str, slot: str, attempt: Any) -> str:
    return f"urn:stroke-server:run:{run_id}:slot:{slot}:attempt:{attempt}"


def agent_id(name: str, version: str) -> str:
    return f"urn:stroke-server:step:{name}:{version}"


class _Graph:
    def __init__(self) -> None:
        self.nodes: dict[str, dict[str, Any]] = {}

    def node(self, iri: str, *types: str) -> dict[str, Any]:
        node = self.nodes.setdefault(iri, {"@id": iri, "@type": []})
        for t in types:
            if t not in node["@type"]:
                node["@type"].append(t)
        return node

    @staticmethod
    def add(node: dict[str, Any], key: str, value: Any) -> None:
        """Multi-valued property: values are kept once, in insertion order."""
        if value is None:
            return
        values = node.setdefault(key, [])
        if value not in values:
            values.append(value)

    def file_entity(
        self, item: Mapping[str, Any], port_key: str | None = None
    ) -> dict[str, Any]:
        node = self.node(digest_id(item["sha256"]), "prov:Entity", "ss:File")
        node["schema:identifier"] = f"sha256:{item['sha256']}"
        if item.get("size_bytes") is not None:
            node["schema:contentSize"] = item["size_bytes"]
        self.add(node, "ss:artefactType", item.get("type"))
        if port_key:
            self.add(node, "ss:port", item.get(port_key))
        return node

    def bundle_entity(
        self, bundle: Mapping[str, Any], info: BundleInfo | None
    ) -> dict[str, Any]:
        node = self.node(
            digest_id(bundle["content_digest"]), "prov:Entity", "ss:ReferenceBundle"
        )
        node["schema:identifier"] = bundle["content_digest"]
        node["schema:name"] = bundle["id"]
        node["schema:version"] = bundle["version"]
        extra = (info or {}).get((bundle["id"], bundle["version"])) or {}
        if extra.get("title"):
            node["dcterms:title"] = extra["title"]
        if extra.get("licence_spdx"):
            node["schema:license"] = extra["licence_spdx"]
        if extra.get("citation"):
            node["schema:citation"] = extra["citation"]
        return node

    def image_entity(self, image: str) -> dict[str, Any]:
        node = self.node(image_id(image), "prov:Entity", "ss:ContainerImage")
        node["schema:identifier"] = image
        return node

    def finish(self) -> list[dict[str, Any]]:
        out = []
        for node in self.nodes.values():
            node = dict(node)
            if len(node["@type"]) == 1:
                node["@type"] = node["@type"][0]
            for key, value in list(node.items()):
                if isinstance(value, list) and key != "@type" and len(value) == 1:
                    node[key] = value[0]
            out.append(node)
        return out


def _agent(graph: _Graph, slot: Mapping[str, Any]) -> str | None:
    impl = slot.get("implementation")
    if not impl:
        return None
    step = impl["step"]
    iri = agent_id(step["name"], step["version"])
    node = graph.node(iri, "prov:Agent", "prov:SoftwareAgent")
    node["schema:name"] = step["name"]
    node["schema:softwareVersion"] = step["version"]
    node["ss:implementation"] = impl.get("id")
    node["ss:stub"] = bool(impl.get("stub", False))
    if impl.get("image"):
        node["ss:image"] = graph.image_entity(impl["image"])["@id"]
    if impl.get("upstream"):
        node["ss:upstream"] = dict(impl["upstream"])
    return iri


def run_to_prov(
    record: Mapping[str, Any], bundle_info: BundleInfo | None = None
) -> dict[str, Any]:
    """PROV-O JSON-LD document of one ``RunProvenance`` record.

    ``bundle_info`` maps ``(bundle id, version)`` to ``{"title", "licence_spdx",
    "citation"}`` of the registered bundle; missing entries only leave those fields out.
    """
    graph = _Graph()
    run_id = record["run_id"]
    run_iri = run_id_iri(run_id)

    platform = record.get("platform") or {}
    platform_iri = f"urn:stroke-server:platform:{platform.get('version', 'unknown')}"
    agent = graph.node(platform_iri, "prov:Agent", "prov:SoftwareAgent")
    agent["schema:name"] = "stroke-server"
    agent["schema:softwareVersion"] = platform.get("version")
    if platform.get("artefact_types_version"):
        agent["ss:artefactTypesVersion"] = platform["artefact_types_version"]

    pipeline = record["pipeline"]
    plan = graph.node(digest_id(pipeline["sha256"]), "prov:Entity", "prov:Plan")
    plan["schema:identifier"] = f"sha256:{pipeline['sha256']}"
    plan["schema:name"] = pipeline["id"]
    plan["schema:version"] = pipeline["version"]

    run = graph.node(run_iri, "prov:Activity", "ss:PipelineRun")
    run["schema:identifier"] = run_id
    run["ss:case"] = run_id_iri(record["case_id"])
    run["ss:status"] = record.get("status")
    run["ss:contractVersion"] = record.get("contract_version")
    run["ss:createdAt"] = record.get("created_at")
    if record.get("finished_at"):
        run["prov:endedAtTime"] = record["finished_at"]
    for key in ("seed", "input_set"):
        if record.get(key) is not None:
            run[f"ss:{'inputSet' if key == 'input_set' else key}"] = record[key]
    if record.get("plan"):
        run["ss:runPlan"] = dict(record["plan"])
    graph.add(run, "prov:wasAssociatedWith", platform_iri)
    run["prov:qualifiedAssociation"] = {
        "@type": "prov:Association",
        "prov:agent": platform_iri,
        "prov:hadPlan": plan["@id"],
    }
    graph.add(run, "prov:used", plan["@id"])
    for item in record.get("inputs", []):
        entity = graph.file_entity(item)
        graph.add(entity, "ss:runInput", item["name"])
        if item.get("origin"):
            entity["ss:declaredOrigin"] = dict(item["origin"])
        graph.add(run, "prov:used", entity["@id"])

    slots = {s["slot"]: s for s in record.get("slots", [])}
    agents = {name: _agent(graph, s) for name, s in slots.items()}
    for slot in slots.values():
        for bundle in slot.get("bundles") or []:
            graph.bundle_entity(bundle, bundle_info)

    generated_by: dict[str, str] = {}
    starts = []
    for step in record.get("steps", []):
        execution = step.get("execution") or {}
        prov = step.get("provenance") or {}
        name = step["slot"]
        activity = graph.node(
            step_activity_id(run_id, name, execution.get("attempt", 1)),
            "prov:Activity",
            "ss:StepRun",
        )
        activity["ss:slot"] = name
        activity["ss:attempt"] = execution.get("attempt", 1)
        activity["ss:outcome"] = execution.get("outcome") or prov.get("status")
        if execution.get("executor"):
            activity["ss:executor"] = execution["executor"]
        if execution.get("runtime"):
            activity["ss:runtime"] = execution["runtime"]
        if execution.get("exit_code") is not None:
            activity["ss:exitCode"] = execution["exit_code"]
        started = execution.get("started_at") or prov.get("started_at")
        ended = execution.get("finished_at") or prov.get("finished_at")
        if started:
            activity["prov:startedAtTime"] = started
            starts.append(started)
        if ended:
            activity["prov:endedAtTime"] = ended
        activity["dcterms:isPartOf"] = run_iri
        if agents.get(name):
            graph.add(activity, "prov:wasAssociatedWith", agents[name])
        image = execution.get("image") or (
            (slots.get(name) or {}).get("implementation") or {}
        ).get("image")
        if image:
            graph.add(activity, "prov:used", graph.image_entity(image)["@id"])
        if execution.get("sif_sha256"):
            sif = graph.node(
                digest_id(execution["sif_sha256"]), "prov:Entity", "ss:ApptainerImage"
            )
            sif["schema:identifier"] = f"sha256:{execution['sif_sha256']}"
            graph.add(activity, "prov:used", sif["@id"])
        if "parameters" in prov:
            activity["ss:parameters"] = dict(prov["parameters"] or {})
        for item in prov.get("inputs") or []:
            entity = graph.file_entity(item, "port")
            graph.add(activity, "prov:used", entity["@id"])
            producer = generated_by.get(entity["@id"])
            if producer and producer != activity["@id"]:
                graph.add(activity, "prov:wasInformedBy", producer)
        bundles = prov.get("bundles")
        if bundles is None:
            bundles = (slots.get(name) or {}).get("bundles") or []
        for bundle in bundles:
            graph.add(
                activity, "prov:used", graph.bundle_entity(bundle, bundle_info)["@id"]
            )
        for item in prov.get("outputs") or []:
            entity = graph.file_entity(item, "port")
            graph.add(entity, "prov:wasGeneratedBy", activity["@id"])
            generated_by.setdefault(entity["@id"], activity["@id"])
        software = prov.get("software")
        if software:
            activity["ss:software"] = list(software)
    if starts:
        run["prov:startedAtTime"] = min(starts)

    return {"@context": PROV_CONTEXT, "@graph": graph.finish()}
