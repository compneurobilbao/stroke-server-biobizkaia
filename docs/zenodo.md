# Persistent identifiers (Zenodo) and data management plan checklist

This page describes how the project will obtain persistent identifiers (DOIs) and which outputs may or may not be deposited. It extends the "No persistent identifiers" gap of [fair.md](fair.md). **Nothing described here has been done yet**: no Zenodo record exists, and every step marked "maintainer action" is carried out by a repository maintainer, not by an agent or by CI. Points that the project owner still has to decide are marked **Open decision**.

## 1. Software DOI (GitHub-Zenodo integration)

Zenodo can archive a GitHub release automatically. The first archived release creates a **concept DOI** (it always resolves to the latest version) and a **version DOI** (one per release, immutable). Cite the version DOI for reproducibility and the concept DOI for the software in general.

### What a maintainer does once

1. Sign in to Zenodo with the GitHub account that administers the repository and, in the GitHub settings page of Zenodo, switch on the repository `compneurobilbao/stroke-server-biobizkaia` (maintainer action; needs admin rights on the repository).
2. Check the deposit metadata (below) and decide the points marked **Open decision**.
3. Create a GitHub release from a tag (`vX.Y.Z`, with the version of `backend/app/main.py`, `frontend/package.json`, `CITATION.cff` and `codemeta.json`; `tests/test_citation_metadata.py` checks that they agree). Zenodo archives the release and assigns the DOIs.
4. In a follow-up change, add the concept DOI to `CITATION.cff` (`identifiers`), `codemeta.json` (`identifier`) and the README, so later releases carry it.

Zenodo reads [`.zenodo.json`](../.zenodo.json) at the repository root and, when it exists, uses it instead of `CITATION.cff`. The file is therefore kept consistent with [`CITATION.cff`](../CITATION.cff): same title, description, keywords, MIT licence ([LICENSE](../LICENSE)) and the same creator (the lab, as an organisation; no individual authors or ORCID identifiers are invented). When the author list of `CITATION.cff` changes, change `.zenodo.json` in the same commit.

### Open decisions

- **Open decision:** the author list and affiliations of the deposit. Today only the lab is named. Individual authors and ORCID iDs can be added to `CITATION.cff` and `.zenodo.json` once the owner has decided who is credited.
- **Open decision:** the first release number and when to tag it (`CITATION.cff` currently says `0.1.0`), and the tag naming. Releases are merges of `develop` into `main` (docs/deployment.md, "Branches and releases"), so the release tags go on `main`.
- **Open decision:** funding information (`grants` in `.zenodo.json`). It is left out on purpose.
- The release archive contains the repository only. Step images stay on the public image registry, pinned by digest; they have no DOI of their own and the digests in the run provenance identify them. **Open decision:** whether wrapped third-party tools get their own citation entries.

## 2. Which outputs may get a DOI

The rule is the licence of the data, not convenience. Every bundle declares `licence.spdx` and `licence.redistributable` in its `bundle.yaml` ([contracts/bundles.md](contracts/bundles.md), [reference-data.md](reference-data.md)). Releases and installers already skip bundles with `redistributable: false`; the same applies to any deposit.

| Output | DOI? | Condition |
|---|---|---|
| Source code and docs (the release) | Yes | MIT licence, section 1. |
| Synthetic fixtures and synthetic bundles (`fixtures/`, the `synthetic-*` bundles written by the step test helpers) | Yes, optional | Original or synthetic; licences are recorded in [fixtures/LICENCES.md](../fixtures/LICENCES.md) and in the bundle manifests (`synthetic: true`). They are already inside the repository release. |
| Reference bundles with `licence.redistributable: true` (for example `xfm-nlin6asym-to-nlin2009aasym`, whose redistribution should be confirmed first, see [reference-data.md](reference-data.md)) | Possible | Only after the owner confirms the licence. The deposit must include the licence text and the bundle `content_digest`. |
| COGNET concept maps (`cognet-concept-maps`) | Only if the licence allows | They derive from Neurosynth data (ODbL-1.0) and the builder writes `redistributable: false` by default. **Open decision:** whether the owner marks them redistributable (the ODbL attribution and share-alike obligations then apply) and deposits them. |
| Bundles derived from HCP or other data-use-term data (`normative-fc` cohorts, `hcp1065-tracts`, `slnm-coarse-cache-*`) | **No** | Their terms forbid redistribution. Never upload them. |
| The MNI152 viewer template (`mni152nlin6asym-t1w-2mm`) | **No** | `LicenseRef-FSL`, non-commercial, `redistributable: false`. Each server builds it. |
| Case data: CT, lesion masks, run outputs and reports of real patients | **No, never** | Patient data are never deposited in a public repository. |
| Aggregate or group-level results derived from patient data | Not by default | **Open decision:** whether any such result is ever published. It would need anonymisation review, ethics approval and a data protection check by the data owner; this is outside what the platform does. |

Before any upload, run `python scripts/bundles/registry.py list --json` (or read `bundles.tsv` of a backup) and check the `redistributable` flag and the licence of every bundle that would be in the deposit.

## 3. Referencing DOIs from a run

- **Software version.** A run records the platform version (`platform.version` of the run provenance, [contracts/provenance.md](contracts/provenance.md)). Once a release has a version DOI, the mapping version to DOI is public and can be added to the report as a citation. Today the report has no "how to cite" section ([fair.md](fair.md), "Reusable"); adding it needs a contract change and is a follow-up.
- **PROV JSON-LD.** `GET /api/v1/runs/{id}/provenance/prov` ([provenance.md](provenance.md)) exports the run with content digests as entity identifiers and, for registered bundles, the title, SPDX licence and citation copied from `bundle.yaml`. If a bundle is ever deposited, put its DOI in the `citation` field of its `bundle.yaml` (a new bundle version, because bundles are immutable); the export then carries it as `schema:citation`. DOIs of the platform or of steps would need a new field in the export; that is a follow-up and is not implemented.
- **Digests stay the primary identifier.** A DOI names a published record; the content digest identifies exactly the bytes. Quote both.
- **Report and sharing.** A report may name the platform version DOI in free text once one exists. The run stays private: the PROV export is served only to users who can read the run, and it should be reviewed before it is shared, since it can contain case identifiers.

## 4. Checklist for the institutional data management plan (DMP)

Use it when the university or hospital DMP template asks about storage, sharing and preservation.

- [ ] **Data types.** Input: lesion masks and CT (case data, personal data under the data protection rules of the deployment). Output: derivatives, reports, run provenance. Reference data: bundles with their own licences.
- [ ] **Where results are stored now.** On the platform server only (PostgreSQL plus the `data/` tree), not in a public repository. Backups follow [operations/backup-restore.md](operations/backup-restore.md) and are copied off the server, encrypted, under the deployment's retention rules.
- [ ] **Access.** Authenticated, role-based API with explicit sharing ([security.md](security.md)). State who administers the server.
- [ ] **Legal basis and ethics.** Reference to the approval that covers the data (owner to fill in). The platform is for research use only.
- [ ] **What will be deposited.** The software release (section 1) and, only where licences allow, synthetic examples and redistributable bundles (section 2). No patient data and no HCP- or FSL-licensed bundles.
- [ ] **When.** Software: at each tagged release. Data: **Open decision**, not before the licence checks of section 2 and the owner's approval.
- [ ] **Repository.** Zenodo for software, with the licence and metadata above. **Open decision:** whether a university repository is required for any dataset, and which.
- [ ] **Formats and metadata.** BIDS, NIfTI, JSON, W3C PROV JSON-LD, JSON Schemas ([fair.md](fair.md)).
- [ ] **Retention.** Case retention is applied by the operator (`make retention-dry-run`, [operations-manual.md](operations-manual.md)). **Open decision:** the retention period to state in the DMP.
- [ ] **Costs and responsibilities.** Server and backup storage costs, and who is responsible after the project ends (**Open decision**).
