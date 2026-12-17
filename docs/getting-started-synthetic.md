# Getting started with synthetic data

This guide is for a new collaborator who wants to run the platform on their own machine, try every feature on fake data and understand how the software is organised. Everything here uses **synthetic data only**: no patient data, no real cohort data, nothing with a restrictive licence. The results are numerically real (the analysis steps really run) but carry no scientific or clinical meaning.

Use the `develop` branch for development work; `main` is what the production instance runs (see [Branches](#branches)). Both work with this guide as long as `pipelines/stroke-lnm/registry.yaml` says `published: true`.

## 1. What the platform is

A web platform where researchers create pseudonymous **cases**, attach **inputs** (today a binary lesion mask in MNI152NLin6Asym 2 mm space, or a CT with a lesion mask drawn on it) and start **runs** of an analysis **pipeline**. Each run produces artefacts, a research **report** (PDF), a **provenance** record and images for a read-only **viewer**. Results are for research use only.

The vocabulary, in the order a run uses it:

| Term | What it is | Where it lives |
|---|---|---|
| Case | A pseudonymous container for inputs and runs. Only a generated label, an optional sex and an optional age band are stored; file names are not kept. | `backend/app/models/`, case store under `data/studies/` (BIDS layout, `backend/app/services/bids.py`) |
| Input | A file attached to a case under a **role** of the pipeline (`lesion_mni`, `ct`, `lesion_native`). Inputs are locked once the case has a run. | `PUT /api/v1/cases/{id}/inputs/{role}` |
| Pipeline | A declarative, versioned graph of **slots** (`pipelines/stroke-lnm/pipeline.yaml`): lesion intake and QC, normalisation, functional disconnection, tract disconnection, COGNET cognitive profile, report. | `pipelines/` |
| Slot, implementation | A slot is a stage with typed input and output ports; an implementation is one step image that can fill it. A slot can offer several (for example the same step pinned to different reference bundles). Which implementations a deployment enables, and which one is the default, is stored in the database and seeded from a **profile** of `registry.yaml` (`deployment` or `ci`). | `pipelines/stroke-lnm/registry.yaml`, `backend/app/cli/seed_implementations.py` |
| Preset, run plan | A preset is a reviewed, versioned set of target outputs (`pipelines/stroke-lnm/presets/*.yaml`); the planner adds the slots the targets need. Without a preset a run gets the full plan, or the user picks targets in free mode ("Custom", allowed by the run-plan policy). | `orchestrator/planning.py`, [design/run-plans.md](design/run-plans.md) |
| Step, step contract | A step is one container image plus its manifest `step.yaml`. It is started with the fixed command `run --in /in --out /out --params /in/params.json`, without network, as an arbitrary non-root user, and must write its outputs and a `provenance.json`. Steps are pinned by image digest. | `steps/`, [contracts/step-contract.md](contracts/step-contract.md), SDK in `steps/sdk/` |
| Reference bundle | Versioned, checksummed reference data a step needs (a normative connectome, a tract atlas, concept maps), registered in the database and mounted read-only into the step. Bundles are data, never part of an image. | `orchestrator/bundles.py`, [reference-data.md](reference-data.md) |
| Run | One execution of a plan on a case: queued, running, then succeeded, failed or canceled. A failed or canceled run can be resumed from the failed step. | `orchestrator/engine.py`, `worker/tasks.py` |
| Provenance | Per run: pipeline digest, every step image digest, the bundles, the inputs with their checksums and declared origin, parameters and seeds. Also exported as W3C PROV. | [provenance.md](provenance.md) |
| Report | The `research-report` step renders a PDF (English or Spanish) from the artefacts and the run record. | `steps/report/` |
| Viewer | A read-only NiiVue viewer of the lesion mask and the disconnection map over an anatomical background when one is available. | `frontend/src/features/viewer/` |
| Batch upload | A web page that turns many lesion masks into one case each, with the same API calls as single uploads. | `frontend/src/features/cases/`, [api.md](api.md) "Batch upload and queue order" |

How a run flows through the services of `docker-compose.yml`:

```mermaid
flowchart LR
  Browser --> Proxy[reverse-proxy nginx :80]
  Proxy --> Frontend[frontend React]
  Proxy --> API[api FastAPI]
  API --> DB[(postgres)]
  API --> Files[(data/: cases, bundles)]
  API -->|run queued| Redis[(redis)]
  Redis --> PW[pipeline-worker: orchestrator]
  Beat[beat: recovery] --> Redis
  PW --> DProxy[docker-proxy: restricted Docker API]
  DProxy --> Steps[step containers, pinned by digest]
  Steps --> Files
  PW --> Mail[mailpit: local e-mail]
```

The `api` checks the request, resolves the plan and enqueues the run. The `pipeline-worker` drives it with the orchestrator: for every slot it starts the step container through the socket proxy, mounts the inputs and bundles, checks the outputs against the contract and records them as artefacts. More detail: [architecture.md](architecture.md) and [processing-pipeline.md](processing-pipeline.md).

## 2. Requirements

- Docker Engine with the Compose plugin (`docker compose version`), or Docker Desktop. A different port than 80 (`HTTP_PORT`) needs Compose 2.24.4 or later.
- Bash, `curl` and `openssl` on the host. Python 3.9 or later for the API smoke test (standard library only). The step images, the bundle generators and the database tools run in containers; nothing else is installed on the host.
- Disk: about 10 GB free for the images (the seven step images are about 1.7 GB compressed, the CT normalisation step alone about 0.9 GB; the platform images are built locally).
- Memory: 8 GB of RAM available to Docker is comfortable (the heaviest steps declare 4 GB). On Docker Desktop, check Settings, Resources.
- Internet access for the first start: Docker Hub (step and base images), the npm and PyPI registries (platform image builds). Later starts work offline once the images are present.
- Free host ports: 80 (web interface; see `HTTP_PORT`), and on the loopback interface 8000 (API), 5173 (frontend) and 8025 (Mailpit).

**Windows.** Use WSL 2: install Docker Desktop with the WSL 2 backend, open a WSL distribution (for example Ubuntu), and clone the repository **inside the Linux file system** (`~/stroke-server`, not `/mnt/c/...`), then run everything from that shell. The docker executor passes host paths of `./data` to the Docker engine (`DOCKER_EXECUTOR_HOST_PATH_MAP`), and Linux paths inside WSL are the tested case. Git Bash on Windows is not tested: the script then writes a `C:/...` path into the map; if steps start with empty inputs, see [Troubleshooting](#10-troubleshooting).

**macOS.** Docker Desktop shares `/Users` by default; keep the checkout under it (or add its location in Settings, Resources, File sharing). The step images are `linux/amd64`; on Apple silicon they run under emulation, more slowly.

## 3. Start the stack

```bash
git clone https://github.com/compneurobilbao/stroke-server-biobizkaia.git stroke-server
cd stroke-server
git checkout develop
make synthetic-up            # or: bash scripts/dev/synthetic_stack.sh up
```

The first start takes several minutes (image builds and pulls). At the end the script prints the admin account **once**:

```text
    Sign in at http://localhost
    e-mail:   synthetic-admin@example.org
    password: <generated>
```

Write the password down; it is not stored anywhere. `RESET_ADMIN=1 bash scripts/dev/synthetic_stack.sh admin` sets a new one.

What `up` does, step by step (each is also a subcommand of `scripts/dev/synthetic_stack.sh`):

| Subcommand | What it does |
|---|---|
| `env` | Writes a throwaway `./.env` marked as written by the script: random `AUTH_SECRET_KEY`, `COMPOSE_PROFILES=pipelines`, `DEPLOYMENT_PROFILE=on-premise` (free mode allowed, `ci` seed accepted), `MIN_IMPLEMENTATION_VALIDATION=unvalidated` (the `ci` profile enables stubs and unvalidated steps), the pipeline and manifest directories under `data/synthetic`, `DOCKER_EXECUTOR_HOST_PATH_MAP=/app/data=<absolute path of ./data>`, notifications to the bundled Mailpit, and `EXAMPLE_INPUTS_DIR=/app/backend/example_inputs`. It refuses to replace a `.env` it did not write; `FORCE=1` replaces it after copying it to `.env.bak.<time>`. A `.env` it wrote before is kept, so the signing key stays the same across restarts. |
| `layout` | Checks that `registry.yaml` says `published: true`, pulls every step image by the digest committed in `pipelines/stroke-lnm/registry.yaml`, reads each image's manifest (`/opt/step/step.yaml`) into `data/synthetic/step-manifests/`, copies `pipeline.yaml`, `registry.yaml` and the presets into `data/synthetic/pipelines/stroke-lnm/`, and the two fixture bundles into `data/synthetic/incoming/`. No step image is built. |
| `start` | `docker compose --profile pipelines up -d --build` (postgres, redis, mailpit, api, frontend, reverse-proxy, pipeline-worker, beat, docker-proxy; api, frontend and the workers are built from the checkout), restarts `reverse-proxy` so that it resolves recreated containers, and waits for `/api/health`. |
| `bundles` | Generates the synthetic concept maps and the synthetic normative cohort with the steps' own generators inside the `api` container, then registers all four synthetic bundles with `python -m orchestrator.bundles --store db --root /app/data/bundles register ...`, verifies them (full re-hash) and lists them. If a generator fails, the script warns and goes on; the slot that needs that bundle is then unavailable. |
| `seed` | `python -m app.cli.seed_implementations --profile ci`: enables the implementations and presets of the `ci` profile. |
| `admin` | Creates `synthetic-admin@example.org` (`ADMIN_EMAIL`) with a generated password (or `ADMIN_PASSWORD`), passed to the container on standard input, never on a command line or in a file. An existing account is left alone. |
| `status` | Services, registered bundles and the addresses to open. |

Other subcommands: `logs` (logs of every service), `down` (stop; the database, the files and the images stay, `up` starts again where you left off) and `clean` (asks, then deletes the database volumes, `data/studies/*`, `data/synthetic` and the synthetic bundles under `data/bundles`, and the `.env` if the script wrote it; `YES=1` without a terminal). Make targets: `synthetic-up`, `synthetic-down`, `synthetic-status`, `synthetic-logs`, `synthetic-clean`, `synthetic-smoke`.

Addresses:

| Address | What |
|---|---|
| `http://localhost` | Web interface (through the reverse proxy) |
| `http://localhost/api/v1/docs` | Swagger UI of the versioned API (`/api/docs` for the unversioned part: login, users, notifications) |
| `http://localhost:8025` | Mailpit: the run notification e-mails, which never leave the machine |
| `http://127.0.0.1:8000`, `http://127.0.0.1:5173` | API and frontend directly, bypassing the proxy (`docker-compose.override.yml`) |

What the `ci` profile enables, and therefore what you can run locally:

| Slot | Implementations (default first) | Reference bundle used locally |
|---|---|---|
| lesion-intake | `lesion-qc` | none |
| normalisation | `ct-lesion-to-mni152` (CT mode) | none (templates inside the image) |
| functional-disconnection | `fdisconnection-stub` (stub: a deterministic synthetic map), `flnm-fast-synthetic` (the real flnm-fast step) | `toy-normative-connectome` for the stub, `synthetic-normative-fc` for flnm-fast |
| tract-disconnection | `lnm-tracts` | `toy-tract-atlas` |
| cognet-profile | `cognet-stroke` | `synthetic-concept-maps` |
| report | `research-report` (English), `research-report-es` (Spanish) | none |

Presets enabled: `full` (default), `mni-mask-analysis`, `ct-normalisation` and `lesion-qc-report`. The production `deployment` profile differs: real cohorts and atlases, no stub, only `mni-mask-analysis`.

## 4. A guided tour in the web interface

Sign in at `http://localhost` with the admin account. Labels below are those of the English interface (**Language** switches to Spanish). The researcher-facing details of every screen are in the [user guide](user-guide/en.md).

1. **Create a case.** **Cases**, **New case**. In **Mode and case data** choose **Lesion mask already in MNI**; optionally set **Sex (optional)** and **Age band (optional)**.
2. **Attach a synthetic lesion.** In **Files**, either press **Use the example lesion (synthetic)** (one of the two masks of `backend/example_inputs`) or upload a file from `fixtures/data/mni_masks/`, for example `lesion_left_medium.nii.gz`. Optionally declare **How was this mask made? (optional)**.
3. **Choose implementations.** In **Implementations**, functional disconnection defaults to the stub. Choose **flnm-fast · synthetic cohort (CI)** to run the real flnm-fast engine on the synthetic cohort. The report slot offers English or Spanish.
4. **Choose the analysis.** In **Analysis**, pick **Disconnection analysis of an MNI lesion mask** (or **Full lesion network analysis**, the default here, or **Custom** to choose outputs yourself). The **Plan** panel shows which slots run and why.
5. **Launch.** **Create case and start run**. The run page shows the **Step timeline**: each slot goes **Queued**, **Running**, **Succeeded** (normalisation is skipped for an MNI mask). **Show log** opens the log of an attempt. A run on a synthetic lesion takes a few minutes.
6. **Open the viewer.** **View images** shows the lesion mask and the disconnection map with **Show**, **Opacity** and **Threshold**. Locally there is no anatomical background (see section 7), so the overlays are drawn on black.
7. **Download the results.** **Download PDF report**, and the artefacts table (functional map, tract table, COGNET profile, QC files). An artefact made by a stub or with a synthetic bundle carries the tag **synthetic**, so here most of them do. The run's provenance is under `GET /api/v1/runs/{id}/provenance` (and `/provenance/prov` for W3C PROV).
8. **Look at the e-mail.** Open `http://localhost:8025`: the notification of the finished run is there.
9. **Batch upload.** **Cases**, **Batch upload**. Drag several masks from `fixtures/data/mni_masks/` (for example the three `lesion_left_*` and `lesion_right_small.nii.gz`), keep **Start the default analysis for each case** ticked and press **Create N cases and start their runs**. Each file becomes its own case and run; the runs queue fairly (`ORCHESTRATOR_WORKER_CONCURRENCY`, 2 by default, run at a time). **Save the list (CSV)** keeps the mapping from your references to case labels on your machine only.
10. **Administration.** **Administration** shows the operational dashboard (queue, storage, services) and user management: create a `researcher` account to see what a non-admin user sees. Enabling or disabling implementations and presets is done through the admin API (`GET/PUT /api/v1/admin/implementations`, `/api/v1/admin/presets`, in Swagger).

Try the failure paths too: give `fixtures/data/cases/case-01/lesion_mask_native.nii.gz` as an MNI mask (its header declares scanner coordinates, which lesion QC refuses), or cancel a running run and resume it (**Cancel run**, then **Resume from canceled step**).

## 5. The same through the API with curl

The commands below need `curl` and `jq`. `BASE` is the address the script printed.

```bash
BASE=http://localhost
read -rs -p "Admin password: " ADMIN_PASSWORD; echo

# 1. token (valid for AUTH_ACCESS_TOKEN_EXPIRE_MINUTES, 480 by default)
TOKEN=$(jq -n --arg e synthetic-admin@example.org --arg p "$ADMIN_PASSWORD" '{email: $e, password: $p}' \
  | curl -fsS -H 'Content-Type: application/json' -d @- "$BASE/api/auth/login" | jq -r .access_token)
AUTH="Authorization: Bearer $TOKEN"

# 2. what is loaded: pipelines, slots with their enabled implementations, presets
curl -fsS -H "$AUTH" "$BASE/api/v1/pipelines" | jq '.[] | {id, version}'
VERSION=$(curl -fsS -H "$AUTH" "$BASE/api/v1/pipelines" | jq -r '.[] | select(.id=="stroke-lnm") | .version')
curl -fsS -H "$AUTH" "$BASE/api/v1/pipelines/stroke-lnm/versions/$VERSION/slots" \
  | jq '.[] | {name, implementations: [.implementations[] | {id, is_default, stub}]}'
curl -fsS -H "$AUTH" "$BASE/api/v1/pipelines/stroke-lnm/versions/$VERSION/presets" | jq '.[] | {id, available}'

# 3. a case and its input (the stored name is generated; the original file name is not kept)
CASE=$(curl -fsS -H "$AUTH" -H 'Content-Type: application/json' -d '{}' "$BASE/api/v1/cases" | jq -r .id)
curl -fsS -X PUT -H "$AUTH" -F "file=@fixtures/data/mni_masks/lesion_left_medium.nii.gz" \
  "$BASE/api/v1/cases/$CASE/inputs/lesion_mni" | jq '{role, artefact_type, size_bytes}'
# or the synthetic example input instead of an upload:
#   curl -fsS -H "$AUTH" "$BASE/api/v1/example-inputs" | jq '.[] | {id, role, label}'
#   curl -fsS -H "$AUTH" -H 'Content-Type: application/json' -d '{"example_id": "mni-lesion-left-medium"}' \
#     "$BASE/api/v1/cases/$CASE/inputs/lesion_mni/example"

# 4. dry run of the plan (nothing is written), then the run
BODY='{"input_roles": ["lesion_mni"], "preset": {"id": "mni-mask-analysis"},
       "implementations": {"functional-disconnection": "flnm-fast-synthetic"}}'
curl -fsS -H "$AUTH" -H 'Content-Type: application/json' -d "$BODY" \
  "$BASE/api/v1/pipelines/stroke-lnm/versions/$VERSION/plan" | jq '{feasible, slots: [.slots[] | {name, status}], reasons}'
RUN=$(curl -fsS -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"pipeline_id": "stroke-lnm", "preset": {"id": "mni-mask-analysis"},
       "implementations": {"functional-disconnection": "flnm-fast-synthetic"}}' \
  "$BASE/api/v1/cases/$CASE/runs" | jq -r .id)

# 5. poll until it finishes
while :; do
  STATUS=$(curl -fsS -H "$AUTH" "$BASE/api/v1/runs/$RUN" | jq -r .status)
  echo "$STATUS"
  case "$STATUS" in succeeded|failed|canceled) break ;; esac
  sleep 5
done
curl -fsS -H "$AUTH" "$BASE/api/v1/runs/$RUN/steps" | jq '.[] | {slot, status, attempt}'

# 6. report, artefacts, provenance
REPORT=$(curl -fsS -H "$AUTH" "$BASE/api/v1/runs/$RUN/reports" | jq -r '.[0].id')
curl -fsS -H "$AUTH" -o report.pdf "$BASE/api/v1/runs/$RUN/reports/$REPORT/pdf"
curl -fsS -H "$AUTH" "$BASE/api/v1/runs/$RUN/artifacts" | jq '.[] | {port, artefact_type, filename, synthetic}'
curl -fsS -H "$AUTH" "$BASE/api/v1/runs/$RUN/provenance" > provenance.json
curl -fsS -H "$AUTH" "$BASE/api/v1/runs/$RUN/provenance/prov" > provenance.prov.jsonld
```

A failed step shows its error with `GET /api/v1/runs/$RUN/steps` (`failure_code`, `failure_message`) and its log with `GET /api/v1/runs/$RUN/steps/<step id>/log`. Every endpoint, error code and permission is in [api.md](api.md).

The same flow as a script: `ADMIN_PASSWORD=... make synthetic-smoke` (`scripts/dev/synthetic_smoke.py`) starts two runs, one on an uploaded mask with the default implementations and one on the example input with `flnm-fast-synthetic`, waits for both and checks that each has a PDF report; `--out DIR` keeps the reports and provenance records. CI runs exactly this ([`.github/workflows/synthetic-stack.yml`](../.github/workflows/synthetic-stack.yml)).

## 6. The synthetic data catalogue

Every file below is generated, from fixed seeds or closed-form formulas, by code in this repository. None is derived from a person, a real cohort or a licensed template.

| Data | What it is | How it is made | Licence |
|---|---|---|---|
| `fixtures/data/mni_masks/*.nii.gz` | Seven binary lesion masks on the MNI152NLin6Asym 2 mm grid (1 to 90 mL, left and right, one two-part blob; `index.tsv` lists side and volume). | Ellipsoids in MNI millimetres (`fixtures/generate.py`, `python -m fixtures.generate --out <dir>`). | CC0-1.0 |
| `backend/example_inputs` (in the api image) | Two of those masks (`lesion_left_medium`, `lesion_right_medium`) offered as example inputs when `EXAMPLE_INPUTS_DIR` is set. | Copied from `fixtures/data/mni_masks/` by `backend/Dockerfile`. | CC0-1.0 |
| `fixtures/data/cases/case-01`, `case-02` | A synthetic "patient" CT (head phantom: scalp, skull, grey and white matter, ventricles, in Hounsfield units), its native lesion mask and the exact MNI mask (`truth.json` holds the random transform). | Analytic phantom sampled through a random affine and a smooth deformation, with noise (`fixtures/phantom.py`). Anatomically crude on purpose: for plumbing and QC logic, not registration accuracy. | CC0-1.0 |
| `toy-normative-connectome` 1.0.0 | Bundle of type `normative-connectome`: a 100-parcel synthetic parcellation and random low-rank connectivity for 20 synthetic participants. Read by the functional-disconnection stub (only its parcellation). | `fixtures/generate.py`, committed under `fixtures/data/bundles/`. | CC0-1.0 |
| `toy-tract-atlas` 1.0.0 | Bundle of type `tract-atlas`: four synthetic tracts, 60 streamlines each, as MRtrix3 `.tck` files with `labels.txt`. Read by `lnm-tracts`. | `fixtures/generate.py`, committed. | CC0-1.0 |
| `synthetic-normative-fc` 1.0.0 | Bundle of type `normative-fc`: 27 block parcels and hash-generated parcel-by-parcel connectivity of 200 synthetic participants, in the layout of a real cohort bundle. Read by `flnm-fast-synthetic`. | `steps/flnm-fast/tests/make_reference.py`, run by the script inside the api container (not committed). | CC0-1.0 |
| `synthetic-concept-maps` 1.0.0 | Bundle of type `concept-maps`: a block parcellation of an ellipsoidal "brain", six concepts in three domains, 1000 null masks per concept. Read by `cognet-stroke`. | `steps/cognet-stroke/tests/make_reference.py`, run by the script inside the api container (not committed). | CC0-1.0 |

Why the results mean nothing clinically: the lesions are ellipsoids placed by hand; the connectivity values come from random numbers or an integer hash, not from brains; the parcellations are blocks; the four tracts and six concepts are invented; and the default functional-disconnection implementation is a stub whose map is a deterministic function of the lesion and the run seed. The pipeline mechanics (validation, plans, containers, provenance, reports) are exactly those of production; the numbers are not science. Fixture licences and decisions: [`fixtures/LICENCES.md`](../fixtures/LICENCES.md), [`fixtures/README.md`](../fixtures/README.md).

## 7. What is not available locally

| Missing | Why | What you see |
|---|---|---|
| Real normative cohorts (`normative-fc-hcp-aging`, `normative-fc-hcp-ya`, derived from Human Connectome Project data) and the HCP1065 tract atlas (`hcp1065-tracts` with its space transform) | Data-use terms: never redistributed, never in the repository or an image; each server builds and registers them ([reference-data.md](reference-data.md)). | The `flnm-fast · HCP ...` and `lnm-tracts · HCP1065 ...` implementations are not enabled by the `ci` profile; the synthetic entries are used instead. |
| The real COGNET-STROKE concept maps (`cognet-concept-maps`, derived from Neurosynth data) | Installed per server, not distributed with the code. | `cognet-stroke` runs on `synthetic-concept-maps`; the concept names in the profile are the six invented ones. |
| The viewer background (`viewer-template` bundle, the MNI152 T1w template) | FSL licence, non-commercial and not redistributable: each server that accepts the terms builds and registers it. | `GET /api/v1/viewer/template` answers 404 and the viewer draws the overlays on a black background and says so. To add it locally after reading the licence, follow [reference-data.md, "The viewer-template bundle"](reference-data.md#the-viewer-template-bundle) (the builder downloads the file; nothing is committed). |
| A realistic CT case | The public head CT template CI uses (`pipelines/stroke-lnm/ci/ct_reference.sh`) is CC BY-NC-SA and is downloaded in CI only. | CT mode is enabled (`ct-lesion-to-mni152`), but the only local CT inputs are the crude phantoms of `fixtures/data/cases/`, which test the plumbing, not the registration. |
| HPC execution (slurm executor) | Needs the cluster. | All steps run with the docker executor on your machine. |

## 8. Where the code lives

| Path | Content |
|---|---|
| `backend/app/api/` | HTTP routers; `v1/` is the case, run, pipeline, plan, admin and viewer API |
| `backend/app/models/`, `backend/alembic/` | SQLAlchemy models and migrations ([data-model.md](data-model.md)) |
| `backend/app/services/` | Case store (BIDS), auth, notifications, example inputs |
| `backend/app/cli/` | `create_admin`, `seed_implementations`, `retention`, `purge_legacy_cases` |
| `orchestrator/` | Catalog of pipelines, steps and presets, planner, engine, bundle registry, provenance, executors (`executors/docker.py`, subprocess, slurm) |
| `worker/` | Celery application and tasks (`run_pipeline`, recovery) |
| `contracts/` | Schemas and validator of steps, pipelines, presets, bundles, provenance; the artefact-type registry ([contracts/](contracts/README.md)) |
| `pipelines/stroke-lnm/` | The pipeline, its registry and profiles, presets, the `registry.py` tool (`check`, `fetch`, `build`, `materialize`, `pin`) and its end-to-end tests |
| `steps/` | Step SDK, the step template and one directory per step |
| `frontend/src/` | React and TypeScript application; `features/` (auth, cases, viewer, admin, notifications), `i18n/locales/` (English and Spanish) |
| `fixtures/` | The synthetic data generator and its committed outputs |
| `scripts/dev/` | This guide's stack script and API smoke test; `scripts/e2e/real_stack.sh` is the CI variant with locally built steps |

## 9. Tests and writing a new step

Python tests (SQLite and in-memory Celery, no services needed):

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r backend/requirements.txt
make test        # PYTHONPATH=.:backend pytest tests
make lint        # ruff
```

Frontend: `cd frontend && npm ci && npm run typecheck && npm run lint && npm test`, and the mocked Playwright specs (`npx playwright install chromium && npm run build && npx playwright test --project=mocked`). Step SDK and template tests use their own pinned dependencies, in a separate virtualenv: `pip install -r steps/sdk/requirements-image.txt pytest==8.3.3 && pip install --no-deps -e steps/sdk`, then `make test-steps`. Everything CI runs, and how to run the PostgreSQL variants, is in [testing.md](testing.md).

To write a step, start from `steps/template` (a trivial working step) and follow [steps/README.md](../steps/README.md) ("Create a new step from the template", "Check a step locally") and the [step contract](contracts/step-contract.md). A new step reaches a pipeline through a slot implementation in `pipeline.yaml` and `registry.yaml`, and reaches this local stack once its image is published and pinned ([deployment.md, "Publishing step images"](deployment.md#publishing-step-images)). Until then, the CI route of `.github/workflows/e2e-stroke-lnm.yml` (build into a throwaway registry, `registry.py materialize`) is the way to run it end to end.

## 10. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `.env exists and was not written by this script` | You have your own `.env`. Move it away, or `FORCE=1 make synthetic-up` (it is copied to `.env.bak.<time>` first). |
| Port 80 is busy (`bind: address already in use`) | `FORCE=1 HTTP_PORT=8080 make synthetic-up` publishes the web interface on 8080 (an extra Compose file under `data/synthetic` replaces the reverse proxy's port; needs Compose 2.24.4 or later). Ports 8000, 5173 and 8025 on the loopback interface cannot be moved this way: stop what uses them. |
| `registry.yaml says published: false` | The checkout has a step version that is not released yet, so its image does not exist on Docker Hub. Use `main`, or wait for the release. |
| Image pulls fail or are slow | Check internet access to Docker Hub. Docker Hub limits anonymous pulls per address; `docker login` with any free account raises the limit. Re-run `bash scripts/dev/synthetic_stack.sh layout`, then `start`. |
| The API does not become healthy | `bash scripts/dev/synthetic_stack.sh logs`; look at the `api` service (a failed migration, or a bad `.env` value). |
| `502 Bad Gateway` after a rebuild (`make rebuild`, `docker compose up -d --build`) | nginx in `reverse-proxy` resolved the old `api` or `frontend` container at its start: `docker compose restart reverse-proxy`. `synthetic_stack.sh start` does this itself. |
| A run stays **Queued** | The `pipeline-worker` is not running or cannot reach Redis: `docker compose ps`, `docker compose logs pipeline-worker`. |
| Steps fail at once with missing or empty inputs, or `image ... not found` | `DOCKER_EXECUTOR_HOST_PATH_MAP` must be `/app/data=<path of ./data as the Docker engine sees it>`. On WSL 2 or Linux the computed path is right; elsewhere set `HOST_DATA_DIR=<path>` with `FORCE=1` and run `env` and `start` again. A missing image means `layout` did not finish: run it again (`DOCKER_EXECUTOR_PULL_MISSING` is off, so the executor never pulls). |
| A slot is **Unavailable** in the plan | Its implementation is not enabled (`seed` not run) or its bundle is missing (`bundles` warned). `bash scripts/dev/synthetic_stack.sh status` lists the registered bundles. |
| Login answers 429 | The reverse proxy limits sign-in attempts per address (10 per minute); wait a minute. |
| Start over | `make synthetic-clean` (asks), then `make synthetic-up`. |

More: [troubleshooting.md](troubleshooting.md).

## Branches

- `develop`: development. Branch from it and open pull requests against it.
- `main`: production; the lab instance runs it. A release merges `develop` into `main`.
- `old`: the historical master's thesis prototype, kept for reference only. It is not this platform.

If you cloned before the default branch was updated and see the old thesis application, run `git fetch origin && git checkout develop`.
