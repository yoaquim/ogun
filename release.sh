#!/usr/bin/env bash
# release.sh — release the checkout this script sits in: a version tag signed with git's
# own signing key (user.signingkey), pushed, with a GitHub Release on top.
#
# It shows the commits and a summary of the diff since the last version tag, asks for the
# new version, and asks once more before it makes anything. Only a clean main that matches
# its remote is released. The tag is what a release is: the GitHub Release is a page for
# the change list, and when making it fails the pushed tag stays (docs/testing.md#releasing).
#
#   ./release.sh
set -uo pipefail

here=$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)
remote=origin
branch=main
die() { echo "ogun release: $*" >&2; exit 1; }
say() { echo "ogun release: $*"; }

# repo_of <url> — the owner/repo a remote's URL ends in, for gh: the URL itself may carry
# a secret, or an ssh host alias gh doesn't know. Nothing, and 1, when it names none.
repo_of() {
    local u="${1%/}" path owner name ok='^[A-Za-z0-9._-]+$'
    u="${u%.git}"
    if [[ "$u" =~ ^[a-z][a-z0-9+.-]*://([^/]*)/(.*)$ ]]; then   # scheme://[user@]host[:port]/path
        path="${BASH_REMATCH[2]}"
    elif [[ "$u" =~ ^([^@/]+@)?[^:/]+:(.*)$ ]]; then            # [user@]host:path
        path="${BASH_REMATCH[2]}"
    else                                                         # a folder
        path="$u"
    fi
    [[ "$path" =~ ^(.*/)?([^/]+)/([^/]+)$ ]] || return 1
    owner="${BASH_REMATCH[2]}" name="${BASH_REMATCH[3]}"
    [[ "$owner" =~ $ok && "$name" =~ $ok ]] || return 1
    echo "$owner/$name"
}

# host_of <url> — the host a remote's URL names, without a user, a secret or a port; an
# ssh host alias is its own host, and a folder has none
host_of() {
    local u="$1" at
    if [[ "$u" =~ ^[a-z][a-z0-9+.-]*://([^/]*)/ ]]; then
        at="${BASH_REMATCH[1]}"
    elif [[ "$u" =~ ^(([^@/]+@)?[^:/]+): ]]; then
        at="${BASH_REMATCH[1]}"
    else
        return 0
    fi
    at="${at##*@}"
    echo "${at%%:*}"
}

# target_of <url> — the repository as gh takes it: host/owner/repo for github.com, named
# outright so no setting of gh's (GH_HOST) sends it elsewhere, and for a host gh is
# signed in to; owner/repo alone otherwise, which gh reads as its own default host: for
# an ssh host alias (github.com-work is one) or a folder
target_of() {
    local repo host
    repo=$(repo_of "$1") || return 1
    host=$(host_of "$1")
    if [[ "$host" == github.com ]] || { [[ -n "$host" ]] && gh auth status --hostname "$host" >/dev/null 2>&1; }; then
        echo "$host/$repo"
    else
        echo "$repo"
    fi
}

# place_of <url> — host and owner/repo together, to tell one repository from another
place_of() {
    local repo host
    repo=$(repo_of "$1") || return 1
    host=$(host_of "$1")
    echo "${host:+$host/}$repo"
}

(( $# == 0 )) || die "it takes no arguments, and asks for the version — run: ./release.sh"
cd "$here" || die "could not enter $here"

on=$(git symbolic-ref --quiet --short HEAD) || on="no branch"
[[ "$on" == "$branch" ]] || die "this checkout is on $on, not $branch: a release is made from $branch"
# untracked files asked for by name: git may be set not to show them
[[ -z "$(git status --porcelain --untracked-files=normal)" ]] || die "the tree has uncommitted changes or untracked files: commit or remove them first"

# one repository is released to: what the remote is read from is where the tag goes, and
# where the GitHub Release is made
url=$(git remote get-url "$remote" 2>/dev/null)
from=$(place_of "$url") || die "can't tell the owner/repo from $remote's URL"
repo=$(target_of "$url")
# every URL a push goes to, since a remote may have several and git pushes to them all;
# the host counts, so an alias to fetch and the real host to push is refused too
while read -r url; do
    to=$(place_of "$url") || die "can't tell the owner/repo from one of $remote's push URLs"
    [[ "$from" == "$to" ]] || die "$remote fetches from $from and pushes to $to: a release needs both to be one repository"
done < <(git remote get-url --push --all "$remote" 2>/dev/null)

# the remote is asked directly, so nothing here trusts a remembered copy of it; its tags
# come too, so a release made on another machine is the last one here as well
theirs=$(git ls-remote "$remote" "refs/heads/$branch" 2>/dev/null | awk '{ print $1 }')
[[ -n "$theirs" ]] || die "could not read $branch from $remote"
git fetch --quiet --tags "$remote" || die "could not fetch $remote's tags"
# the commit checked here is the one shown, asked about and tagged, whatever the checkout
# does while a question waits
head=$(git rev-parse HEAD)
[[ "$head" == "$theirs" ]] || die "$branch differs from $remote/$branch: push or pull until they match"

version='^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$'
# the version tags here, highest first, one a line whatever git is set to show (columns)
version_tags() { git for-each-ref --sort=-v:refname --format='%(refname:lstrip=2)' 'refs/tags/v*' | grep -E "^v${version:1}"; }
# a version tag here that the remote lacks is a release left half made (a push that
# failed, say): it is never counted as the last release, and nothing goes on over it
released=$(git ls-remote --tags --refs "$remote" 'v*' 2>/dev/null) || die "could not read $remote's tags"
released=$(awk '{ sub("^refs/tags/", "", $2); print $2 }' <<<"$released")
while read -r t; do
    grep -qxF "$t" <<<"$released" \
        || die "$t is a version tag here that $remote doesn't have: push it (git push $remote $t) or drop it (git tag -d $t)"
done < <(version_tags)
last=$(version_tags | head -1)
if [[ -n "$last" ]]; then
    range="$last..$head"
    say "since $last:"
else
    range="$head"
    say "no release yet, so every commit:"
fi
count=$(git rev-list --count "$range") || die "could not list the commits since ${last:-the start}"
(( count > 0 )) || die "nothing to release: no commit since $last"
notes=$(git log --format='- %s' "$range")
echo
git --no-pager log --format='  %h %s' "$range"
echo
if [[ -n "$last" ]]; then
    git --no-pager diff --stat "$last" "$head"
else
    # the whole repo would be listed file by file: one line instead
    git --no-pager diff --shortstat "$(git hash-object -t tree /dev/null)" "$head"
fi
echo

# above <a> <b> — version a is higher than version b
above() {
    local a1 a2 a3 b1 b2 b3
    IFS=. read -r a1 a2 a3 <<<"$1"
    IFS=. read -r b1 b2 b3 <<<"$2"
    (( a1 != b1 )) && { (( a1 > b1 )); return; }
    (( a2 != b2 )) && { (( a2 > b2 )); return; }
    (( a3 > b3 ))
}

printf 'Version (last: %s): ' "${last:-none}"
read -r ver || ver=""
ver=${ver#v}
[[ -n "$ver" ]] || die "no version given: nothing made"
[[ "$ver" =~ $version ]] || die "'$ver' is not a version: three numbers, as in 1.2.3"
tag="v$ver"
if [[ -n "$last" ]]; then
    above "$ver" "${last#v}" || die "$tag is not above the last release, $last"
fi

printf 'Sign %s at %s and push it to %s? [y/N] ' "$tag" "$(git rev-parse --short "$head")" "$remote"
read -r yes || yes=""
case "$yes" in
    y|Y|yes) ;;
    *) die "not released: nothing made" ;;
esac

[[ "$(git rev-parse HEAD)" == "$head" ]] \
    || die "the checkout moved on from $(git rev-parse --short "$head") while this waited: nothing made, run it again"
git tag -s "$tag" -m "$tag" -m "$notes" "$head" || die "git could not sign $tag (is user.signingkey set?): nothing made"
if ! git verify-tag "$tag" >/dev/null 2>&1; then
    git tag -d "$tag" >/dev/null
    die "git can't verify $tag's signature against its signers (an ssh key must be in gpg.ssh.allowedSignersFile): tag dropped, nothing pushed"
fi
# this tag and no other: git set to push every tag it can (push.followTags) would send more
git push --quiet --no-follow-tags "$remote" "refs/tags/$tag" \
    || die "could not push $tag to $remote. It is still here: push it (git push $remote $tag) or drop it (git tag -d $tag)"
say "$tag is signed and on $remote"

# in the repository the tag went to, by name: left to itself gh may pick another (its own
# default, or a remote named upstream)
if ! gh release create "$tag" -R "$repo" --verify-tag --title "$tag" --notes "$notes"; then
    die "$tag is released, but its GitHub Release was not made — run: gh release create $tag -R $repo --verify-tag --notes-from-tag"
fi
say "GitHub Release $tag made"
