#!/usr/bin/env bash
# Install hermes-hub into your Hermes, from a clone of this repository, in one command.
#
#   scripts/install.sh                      checks what it needs, shows the plan, asks, installs, then offers to set
#                                           up each coding harness it finds (Claude Code, Codex CLI, Antigravity,
#                                           OpenCode), one question each, with that harness's own backups
#   scripts/install.sh --yes                no question for the install itself (the restart and each harness still ask)
#   scripts/install.sh --rollback DIR       puts back what an earlier install backed up (DIR: <home>/backups/…)
#
# Options: --home DIR (default HERMES_HOME or ~/.hermes), --mode ask|always (what a harness starts with; ask, the
# default, brings Hermes in only once you write "use my Hermes hub" in a prompt), --restart / --no-restart, and
# --no-harnesses (set up none; later: hermes hub setup <harness>).
#
# It never signs in, never copies or asks for keys, and backs up everything it replaces.
set -euo pipefail

repo="$(cd "$(dirname "$0")/.." && pwd)"
yes=0 restart=ask rollback= mode=ask harnesses=1 home="${HERMES_HOME:-$HOME/.hermes}"
while [ $# -gt 0 ]; do
  case "$1" in
    --yes|-y) yes=1 ;;
    --restart) restart=yes ;;
    --no-restart) restart=no ;;
    --no-harnesses) harnesses=0 ;;
    --mode) mode="${2:?--mode needs ask or always}"; shift ;;
    --rollback) rollback="${2:?--rollback needs the backup folder}"; shift ;;
    --home) home="${2:?--home needs a folder}"; shift ;;
    *) printf 'install: unknown option %s\n' "$1" >&2; exit 2 ;;
  esac
  shift
done
home="${home/#\~/$HOME}"
case "$mode" in ask|always) ;; *) echo "install: --mode is ask or always" >&2; exit 2 ;; esac

fail() { printf 'install: %s\n' "$*" >&2; exit 1; }
ask() {  # ask "question" [always-ask] → 0 for yes
  [ "$yes" = 1 ] && [ -z "${2:-}" ] && return 0
  local answer
  read -r -p "$1 [y/N] " answer || return 1
  [[ "$answer" =~ ^[Yy] ]]
}
hub_py() { python3 "$repo/scripts/install.py" --home "$home" "$@"; }

# --- 1. What it needs -----------------------------------------------------------------------------------------------
command -v python3 >/dev/null 2>&1 || fail "python3 is needed (3.9 or newer)"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' || fail "python3 3.9 or newer is needed"
hermes_bin="$(command -v hermes 2>/dev/null || true)"
[ -z "$hermes_bin" ] && [ -x "$HOME/.local/bin/hermes" ] && hermes_bin="$HOME/.local/bin/hermes"
[ -n "$hermes_bin" ] || fail "Hermes is not installed here (no hermes command). Install Hermes Agent first."
[ -f "$home/config.yaml" ] || fail "$home is not a Hermes home (no config.yaml): run \`hermes setup\` first"
needed="$(sed -n 's/^requires_hermes: *[^0-9]*\([0-9.]*\).*/\1/p' "$repo/plugin/hermes-hub/plugin.yaml")"
have="$("$hermes_bin" --version 2>/dev/null | sed -n 's/.*v\([0-9][0-9.]*\).*/\1/p' | head -1)"
if [ -n "$needed" ] && [ -n "$have" ]; then
  python3 - "$have" "$needed" <<'EOF' || fail "Hermes $have is older than hermes-hub needs ($needed): run \`hermes update\`"
import sys
version = lambda text: tuple(int(part) for part in text.split('.') if part.isdigit())
sys.exit(version(sys.argv[1]) < version(sys.argv[2]))
EOF
fi
printf 'Hermes %s at %s; home %s\n\n' "${have:-?}" "$hermes_bin" "$home"
hermes() { HERMES_HOME="$home" "$hermes_bin" "$@"; }

# --- 2. The plan, then the change -----------------------------------------------------------------------------------
if [ -n "$rollback" ]; then
  python3 "$repo/scripts/install.py" --rollback "$rollback"
  ask "Roll back as shown?" || { echo "Nothing changed."; exit 0; }
  python3 "$repo/scripts/install.py" --rollback "$rollback" --apply
else
  hub_py
  echo
  ask "Install as shown?" || { echo "Nothing changed."; exit 0; }
  hub_py --apply
fi

# --- 3. The gateway starts the hub's servers when it restarts -------------------------------------------------------
echo
if [ "$restart" = yes ] || { [ "$restart" = ask ] && ask "Restart the Hermes gateway now (it starts the hub's servers)?" always; }; then
  hermes gateway restart
else
  echo "Restart it yourself when nothing runs: hermes gateway restart"
fi
[ -n "$rollback" ] && exit 0

# --- 4. Each coding harness, one question each ----------------------------------------------------------------------
if [ "$harnesses" = 1 ]; then
  for pair in claude-code:claude codex-cli:codex antigravity:agy opencode:opencode; do
    harness="${pair%%:*}" binary="${pair#*:}"
    command -v "$binary" >/dev/null 2>&1 || continue
    echo
    hermes hub setup "$harness" --mode "$mode" --dry-run || continue
    if ask "Set up $harness as shown (backed up first)?" always; then
      hermes hub setup "$harness" --mode "$mode"
    fi
  done
fi

# --- 5. Check ---------------------------------------------------------------------------------------------------------
echo
hermes hub || echo "hermes hub reported problems: see above."
