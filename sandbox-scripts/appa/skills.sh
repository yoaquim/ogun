#!/usr/bin/env bash
# skills.sh — run INSIDE a sandbox with OpenAPPA, by activate.sh before the plugin install and
# by ensure.sh before each session (docs/appa.md). sbx may mount its skills store read-only at
# ~/.claude/skills, where OpenAPPA keeps a skill of its own. Then a folder of this sandbox's goes
# over it: a link to each of the store's skills, which stay read-only, and room for OpenAPPA's.
# A stop undoes mounts but keeps the folder, so the next run only mounts again. A folder that
# can be written to is left alone. Exits non-zero, saying why, when a mount can't be made.
# test-first-ok: tests/test_appa_skills.py runs this script for real, as pytest does for og's other in-sandbox scripts
set -euo pipefail
skills=$HOME/.claude/skills
own=$HOME/.local/share/ogun/skills store=$HOME/.local/share/ogun/skills-store
bind() { sudo -n mount --bind "$1" "$2"; }
covered() { ! mountpoint -q "$skills" || [[ -w "$skills" ]]; }

if covered && ! mountpoint -q "$store"; then exit 0; fi
mkdir -p "$own" "$store"
# one at a time: a second run between the two mounts would take the cover for the store
exec 9>"$own.lock"
flock 9
if ! covered && ! mountpoint -q "$store"; then bind "$skills" "$store"; fi
for s in "$store"/*; do
    n=${s##*/}
    [[ -e "$s" ]] || continue
    if [[ -L "$own/$n" || ! -e "$own/$n" ]]; then ln -sfn "$s" "$own/$n"; fi   # a real one there is OpenAPPA's
done
for l in "$own"/*; do
    if [[ -L "$l" && ! -e "$l" && "$(readlink "$l")" == "$store"/* ]]; then rm -f "$l"; fi   # gone from the store
done
if ! covered; then bind "$own" "$skills"; fi
