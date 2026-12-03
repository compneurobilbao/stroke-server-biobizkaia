"""Assemble the content of the report (the dictionary written as report.json).

Everything here is a pure function of the staged inputs: no clock, no randomness, no
software versions, so equal inputs give an identical report.json. Missing optional
inputs produce a section with status ``absent`` instead of an error.
"""

from __future__ import annotations

import csv
from pathlib import Path

import nibabel as nib
import numpy as np

REPORT_VERSION = "1.4"
RESEARCH_USE_ONLY = "For research use only, not for clinical decisions."
# analysis section of the report -> pipeline slot that produces its input
SECTION_SLOTS = {
    "functional_disconnection": "functional-disconnection",
    "tract_disconnection": "tract-disconnection",
    "cognitive_profile": "cognet-profile",
}
MEASURES = ("disconnection_positive", "disconnection_negative", "lesion_overlap")

LESION_QC_REQUIRED = (
    "mode",
    "n_voxels",
    "volume_ml",
    "hemisphere",
    "components",
    "bounding_box",
    "centroid_mm",
    "warnings",
    "grid",
)


class InvalidInput(ValueError):
    """An input has the right type but unusable content (maps to input_format_invalid)."""


def _num(x, nd: int | None = None) -> float:
    x = float(x)
    return round(x, nd) if nd is not None else x


# --- lesion ----------------------------------------------------------------------


def mask_stats(path: Path) -> dict:
    img = nib.load(str(path))
    data = np.asanyarray(img.dataobj)
    idx = np.argwhere(data > 0)
    if len(idx) == 0:
        raise InvalidInput("the lesion mask has no voxels set")
    voxel_ml = abs(float(np.linalg.det(img.affine[:3, :3]))) / 1000.0
    centroid = nib.affines.apply_affine(img.affine, idx.mean(axis=0))
    return {
        "n_voxels": int(len(idx)),
        "volume_ml": _num(len(idx) * voxel_ml, 4),
        "centroid_mm": [_num(v, 2) for v in centroid],
    }


def lesion_section(lesion_qc: dict, mask: dict) -> dict:
    missing = [k for k in LESION_QC_REQUIRED if k not in lesion_qc]
    if missing:
        raise InvalidInput("lesion_qc lacks: " + ", ".join(missing))
    hemi = lesion_qc["hemisphere"]
    comps = lesion_qc["components"]
    return {
        "status": "available",
        "qc_mode": lesion_qc["mode"],
        "n_voxels": int(lesion_qc["n_voxels"]),
        "volume_ml": lesion_qc["volume_ml"],
        "hemisphere": hemi["label"],
        "hemisphere_voxels": {
            "left": hemi.get("left_voxels"),
            "right": hemi.get("right_voxels"),
            "midline": hemi.get("midline_voxels"),
        },
        "components": {
            "count": int(comps["count"]),
            "largest_fraction": comps.get("largest_fraction"),
            "volumes_ml": list(comps.get("volumes_ml", [])),
        },
        "centroid_mm": list(lesion_qc["centroid_mm"]),
        "bounding_box_mm": lesion_qc["bounding_box"].get("world_mm"),
        "grid": {
            "name": lesion_qc["grid"].get("name"),
            "shape": list(lesion_qc["grid"].get("shape", [])),
            "voxel_size_mm": list(lesion_qc["grid"].get("voxel_size_mm", [])),
        },
        "qc_warnings": [
            {"code": w["code"], "message": w["message"]} for w in lesion_qc["warnings"]
        ],
        "mask_on_working_grid": mask,
        "mask_agrees_with_qc": abs(mask["volume_ml"] - float(lesion_qc["volume_ml"])) < 0.001
        and mask["n_voxels"] == int(lesion_qc["n_voxels"]),
    }


# --- disconnection -----------------------------------------------------------------


def read_tract_table(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        rows = []
        for n, row in enumerate(reader, start=2):
            try:
                value = float(row["disconnection"])
            except (KeyError, TypeError, ValueError):
                raise InvalidInput(f"tract table row {n}: disconnection is not a number") from None
            if not 0.0 <= value <= 1.0:  # also false for NaN
                raise InvalidInput(f"tract table row {n}: disconnection outside [0, 1]")
            name = (row.get("tract") or "").strip()
            if not name:
                raise InvalidInput(f"tract table row {n}: empty tract name")
            rows.append({"tract": name, "disconnection": value})
    if not rows:
        raise InvalidInput("the tract table has no rows")
    names = [r["tract"] for r in rows]
    if len(set(names)) != len(names):
        raise InvalidInput("the tract table has duplicate tract names")
    rows.sort(key=lambda r: (-r["disconnection"], r["tract"]))
    return rows


def tract_section(rows: list[dict] | None) -> dict:
    if rows is None:
        return {"status": "absent"}
    values = [r["disconnection"] for r in rows]
    return {
        "status": "available",
        "n_tracts": len(rows),
        "max_tract": rows[0]["tract"],
        "max_disconnection": rows[0]["disconnection"],
        "mean_disconnection": sum(values) / len(values),
        "n_tracts_above_0_5": sum(1 for v in values if v > 0.5),
        "tracts": rows,
    }


def fdisconnection_stats(path: Path) -> dict:
    img = nib.load(str(path))
    data = np.asanyarray(img.dataobj).astype(np.float64)
    if np.isinf(data).any():
        raise InvalidInput("the functional disconnection map has infinite values")
    # NaN is "no value" (the functional disconnection step writes it for parcels whose statistic
    # is undefined): the statistics use the voxels that have a value
    undefined = np.isnan(data)
    n_undefined = int(undefined.sum())
    if n_undefined == data.size:
        raise InvalidInput("the functional disconnection map has no defined value")
    data = np.where(undefined, 0.0, data)
    pos = data > 0
    n = int(pos.sum())
    section = {
        "status": "available",
        "max": _num(data[~undefined].max(), 4),
        "n_positive_voxels": n,
        "mean_of_positive": _num(data[pos].mean(), 4) if n else 0.0,
    }
    if n_undefined:
        section["n_undefined_voxels"] = n_undefined
    return section


# --- cognitive profile ---------------------------------------------------------------


def cognet_section(profile: dict | None) -> dict:
    if profile is None:
        return {"status": "absent"}
    sig_concepts = []
    for c in profile["concepts"]:
        flags = [m for m in MEASURES if c[m]["significant"]]
        if flags:
            sig_concepts.append(
                {
                    "concept": c["concept"],
                    "domain": c["domain"],
                    "significant_measures": flags,
                    **{m: c[m] for m in MEASURES},
                }
            )
    sig_concepts.sort(key=lambda c: (c["domain"], c["concept"]))
    # bundle.synthetic is optional in the profile schema (COGNET-STROKE writes it only for a
    # synthetic bundle, as bundle.yaml defaults it to false): absent means not synthetic. The
    # report always states it, so the templates read a defined value.
    bundle = dict(profile["bundle"])
    bundle["synthetic"] = bool(bundle.get("synthetic", False))
    section = {
        "status": "available",
        "profile_version": profile["profile_version"],
        "method": profile["method"],
        "bundle": bundle,
        "n_concepts": len(profile["concepts"]),
        "domains": sorted(profile["domains"], key=lambda d: d["domain"]),
        "significant_concepts": sig_concepts,
    }
    if (profile.get("excluded_parcels") or {}).get("count", 0) > 0:
        # COGNET-STROKE 1.1.0: parcels without a value in the disconnection map were left out
        section["excluded_parcels"] = dict(profile["excluded_parcels"])
    return section


# --- provenance --------------------------------------------------------------------


def _image_digest(image: str | None) -> str | None:
    if image and "@sha256:" in image:
        return "sha256:" + image.split("@sha256:", 1)[1]
    return None


def provenance_section(run: dict) -> dict:
    """Run provenance without the accounting block (user and billing identifiers)."""
    slots = []
    for s in run.get("slots", []):
        rec = {
            "slot": s["slot"],
            "status": s["status"],
            "reason": s.get("reason"),
            "implementation": None,
        }
        if s.get("plan_role"):
            rec["plan_role"] = s["plan_role"]
        impl = s.get("implementation")
        if impl:
            rec["implementation"] = {
                "id": impl["id"],
                "step_name": impl["step"]["name"],
                "step_version": impl["step"]["version"],
                "image": impl["image"],
                "image_digest": _image_digest(impl["image"]),
                "stub": bool(impl["stub"]),
                "chosen_by": impl["chosen_by"],
            }
            if impl.get("upstream"):
                rec["implementation"]["upstream"] = dict(impl["upstream"])
        rec["bundles"] = [
            {k: b[k] for k in ("name", "id", "version", "content_digest")}
            for b in s.get("bundles", [])
        ]
        slots.append(rec)
    steps = []
    for st in run.get("steps", []):
        prov = st.get("provenance") or {}
        execution = st.get("execution") or {}
        steps.append(
            {
                "slot": st["slot"],
                "step_name": (prov.get("step") or {}).get("name"),
                "step_version": (prov.get("step") or {}).get("version"),
                "image": execution.get("image"),
                "outcome": execution.get("outcome"),
                "exit_code": execution.get("exit_code"),
                "software": list(prov.get("software", [])),
                "inputs": [
                    {"port": a["port"], "sha256": a["sha256"]} for a in prov.get("inputs", [])
                ],
                "outputs": [
                    {"port": a["port"], "sha256": a["sha256"]} for a in prov.get("outputs", [])
                ],
            }
        )
    return {
        "run": {
            "run_id": run["run_id"],
            "case_id": run["case_id"],
            "pipeline": run["pipeline"],
            # version fields only: the platform citation (contract 1.3) is in ``citations``
            "platform": {k: run["platform"][k] for k in ("version", "artefact_types_version")},
            "status": run["status"],
            "created_at": run["created_at"],
            "seed": run.get("seed"),
            "input_set": run.get("input_set"),
        },
        "slots": slots,
        "steps": steps,
    }


# --- plan, external tools, declared origins (contract 1.2 records) ------------------------


def plan_section(run: dict) -> dict | None:
    """The plan of the run as the record states it, or None for a record without ``plan``
    (contract 1.0 and 1.1 records, which mean the full plan)."""
    plan = run.get("plan")
    if plan is None:
        return None
    targets = plan.get("targets") or {}
    return {
        "mode": plan["mode"],
        "preset": dict(plan["preset"]) if plan.get("preset") else None,
        "targets": {
            "required": list(targets.get("required", [])),
            "if_available": list(targets.get("if_available", [])),
        },
    }


def external_tools_section(run: dict) -> list[dict]:
    """One record per selected slot whose implementation wraps an external tool (it carries
    the ``upstream`` block of its step manifest). The run record holds nothing about the
    validation level of an implementation, so none is stated here."""
    tools = []
    for s in run.get("slots", []):
        impl = s.get("implementation") or {}
        if s.get("status") != "selected" or not impl.get("upstream"):
            continue
        tools.append(
            {
                "slot": s["slot"],
                "implementation": impl["id"],
                "step_name": impl["step"]["name"],
                "step_version": impl["step"]["version"],
                "upstream": dict(impl["upstream"]),
            }
        )
    return tools


# Reserved origin tool of the synthetic example inputs a deployment may offer (the platform
# stores it as the declared origin of an attached example; run record contract 1.2).
EXAMPLE_ORIGIN_TOOL = "stroke-server-example"


def has_example_input(declared_origins: list[dict] | None) -> bool:
    """True when a supplied input carries the reserved origin of a synthetic example."""
    return any(
        d["origin"].get("kind") == "external-tool" and d["origin"].get("tool") == EXAMPLE_ORIGIN_TOOL
        for d in declared_origins or []
    )


def declared_origins_section(run: dict) -> list[dict]:
    """Run inputs whose uploader declared an origin. The platform cannot verify it."""
    out = []
    for item in run.get("inputs", []):
        if item.get("origin"):
            out.append(
                {
                    "name": item["name"],
                    "type": item["type"],
                    "sha256": item["sha256"],
                    "origin": dict(item["origin"]),
                }
            )
    out.sort(key=lambda i: i["name"])
    return out


def mark_not_requested(section: dict, run: dict, key: str) -> dict:
    """An absent analysis section whose slot is outside the run plan says so, instead of
    "input not provided"."""
    if section["status"] != "absent":
        return section
    slot = SECTION_SLOTS[key]
    for s in run.get("slots", []):
        if s["slot"] == slot and s.get("reason") == "not_requested":
            return {"status": "not_requested"}
    return section


# --- how to cite (contract 1.3 records) -------------------------------------------------


def _used(slot: dict, run: dict, generator: dict) -> bool:
    """A selected slot whose results the run used: the report's own step, or a slot with a
    succeeded attempt, or one the record has no attempt for (it says nothing against it).
    Slots whose recorded attempts all failed are left out."""
    if slot.get("status") != "selected":
        return False
    step = slot["implementation"]["step"]
    if (step["name"], step["version"]) == (generator["name"], generator["version"]):
        return True
    outcomes = [
        (st.get("execution") or {}).get("outcome")
        for st in run.get("steps", [])
        if st["slot"] == slot["slot"]
    ]
    return not outcomes or "succeeded" in outcomes


def citations_section(run: dict, generator: dict) -> dict:
    """What to cite for this run: the platform, every step it used with its version and
    the references its manifest declares (``implementation.citations``, contract 1.3) and
    the upstream citation of a wrapped tool (1.2), and every reference bundle it used with
    its citation and licence (1.3). A record of an older contract, or an entry that
    declares nothing, gives the entry with what is known: ``citation`` null or
    ``citations`` empty."""
    platform = run.get("platform") or {}
    steps = []
    bundles: dict[tuple[str, str], dict] = {}
    for s in run.get("slots", []):
        if not _used(s, run, generator):
            continue
        impl = s["implementation"]
        entry = {
            "slot": s["slot"],
            "step_name": impl["step"]["name"],
            "step_version": impl["step"]["version"],
            "stub": bool(impl.get("stub", False)),
            "citations": list(impl.get("citations", [])),
        }
        upstream = impl.get("upstream")
        if upstream:
            entry["upstream"] = {
                "name": upstream["name"],
                "version": upstream["version"],
                "citation": upstream.get("citation"),
            }
        steps.append(entry)
        for b in s.get("bundles", []):
            bundles.setdefault(
                (b["id"], b["version"]),
                {
                    "id": b["id"],
                    "version": b["version"],
                    "citation": b.get("citation"),
                    "licence": b.get("licence"),
                },
            )
    return {
        "platform": {"version": platform.get("version"), "citation": platform.get("citation")},
        "steps": steps,
        "bundles": [bundles[k] for k in sorted(bundles)],
    }


def citations_complete(citations: dict) -> bool:
    """True when the platform and every listed step and bundle declare a citation (a step
    counts as cited by its own citations or by the upstream citation of its wrapped tool;
    stubs need none)."""
    if not citations["platform"]["citation"]:
        return False
    for s in citations["steps"]:
        if s["stub"] or s["citations"] or (s.get("upstream") or {}).get("citation"):
            continue
        return False
    return all(b["citation"] for b in citations["bundles"])


# --- whole report --------------------------------------------------------------------


def build_report(
    *,
    language: str,
    step: dict,
    run_provenance: dict,
    inputs: list[dict],
    lesion: dict,
    functional: dict,
    tracts: dict,
    cognet: dict,
    plan: dict | None = None,
    external_tools: list[dict] | None = None,
    declared_origins: list[dict] | None = None,
    citations: dict | None = None,
) -> dict:
    """``plan``, ``external_tools`` and ``declared_origins`` are added to the report only
    when the run record has something to say, so a report of a 1.0 or 1.1 record has the
    content of report version 1.0 apart from the version fields and ``citations``.
    ``citations`` (report 1.4, ``citations_section``) is always present: a call without
    it states nothing known."""
    if citations is None:
        citations = citations_section({}, step)
    sections = {
        "lesion": lesion["status"],
        "functional_disconnection": functional["status"],
        "tract_disconnection": tracts["status"],
        "cognitive_profile": cognet["status"],
    }
    notes = []
    if not lesion["mask_agrees_with_qc"]:
        notes.append("lesion_mask_differs_from_qc")
    if cognet.get("bundle", {}).get("synthetic"):
        notes.append("synthetic_reference_data")
    if cognet.get("excluded_parcels"):
        notes.append("parcels_excluded_from_cognitive_profile")
    if external_tools:
        notes.append("external_tool_used")
    if declared_origins:
        notes.append("input_origin_declared_by_user")
    if has_example_input(declared_origins):
        notes.append("synthetic_example_input")
    if not citations_complete(citations):
        notes.append("citations_incomplete")
    report = {
        "kind": "ResearchReport",
        "report_version": REPORT_VERSION,
        "language": language,
        "research_use_only": True,
        "research_use_statement": RESEARCH_USE_ONLY,
        "generator": {"step": step["name"], "version": step["version"]},
        "sections": sections,
        "notes": notes,
        "lesion": lesion,
        "functional_disconnection": functional,
        "tract_disconnection": tracts,
        "cognitive_profile": cognet,
        "provenance": run_provenance,
        "inputs": inputs,
        "citations": citations,
    }
    if plan is not None:
        report["plan"] = plan
    if external_tools:
        report["external_tools"] = external_tools
    if declared_origins:
        report["declared_origins"] = declared_origins
    return report
