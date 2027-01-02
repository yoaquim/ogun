#!/usr/bin/env bash
# clone-repo.sh <folder> <remote> <url> [url|pushurl <remote> <address> | user name|email <value>]... — run INSIDE a
# new sandbox by src/ogun/sandbox/clone.py: the repo cloned into <folder> at its default
# branch, its remote named as on the Mac, then the Mac's other remotes and push addresses
# added, none of them fetched. Who commits goes in the sandbox's own git config, unless it says already.
# GitHub over ssh goes by HTTPS, where the sandbox's token is. That rule stays in the clone.
# test-first-ok: tests/test_clone.py runs this script for real, as pytest does for og's other in-sandbox scripts
set -euo pipefail
at=$1 remote=$2 url=$3; shift 3
# LFS files stay pointers: og's network rules block their download until it's allowed for this
# sandbox, and a checkout that can't get one fails the whole clone
export GIT_TERMINAL_PROMPT=0 GIT_LFS_SKIP_SMUDGE=1
mkdir -p "$(dirname "$at")"
git clone -q --origin "$remote" -c "url.https://github.com/.insteadOf=git@github.com:" \
  -c "url.https://github.com/.insteadOf=ssh://git@github.com/" -- "$url" "$at" </dev/null
cd "$at"
if git grep -q "filter=lfs" -- ".gitattributes" "**/.gitattributes" 2>/dev/null; then
  echo "its Git LFS files are pointers for now: allow their download for this sandbox, then git lfs pull in it"
fi
while (( $# >= 3 )); do
  if [[ "$1" == user ]]; then
    git config --global --get "user.$2" >/dev/null || git config --global "user.$2" "$3"
  elif [[ "$1" == url ]] && ! git config --get "remote.$2.url" >/dev/null; then
    git remote add -- "$2" "$3"
  else
    git config --add "remote.$2.$1" "$3"
  fi
  shift 3
done
