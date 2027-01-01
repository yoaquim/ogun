#!/usr/bin/env bash
# shellcheck disable=SC2024  # the temp file is ours to read; only tee, writing the file, runs as root
# agent-guide.sh write|remove [<file>] — runs inside a sandbox: og's guide for the agent
# (stdin) put in the file Claude Code reads in every session, or taken out of it. og owns
# only the block between its two marks; the rest of the file is kept as it is. Sent by
# src/ogun/sandbox/guide.py. <file> is for the tests: an argument the host passes, never
# sandbox env.
set -uo pipefail
do="$1"; f="${2:-/etc/claude-code/CLAUDE.md}"

# a link leads to a file that isn't og's to change: a mounted one, or one in a repo
d=$(dirname "$f")
for p in "$f" "$d"; do
  if [[ -L "$p" ]]; then
    echo "$p is a link, so og left it alone; og's guide needs a real file in a real folder" >&2
    exit 1
  fi
done
if [[ -e "$f" && ! -r "$f" ]]; then
  echo "$f can't be read, so og left it alone" >&2
  exit 1
fi
[[ "$do" == write || -e "$f" ]] || exit 0

t=$(mktemp -d) || exit 1
trap 'rm -rf "$t"' EXIT
cat > "$t/guide" || exit 1
if [[ -e "$f" ]]; then cat "$f" > "$t/old" || exit 1; else : > "$t/old"; fi

# a block goes back where it was, else at the end. A begin with no end isn't a block: what
# follows it may be someone's own, so only the mark goes
awk -v mode="$do" -v guide="$t/guide" '
  function put(   l) { print B; while ((getline l < guide) > 0) print l; print E; placed = 1 }
  function keep(   i) { for (i = 1; i <= n; i++) print held[i]; n = 0 }
  BEGIN { B = "<!-- og guide: begin -->"; E = "<!-- og guide: end -->" }
  $0 == B { if (inside) keep(); inside = 1; n = 0; next }
  $0 == E { if (inside && mode == "write" && !placed) put(); inside = 0; n = 0; next }
  inside { held[++n] = $0; next }
  { print }
  END { if (inside) keep(); if (mode == "write" && !placed) put() }
' "$t/old" > "$t/new" || exit 1

if [[ "$do" == remove && ! -s "$t/new" ]]; then
  rm -f "$f" 2>/dev/null || sudo -n rm -f "$f"
  exit
fi
[[ -e "$f" ]] && cmp -s "$t/new" "$f" && exit 0
mkdir -p "$d" 2>/dev/null || sudo -n mkdir -p "$d" || exit 1
# written in place, so the file keeps its owner and mode
{ cat "$t/new" > "$f"; } 2>/dev/null || sudo -n tee "$f" < "$t/new" >/dev/null
