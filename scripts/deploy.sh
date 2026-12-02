#!/usr/bin/env bash
# Deploy the latest code: pull, install, check, test, collect static, restart, smoke-test.
#
#   ./scripts/deploy.sh               # full deploy
#   ./scripts/deploy.sh --no-pull     # deploy what's already checked out
#   ./scripts/deploy.sh --skip-tests  # skip the test suite (faster, riskier)
#
# Restart: set ALWAYSDATA_API_KEY, ALWAYSDATA_ACCOUNT and ALWAYSDATA_SITE_ID (in .env or ~/.bashrc) and the site is
# restarted through the alwaysdata API. Otherwise the script reminds you to restart from the panel.
# Smoke test: set SITE_URL (e.g. https://linkgrab.example.com) to check the home page and stylesheet after restarting.
#
# LinkGrab has no database, so there are no migrations to run.
source "$(dirname "$0")/_env.sh"

PULL=1
TESTS=1
for arg in "$@"; do
  case "$arg" in
    --no-pull) PULL=0 ;;
    --skip-tests) TESTS=0 ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) die "Unknown option: $arg (try --help)" ;;
  esac
done

[ -n "${DJANGO_SECRET_KEY:-}" ] || die "DJANGO_SECRET_KEY is not set. Run ./scripts/setup.sh or add it to .env."
debug="$(manage shell -c 'from django.conf import settings; print(settings.DEBUG)' 2>/dev/null | tail -1)"
[ "$debug" = False ] || die "DEBUG is on (got '$debug'). Set DJANGO_DEBUG=0 in .env before deploying."

log "Deploying $(git rev-parse --short HEAD) with $DJANGO_SETTINGS_MODULE"

if [ "$PULL" = 1 ]; then
  BEFORE="$(git rev-parse HEAD)"
  git pull --ff-only
  log "Now at $(git rev-parse --short HEAD)"
  if ! git diff --quiet "$BEFORE" HEAD -- requirements.txt; then
    log "requirements.txt changed: installing packages"
    pip_install -r requirements.txt
  fi
fi

log "Checking configuration"
manage check --deploy --fail-level ERROR

if [ "$TESTS" = 1 ]; then
  log "Running tests"
  if ! out="$(DJANGO_DEBUG=1 manage test --verbosity 1 2>&1)"; then
    printf '%s\n' "$out" | tail -25
    die "Tests failed. Nothing was restarted."
  fi
  printf '%s\n' "$out" | grep -E '^(Ran|OK)' || true
fi

log "Collecting static files"
manage collectstatic --noinput | tail -1

if [ -n "${ALWAYSDATA_API_KEY:-}" ] && [ -n "${ALWAYSDATA_ACCOUNT:-}" ] && [ -n "${ALWAYSDATA_SITE_ID:-}" ]; then
  log "Restarting site $ALWAYSDATA_SITE_ID through the alwaysdata API"
  curl -fsS --basic --user "$ALWAYSDATA_API_KEY account=$ALWAYSDATA_ACCOUNT:" \
    --request POST "https://api.alwaysdata.com/v1/site/$ALWAYSDATA_SITE_ID/restart/" >/dev/null
  sleep 5
else
  log "RESTART THE SITE NOW from the alwaysdata panel (or set ALWAYSDATA_API_KEY/ACCOUNT/SITE_ID)."
fi

if [ -n "${SITE_URL:-}" ]; then
  SITE_URL="${SITE_URL%/}"
  log "Smoke test: $SITE_URL"
  page="$(mktemp)"
  trap 'rm -f "$page"' EXIT
  code="$(curl -s -o "$page" -w '%{http_code}' -L "$SITE_URL/")"
  [ "$code" = 200 ] || die "home page returned $code"
  grep -q 'LinkGrab' "$page" || die "home page loaded but doesn't look like LinkGrab"
  log "Home page OK (200)"
  css="$(grep -o 'href="[^"]*app[^"]*\.css"' "$page" | head -1 | sed 's/^href="//; s/"$//')"
  if [ -n "$css" ]; then
    case "$css" in http*) css_url="$css" ;; /*) css_url="$SITE_URL$css" ;; *) css_url="$SITE_URL/$css" ;; esac
    code="$(curl -s -o /dev/null -w '%{http_code}' "$css_url")"
    [ "$code" = 200 ] || die "stylesheet $css returned $code (did collectstatic run on the live copy?)"
    log "Stylesheet OK (200)"
  fi
fi

log "Deploy finished."
