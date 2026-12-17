# Docs

This folder contains the technical and operational documentation of the platform.

## Responsibility

- Explain architecture, deployment, operation, security and maintenance.
- Document the processing pipeline.
- Keep a realistic plan of work.

## Main Documents

- `getting-started-synthetic.md`: start here. A local stack on synthetic data (`make synthetic-up`), what the platform is, a guided tour in the web interface and through the API, the synthetic data catalogue, tests and troubleshooting.
- `plan/IMPLEMENTATION_PLAN.md`: implementation plan for the platform and the pipelines (English).
- `adr/`: architecture decision records (English).
- `contracts/`: normative step contract specification (step, pipeline, provenance, bundles, artefact types, versioning).
- `design/`: design documents behind accepted ADRs (e.g. `run-plans.md`: presets, free mode, external tools per slot; ADR-0018).
- `architecture.md`: architecture, components, ER diagram and states.
- `processing-pipeline.md`: API, Redis, worker, adapter, script and PDF flow.
- `roadmap.md`: historical phase-based roadmap (superseded by the implementation plan).
- `configuration.md`: environment variables and use of `.env`.
- `deployment.md`: local installation and Docker Compose deployment.
- `user-guide/en.md`, `user-guide/es.md`: user guide for lab researchers who use the web platform (case wizard, analyses, report, failures), in English and Spanish.
- `user-manual.md`: manual for functional users (thesis prototype, studies flow).
- `developer-manual.md`: development guide and safe changes by type of modification.
- `operations-manual.md`: daily operation, basic administration and maintenance.
- `operations/backup-restore.md`: deployment backup and restore, scheduling, restore tests, RPO/RTO.
- `security.md`: current security state and pending items.
- `api.md`: main endpoints.
- `provenance.md`: run provenance as W3C PROV (PROV-O, JSON-LD): endpoint, mapping, tests.
- `operations/migration.md`: moving the platform to a new server.
- `zenodo.md`: persistent identifiers (Zenodo), what may be deposited, DMP checklist.
- `fair.md`: FAIR self-assessment (what the platform does and the gaps); citation metadata in `CITATION.cff` and `codemeta.json` at the repository root.
- `testing.md`: available tests.
- `ai-development-rules.md`: rules for AI-assisted development.
- `troubleshooting.md`: common issues.
- `demo-guide.md`: historical note, the script used to demonstrate the prototype in a thesis defence.
- `tfm-technical-summary.md`: historical note, the technical summary written for the master's thesis.
- `agentic-workflow-audit.md`: audit and decisions on OpenCode/agent configuration.

## Maintenance Rule

If architecture, endpoints, deployment, processing flow or security change, this folder must be updated together with the code.
