# Step contract specification

Normative specification of contract version **1.3** (history: [versioning.md §2.1](versioning.md#21-history)): how processing tools (steps) are packaged and run, how pipelines are declared, which analyses (presets and run plans) a run can request, and what provenance the platform keeps. Plan references: decisions D1–D8 and D15, cards F0-10 and F1-17. Decision records: [docs/adr/](../adr/README.md).

| Document | Defines | Schema |
|---|---|---|
| [step-contract.md](step-contract.md) | `step.yaml`, invocation, filesystem, environment, behaviour, logging, exit codes, `error.json`, Docker and Apptainer constraints | [step](../../contracts/schemas/v1/step.schema.json), [error](../../contracts/schemas/v1/error.schema.json) |
| [pipeline.md](pipeline.md) | `pipeline.yaml`: inputs, input sets, slots, wiring, conditions, implementations, run resolution | [pipeline](../../contracts/schemas/v1/pipeline.schema.json) |
| [presets.md](presets.md) | Presets (`presets/<id>.yaml`), plan requests, targets, the static plan closure and its refusal reasons (1.2) | [preset](../../contracts/schemas/v1/preset.schema.json) |
| [provenance.md](provenance.md) | `provenance.json`: step and run records, plan record, declared input origins, accounting | [provenance](../../contracts/schemas/v1/provenance.schema.json) |
| [bundles.md](bundles.md) | `bundle.yaml`, content digest, verification, licences | [bundle](../../contracts/schemas/v1/bundle.schema.json) |
| [artefact-types.md](artefact-types.md) | The artefact type registry, formats, grids, naming inputs for the case store | [artefact-types](../../contracts/schemas/v1/artefact-types.schema.json) |
| [versioning.md](versioning.md) | Versions of the contract, steps, pipelines, presets, bundles and registry; compatibility checks | — |

Machine-readable parts live in [`contracts/`](../../contracts/): JSON Schemas (draft 2020-12) in `schemas/v1/`, the artefact type registry `artefact-types.yaml`, worked examples in `examples/` (with schema-invalid counter-examples in `examples/invalid/`), and the validator.

## Validating documents

```sh
python contracts/validate.py contracts/examples/*.yaml contracts/examples/*.json
python contracts/validate.py --kind step path/to/step.yaml
python contracts/validate.py --strict pipelines/stroke-lnm/pipeline.yaml steps/*/step.yaml
python contracts/validate.py pipelines/stroke-lnm/pipeline.yaml pipelines/stroke-lnm/presets/*.yaml
```

The kind is detected from the `kind` field (or the file name). Files given together are cross-checked: pipeline implementations against the step manifests supplied, bundle pins against bundles, provenance against manifests and pipeline, presets against every supplied version of their pipeline (rules P2–P8). The static plan closure is importable as `contracts.validate.plan_closure`. Implementations whose manifest is not supplied are reported as notes, or as errors with `--strict`. Exit status is 0 when everything is valid. Tests: `tests/test_contracts.py`.

## Conventions

- The key words MUST, MUST NOT, REQUIRED, SHALL, SHALL NOT, SHOULD, SHOULD NOT, RECOMMENDED, MAY and OPTIONAL are to be interpreted as described in RFC 2119 and RFC 8174 when, and only when, they appear in capitals.
- Identifiers: step names, slot names, pipeline ids, bundle ids and bundle types are kebab-case (`^[a-z][a-z0-9]*(-[a-z0-9]+)*$`, at most 64 characters); port names, parameter names, artefact type names, error codes and bundle requirement names are snake_case (`^[a-z][a-z0-9]*(_[a-z0-9]+)*$`).
- File hashes are lowercase hexadecimal SHA-256 in fields named `sha256`; image and bundle digests are `sha256:<hex>` strings.
- Image references are fully qualified (`registry/namespace/name`); pipelines pin them by digest. This avoids registry defaults that differ between Docker and Apptainer.
- Timestamps are RFC 3339, UTC, with a literal `Z`.
- YAML documents MUST map to JSON and MUST parse identically under YAML 1.1 and 1.2 loaders: quote version-like strings (`"1.0"`) and words such as `yes`, `no`, `on`, `off`.
- Every schema rejects unknown fields. Every field has a named consumer in the tables of the documents above.
- Text in documents, messages and logs is English. Nothing in any contract document identifies a person, a host or an institution.

## Decisions taken in this specification beyond the plan

The plan fixes the decisions D1–D8 and D15. Where it is silent, this specification decides; each item below states where the rationale is. The project owner may veto any of them; a veto before the first step is built costs only a text change.

1. One contract version for all schemas; strict schemas; newer minor versions are rejected, older accepted ([versioning.md §2](versioning.md#2-the-contract-version)).
2. The manifest is baked into the image at `/opt/step/step.yaml` and read from the image by digest; `step.yaml` names only the image repository, pipelines pin digests ([step-contract.md §1.1](step-contract.md#11-location)).
3. Fixed command `/usr/local/bin/run`; image entry points are ignored ([§2.1](step-contract.md#21-command)).
4. Files are staged as `/in/<port><ext>` and written as `/out/<port><ext>`; containers never see subject identifiers; one file per port; `/out/extra/` for diagnostics ([§2.2](step-contract.md#22-filesystem)).
5. A shared artefact type registry with named voxel grids, and a single working grid, MNI152NLin6Asym 2 mm ([artefact-types.md](artefact-types.md#51-working-grid)).
6. `tract_disconnection` is the fraction of streamlines that intersect the lesion ([artefact-types.md §5](artefact-types.md#5-types-in-registry-100)).
7. Every parameter has a default; `seed` is reserved; users choose implementations, not parameter values; configured variants and bindings to `case.sex` / `case.age_band` cover the rest ([pipeline.md §5](pipeline.md#5-parameters)).
8. Provenance in two levels: the step's record is wrapped verbatim by the platform's run record, which adds digest, executor, resources, slot choice and accounting ([provenance.md](provenance.md)).
9. Exit code 10 covers both rejected input and failed QC, distinguished by `error.json.category`; error codes are declared in the manifest; non-fatal findings are `warnings` in provenance; defined contract violations ([step-contract.md §4](step-contract.md#4-exit-codes-and-errorjson)).
10. No network opt-in in contract 1.1 ([step-contract.md §2.4](step-contract.md#24-behaviour)).
11. Input sets, conditions on input presence only, conditional produced ports, ordered fallback sources, and a static availability check ([pipeline.md §2–3](pipeline.md#2-input-sets)).
12. Slot matching by port name and type (rules M1–M5); one node per slot name per pipeline ([pipeline.md §4.1](pipeline.md#41-matching-a-step-to-a-slot)).
13. Any step failure stops the run; `optional` means "may be unavailable", not "may fail" ([pipeline.md §6](pipeline.md#6-run-resolution)).
14. Implementation choice order: user, deployment default, pipeline default; stubs may be allowed but are enabled only in CI or demo deployments; a stub-only slot has no default ([pipeline.md §4, §6](pipeline.md#4-slots-and-implementations)).
15. A step name and version map to exactly one image digest ([versioning.md §3](versioning.md#3-steps)).
16. Bundle requirements match on bundle type with optional id and version range, and mount at `/ref/<requirement name>`; content digest formula; `redistributable` and `synthetic` flags; small method templates may stay in the image ([bundles.md](bundles.md), [step-contract.md §1.5](step-contract.md#15-reference-bundle-requirements)).
17. Semantic versioning rules where results-changing step changes are at least minor and patches must pass the previous reference test ([versioning.md §3](versioning.md#3-steps)).
18. `executor: external` is reserved for results uploaded through the SP2 endpoint ([provenance.md §3.2](provenance.md#32-step-records)).
19. Executor runtime settings: clean environment with `STEP_CPUS` and thread variables, `SIGTERM` then `SIGKILL` after 30 s, Docker and Apptainer flags ([step-contract.md §2.3, §6](step-contract.md#6-container-constraints-docker-and-apptainer)).

Added in 1.1 ([ADR-0017](../adr/0017-contract-1-1-sdk-gaps.md)):

20. Reserved, implicitly declared error codes `input_missing`, `input_format_invalid`, `invalid_parameters` and `terminated` ([step-contract.md §4.4](step-contract.md#44-reserved-error-codes)).
21. Rejected and failed provenance records keep the raw supplied parameters and are not checked against the parameter schema; their `outputs` are empty and `/out` holds no output files after exit 10 ([provenance.md §2](provenance.md#2-stepprovenance)).
22. After `SIGTERM`: exit code 143 and a best-effort `internal` report with code `terminated`; the executor's own outcome wins ([step-contract.md §2.4](step-contract.md#24-behaviour)).
23. Reference fixtures may be generated by a deterministic, synthetic-only Python script named in `reference_test.generator` ([step-contract.md §1.7](step-contract.md#17-reference-test)).
24. `software[]` stays free-form; the SDK adds itself and the Python version ([provenance.md §2](provenance.md#2-stepprovenance)).

Added in 1.2 ([ADR-0018](../adr/0018-presets-free-mode-external-tools.md); the design is [run-plans.md](../design/run-plans.md)):

25. Presets are separate documents next to their pipeline, validated per attached pipeline version (rules P1–P8); the pipeline range uses the comma-separated range syntax of versioning.md §7 ([presets.md](presets.md)).
26. A bare target that names both a slot and a produced artefact type is `ambiguous_target`; the closure's work list is first-in first-out in the order the targets are written; sources that can run in the deployment are preferred, so that the full plan equals the run resolution; a slot whose condition is false is `condition_false` even when it was not requested; a slot both required and if available (`conflicting_targets`) and a request with targets of which none applies (`empty_request`) are refused in every mode ([presets.md §4](presets.md#4-static-plan-closure)).
27. If-available targets of a preset must apply under every input set the preset accepts (P4); a fixed stub is checked only when its manifest is supplied (P6); a second file with the same preset identity is refused even if identical (P8).
28. Plan records: `targets` is `{}` for the full plan; `plan_role` is required for planned, unavailable and `upstream_absent` slots of a record with `plan`; `not_requested` only in `preset` and `free` plans ([provenance.md §3.1](provenance.md#31-slot-records)).
29. The `upstream` block requires `name`, `version`, `homepage`, `image` (by digest) and `licence`, and the tool must also be in `licence.third_party[]` ([step-contract.md §1.8](step-contract.md#18-external-tools-the-upstream-block)).
30. Declared input origins are `manual` and `external-tool` only; `platform-run` is reserved for a later minor version ([provenance.md §3.3](provenance.md#33-declared-input-origins)).

Added in 1.3 ([ADR-0019](../adr/0019-contract-1-3-citations.md), card CITE-01):

31. A step manifest MAY list `citations`, the references to cite when results depend on the step ([step-contract.md §1.9](step-contract.md#19-citations)); the platform copies them into the slot record (`implementation.citations`).
32. A run record MAY carry the platform citation (`platform.citation`, from the platform's `CITATION.cff`) and, per slot bundle, the `citation` and `licence` of its `bundle.yaml` ([provenance.md §3.1](provenance.md#31-slot-records)). The research report uses them for its "How to cite" section.
