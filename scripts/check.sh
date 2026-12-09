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
    echo "Set HERMES_PYTHON to a Python on Hermes's current environment with pytest (on Hermes 1.0 the old venv no" >&2
    echo "longer runs Hermes; \`hermes pm install --test-environment\` makes Hermes's own test environment)." >&2
    exit 2
fi

echo "== unit tests ($python)"
out="$(mktemp)"
status=0
PYTHONPYCACHEPREFIX="$repo/.pycache" "$python" -m pytest "$repo/tests" -q -p no:cacheprovider 2>&1 | tee "$out" || status=$?
if ! grep -qE '[0-9]+ (passed|failed|error)' "$out"; then
    # Hermes 1.0 re-launches a process that loads Hermes from an old environment onto its managed Python 3.14, which
    # has no pytest: the run ends after a few tests without a word (Dec 9).
    echo "pytest stopped without a result. On Hermes 1.0 set HERMES_PYTHON to a Python on Hermes's current environment" >&2
    echo "with pytest (\`hermes pm install --test-environment\` makes Hermes's own test environment)." >&2
    rm -f "$out"; exit 2
fi
rm -f "$out"
[ "$status" -eq 0 ] || exit "$status"
echo "== hermes plugins doctor --ci"
"$hermes" plugins doctor "$plugin" --ci < /dev/null
echo "== hermes plugins validate"
"$hermes" plugins validate "$plugin" < /dev/null
