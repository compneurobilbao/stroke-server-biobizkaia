#!/usr/bin/env bash
# Local stack on synthetic data only (card DOCS-03): the whole platform with the `pipelines`
# profile, running real analyses on synthetic lesion masks and synthetic reference bundles.
# Nothing is built for the steps: the step images are the ones published on Docker Hub and
# pinned by digest in pipelines/stroke-lnm/registry.yaml (`published: true`). The platform
# services (api, frontend, workers) are built locally from this checkout.
#
# For development and evaluation on one machine only, never for a deployment: it writes a
# throwaway .env (random signing key), enables the `ci` implementation profile (stubs and
# unvalidated steps) and prints a generated admin password. Guide:
# docs/getting-started-synthetic.md.
#
#   synthetic_stack.sh up        everything below in order: env layout start bundles seed admin status
#   synthetic_stack.sh env       write ./.env (refuses to replace a .env it did not write; FORCE=1)
#   synthetic_stack.sh layout    pull the step images, read their manifests, copy the pipeline and
#                                the fixture bundles under ./data/synthetic
#   synthetic_stack.sh start     docker compose --profile pipelines up -d --build, wait for the API
#   synthetic_stack.sh bundles   generate the synthetic concept maps and normative cohort, register
#                                and verify every synthetic bundle
#   synthetic_stack.sh seed      seed the implementations and presets of the `ci` profile
#   synthetic_stack.sh admin     create the admin account (prints a generated password once)
#   synthetic_stack.sh status    services, registered bundles and the addresses to open
#   synthetic_stack.sh logs      logs of every service
#   synthetic_stack.sh down      stop the stack (database, files and images are kept)
#   synthetic_stack.sh clean     stop and delete the database, the case files and ./data/synthetic
#                                (asks first; YES=1 when there is no terminal)
#
# Environment:
#   FORCE=1          env: replace an existing .env (it is first copied to .env.bak.<time>)
#   HTTP_PORT=8080   env: publish the web interface on another port than 80 (Compose >= 2.24.4)
#   HOST_DATA_DIR    env: the host path of ./data as the Docker engine sees it (default: computed)
#   ADMIN_EMAIL      admin: account e-mail (default synthetic-admin@example.org)
#   ADMIN_PASSWORD   admin: use this password instead of generating one (it is then not printed)
#   RESET_ADMIN=1    admin: set a new password when the account already exists
#   YES=1            clean: do not ask
set -euo pipefail

cd "$(dirname "$0")/../.."
ROOT="$PWD"
MARKER="# Written by scripts/dev/synthetic_stack.sh"
SYN_DIR="data/synthetic"            # host side, relative to the checkout
SYN_APP="/app/$SYN_DIR"             # the same directory inside api and the workers
BUNDLE_ROOT="/app/data/bundles"
REGISTRY="pipelines/stroke-lnm/registry.yaml"
ADMIN_EMAIL="${ADMIN_EMAIL:-synthetic-admin@example.org}"
# bundle directories registered from data/synthetic (container paths) and the ids they hold
SYNTHETIC_BUNDLES=(toy-normative-connectome toy-tract-atlas synthetic-concept-maps synthetic-normative-fc)

log() { printf '==> %s\n' "$*"; }
warn() { printf 'WARNING: %s\n' "$*" >&2; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

# Generated when HTTP_PORT is not 80. Kept outside $SYN_DIR, which `clean` deletes before its
# last compose command (the .env names this file in COMPOSE_FILE until the very end).
PORT_OVERRIDE=".synthetic-http-port.compose.yml"
compose() { docker compose --profile pipelines "$@"; }
# -T: no pseudo-terminal, so that the commands also work without one (CI, pipes)
exec_api() { compose exec -T api "$@"; }

our_env() { [ -f .env ] && [ "$(head -n 1 .env)" = "$MARKER" ]; }

env_value() {  # value of a variable in ./.env (empty when absent)
  [ -f .env ] || return 0
  sed -n "s/^$1=//p" .env | tail -n 1
}

base_url() {
  local url
  url="$(env_value APP_PUBLIC_BASE_URL)"
  if [ -n "$url" ] && our_env; then
    printf '%s' "$url"
  elif [ -n "${HTTP_PORT:-}" ] && [ "${HTTP_PORT}" != "80" ]; then
    printf 'http://localhost:%s' "$HTTP_PORT"
  else
    printf 'http://localhost'
  fi
}

need() { command -v "$1" > /dev/null 2>&1 || die "$1 is required (see docs/getting-started-synthetic.md, Requirements)"; }

host_data_dir() {
  if [ -n "${HOST_DATA_DIR:-}" ]; then
    printf '%s' "$HOST_DATA_DIR"
    return
  fi
  case "$(uname -s)" in
    MINGW* | MSYS* | CYGWIN*)
      # Git Bash on Windows: give the engine a Windows path (C:/...). Running from WSL 2 with
      # the checkout inside the Linux file system is the tested route (see the guide).
      if command -v cygpath > /dev/null 2>&1; then cygpath -m "$ROOT/data"; else printf '%s' "$ROOT/data"; fi ;;
    *) printf '%s' "$ROOT/data" ;;
  esac
}

# --------------------------------------------------------------------------- env

cmd_env() {
  need openssl
  if [ -f .env ]; then
    if [ "${FORCE:-}" = "1" ]; then
      local backup
      backup=".env.bak.$(date +%Y%m%d%H%M%S)"
      cp .env "$backup"
      log "existing .env copied to $backup (FORCE=1)"
    elif our_env; then
      log ".env was written by this script before: kept (FORCE=1 writes a new one)"
      return 0
    else
      die ".env exists and was not written by this script. Move it away, or run with FORCE=1 (it is backed up first)."
    fi
  fi
  local port url secret
  port="${HTTP_PORT:-80}"
  [[ "$port" =~ ^[0-9]+$ ]] || die "HTTP_PORT must be a number"
  if [ "$port" = "80" ]; then url="http://localhost"; else url="http://localhost:$port"; fi
  secret="$(openssl rand -hex 32)"
  mkdir -p "$SYN_DIR"
  {
    echo "$MARKER"
    echo "# Local stack on synthetic data only; never use this file on a server."
    echo "ENVIRONMENT=development"
    echo "AUTH_SECRET_KEY=$secret"
    echo "APP_PUBLIC_BASE_URL=$url"
    # Notifications go to the bundled Mailpit (web UI on http://localhost:8025), never outside.
    echo "NOTIFICATIONS_EMAIL_ENABLED=true"
    echo "SMTP_HOST=mailpit"
    echo "SMTP_PORT=1025"
    echo "SMTP_USERNAME="
    echo "SMTP_PASSWORD="
    echo "SMTP_USE_TLS=false"
    echo "SMTP_FROM_EMAIL=noreply@example.org"
    # on-premise: free mode (Custom) for researchers, and the `ci` seed profile is accepted.
    echo "DEPLOYMENT_PROFILE=on-premise"
    # The `ci` profile enables stubs and unvalidated steps (docs/configuration.md).
    echo "MIN_IMPLEMENTATION_VALIDATION=unvalidated"
    echo "COMPOSE_PROFILES=pipelines"
    echo "PIPELINES_DIR=$SYN_APP/pipelines"
    echo "STEP_MANIFESTS_DIR=$SYN_APP/step-manifests"
    echo "API_PIPELINES_DIR=$SYN_APP/pipelines"
    echo "API_STEP_MANIFESTS_DIR=$SYN_APP/step-manifests"
    echo "BUNDLE_ROOT=$BUNDLE_ROOT"
    echo "ORCHESTRATOR_EXECUTOR=docker"
    echo "ORCHESTRATOR_POLL_SECONDS=2"
    echo "ORCHESTRATOR_MAX_ATTEMPTS=1"
    # Worker path -> the same directory as the Docker host sees it (docs/deployment.md).
    echo "DOCKER_EXECUTOR_HOST_PATH_MAP=/app/data=$(host_data_dir)"
    # The two synthetic example lesions baked into the api image (backend/example_inputs).
    echo "EXAMPLE_INPUTS_DIR=/app/backend/example_inputs"
    if [ "$port" != "80" ]; then
      echo "COMPOSE_PATH_SEPARATOR=:"
      echo "COMPOSE_FILE=docker-compose.yml:docker-compose.override.yml:$PORT_OVERRIDE"
    fi
  } > .env
  if [ "$port" != "80" ]; then
    {
      echo "$MARKER"
      echo "services:"
      echo "  reverse-proxy:"
      echo "    ports: !override"
      echo "      - \"$port:80\""
    } > "$PORT_OVERRIDE"
  fi
  log ".env written (the signing key is not shown):"
  sed 's/^AUTH_SECRET_KEY=.*/AUTH_SECRET_KEY=<generated>/' .env
}

# --------------------------------------------------------------------------- layout

step_images() {  # every published step image of the registry, once
  grep -oE 'docker\.io/[A-Za-z0-9._/-]+@sha256:[0-9a-f]{64}' "$REGISTRY" | sort -u
}

cmd_layout() {
  need docker
  grep -qE '^published: true' "$REGISTRY" \
    || die "$REGISTRY says published: false: a step version of this checkout is not released yet, so its image cannot be pulled. Use the main branch, or wait for the release."
  rm -rf "$SYN_DIR/pipelines" "$SYN_DIR/step-manifests" "$SYN_DIR/incoming"
  mkdir -p "$SYN_DIR/pipelines/stroke-lnm/presets" "$SYN_DIR/step-manifests" "$SYN_DIR/incoming"

  # The committed pipeline, registry and presets carry the published digests (the presets are
  # copied byte for byte: runs record their SHA-256).
  cp pipelines/stroke-lnm/pipeline.yaml pipelines/stroke-lnm/registry.yaml "$SYN_DIR/pipelines/stroke-lnm/"
  cp pipelines/stroke-lnm/presets/*.yaml "$SYN_DIR/pipelines/stroke-lnm/presets/"

  local ref repo dir
  while read -r ref; do
    if [[ "$ref" == *"@sha256:0000000000000000000000000000000000000000000000000000000000000000" ]]; then
      warn "placeholder digest skipped: $ref"
      continue
    fi
    log "pull $ref"
    docker pull --quiet "$ref"
    # The manifest the orchestrator validates against is the one inside the image.
    repo="${ref%@*}"
    dir="$SYN_DIR/step-manifests/${repo##*/}-$(printf '%s' "${ref#*@sha256:}" | cut -c1-12)"
    mkdir -p "$dir"
    docker run --rm --entrypoint cat "$ref" /opt/step/step.yaml > "$dir/step.yaml"
  done < <(step_images)

  # Synthetic fixtures committed in this repository (CC0-1.0).
  cp -R fixtures/data/bundles/toy-normative-connectome/1.0.0 "$SYN_DIR/incoming/toy-normative-connectome"
  cp -R fixtures/data/bundles/toy-tract-atlas/1.0.0 "$SYN_DIR/incoming/toy-tract-atlas"
  # Step containers run as an unrelated numeric user and must traverse and read these. Only
  # what this step wrote: generated/ is written by the api container (root) and handled there.
  chmod a+rX data "$SYN_DIR"
  chmod -R a+rX "$SYN_DIR/pipelines" "$SYN_DIR/step-manifests" "$SYN_DIR/incoming"
  find "$SYN_DIR" -maxdepth 3 -not -path "$SYN_DIR/generated*" -print
}

# --------------------------------------------------------------------------- start

cmd_start() {
  need docker
  need curl
  [ -f .env ] || die "no .env: run '$0 env' first"
  [ -d "$SYN_DIR/pipelines" ] || die "no $SYN_DIR/pipelines: run '$0 layout' first"
  local url
  url="$(base_url)"
  compose up -d --build
  # nginx resolves the api and frontend addresses when it starts: after either container was
  # recreated (a rebuild), a proxy that kept running would answer 502. Restarting it is cheap.
  compose restart reverse-proxy
  log "waiting for $url/api/health"
  for _ in $(seq 1 120); do
    if curl -fsS "$url/api/health" > /dev/null 2>&1; then
      log "API is up"
      compose ps
      return 0
    fi
    sleep 2
  done
  compose ps >&2
  die "the API did not become healthy: '$0 logs' shows why"
}

# --------------------------------------------------------------------------- bundles

generate() {  # generate NAME SCRIPT [ARGS...]: run a step's synthetic generator inside api
  local name="$1"
  shift
  if [ -f "$SYN_DIR/generated/$name/bundle/bundle.yaml" ]; then
    log "$name: already generated"
    return 0
  fi
  log "$name: generating (synthetic, fixed formulas and seeds)"
  exec_api python "$@" > /dev/null
}

cmd_bundles() {
  # The two bundles CI generates instead of committing them, made with the same generators
  # inside the api container (it has numpy, nibabel and PyYAML, and /app/steps is mounted).
  local registered=()
  if generate cognet "/app/steps/cognet-stroke/tests/make_reference.py" "$SYN_APP/generated/cognet" /app/contracts; then
    registered+=("$SYN_APP/generated/cognet/bundle")
  else
    warn "the synthetic concept maps could not be generated: the COGNET slot stays unavailable"
  fi
  if generate flnm "/app/steps/flnm-fast/tests/make_reference.py" "$SYN_APP/generated/flnm"; then
    registered+=("$SYN_APP/generated/flnm/bundle")
  else
    warn "the synthetic normative cohort could not be generated: flnm-fast (synthetic cohort) stays unavailable"
  fi
  exec_api chmod -R a+rX "$SYN_APP/generated" || true
  local dir
  for dir in "$SYN_APP/incoming/toy-normative-connectome" "$SYN_APP/incoming/toy-tract-atlas" ${registered[@]+"${registered[@]}"}; do
    exec_api python -m orchestrator.bundles --store db --root "$BUNDLE_ROOT" register "$dir"
  done
  exec_api python -m orchestrator.bundles --store db --root "$BUNDLE_ROOT" verify
  exec_api python -m orchestrator.bundles --store db --root "$BUNDLE_ROOT" list
}

# --------------------------------------------------------------------------- seed

cmd_seed() {
  # The command behind `make seed-implementations PROFILE=ci` (docs/deployment.md), with -T.
  exec_api python -m app.cli.seed_implementations --profile ci
}

# --------------------------------------------------------------------------- admin

# Reads the password from stdin, so that it never appears in a process list.
ADMIN_PY='
import os, sys
from app.db.session import SessionLocal
from app.services.auth import get_user_by_email, normalize_email
email = sys.argv[1]
secret = sys.stdin.readline().rstrip("\n")
db = SessionLocal()
try:
    exists = get_user_by_email(db, normalize_email(email)) is not None
finally:
    db.close()
if exists and os.environ.get("RESET_ADMIN") != "1":
    print("exists")
    raise SystemExit(0)
sys.argv = ["create_admin", "--email", email, "--full-name", "Synthetic stack administrator", "--password", secret]
from app.cli.create_admin import main
main()
'

cmd_admin() {
  local secret generated="" out
  if [ -n "${ADMIN_PASSWORD:-}" ]; then
    secret="$ADMIN_PASSWORD"
  else
    need openssl
    secret="$(openssl rand -hex 12)"
    generated=1
  fi
  out="$(printf '%s\n' "$secret" | compose exec -T -e "RESET_ADMIN=${RESET_ADMIN:-}" api python -c "$ADMIN_PY" "$ADMIN_EMAIL")"
  if [ "$out" = "exists" ]; then
    log "admin $ADMIN_EMAIL already exists: password unchanged (RESET_ADMIN=1 '$0 admin' sets a new one)"
    return 0
  fi
  log "$out"
  if [ -n "$generated" ]; then
    # Shown once, here only: it is not written to any file.
    printf '\n    Sign in at %s\n    e-mail:   %s\n    password: %s\n\n' "$(base_url)" "$ADMIN_EMAIL" "$secret"
    printf '    Keep it now; it is not shown again (RESET_ADMIN=1 %s admin sets a new one).\n\n' "$0"
  fi
}

# --------------------------------------------------------------------------- status, logs

cmd_status() {
  local url
  url="$(base_url)"
  compose ps
  exec_api python -m orchestrator.bundles --store db --root "$BUNDLE_ROOT" list || true
  if curl -fsS "$url/api/health" > /dev/null 2>&1; then log "API healthy"; else warn "API not answering at $url"; fi
  cat << EOF

  Web interface     $url
  API docs (v1)     $url/api/v1/docs
  Mailpit (e-mail)  http://localhost:8025
  Guide             docs/getting-started-synthetic.md
  Smoke test        python3 scripts/dev/synthetic_smoke.py   (ADMIN_EMAIL, ADMIN_PASSWORD)
  Stop              $0 down      Delete everything: $0 clean
EOF
}

cmd_logs() {
  compose ps -a || true
  compose logs --no-color --timestamps || true
}

# --------------------------------------------------------------------------- down, clean

cmd_down() {
  compose down --remove-orphans
}

cmd_clean() {
  if [ "${YES:-}" != "1" ]; then
    [ -t 0 ] || die "clean deletes the database, the case files and $SYN_DIR: run with YES=1"
    printf 'This deletes the database volumes, data/studies/*, %s and the synthetic bundles under data/bundles. Type yes: ' "$SYN_DIR"
    local answer
    read -r answer
    [ "$answer" = "yes" ] || die "nothing deleted"
  fi
  # Files written by the containers belong to root on a Linux host: delete them from a
  # throwaway container of the api image (no other service is started).
  local targets="rm -rf $SYN_APP /app/data/studies/* /app/data/studies/.incoming"
  local id
  for id in "${SYNTHETIC_BUNDLES[@]}"; do targets="$targets $BUNDLE_ROOT/$id"; done
  compose run --rm --no-deps -T --entrypoint sh api -c "$targets" \
    || warn "could not clean up through the api image; deleting what this user can"
  rm -rf "$SYN_DIR" 2> /dev/null || true
  for id in "${SYNTHETIC_BUNDLES[@]}"; do rm -rf "data/bundles/$id" 2> /dev/null || true; done
  compose down -v --remove-orphans
  mkdir -p data/studies
  touch data/studies/.gitkeep
  if our_env; then
    rm -f .env
    log ".env written by this script removed"
  fi
  if [ -f "$PORT_OVERRIDE" ] && grep -qxF "$MARKER" "$PORT_OVERRIDE"; then rm -f "$PORT_OVERRIDE"; fi
  log "clean: done (the pulled step images are kept; 'docker image prune' removes unused images)"
}

case "${1:-}" in
  up)
    cmd_env
    cmd_layout
    cmd_start
    cmd_bundles
    cmd_seed
    cmd_admin
    cmd_status
    ;;
  env) cmd_env ;;
  layout) cmd_layout ;;
  start) cmd_start ;;
  bundles) cmd_bundles ;;
  seed) cmd_seed ;;
  admin) cmd_admin ;;
  status) cmd_status ;;
  logs) cmd_logs ;;
  down) cmd_down ;;
  clean) cmd_clean ;;
  *) sed -n '2,35p' "$0"; exit 2 ;;
esac
