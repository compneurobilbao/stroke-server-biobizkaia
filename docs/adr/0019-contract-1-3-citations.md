# ADR-0019: Contract 1.3 carries citations to the research report

- Status: proposed (needs approval by the project owner; plan section 7: contract changes need a new ADR and a version bump)
- Date: 2026-12-03
- Plan reference: decision D1, card CITE-01 ("How to cite" section in the research report)

## Context

A user who publishes results of a run must cite the platform, the methods of the steps that produced them and the reference data they used. Before this change the research report listed the steps with their versions and image digests and the bundles with their content digests, but no citation: the step manifest had no place for the reference of the method it implements (only the `upstream` block of a wrapped third-party tool had an optional `citation`), and the run record, the only document the report reads about the run, carried neither the platform's citation (`CITATION.cff`) nor the `citation` and licence of the bundles (`bundle.yaml`). Hard-coding references in the report step would tie them to the report's release instead of to the step and bundle versions that actually ran.

## Decision

The contract becomes version `1.3` ([versioning.md §2.1](../contracts/versioning.md#21-history)). All changes are optional fields:

1. **Step manifest:** `citations`, a list of 1 to 20 complete references (strings of at most 2000 characters) to cite when results depend on the step ([step-contract.md §1.9](../contracts/step-contract.md#19-citations)). References come from the upstream project; identifiers are never invented. The citation of a wrapped tool stays in `upstream.citation`; reference data are cited through their bundles.
2. **Run record:**
   - `implementation.citations` in a slot record: a copy of the manifest's `citations`, present exactly when the manifest has them (like `upstream` in 1.2). The orchestrator stores it on `run_slots.citations` (migration 0016) so that the record can be regenerated from the database.
   - `citation` and `licence` on each slot bundle record: copies of the bundle's `citation` and `licence.spdx`, which the bundle registry already stores.
   - `platform.citation`: how to cite the platform, built by the orchestrator from the repository's `CITATION.cff` (authors, title, DOI when present, repository URL) with the platform version of the run. The backend and worker images copy the file.
3. Fields added in 1.3 are accepted only in documents declaring 1.3 (versioning.md §2 rule 8). `contracts/validate.py` (`CONTRACT_MINOR = 3`) checks that, and, when the documents are given together, that `implementation.citations` equals the manifest's `citations` and a slot bundle's `citation` and `licence` equal its `bundle.yaml`.
4. A step reads the run record in the form of the contract it declares. The 1.3 fields are descriptive, so the orchestrator gives a step declaring 1.2 or earlier the record without them, relabelled; every record has such a form.
5. The research report (`research-report` 0.6.0, report 1.4) ends with a "How to cite" section built only from the run record: the platform citation, every step the run used with its version, its `citations` and the citation of a wrapped tool, and every bundle used with its citation and licence. What a record does not state (records of contract 1.0 to 1.2, steps or bundles without a citation) is shown as not stated, with the note `citations_incomplete`.

## Alternatives considered

- **A single `citation` string per step**, like the bundle and upstream fields. Rejected: a step often needs several references (method paper, template, registration method), and one string per reference renders as a list without parsing.
- **Citations in `StepProvenance`** (written by the step from its manifest). Rejected: it needs an SDK change in every step, and a step whose attempt failed or was reused would have none; the manifest is already copied into the slot record for `upstream`.
- **Reading manifests and bundles in the report step.** Rejected: a step knows nothing about other steps or bundles that are not mounted for it (step-contract.md, introduction); the run record is its only source.

## Consequences

- Run records written by a platform that has `CITATION.cff` declare contract 1.3, also for runs without a plan. A deployment without the file writes records as before (1.1 or 1.2).
- Steps that add `citations` declare contract 1.3 and get a new (patch) version, which a pipeline pins with a new minor version; their images must be released and pinned before a deployment uses them. Steps without `citations` are unchanged and keep their contract version.
- The report's section is only as complete as the record: old runs and steps without references give entries marked as not stated.
- The SDK implements 1.3 (`SUPPORTED_CONTRACT_VERSION`); it does nothing with `citations` beyond validating the manifest.
