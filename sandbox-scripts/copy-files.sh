#!/usr/bin/env bash
# copy-files.sh [<profile>] — runs inside a sandbox: the files of og's `files` folder (a tar on
# stdin) put in the home, and the Mac's og profile name in ~/.config/sbx/og-profile, no such
# file when it has none. Sent by src/ogun/sandbox/homefiles.py.
set -uo pipefail
name="$HOME/.config/sbx/og-profile"
rm -f "$name" || exit 1   # first: a link there would be written through
if [[ -n "${1:-}" ]]; then
  mkdir -p "${name%/*}" && printf '%s\n' "$1" > "$name" || exit 1
fi
# tar replaces a file or a link at a path rather than writing through it: what a link there
# points at (a mounted file, one in a repo) isn't og's to change. -P: a folder reached through
# a link is one, wherever it leads; og made every path here, and none starts with / or has ..
# -p: modes as they were on the Mac, not cut by the umask
tar -P -p -xf - -C "$HOME" && exit 0
echo "if a path named above was a file and is now a folder, or the other way round, remove it in the sandbox first" >&2
exit 1
