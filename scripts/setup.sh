#!/usr/bin/env bash
# First-time setup on a server (or a fresh clone): virtualenv, packages, .env with a new secret key, static files.
#
#   ./scripts/setup.sh linkgrab.example.com        # production: sets ALLOWED_HOSTS, CSRF origin and SITE_URL
#   ./scripts/setup.sh --dev                       # local development (DJANGO_DEBUG=1)
#
# Safe to run again: it never overwrites an existing .env, it only adds what's missing.
# Afterwards, point your host's WSGI setting at linkgrab/wsgi.py (or run gunicorn) and use ./scripts/deploy.sh.
set -euo pipefail
cd "$(dirname "$0")/.."

DOMAIN="${1:-}"
[ -n "$DOMAIN" ] || { sed -n '2,8p' "$0"; exit 1; }

log() { printf '\033[1;35m[%s]\033[0m %s\n' "$(date +%H:%M:%S)" "$*"; }

BASE_PYTHON="$(command -v python3 || command -v python)"
if [ ! -d .venv ]; then
  log "Creating virtualenv in .venv"
  "$BASE_PYTHON" -m venv .venv
fi
PYTHON=.venv/bin/python
[ -x "$PYTHON" ] || PYTHON=.venv/Scripts/python.exe

log "Installing packages"
"$PYTHON" -m pip install --quiet --disable-pip-version-check --upgrade pip
"$PYTHON" -m pip install --quiet --disable-pip-version-check -r requirements.txt

add_env() {  # add KEY=value to .env unless KEY is already there
  grep -q "^$1=" .env 2>/dev/null || { printf '%s=%s\n' "$1" "$2" >> .env; log "  .env: set $1"; }
}

[ -f .env ] || { touch .env; chmod 600 .env; log "Created .env (private, not committed)"; }
add_env DJANGO_SECRET_KEY "$("$PYTHON" -c 'import secrets; print(secrets.token_urlsafe(50))')"
if [ "$DOMAIN" = "--dev" ]; then
  add_env DJANGO_DEBUG 1
else
  add_env DJANGO_DEBUG 0
  add_env DJANGO_ALLOWED_HOSTS "$DOMAIN"
  add_env DJANGO_CSRF_TRUSTED_ORIGINS "https://$DOMAIN"
  add_env LINK_GRABBER_TRUST_PROXY 1
  add_env SITE_URL "https://$DOMAIN"
fi

log "Checking configuration"
"$PYTHON" manage.py check --fail-level ERROR

if [ "$DOMAIN" != "--dev" ]; then
  log "Collecting static files"
  "$PYTHON" manage.py collectstatic --noinput | tail -1
fi

chmod +x scripts/*.sh 2>/dev/null || true
log "Setup finished."
if [ "$DOMAIN" = "--dev" ]; then
  log "Start it with: $PYTHON manage.py runserver"
else
  log "Next: set the site's WSGI file to $(pwd)/linkgrab/wsgi.py (working directory $(pwd)),"
  log "      or run: .venv/bin/gunicorn linkgrab.wsgi --bind 0.0.0.0:8000"
  log "Optional: add ALWAYSDATA_API_KEY, ALWAYSDATA_ACCOUNT and ALWAYSDATA_SITE_ID to .env for automatic restarts."
  log "Then deploy updates with ./scripts/deploy.sh"
fi
