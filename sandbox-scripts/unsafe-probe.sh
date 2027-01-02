#!/usr/bin/env bash
# The check for unsaved work, run INSIDE a sandbox before og removes it
# (src/ogun/sandbox/remove.py sends it: sbx exec <name> bash -lc "<this>" _ [--root <workspace>] [mode]).
# It prints one line per reason the sandbox must stay, and nothing when removing it
# loses nothing: commits no remote has, on a branch or in a pull request,
# uncommitted/untracked changes (ignoring sbx's and og's own files) in any checkout or
# any worktree of one, or background Claude jobs (any `claude --bg` session) mid-turn or
# waiting on a person, while their process runs, or an open terminal (attach, sh, ssh).
# --idle-ok (`og rm --if-clean`): such a job counts with its process gone too. --stopped: the sandbox was
# stopped before this check booted it, so nothing ran in it — only the git half is
# asked (a job stopped mid-turn leaves its `working` state behind for good).
# --root <dir> (any number, before the mode): another place to look, the sandbox's
# own workspace, which og may have mounted from outside the usual roots.
# OG_PROBE_ROOTS (where checkouts are looked for) is for tests.
mode=""; extra=()
while [ $# -gt 0 ]; do
  case "$1" in
    --root) [ -n "${2:-}" ] && extra+=("$2"); shift; [ $# -gt 0 ] && shift ;;   # a lone --root: skipped, never a loop
    *) mode="$1"; shift ;;
  esac
done
# read-only mounts (related checkouts, host reference folders, any other ro
# workspace) only mirror host state: the sandbox cannot have changed them,
# so their dirt is the HOST checkout's and is not lost with the sandbox
# — it must not block removal. /proc/mounts marks them ro.
ro=""; while read -r _ mp _ opts _; do case ",$opts," in *,ro,*) ro="$ro $mp";; esac; done < /proc/mounts
is_ro() { for mp in $ro; do case "$1" in "$mp"|"$mp"/*) return 0;; esac; done; return 1; }
read -ra roots <<< "${OG_PROBE_ROOTS:-/Users /home/agent}"   # split on spaces, never globbed
roots+=(${extra[@]+"${extra[@]}"})
# The remotes are asked within limits, so one that hangs can't use up the whole check's
# time. A squash merge puts new commits on main, so once the merged branch is deleted only
# the pull request, which GitHub keeps, still holds the ones made here. A remote that
# doesn't answer saves nothing: its commits stay unpushed. Commits and refs go to git on
# stdin, as a big repository has more than a command line takes.
within() { if command -v timeout >/dev/null; then timeout "$@"; else shift; "$@"; fi; }
export GIT_TERMINAL_PROMPT=0 GIT_NO_LAZY_FETCH=1
# A remote inside this sandbox, a folder or a server, goes away with it, so it saves nothing.
self=$(hostname 2>/dev/null | tr "[:upper:]" "[:lower:]")
# nowhere <checkout> <path>: a path that is no folder. One that leads to nothing is "away": a
# folder not mounted here, or a word put as the push address so nothing is pushed. Git may
# still find a repository by it, which is "here": x for x.git, a bundle, %20 for a space, ~
nowhere() {
  local p
  case "$2" in *%*|"~"*) echo here; return ;; esac
  for p in "$2" "$2.git" "$2.bundle"; do
    (cd "$1" && [ -e "$p" ]) && { echo here; return; }
  done
  echo away
}
# at <checkout> <url>: where it is: a folder's path, "here" for anything else known to be in
# this sandbox, "github", else "away". A path is told from a host as git tells them
at() {
  local u=$2 h
  case "$u" in
    file://*) u=${u#file://}; h="" ;;
    [a-z]*::*) echo here; return ;;   # a helper's: no telling where it goes
    *://*) h=${u#*://}; h=${h%%/*} ;;
    *) h=${u%%/*}; case "$h" in *:*) ;; *) h="" ;; esac ;;
  esac
  if [ -z "$h" ]; then (cd "$1" && cd -- "$u" 2>/dev/null && pwd -P) || nowhere "$1" "$u"; return; fi
  h=$(tr "[:upper:]" "[:lower:]" <<< "${h##*@}")
  case "$h" in
    github.com|github.com:*) echo github ;;
    localhost|localhost:*|127.*|0.0.0.0*|"[::1]"*|"${self:-localhost}"|"${self:-localhost}":*) echo here ;;
    *) echo away ;;
  esac
}
# a read-only mount is the host's, so it stays
hosts() { case "$1" in /*) is_ro "$1" ;; *) return 1 ;; esac; }
# tracked <checkout>: sets tracking to git's arguments for what it last saw on its remotes,
# but for those it fetches from, or pushes to, inside this sandbox
tracked() {
  local m u w
  tracking=()
  while IFS= read -r m; do
    while IFS= read -r u; do
      w=$(at "$1" "$u")
      [ "$w" = github ] || [ "$w" = away ] || hosts "$w" || { tracking+=("--exclude=$m/*"); break; }
    done < <(git -C "$1" ls-remote --get-url "$m" 2>/dev/null; git -C "$1" remote get-url --push --all "$m" 2>/dev/null)
  done < <(git -C "$1" remote 2>/dev/null)
  tracking+=(--remotes)
}
# ask <checkout> [<folders on the way, each :like this:>]: what its remotes' branches and
# pull requests end at: <commit> <remote> <ref>. Only GitHub is asked, and the host's
# folders: a server anywhere else may be in this sandbox too, under an address that doesn't
# say so. For a folder in this sandbox, what that one's own remotes have: <commit> . (every
# commit, as a copy may lack the newest), and so on to the first original. One already on
# the way ends it, or two that point at each other would never stop
ask() {
  git -C "$1" remote | while IFS= read -r m; do
    [ "$SECONDS" -lt 40 ] || break
    w=$(at "$1" "$(git -C "$1" ls-remote --get-url "$m" 2>/dev/null)")
    if [ "$w" = github ] || hosts "$w"; then
      within 10 git -C "$1" ls-remote "$m" "refs/heads/*" "refs/pull/*/head" </dev/null 2>/dev/null |
        awk -v m="$m" '{ print $1, m, $2 }'
    elif [ "${w#/}" != "$w" ] && [[ "${2:-}" != *":$w:"* ]]; then
      tracked "$w"
      { git -C "$w" rev-list "${tracking[@]}" 2>/dev/null; ask "$w" "${2:-}:$w:"; } | awk 'NF { print $1, "." }'
    fi
  done
}
# fetched <checkout> <unpushed> <asked, not here>: the unpushed still left once the ends
# this checkout never fetched are (a pull request updated on GitHub). They go to a
# repository of their own, which borrows the checkout's commits, where its history is cut
# off and its own way in to the remotes, so nothing here changes
fetched() {
  local t m left rc
  t=$(mktemp -d) || return 1
  git init -q --bare "$t" && echo "$1/.git/objects" > "$t/objects/info/alternates"
  if [ -f "$1/.git/shallow" ]; then cp "$1/.git/shallow" "$t/shallow"; fi
  while IFS= read -r -d "" m; do
    git -C "$t" config --add "${m%%$'\n'*}" "${m#*$'\n'}"
  done < <(git -C "$1" config --local -z --get-regexp "^(core\.sshcommand|credential\.|http\.)")
  while IFS= read -r m; do
    [ "$SECONDS" -lt 40 ] || break
    git -C "$t" remote add "$m" "$(git -C "$1" remote get-url "$m")"
    awk -v m="$m" '$2 == m { print "+" $3 ":refs/og/" m "/" $3 }' <<< "$3" |
      within 20 git -C "$t" fetch -q --no-tags --filter=tree:0 --stdin "$m" 2>/dev/null
  done < <(awk '{ print $2 }' <<< "$3" | sort -u)
  left=$({ echo "$2"; git -C "$1" rev-parse "${tracking[@]}" | sed "s/^/^/"; } | git -C "$t" rev-list --stdin --not --all 2>/dev/null)
  rc=$?
  rm -rf "$t"
  # the walk goes on into commits already found saved: only the unpushed asked about count
  printf "%s\n" "$2" -- "$left" | awk '$1 == "--" { walked = 1; next } !walked { asked[$1] = 1; next } $1 in asked'
  return "$rc"
}
# unpushed <checkout>: every commit no remote has, newest first. Fails when git can't say
unpushed() {
  local u asked here left tracking
  tracked "$1"
  u=$(git -C "$1" rev-list "--exclude=refs/remotes/*" --all --not "${tracking[@]}" 2>/dev/null) || return 1
  if [ -n "$u" ] && asked=$(ask "$1") && [ -n "$asked" ]; then
    here=$(awk '{ print $1 }' <<< "$asked" | sort -u | git -C "$1" cat-file --batch-check="%(objectname) %(objecttype)" 2>/dev/null |
      awk '$2 == "commit" { print $1 }')
    left=$(awk 'NF { print "^" $1 }' <<< "$here" | git -C "$1" rev-list "--exclude=refs/remotes/*" --all --stdin --not "${tracking[@]}" 2>/dev/null) && u=$left
    asked=$(printf "%s\n" "$here" "$asked" | awk 'NF == 1 { here[$1] = 1; next } NF && $2 != "." && !($1 in here)')
    if [ -n "$u" ] && [ -n "$asked" ]; then left=$(fetched "$1" "$u" "$asked") && u=$left; fi
  fi
  printf "%s" "$u"
}
# holders <checkout> <unpushed>: what ends at one of them, three by name
holders() {
  { echo "$2"
    git -C "$1" for-each-ref --format="%(if)%(*objectname)%(then)%(*objectname)%(else)%(objectname)%(end) %(refname)"
    git -C "$1" worktree list --porcelain | awk '/^worktree / { w = substr($0, 10) } /^HEAD / { h = $2 } /^detached/ { print h, "a detached HEAD in " w }'
  } | awk 'NF == 1 { left[$1] = 1; next }
    !($1 in left) || $2 ~ /^refs\/remotes\// { next }
    { name = substr($0, length($1) + 2)
      sub(/^refs\/heads\//, "", name); sub(/^refs\/tags\//, "the tag ", name); sub(/^refs\/stash$/, "a stash", name)
      if (++n <= 3) s = s (n > 1 ? ", " : "") name }
    END { print s (n > 3 ? " and " n - 3 " more" : "") }'
}
# a path from sbx's table, read at its spaces, is cut at the first one: the real workspace may
# be any folder here that goes on from it, also when a folder is at the cut path too
for r in ${extra[@]+"${extra[@]}"}; do
  there=""; [ -d "$r" ] && there=1
  for w in "$r "*; do [ -d "$w" ] && { roots+=("$w"); there=1; }; done
  [ -n "$there" ] || echo "its workspace $r isn't there to check for unsaved work"
done
# a workspace under a usual root is found twice: once is the report
find "${roots[@]}" -maxdepth 6 -name .git -type d 2>/dev/null | sort -u | while IFS= read -r g; do
  r=${g%/.git}
  is_ro "$r" && continue
  # refs are shared by every worktree: one count covers them all. Every
  # local ref and HEAD, not only branches: a detached HEAD, a stash or a
  # local tag holds commits a remote may not have
  if l=$(unpushed "$r"); then
    n=$(printf "%s" "$l" | grep -c .)
    [ "$n" -gt 0 ] && echo "$r: $n unpushed commit(s) on $(holders "$r" "$l"), newest $(
      git -C "$r" log -1 --format="%h %<(60,trunc)%s" "${l%%$'\n'*}" 2>/dev/null | sed "s/ *$//")"
  else
    echo "$r: git could not read its history — unsaved work unknown"
  fi
  # each worktree has its own changes (.git is a file there, so only the
  # checkout it hangs off finds it). Claude Code's worktrees dir, checked
  # worktree by worktree, isn't the checkout's own work, and is excluded by
  # pathspec, not filtered after: git folds an untracked dir holding only
  # worktrees into ".claude/", which no line filter can tell from real work.
  git -C "$r" worktree list --porcelain 2>/dev/null | sed -n "s/^worktree //p" | while IFS= read -r w; do
    # a git that fails to answer (a corrupt index) is unknown work: it
    # keeps the sandbox, never reads as clean
    if l=$(git -C "$w" status --porcelain -- . ":(exclude,glob)**/.claude/worktrees/**" \
          ":(exclude,glob)**/.sbxenv.yaml" ":(exclude,glob)**/.inbox/**" 2>/dev/null); then
      d=$(printf "%s" "$l" | grep -c .); [ "$d" -gt 0 ] && echo "$w: $d uncommitted/untracked file(s)"
    else
      echo "$w: git status failed — unsaved work unknown"
    fi
  done
done
[ "$mode" = --stopped ] && exit 0
# runs <job>: a live job is in both of Claude's lists, sessions/<pid>.json and its daemon's
# roster, and a stopped one is soon in neither, so either is enough. When they can't settle
# it, the job counts as running: no lists, one that can't be read, or a live background
# session that names no job
runs() {
  [ -d "$HOME/.claude/sessions" ] || return 0
  local s p seen=""
  if [ -f "$HOME/.claude/daemon/roster.json" ]; then
    [ -s "$HOME/.claude/daemon/roster.json" ] || return 0
    seen=1
    p=$(jq -r --arg j "$1" '.workers[$j].pid // empty' "$HOME/.claude/daemon/roster.json" 2>/dev/null) || return 0
    [ -n "$p" ] && kill -0 "$p" 2>/dev/null && return 0
  fi
  for s in "$HOME"/.claude/sessions/*.json; do
    [ -f "$s" ] || continue
    [ -s "$s" ] || return 0
    seen=1
    p=$(jq -r --arg j "$1" 'select(.jobId == $j or (.kind == "bg" and .jobId == null)) | .pid' "$s" 2>/dev/null) || return 0
    [ -n "$p" ] && kill -0 "$p" 2>/dev/null && return 0
  done
  [ -z "$seen" ]
}
j=0; for f in "$HOME"/.claude/jobs/*/state.json; do [ -f "$f" ] || continue
  # a state that can't be read is unknown, so it counts
  { [ -s "$f" ] && st=$(jq -r ".state // .status // \"\"" "$f" 2>/dev/null); } || st=working
  st=$(tr "[:upper:]" "[:lower:]" <<< "$st")
  # a session whose turn ended (a finished job sits idle, alive) loses nothing. One whose
  # process is gone keeps its last state, and may go on when Claude next starts: --idle-ok,
  # which asks no one, keeps it
  if [ "$mode" = --idle-ok ]; then
    case "$st" in working|running|busy|needs_input|blocked) j=$((j+1));; esac
  else
    case "$st" in idle|completed|complete|done|failed|error|killed|cancelled|canceled|stopped|"") continue;; esac
    d=${f%/state.json}; runs "${d##*/}" && j=$((j+1))
  fi
done; [ "$j" -gt 0 ] && echo "$j background Claude job(s) still running"
# a person in it: a process on a terminal (this check has none) — but
# not one of Claude's own: `claude --bg` runs every session, and the
# daemon its spare, on a pty under a `claude bg-pty-host`, and whatever
# the session runs inherits that tty. A tty one of those holds is no one.
# Processes that can't be listed leave it unknown, and unknown keeps the sandbox
if ! procs=$(ps -eo pid=,ppid=,tty=,args= 2>/dev/null) || [ -z "$procs" ]; then
  echo "its processes couldn't be listed, so a terminal may be open in it"
elif [ -n "$(printf "%s\n" "$procs" | awk "
    { pid[NR] = \$1; pp[NR] = \$2; tt[NR] = \$3; if (\$5 == \"bg-pty-host\") host[\$1] = 1 }
    END { for (i = 1; i <= NR; i++) if (host[pp[i]]) bg[tt[i]] = 1
          for (i = 1; i <= NR; i++) if (tt[i] != \"?\" && !bg[tt[i]]) { print tt[i]; exit } }")" ]; then
  echo "a terminal is open in it (attach, ogun sh or ssh)"
fi
true
