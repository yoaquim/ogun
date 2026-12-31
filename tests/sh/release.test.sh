#!/usr/bin/env bash
# release.sh — a release of the checkout it sits in: the changes since the last version
# tag, a version asked for, a tag signed with git's own signing key, pushed, and a GitHub
# Release on top. It refuses anything but a clean main that matches its remote, and makes
# nothing on a "no". A scratch repo with a local bare remote stands in for GitHub, a
# throwaway ssh key signs, and gh is a stub that logs how it was called.
# shellcheck disable=SC2016  # the bash -c bodies expand in the child, on purpose
set -uo pipefail
# shellcheck source=/dev/null
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
echo "release.sh"

R="$OGUN/release.sh"
F="$TEST_TMP/rel"
mkdir -p "$F/stub"
# no setting of the machine running the tests reaches the scratch repo's git
export R F GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
ssh-keygen -q -t ed25519 -N '' -C t@t -f "$F/key"
ssh-keygen -q -t ed25519 -N '' -C other -f "$F/other"
echo "t@t $(cat "$F/key.pub")" > "$F/signers"
echo "t@t $(cat "$F/other.pub")" > "$F/strangers"
cat > "$F/stub/gh" <<'EOF'
#!/usr/bin/env bash
# asked whether it is signed in to a host: only to the one GH_KNOWS names, and not logged
if [[ "$1 $2 $3" == "auth status --hostname" ]]; then [[ "$4" == "${GH_KNOWS:-}" ]]; exit; fi
{ printf 'gh'; printf ' [%s]' "$@"; echo; } >> "$F/gh.log"
exit "${GH_RC:-0}"
EOF
chmod +x "$F/stub/gh"

# fresh — a new remote and a clone of it on main, two commits pushed, signing set up
fresh() {
  rm -rf "$F/gh.git" "$F/work" "$F/gh.log" "$F/out"
  git init -q --bare -b main "$F/gh.git"
  git clone -q "$F/gh.git" "$F/work" 2>/dev/null
  ( cd "$F/work" && git checkout -q -b main 2>/dev/null
    cp "$R" release.sh && git add release.sh && git commit -qm "First change" \
      && echo a > a.txt && git add a.txt && git commit -qm "Second change" && git push -q origin main \
      && git config gpg.format ssh && git config user.signingkey "$F/key" \
      && git config gpg.ssh.allowedSignersFile "$F/signers" )
}
# rel <answers…> — run the checkout's script, each answer a line on its stdin; what it
# printed (both streams) is left in $F/out
rel() { ( cd "$F/work" && printf '%s\n' "$@" | PATH="$F/stub:$PATH" "${REL_SHELL:-bash}" ./release.sh > "$F/out" 2>&1 ); }
says() { grep -qF -- "$1" "$F/out"; }
here() { git -C "$F/work" rev-parse -q --verify "refs/tags/$1" >/dev/null; }
there() { git -C "$F/gh.git" rev-parse -q --verify "refs/tags/$1" >/dev/null; }
no_tags() { [[ -z "$(git -C "$F/work" tag)" && -z "$(git -C "$F/gh.git" tag)" ]]; }
no_gh() { [[ ! -e "$F/gh.log" ]]; }
commit() { ( cd "$F/work" && echo "$1" >> a.txt && git commit -qam "$1" ); }
export -f fresh rel says here there no_tags no_gh commit

fresh
expect_cmd 0 "a good run: a tag for the version given, in the checkout and on the remote" \
  bash -c 'rel 0.1.0 y && here v0.1.0 && there v0.1.0'
expect_cmd 0 "…annotated and signed: git verify-tag accepts it against the signer" \
  bash -c '[[ "$(git -C "$F/work" cat-file -t v0.1.0)" == tag ]] && git -C "$F/work" verify-tag v0.1.0'
expect_cmd 0 "…at main's commit, on the remote as the same tag object, its message the change list" \
  bash -c 'w="$F/work"; [[ "$(git -C "$w" rev-parse "v0.1.0^{commit}")" == "$(git -C "$w" rev-parse main)" \
             && "$(git -C "$w" rev-parse v0.1.0)" == "$(git -C "$F/gh.git" rev-parse v0.1.0)" ]] \
           && m=$(git -C "$w" tag -l --format="%(contents)" v0.1.0) && [[ "$m" == *"- First change"* && "$m" == *"- Second change"* ]]'
expect_cmd 0 "…the changes were printed before the version was asked for" \
  bash -c 'c=$(grep -n "Second change" "$F/out" | head -1 | cut -d: -f1); a=$(grep -n "Version" "$F/out" | head -1 | cut -d: -f1)
           [[ -n "$c" && -n "$a" ]] && (( c < a )) && says "First change"'
expect_cmd 0 "…and the GitHub Release is made from the tag, which must be on the remote, with the change list" \
  bash -c '[[ "$(grep -c "^gh \[" "$F/gh.log")" == 1 ]] && l=$(tr "\n" " " < "$F/gh.log") \
           && [[ "$l" == "gh [release] [create] [v0.1.0]"* && "$l" == *"[--verify-tag]"* && "$l" == *"- Second change"* ]]'
expect_cmd 0 "a version typed with its v is the same version" \
  bash -c 'commit "Fourth change" && git -C "$F/work" push -q origin main && rel v0.1.1 y && there v0.1.1 && ! here vv0.1.1'
expect_cmd 0 "the next release shows only what came after the last tag, with a summary of the diff" \
  bash -c 'rm -f "$F/gh.log"; commit "Third change" && git -C "$F/work" push -q origin main && rel 0.2.0 y && there v0.2.0 \
           && says "Third change" && ! says "Second change" && says "v0.1.1" && says "1 file changed" \
           && ! grep -q "Second change" "$F/gh.log"'
expect_cmd 1 "nothing new since the last tag: refused, said" \
  bash -c 'rm -f "$F/gh.log"; rel 0.3.0 y; rc=$?; says "v0.2.0" && ! here v0.3.0 && no_gh || exit 9; exit $rc'
expect_cmd 0 "a tag made elsewhere and already on the remote counts as the last one" \
  bash -c 'git clone -q "$F/gh.git" "$F/mac2" 2>/dev/null && ( cd "$F/mac2" && echo b > b.txt && git add b.txt && git commit -qm "Elsewhere" \
             && git push -q origin main && git tag -a v0.5.0 -m v0.5.0 && git push -q origin v0.5.0 ) \
           && git -C "$F/work" pull -q --ff-only origin main && commit "Fifth change" && git -C "$F/work" push -q origin main \
           && ! rel 0.4.0 y && says "v0.5.0" && ! here v0.4.0 && rel 0.5.1 y && says "Fifth change" && ! says "Elsewhere" && there v0.5.1'

fresh
expect_cmd 1 "a no at the last question: no tag anywhere, gh never called" \
  bash -c 'rel 0.1.0 n; rc=$?; no_tags && no_gh || exit 9; exit $rc'
expect_cmd 1 "…and anything but a yes is a no" \
  bash -c 'rel 0.1.0 ""; rc=$?; no_tags && no_gh || exit 9; exit $rc'
expect_cmd 1 "no version given: nothing made" \
  bash -c 'rel ""; rc=$?; no_tags && no_gh || exit 9; exit $rc'
expect_cmd 1 "a version that isn't three numbers: refused, nothing made" \
  bash -c 'rel 1.2 y; rc=$?; says "1.2" && no_tags && no_gh || exit 9; exit $rc'
expect_cmd 1 "…nor one with a leading zero or anything after the numbers" \
  bash -c 'rel 01.2.3 y; a=$?; rel 1.2.3-rc1 y; b=$?; no_tags && no_gh || exit 9; (( a == 1 && b == 1 )) && exit 1; exit 9'
expect_cmd 1 "a dirty tree: refused, the reason named, before anything is asked" \
  bash -c 'echo x >> "$F/work/a.txt"; rel 0.1.0 y; rc=$?; git -C "$F/work" checkout -q a.txt
           says "uncommitted" && ! says "Version" && no_tags && no_gh || exit 9; exit $rc'
expect_cmd 1 "…a file git doesn't know is dirty too" \
  bash -c 'echo x > "$F/work/new.txt"; rel 0.1.0 y; rc=$?; rm -f "$F/work/new.txt"; says "uncommitted" && no_tags || exit 9; exit $rc'
expect_cmd 1 "another branch: refused, naming it" \
  bash -c 'git -C "$F/work" switch -q -c topic; rel 0.1.0 y; rc=$?; git -C "$F/work" switch -q main; git -C "$F/work" branch -q -D topic
           says "topic" && says "main" && no_tags && no_gh || exit 9; exit $rc'
expect_cmd 1 "no branch at all (a detached HEAD): refused" \
  bash -c 'git -C "$F/work" switch -q --detach; rel 0.1.0 y; rc=$?; git -C "$F/work" switch -q main; says "main" && no_tags || exit 9; exit $rc'
expect_cmd 1 "main ahead of its remote (a commit not pushed): refused, the reason named" \
  bash -c 'commit "Unpushed"; rel 0.1.0 y; rc=$?; git -C "$F/work" reset -q --hard origin/main
           says "differs" && says "origin" && no_tags && no_gh || exit 9; exit $rc'
expect_cmd 1 "main behind its remote (a commit pushed from elsewhere): refused" \
  bash -c 'git clone -q "$F/gh.git" "$F/mac3" 2>/dev/null && ( cd "$F/mac3" && echo c > c.txt && git add c.txt && git commit -qm "Elsewhere" && git push -q origin main )
           rel 0.1.0 y; rc=$?; says "differs" && no_tags && no_gh || exit 9; git -C "$F/work" pull -q --ff-only origin main; exit $rc'
expect_cmd 1 "a remote that can't be reached: refused, nothing made" \
  bash -c 'git -C "$F/work" remote set-url origin "$F/nowhere.git"; rel 0.1.0 y; rc=$?; git -C "$F/work" remote set-url origin "$F/gh.git"
           says "origin" && no_tags && no_gh || exit 9; exit $rc'
expect_cmd 1 "git has no signing key: refused, no tag anywhere" \
  bash -c 'git -C "$F/work" config --unset user.signingkey; rel 0.1.0 y; rc=$?; git -C "$F/work" config user.signingkey "$F/key"
           says "sign" && no_tags && no_gh || exit 9; exit $rc'
expect_cmd 1 "a tag git can't verify against the signers (another key signed it): dropped, never pushed" \
  bash -c 'git -C "$F/work" config gpg.ssh.allowedSignersFile "$F/strangers"; rel 0.1.0 y; rc=$?
           git -C "$F/work" config gpg.ssh.allowedSignersFile "$F/signers"; says "verify" && no_tags && no_gh || exit 9; exit $rc'
expect_cmd 1 "the push refused by the remote: said, with the tag kept here and no GitHub Release" \
  bash -c 'printf "#!/bin/sh\nexit 1\n" > "$F/gh.git/hooks/pre-receive"; chmod +x "$F/gh.git/hooks/pre-receive"; rel 0.1.0 y; rc=$?
           rm -f "$F/gh.git/hooks/pre-receive"; says "push" && here v0.1.0 && ! there v0.1.0 && no_gh || exit 9
           git -C "$F/work" tag -d v0.1.0 >/dev/null; exit $rc'
expect_cmd 1 "the GitHub Release failing: said, with the command to make it, and the pushed tag stays" \
  bash -c 'GH_RC=1 rel 0.1.0 y; rc=$?; says "gh release create v0.1.0" && here v0.1.0 && there v0.1.0 || exit 9; exit $rc'
expect_cmd 1 "a version not above the last release: refused" \
  bash -c 'rm -f "$F/gh.log"; commit "Later" && git -C "$F/work" push -q origin main; rel 0.1.0 y; a=$?; rel 0.0.9 y; b=$?
           says "v0.1.0" && ! here v0.0.9 && no_gh || exit 9; (( a == 1 && b == 1 )) && exit 1; exit 9'
expect_cmd 0 "…and versions compare as numbers: 0.10.0 is above 0.9.0" \
  bash -c 'rel 0.9.0 y && commit "Later still" && git -C "$F/work" push -q origin main && rel 0.10.0 y && there v0.10.0'
expect_cmd 0 "it releases the checkout it sits in, wherever it is run from" \
  bash -c 'commit "Last" && git -C "$F/work" push -q origin main && cd / && printf "1.0.0\ny\n" | PATH="$F/stub:$PATH" bash "$F/work/release.sh" >/dev/null 2>&1 && there v1.0.0'
expect_cmd 1 "an argument it doesn't take: refused with how to run it" \
  bash -c 'cd "$F/work" && bash ./release.sh 9.9.9 > "$F/out" 2>&1; rc=$?; says "release.sh" && ! here v9.9.9 || exit 9; exit $rc'

fresh
expect_cmd 0 "the GitHub Release is made in origin's repository, named owner/repo from its URL, whatever gh would pick itself" \
  bash -c 'rel 0.1.0 y && grep -qF "[-R] [rel/gh]" "$F/gh.log"'
expect_cmd 1 "…and the command said when it fails names that repository too, never the URL" \
  bash -c 'commit "More" && git -C "$F/work" push -q origin main; GH_RC=1 rel 0.2.0 y; rc=$?; says "-R rel/gh " && ! says "gh.git" || exit 9; exit $rc'
# the script's own function, on the forms a remote's URL takes
for fn in repo_of host_of target_of; do sed -n "/^$fn() {\$/,/^}\$/p" "$R"; done > "$F/repo_of.sh"
# shellcheck source=/dev/null
. "$F/repo_of.sh"
names() { local want="$1" u; shift; for u in "$@"; do [[ "$(repo_of "$u")" == "$want" ]] || { echo "  $u gave '$(repo_of "$u")'"; return 1; }; done; }
expect_cmd 0 "owner/repo is read from https, ssh and scp-style URLs, with or without .git, a port or a trailing slash" \
  names acme/widgets https://github.com/acme/widgets.git https://github.com/acme/widgets https://github.com/acme/widgets/ \
    git@github.com:acme/widgets.git ssh://git@github.com/acme/widgets.git ssh://git@github.com:22/acme/widgets git://github.com/acme/widgets.git
expect_cmd 0 "…from an ssh host alias, which names no GitHub host gh would know" \
  names acme/widgets work:acme/widgets.git git@work:acme/widgets
expect_cmd 0 "…and from a URL carrying a name and a secret, neither of which is kept" \
  names acme/widgets https://someone:secret@github.com/acme/widgets.git
expect_cmd 0 "a URL with no owner and repo in it gives nothing" \
  bash -c '. "$F/repo_of.sh"; for u in widgets https://github.com/widgets "git@github.com:widgets.git" "https://github.com/ac me/widgets" ""; do
             o=$(repo_of "$u") && exit 1; [[ -z "$o" ]] || exit 1; done'
hosts() { local want="$1" u; shift; for u in "$@"; do [[ "$(host_of "$u")" == "$want" ]] || { echo "  $u gave '$(host_of "$u")'"; return 1; }; done; }
expect_cmd 0 "the host is read from each form too, without the name, the secret or the port" \
  hosts github.com https://github.com/acme/widgets.git git@github.com:acme/widgets ssh://git@github.com:22/acme/widgets https://someone:secret@github.com/acme/widgets
expect_cmd 0 "…an ssh host alias is its own host, and a folder has none" \
  bash -c '. "$F/repo_of.sh"; [[ "$(host_of work:acme/widgets.git)" == work && -z "$(host_of /srv/acme/widgets.git)" ]]'
expect_cmd 0 "gh is given the host with owner/repo for github.com, named outright so no setting of gh's sends it elsewhere, and for a host gh is signed in to" \
  env PATH="$F/stub:$PATH" GH_KNOWS=git.corp.example bash -c '. "$F/repo_of.sh"
    [[ "$(target_of https://git.corp.example/acme/widgets.git)" == git.corp.example/acme/widgets \
       && "$(target_of git@github.com:acme/widgets.git)" == github.com/acme/widgets \
       && "$(target_of https://github.com/acme/widgets)" == github.com/acme/widgets ]]'
expect_cmd 0 "…and owner/repo alone for an ssh host alias, one with a dot in it too, a host gh doesn't know, or a folder" \
  env PATH="$F/stub:$PATH" bash -c '. "$F/repo_of.sh"; for u in work:acme/widgets.git git@github.com-work:acme/widgets.git \
      https://git.corp.example/acme/widgets.git /srv/acme/widgets.git; do [[ "$(target_of "$u")" == acme/widgets ]] || exit 1; done; ! grep -qs auth "$F/gh.log"'
expect_cmd 0 "only the tag asked about is pushed, even when git is set to push every tag it can (push.followTags)" \
  bash -c 'w="$F/work"; git -C "$w" config push.followTags true && git -C "$w" tag -a mine -m mine && commit "Again" \
           && git -C "$w" push -q --no-follow-tags origin main && rel 0.3.0 y && there v0.3.0 && ! there mine'
expect_cmd 1 "a version tag here that origin doesn't have (a push that failed): refused, naming it, before anything is asked" \
  bash -c 'w="$F/work"; rm -f "$F/gh.log"; commit "Onward" && git -C "$w" push -q --no-follow-tags origin main && git -C "$w" tag -a v0.4.0 -m v0.4.0
           rel 0.5.0 y; rc=$?; says "v0.4.0" && says "git push origin v0.4.0" && says "git tag -d v0.4.0" && ! says "Version" \
             && ! here v0.5.0 && ! there v0.4.0 && no_gh || exit 9; exit $rc'
expect_cmd 0 "…and once it is dropped the release goes on from origin's last one" \
  bash -c 'git -C "$F/work" tag -d v0.4.0 >/dev/null && rel 0.4.0 y && there v0.4.0 && says "since v0.3.0" && says "Onward"'
expect_cmd 0 "a tag here that isn't a version is nobody's business" \
  bash -c 'commit "Still" && git -C "$F/work" push -q --no-follow-tags origin main && git -C "$F/work" tag vnext && rel 0.5.0 y && there v0.5.0'

expect_cmd 1 "a file git doesn't know is dirty even when git is set not to show such files (status.showUntrackedFiles)" \
  bash -c 'w="$F/work"; commit "Yet more" && git -C "$w" push -q --no-follow-tags origin main && git -C "$w" config status.showUntrackedFiles no
           echo x > "$w/new.txt"; rel 0.6.0 y; rc=$?; rm -f "$w/new.txt"; git -C "$w" config --unset status.showUntrackedFiles
           says "uncommitted" && ! here v0.6.0 || exit 9; exit $rc'
expect_cmd 1 "origin pushing to another repository than it fetches from: refused, naming both, before anything is asked" \
  bash -c 'w="$F/work"; rm -f "$F/gh.log"; git clone -q --bare "$F/gh.git" "$F/push.git" 2>/dev/null && git -C "$w" remote set-url --push origin "$F/push.git"
           rel 0.6.0 y; rc=$?; git -C "$w" remote set-url --delete --push origin "$F/push.git"
           says "rel/gh" && says "rel/push" && ! says "Version" && ! here v0.6.0 && no_gh \
             && ! git -C "$F/push.git" rev-parse -q --verify refs/tags/v0.6.0 >/dev/null || exit 9; exit $rc'
expect_cmd 0 "…another URL for the same repository is fine: this release and the next both go through" \
  bash -c 'w="$F/work"; git -C "$w" remote set-url --push origin "$F/../rel/gh.git" && rel 0.6.0 y && there v0.6.0 && grep -qF "[-R] [rel/gh]" "$F/gh.log" \
           && commit "And on" && git -C "$w" push -q --no-follow-tags origin main && rel 0.7.0 y && there v0.7.0 && says "since v0.6.0"; rc=$?
           git -C "$w" remote set-url --delete --push origin "$F/../rel/gh.git"; exit $rc'
expect_cmd 1 "origin with a second push URL to another repository: refused, and the tag reaches neither" \
  bash -c 'w="$F/work"; rm -f "$F/gh.log"; git -C "$w" remote set-url --push origin "$F/gh.git" && git -C "$w" remote set-url --add --push origin "$F/push.git"
           rel 0.8.0 y; rc=$?; git -C "$w" remote set-url --delete --push origin "$F/push.git"; git -C "$w" remote set-url --delete --push origin "$F/gh.git"
           says "rel/push" && ! says "Version" && ! here v0.8.0 && ! there v0.8.0 && no_gh \
             && ! git -C "$F/push.git" rev-parse -q --verify refs/tags/v0.8.0 >/dev/null || exit 9; exit $rc'
expect_cmd 1 "the same owner/repo on another host to push to: refused, naming both hosts, before anything is asked" \
  bash -c 'w="$F/work"; git -C "$w" remote set-url origin "https://github.com/acme/widgets.git" && git -C "$w" remote set-url --push origin "git@gitlab.com:acme/widgets.git"
           rel 0.8.0 y; rc=$?; git -C "$w" remote set-url --delete --push origin "git@gitlab.com:acme/widgets.git"; git -C "$w" remote set-url origin "$F/gh.git"
           says "github.com/acme/widgets" && says "gitlab.com/acme/widgets" && ! says "Version" && ! here v0.8.0 && no_gh || exit 9; exit $rc'
# moved <answers…> — as rel, but a commit is made in the checkout while the script waits
# at its first question: the answers are held back until that question is in $F/out
# (it gives up after 10 seconds, so a script that never asks fails the case, not hangs it)
# shellcheck disable=SC2094  # the reader only waits for what the script, the writer, prints
moved() { ( cd "$F/work" && { n=0; until grep -q "Version" "$F/out" 2>/dev/null || (( ++n > 100 )); do sleep 0.1; done
              echo late >> a.txt && git commit -qam "Sneaked in"; printf '%s\n' "$@"; } \
            | PATH="$F/stub:$PATH" bash ./release.sh > "$F/out" 2>&1 ); }
export -f moved
expect_cmd 1 "the checkout moving on while a question waits: refused, said, and no tag for the commit that was never checked" \
  bash -c 'rm -f "$F/out" "$F/gh.log"; commit "Checked" && git -C "$F/work" push -q --no-follow-tags origin main || exit 9
           moved 0.8.0 y; rc=$?; says "Version" || exit 9; git -C "$F/work" reset -q --hard origin/main
           says "moved" && ! here v0.8.0 && ! there v0.8.0 && no_gh || exit 9; exit $rc'
expect_cmd 1 "git set to list tags in columns: the releases are still all seen, the last one and a leftover alike" \
  bash -c 'w="$F/work"; rm -f "$F/gh.log"; git -C "$w" config column.ui always; commit "Columns" && git -C "$w" push -q --no-follow-tags origin main || exit 9
           rel 0.0.1 y; a=$?; says "since v0.7.0" && says "not above" && ! here v0.0.1 || exit 9
           git -C "$w" tag -a v0.9.0 -m v0.9.0; rel 0.9.1 y; b=$?; says "v0.9.0 is a version tag here" && ! here v0.9.1 && no_gh || exit 9
           git -C "$w" tag -d v0.9.0 >/dev/null; git -C "$w" config --unset column.ui; (( a == 1 && b == 1 )) && exit 1; exit 9'
expect_cmd 1 "a remote whose URL names no owner and repo: refused before anything is asked, the URL not printed" \
  bash -c 'w="$F/work"; git -C "$w" remote set-url origin "https://someone:secret@github.com/widgets"; rel 0.8.0 y; rc=$?
           git -C "$w" remote set-url origin "$F/gh.git"; says "owner/repo" && ! says "secret" && ! says "Version" && ! here v0.8.0 || exit 9; exit $rc'

# a Mac's /bin/bash is 3.2, and the script is run there: the whole good path under one
# (the test container builds it as bash3.2; a Mac has it as /bin/bash)
B32="$(command -v bash3.2 || true)"
[[ -z "$B32" && "$(/bin/bash -c 'echo "${BASH_VERSINFO[0]}.${BASH_VERSINFO[1]}"' 2>/dev/null)" == 3.2 ]] && B32=/bin/bash
if [[ -n "$B32" ]]; then
  fresh
  expect_cmd 0 "a first and a second release under bash 3.2 ($("$B32" -c 'echo "$BASH_VERSION"'))" \
    env REL_SHELL="$B32" bash -c 'rel 0.9.0 y && git -C "$F/work" verify-tag v0.9.0 && commit "Next" && git -C "$F/work" push -q origin main \
      && ! rel 0.9.0 y && rel 0.10.0 y && there v0.10.0 && says "Next"'
  expect_cmd 0 "…and every form of URL reads the same there" \
    "$B32" -c '. "$F/repo_of.sh"
      for u in https://github.com/acme/widgets.git git@github.com:acme/widgets ssh://git@github.com:22/acme/widgets/ work:acme/widgets.git \
               https://someone:secret@github.com/acme/widgets /srv/acme/widgets.git; do [[ "$(repo_of "$u")" == acme/widgets ]] || exit 1; done
      ! repo_of https://github.com/widgets'
else
  echo "  skip  a release under bash 3.2: no bash3.2 here (the test container has one)"
  [[ -n "${TEST_SKIPS:-}" ]] && printf '%s\n' "$(basename "$0")" >> "$TEST_SKIPS"
fi

expect_cmd 0 "the script is shellcheck clean" bash -c '! command -v shellcheck >/dev/null || shellcheck "$R"'

summarize
