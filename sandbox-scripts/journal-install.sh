#!/usr/bin/env bash
# shellcheck disable=SC2016  # the hook's $HOME is the session's to expand
# journal-install.sh <invitation> [<folder>] — runs inside a sandbox: the journal command
# (stdin, journal.sh) put on the PATH, what it says about itself beside it, and the hook
# its one reminder comes from. The hook is a settings file of og's own, which Claude Code
# reads beside the user's, so no settings of theirs are touched. Sent by
# src/ogun/sandbox/session.py. <folder>, for the tests: where Claude Code's system
# settings are.
set -uo pipefail
etc="${2:-/etc/claude-code}"; d="$etc/managed-settings.d"; f="$d/og-journal.json"
bin="$HOME/.local/bin"; share="$HOME/.local/share/ogun"

mkdir -p "$bin" "$share" || exit 1
{ cat > "$bin/journal.new" && chmod 755 "$bin/journal.new" && mv -f "$bin/journal.new" "$bin/journal"; } || exit 1
printf '%s\n' "$1" > "$share/journal.md" || exit 1

for p in "$etc" "$d" "$f"; do
  if [[ -L "$p" ]]; then
    echo "$p is a link, so og left it alone; the journal works, without its reminder" >&2
    exit 1
  fi
done
hook='{"hooks":{"PostToolUse":[{"hooks":[{"type":"command","command":"\"$HOME/.local/bin/journal\" remind","timeout":5}]}]}}'
[[ -f "$f" && "$(cat "$f" 2>/dev/null)" == "$hook" ]] && exit 0
mkdir -p "$d" 2>/dev/null || sudo -n mkdir -p "$d" || exit 1
{ printf '%s\n' "$hook" > "$f"; } 2>/dev/null || printf '%s\n' "$hook" | sudo -n tee "$f" >/dev/null
