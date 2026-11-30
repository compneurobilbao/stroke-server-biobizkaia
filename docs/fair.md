# FAIR self-assessment

A short, honest assessment of the platform against the FAIR principles for research software and
its outputs (Findable, Accessible, Interoperable, Reusable). It covers the code, the step images,
the reference bundles and the per-run outputs; case data are private research data and are not
meant to be published. Nothing here has been published outside this repository and the public
image registry.

## Findable

What the platform does:

- **Identifiers inside the platform.** Steps, pipelines, presets and bundles have kebab-case ids
  and semantic versions ([contracts/versioning.md](contracts/versioning.md)); cases and runs
  have UUIDs.
- **Content digests.** Step images are pinned by digest in the pipeline registry, bundles carry a
  `content_digest` and per-file SHA-256, pipeline definitions and presets are recorded with their
  SHA-256, and every input and output file of a run is recorded with its SHA-256
  ([contracts/provenance.md](contracts/provenance.md)).
- **Citation metadata.** [`CITATION.cff`](../CITATION.cff) (Citation File Format 1.2.0) and
  [`codemeta.json`](../codemeta.json) (CodeMeta 3.0) describe the platform, with the lab as the
  author; a test checks both against a schema and against the platform version.

Gaps:

- **No persistent identifiers.** The platform, the step images and the bundles have no DOI or
  other persistent identifier. Archiving releases (for example on Zenodo) would give them one,
  but publishing needs a decision of the project owner and is not done.
- No entry in a software or data registry; the GitHub repository and the image registry are the
  only places the platform can be found.

## Accessible

What the platform does:

- The code is in a public repository and the step images are public on Docker Hub, pulled by
  digest, so anyone can fetch exactly the image a run used.
- Bundle manifests (`bundle.yaml`) record whether the data may be redistributed; bundle payloads
  stay outside Git ([adr/0006](adr/0006-reference-bundles-are-data.md)).
- Run outputs, the run record and its W3C PROV export ([provenance.md](provenance.md)) are
  available through the authenticated API to whoever can read the run.

Gaps:

- Some reference data cannot be redistributed under their data use terms (for example data
  derived from the Human Connectome Project), so those bundles are only available where the
  operator has the right to hold them.
- Case data and run outputs are deliberately not public.

## Interoperable

What the platform does:

- **BIDS.** Inputs and step outputs are written as BIDS raw and derivative datasets, validated by
  the pinned BIDS validator in CI (`bids-validator` job, [testing.md](testing.md)).
- **Standard space names.** Images and atlases use TemplateFlow template names
  (`MNI152NLin6Asym`, `MNI152NLin2009aAsym`), recorded in bundle metadata.
- **Contracts.** Step manifests, pipelines, presets, bundles, step and run provenance and errors
  have JSON Schemas ([`contracts/schemas/v1/`](../contracts/schemas/v1/)) and a validator.
- **Provenance vocabulary.** Every run record can be exported as W3C PROV (PROV-O, JSON-LD), with
  content digests as entity identifiers ([provenance.md](provenance.md)).
- **Ontology mapping.** 17 of the 22 COGNET concepts are mapped to Cognitive Atlas concept
  identifiers by exact name ([steps/cognet-stroke/README.md](../steps/cognet-stroke/README.md#cognitive-atlas-identifiers-optional-not-read-by-the-step)).

Gaps:

- The ontology mapping is partial (5 concepts have no Cognitive Atlas concept of the same name)
  and the identifiers are not yet in the COGNET profile or the report; that needs a new step
  version.
- Platform-specific PROV terms use a non-resolvable namespace (`urn:stroke-server:terms:`).
- CT and some derivative suffixes have no BIDS equivalent and are listed in `.bidsignore`.

## Reusable

What the platform does:

- **Licences in SPDX.** Every step manifest declares its licence and its third-party components
  in SPDX terms, every bundle its data licence, and wrappers of external code record the upstream
  licence ([contracts/step-contract.md](contracts/step-contract.md),
  [contracts/bundles.md](contracts/bundles.md)).
- **Immutable, versioned software.** Steps are container images pinned by digest; a change in
  behaviour is a new version, and pipeline versions pin step versions.
- **Per-run provenance.** Each run records the pipeline version and digest, the platform version,
  every step version and image digest, parameters, inputs with their declared origin, outputs,
  bundles with their digests, and execution details; the report repeats the image digests.
- Tests use synthetic fixtures with recorded licences, so they can be rerun by anyone.

Gaps:

- **No licence for the platform repository itself.** The repository has no `LICENSE` file (step
  wrappers and the step SDK declare MIT in their own manifests); choosing one is an owner
  decision. `CITATION.cff` and `codemeta.json` therefore declare no licence.
- The research report does not yet have a "how to cite" section. The step implementations and
  their digests are in the report's provenance table, but bundle citations and licences are not
  in the run record the report reads (bundles appear only with id, version and digest), so adding
  them needs a contract change and is a follow-up.
- The PROV export is served by the API and is not one of the run's stored artefacts.
