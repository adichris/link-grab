# Shared setup for the scripts in this folder. Source it; don't run it.
#
# - Stops on the first error.
# - Moves to the project root, so scripts work from any directory.
# - Loads .env (KEY=value lines) so script settings such as SITE_URL and ALWAYSDATA_* are available.
# - Picks the project's virtualenv Python (.venv or venv), falling back to python3.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [ -f .env ]; then
  # Same rules as linkgrab/settings.py: KEY=value, # comments, optional quotes; variables already set win.
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line%$'\r'}"
    line="${line#export }"
    case "$line" in ''|'#'*|*[!A-Za-z0-9_]*=*) [[ "$line" =~ ^[A-Za-z_][A-Za-z0-9_]*= ]] || continue ;; esac
    key="${line%%=*}"
    value="${line#*=}"
    value="${value%% #*}"
    value="$(printf '%s' "$value" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' -e "s/^[\"']//" -e "s/[\"']\$//")"
    [ -n "${!key+x}" ] || export "$key=$value"
  done < .env
fi

export DJANGO_SETTINGS_MODULE="${DJANGO_SETTINGS_MODULE:-linkgrab.settings}"

PYTHON=""
for candidate in .venv/bin/python venv/bin/python .venv/Scripts/python.exe venv/Scripts/python.exe; do
  if [ -x "$candidate" ]; then PYTHON="$ROOT/$candidate"; break; fi
done
PYTHON="${PYTHON:-$(command -v python3 || command -v python)}"

log() { printf '\033[1;35m[%s]\033[0m %s\n' "$(date +%H:%M:%S)" "$*"; }
die() { log "ERROR: $*"; exit 1; }
manage() { "$PYTHON" manage.py "$@"; }
pip_install() { "$PYTHON" -m pip install --quiet --disable-pip-version-check "$@"; }
