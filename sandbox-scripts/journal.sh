#!/usr/bin/env bash
# journal — og's journal for a sandbox's agent, put at ~/.local/bin/journal by
# journal-install.sh.
#   journal                 what it's for and how to use it
#   journal < text          add an entry
#   journal read [<count>]  this sandbox's own newest entries (10), newest last
#   journal remind          the hook's: once in a long session with no entry, one line
# Journals are on while the switch is there, a file og keeps where no sandbox can write;
# it's looked at on every run, so turning them off on the Mac stops a running sandbox.
set -uo pipefail

ENTRY_MAX=16384 JOURNAL_MAX=1048576   # = src/ogun/exchange/journals.py
LONG=7200                             # seconds in a session before the reminder

die() { echo "journal: $*" >&2; exit 1; }

# the exchange is where og said at setup
shared=$(head -n 1 "$HOME/.config/sbx/exchange-shared-root" 2>/dev/null)
name="${SANDBOX_NAME:-$(hostname 2>/dev/null)}"
dir="$(dirname "${shared:-/none/none}")/journals/$name"
file="$dir/journal.jsonl"

on() { [[ "$shared" == /* && -f "$shared/.journals-on" ]]; }

# owner/repo from the remote, or just repo when nothing owns it; never the rest of its
# URL, which can hold a password
repo() {
  local u o
  # an @ past a ? or # could end a login or be in a token: then the folder's name will do
  if u=$(git remote get-url origin 2>/dev/null) && [[ "$u" == */* && "$u" != *[?#]*@* ]]; then
    u=${u%%[?#]*}; u=${u%/}; u=${u%.git}
    # the host and any login go first, so neither can pass for an owner
    if [[ "$u" == *://* ]]; then u=${u#*://}; u=${u##*@}; u=${u#*/}; fi
    o=""; [[ "$u" == */* ]] && { o=${u%/*}; o=${o##*[:/]}; }
    echo "${o:+$o/}${u##*/}"
  elif u=$(git rev-parse --show-toplevel 2>/dev/null); then
    echo "${u##*/}"
  fi
}

about() {
  cat "$HOME/.local/share/ogun/journal.md" 2>/dev/null
  printf '\nWrite:  journal <<'\''EOF'\''  …your text…  EOF\nRead your own:  journal read [<count>]\n'
}

add() {   # <file holding the text>
  local line size
  (( $(wc -c < "$1") <= ENTRY_MAX )) || die "too long: an entry is at most $ENTRY_MAX bytes; nothing was written"
  line=$(jq -Rsc --arg t "$(date -u +%Y-%m-%dT%H:%M:%SZ)" --arg repo "$(repo)" --arg session "${CLAUDE_CODE_SESSION_ID:-}" \
    '{t: $t, repo: $repo, session: $session, text: sub("\n+$"; "")}' "$1") || die "couldn't make the entry; nothing was written"
  # one writer at a time: two sessions' entries must not interleave
  exec 9>> "$file" || die "couldn't write in $dir"
  if command -v flock >/dev/null; then flock 9; fi
  # a write cut short left no newline: end its line, or this entry is lost with it
  if [[ -n "$(tail -c 1 "$file")" ]]; then echo >&9; fi
  size=$(wc -c < "$file")
  (( size + $(printf '%s' "$line" | wc -c) < JOURNAL_MAX )) || die "the journal is full; the person you work with can export and clear it with og journal. Nothing was written"
  printf '%s\n' "$line" >&9 || die "couldn't write in $dir"
  echo "written"
}

read_back() {
  [[ "${1:-10}" =~ ^[1-9][0-9]{0,5}$ ]] || die "read takes a count"
  [[ -s "$file" ]] || { echo "nothing written yet"; return; }
  tail -n "${1:-10}" "$file" | jq -Rr 'fromjson? | "\(.t)  \(.repo)\n\(.text)\n"'
}

# heard on every tool call, so it leaves at the first reason to. It never fails, blocks or
# asks for anything: what it prints is a note the agent reads with the tool's result
remind() {
  local heard id state start
  on && [[ -d "$dir" ]] || return 0
  # a subagent's calls come with the session's id too, and the one reminder isn't for it
  heard=$(jq -r 'if .agent_id then "" else .session_id // "" end' 2>/dev/null) || return 0
  id="$heard"
  [[ "$id" =~ ^[A-Za-z0-9_-]+$ ]] || return 0
  state="$HOME/.local/state/ogun/journal"
  [[ -d "$state/$id.reminded" ]] && return 0
  if [[ ! -f "$state/$id" ]]; then
    mkdir -p "$state" && date +%s > "$state/$id"
    return 0
  fi
  start=$(< "$state/$id")
  [[ "$start" =~ ^[0-9]+$ ]] && (( $(date +%s) - start >= LONG )) || return 0
  grep -qF "\"session\":\"$id\"" "$file" 2>/dev/null && return 0
  mkdir "$state/$id.reminded" || return 0   # one of two calls at once makes it, and speaks
  jq -nc '{hookSpecificOutput: {hookEventName: "PostToolUse",
    additionalContext: "Your journal is there if you want it: run `journal`. Or ignore this; it won'\''t come up again."}}'
}

if [[ "${1:-}" == remind ]]; then
  remind 2>/dev/null
  exit 0
fi
on || die "journals are off on this Mac; nothing was written"
[[ -d "$dir" ]] || die "this sandbox was made with no journal folder, so it has no journal"
command -v jq >/dev/null || die "it needs jq, which isn't here"
case "${1:-}" in
  "")
    if [[ -t 0 ]]; then about; exit; fi
    t=$(mktemp) || die "couldn't make a temporary file"
    trap 'rm -f "$t"' EXIT
    head -c $((ENTRY_MAX + 1)) > "$t"
    if grep -q '[^[:space:]]' "$t"; then add "$t"; else about; fi ;;
  read) read_back "${2:-10}" ;;
  help|-h|--help) about ;;
  *) die "it takes no '$1': pipe the text in, or use journal read [<count>]; nothing was written" ;;
esac
