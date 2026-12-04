#!/usr/bin/env bash
# Unit tests, then Hermes's plugin doctor and validate on the hub plugin.
# Usage: scripts/check.sh
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
plugin="$repo/plugin/hermes-hub"
hermes="$(command -v hermes || echo "$HOME/.local/bin/hermes")"

python="${HERMES_PYTHON:-}"
if [ -z "$python" ] && "$HOME/.hermes/hermes-agent/venv/bin/python" -c 'import pytest' 2>/dev/null; then
    python="$HOME/.hermes/hermes-agent/venv/bin/python"  # the Python Hermes runs plugins on
fi
if [ -z "$python" ] || ! "$python" -c 'import pytest' 2>/dev/null; then
    echo "Set HERMES_PYTHON to a Python with pytest (Hermes's own venv has it)." >&2
    exit 2
fi

echo "== unit tests ($python)"
PYTHONPYCACHEPREFIX="$repo/.pycache" "$python" -m pytest "$repo/tests" -q -p no:cacheprovider
echo "== hermes plugins doctor --ci"
"$hermes" plugins doctor "$plugin" --ci < /dev/null
echo "== hermes plugins validate"
"$hermes" plugins validate "$plugin" < /dev/null
