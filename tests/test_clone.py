"""clone: a new sandbox's repo cloned inside it from its remote, and the empty folder og
gives sbx as its workspace, so none of the repo's folder on the Mac is mounted."""

import os
import subprocess

import pytest

from ogun.core import paths, records, workspaces
from ogun.sandbox import clone

HTTPS = "https://github.com/octocat/app.git"


def git(d, *args) -> str:
    return subprocess.run(["git", "-C", str(d), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(home, real_git):
    """personal/app, one commit; repo(origin=..., upstream=...) adds its remotes."""
    d = home / "Projects/personal/app"
    d.mkdir(parents=True)
    git(d, "init", "-q")
    git(d, "commit", "-q", "--allow-empty", "-m", "one")

    def put(**remotes):
        for name, url in remotes.items():
            git(d, "remote", "add", name, url)
        return d

    return put


# ── what is cloned ──

def test_origin_is_cloned_into_a_folder_named_for_the_repo_under_the_projects_folder(repo):
    s = clone.source(str(repo(upstream="https://github.com/acme/app.git", origin=HTTPS)))
    assert (s.remote, s.url, s.path) == ("origin", HTTPS, "/home/agent/Projects/app")
    assert s.more == [("url", "upstream", "https://github.com/acme/app.git")]


def test_a_repos_subfolder_clones_the_whole_repo(repo):
    (repo(origin=HTTPS) / "sub").mkdir()
    assert clone.source(str(repo() / "sub")).path == "/home/agent/Projects/app"


def test_with_no_origin_another_remote_is_cloned(repo):
    assert clone.source(str(repo(upstream=HTTPS))).remote == "upstream"


@pytest.mark.parametrize("url", ["git@github.com:octocat/app.git", "ssh://git@git.example.com/me/app", "https://git.example.com/me/app"])
def test_a_remote_on_any_server_is_cloned(repo, url):
    assert clone.source(str(repo(origin=url))).url == url


@pytest.mark.parametrize("url", ["", "/srv/app.git", "../app.git", "file:///srv/app.git", "ext::sh -c x"],
                         ids=["none", "a path", "a relative one", "file", "a helper"])
def test_one_with_no_remote_a_sandbox_can_reach_has_nothing_to_clone(repo, url):
    assert clone.source(str(repo(**({"origin": url} if url else {})))) is None


def test_a_folder_that_isnt_a_repo_has_nothing_to_clone(home, real_git):
    (home / "loose").mkdir()
    assert clone.source(str(home / "loose")) is None


def test_a_password_or_token_in_a_remotes_address_never_goes_in(repo):
    d = repo(origin="https://me:ghp_x@github.com/octocat/app.git", upstream="https://ghp_y@github.com/acme/app.git")
    git(d, "remote", "set-url", "--push", "origin", "https://ghp_z@github.com/octocat/fork.git")
    s = clone.source(str(d))
    assert s.url == HTTPS and "ghp_" not in repr(s)
    assert ("pushurl", "origin", "https://github.com/octocat/fork.git") in s.more


def test_an_address_shortened_by_the_macs_git_config_is_written_out(repo):
    d = repo(origin="gh:octocat/app.git")
    git(d, "config", "url.https://github.com/.insteadOf", "gh:")
    assert clone.source(str(d)).url == HTTPS


@pytest.fixture
def ssh_alias(tmp_path, monkeypatch):
    """The Mac's ssh config: gh-work is GitHub, gh-443 its port 443 host, lab another server."""
    b = tmp_path / "ssh-bin"
    b.mkdir()
    (b / "ssh").write_text('#!/bin/sh\nfor h; do :; done\ncase "$h" in gh-work) h=github.com ;; gh-443) h=ssh.github.com ;; '
                           'lab) h=git.example.com ;; esac\necho "user git"\necho "hostname $h"\n')
    (b / "ssh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{b}{os.pathsep}{os.environ['PATH']}")


@pytest.mark.parametrize("url", ["git@gh-work:octocat/app.git", "gh-work:octocat/app.git", "ssh://git@gh-work/octocat/app.git",
                                 "ssh://git@gh-443:443/octocat/app.git"])
def test_githubs_name_in_the_macs_ssh_config_is_written_out(repo, ssh_alias, url):
    d = repo(origin=url, upstream="git@gh-work:acme/app.git")
    git(d, "remote", "set-url", "--push", "origin", "git@gh-work:octocat/fork.git")
    s = clone.source(str(d))
    assert s.url == "git@github.com:octocat/app.git"
    assert s.more == [("url", "upstream", "git@github.com:acme/app.git"), ("pushurl", "origin", "git@github.com:octocat/fork.git")]


@pytest.mark.parametrize("url", ["org-123@github.com:octocat/app.git", "github.com:octocat/app.git", "git@GitHub.com:octocat/app.git",
                                 "ssh://git@github.com:22/octocat/app.git", "ssh://github.com/octocat/app.git",
                                 "git@github.com:/octocat/app.git"])
def test_every_way_to_write_githubs_ssh_address_is_the_one_the_clone_takes_over_https(repo, url):
    assert clone.source(str(repo(origin=url))).url == "git@github.com:octocat/app.git"


@pytest.mark.parametrize("url", ["git@lab:me/app.git", "ssh://git@git.example.com/me/app"])
def test_another_servers_address_stays_as_git_has_it_for_the_templates_own_setup(repo, ssh_alias, url):
    assert clone.source(str(repo(origin=url))).url == url


@pytest.mark.parametrize("folder", ["~/code/", "~/code//"])
def test_a_projects_folder_written_with_a_last_slash_names_the_same_clone(repo, home, monkeypatch, folder):
    monkeypatch.setenv("OG_PROJECTS", folder)
    assert clone.source(str(repo(origin=HTTPS))).path == "/home/agent/code/app"


def test_a_remote_kept_from_pushing_stays_so(repo):
    d = repo(origin=HTTPS, upstream="https://github.com/acme/app.git")
    git(d, "remote", "set-url", "--push", "upstream", "no-push")
    assert ("pushurl", "upstream", "no-push") in clone.source(str(d)).more


def test_a_remotes_folder_on_the_mac_is_no_push_address_inside(repo):
    d = repo(origin=HTTPS)
    git(d, "remote", "set-url", "--add", "origin", "/Volumes/backup/app.git")
    assert clone.source(str(d)).more == []
    fork = "https://github.com/octocat/fork.git"
    git(d, "remote", "set-url", "--push", "origin", fork)
    git(d, "remote", "set-url", "--push", "--add", "origin", "/Volumes/backup/app.git")
    assert clone.source(str(d)).more == [("pushurl", "origin", fork)]


def test_a_remote_that_pushes_only_to_a_folder_on_the_mac_never_pushes_to_its_server_instead(repo):
    d = repo(origin=HTTPS)
    git(d, "remote", "set-url", "--push", "origin", "/Volumes/backup/app.git")
    assert clone.source(str(d)).more == [("pushurl", "origin", "/Volumes/backup/app.git")]


@pytest.mark.parametrize("url", ["http://git.example.com/me/app", "HTTPS://git.example.com/me/app", "git://git.example.com/me/app"])
def test_every_address_git_reaches_a_server_with_itself_is_cloned(repo, url):
    assert clone.source(str(repo(origin=url))).url == url


@pytest.mark.parametrize("url", ["http://localhost:3000/me/app.git", "ssh://git@127.0.0.1:2222/me/app.git", "git@localhost:me/app.git",
                                 "http://[::1]:3000/me/app.git", "https://LOCALHOST/me/app.git"])
def test_a_server_on_the_mac_itself_isnt_one_the_sandbox_reaches(repo, url):
    d = repo(origin=url)
    assert clone.source(str(d)) is None
    repo(upstream=HTTPS)
    git(d, "remote", "set-url", "--push", "upstream", HTTPS)
    git(d, "remote", "set-url", "--push", "--add", "upstream", url)
    s = clone.source(str(d))
    assert s.remote == "upstream" and s.more == [("pushurl", "upstream", HTTPS)]


@pytest.mark.parametrize("url", ["git@localhoster:me/app.git", "https://git.example.com/localhost/app"])
def test_a_server_only_named_like_it_is_cloned(repo, url):
    assert clone.source(str(repo(origin=url))).url == url


SBXS = "git://127.0.0.1:49200/app"   # what sbx adds to the Mac's checkout for a sandbox with its own clone of it


def test_the_remote_sbx_adds_for_another_sandbox_is_neither_cloned_nor_handed_on(repo, capfd):
    d = repo(**{"sandbox-box": SBXS})
    assert clone.source(str(d)) is None
    clone.warn_mounted(str(d))
    assert "".join(capfd.readouterr()) == ""
    repo(origin=HTTPS, **{"sandbox-app": "https://github.com/acme/app.git"})
    assert clone.source(str(d)).more == [("url", "sandbox-app", "https://github.com/acme/app.git")]   # only named like one


def test_commits_only_another_sandbox_has_are_warned_of_too(repo, capfd):
    d = repo(origin=HTTPS, **{"sandbox-box": SBXS})
    git(d, "update-ref", "refs/remotes/sandbox-box/main", "HEAD")
    clone.warn_unpushed(str(d))
    assert "1 commit here is on no remote" in "".join(capfd.readouterr())


# ── commits no remote has ──

def test_commits_on_no_remote_are_warned_of_and_pushed_ones_arent(repo, capfd):
    d = repo(origin=HTTPS)
    clone.warn_unpushed(str(d))
    assert "1 commit here is on no remote" in "".join(capfd.readouterr())
    git(d, "update-ref", "refs/remotes/origin/main", "HEAD")
    clone.warn_unpushed(str(d))
    assert "".join(capfd.readouterr()) == ""
    git(d, "checkout", "-q", "-b", "other")
    git(d, "commit", "-q", "--allow-empty", "-m", "two")
    git(d, "commit", "-q", "--allow-empty", "-m", "three")
    git(d, "checkout", "-q", "-")
    clone.warn_unpushed(str(d))
    assert "2 commits here are on no remote" in "".join(capfd.readouterr())


# ── the empty folder ──

def test_each_sandbox_gets_an_empty_folder_of_its_own_outside_every_repo(home):
    a, b = clone.make_empty("box"), clone.make_empty("box")
    assert a != b and os.listdir(a) == [] and os.path.dirname(a) == str(workspaces.empties())


def test_a_folder_that_cant_be_made_is_said(home, capfd):
    paths.state_dir().mkdir(parents=True, exist_ok=True)
    (paths.state_dir() / "workspaces").write_text("")
    assert clone.make_empty("box") == "" and "couldn't make" in capfd.readouterr().err


def recorded(empty) -> None:
    records.create("box", {"version": 1, "sandbox": "box", "workspace": "/x/app", "empty": empty})


def test_it_goes_with_the_sandbox_and_so_does_its_environment_file(home):
    at = clone.make_empty("box")
    clone.env_file(at).write_text("x")
    recorded(at)
    clone.drop_empty("box")
    assert os.listdir(workspaces.empties()) == []


def test_one_with_something_written_in_it_is_kept_and_said(home, capfd):
    at = clone.make_empty("box")
    with open(f"{at}/notes.md", "w") as f:
        f.write("x")
    recorded(at)
    clone.drop_empty("box")
    assert os.listdir(at) == ["notes.md"]
    said = "".join(capfd.readouterr())
    assert "kept" in said and os.path.basename(at) in said


def test_only_a_folder_og_made_there_is_ever_removed(home):
    other = home / "other"
    other.mkdir()
    for x in (str(other), f"{workspaces.empties()}/../../../../other", str(workspaces.empties()), "", 3):
        recorded(x)
        clone.drop_empty("box")
    assert other.is_dir()
    records.remove("box")
    clone.drop_empty("box")   # no record: nothing to do


# ── the clone, its script run for real ──

@pytest.fixture
def local(tmp_path, home, real_git, monkeypatch):
    """`sbx exec <name> <command>` run here; origin is a folder standing in for the server."""
    b = tmp_path / "local-exec"
    b.mkdir()
    (b / "sbx").write_text('#!/bin/sh\n[ "$1" = exec ] && { shift 2; exec "$@"; }\nexit 0\n')
    (b / "sbx").chmod(0o755)
    monkeypatch.setenv("PATH", f"{b}{os.pathsep}{os.environ['PATH']}")
    server = tmp_path / "server"
    server.mkdir()
    git(server, "init", "-q", "-b", "trunk")
    (server / "a.txt").write_text("a\n")
    git(server, "add", "a.txt")
    git(server, "commit", "-q", "-m", "one")
    return server, tmp_path / "in it/My App"


def test_the_repo_is_cloned_at_its_default_branch_with_the_macs_other_remotes(local):
    server, at = local
    s = clone.Source("upstream", str(server), str(at), [("url", "origin", HTTPS), ("pushurl", "origin", "no-push"),
                                                        ("pushurl", "upstream", HTTPS)])
    assert clone.clone("box", s)
    assert (at / "a.txt").read_text() == "a\n" and git(at, "branch", "--show-current") == "trunk"
    assert git(at, "remote").splitlines() == ["origin", "upstream"]
    assert git(at, "remote", "get-url", "upstream") == str(server)
    assert [git(at, "remote", "get-url", "--push", r) for r in ("origin", "upstream")] == ["no-push", HTTPS]


def test_who_commits_is_the_macs_own_for_that_repo(repo):
    d = repo(origin=HTTPS)
    git(d, "config", "user.name", "Mona Lisa")
    git(d, "config", "user.email", "mona@example.com")
    s = clone.source(str(d))
    assert (s.name, s.email) == ("Mona Lisa", "mona@example.com")


def test_commits_inside_are_made_as_the_person_on_the_mac(local, home):
    server, at = local
    assert clone.clone("box", clone.Source("origin", str(server), str(at), [], "Mona Lisa", "mona@example.com"))
    subprocess.run(["git", "-C", str(at), "commit", "-q", "--allow-empty", "-m", "two"], check=True)
    assert git(at, "log", "-1", "--format=%an <%ae>") == "Mona Lisa <mona@example.com>"
    # for the whole sandbox, as sbx does it, so a provision command's own --global still wins
    assert "user." not in (at / ".git/config").read_text() and "[user]" not in (at / ".git/config").read_text()


def test_a_name_the_sandbox_already_has_is_kept(local, home):
    server, at = local
    (home / ".gitconfig").write_text("[user]\n\temail = template@example.com\n")
    assert clone.clone("box", clone.Source("origin", str(server), str(at), [], "Mona Lisa", "mona@example.com"))
    assert [git(at, "config", "--global", k) for k in ("user.name", "user.email")] == ["Mona Lisa", "template@example.com"]


def test_with_no_name_on_the_mac_none_is_set(local, home):
    server, at = local
    assert clone.clone("box", clone.Source("origin", str(server), str(at), []))
    assert not (home / ".gitconfig").exists()


@pytest.mark.parametrize("url", ["git@github.com:octocat/app.git", "ssh://git@github.com/octocat/app.git"])
def test_an_ssh_github_address_is_cloned_over_https(local, monkeypatch, capfd, url):
    _, at = local
    # git told to use no https, so it stops there, and what it says shows which way it went
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "ssh:file")
    monkeypatch.setenv("GIT_SSH_COMMAND", "false")
    assert not clone.clone("box", clone.Source("origin", url, str(at), []))
    assert "transport 'https' not allowed" in "".join(capfd.readouterr())


def test_a_clone_that_fails_says_gits_reason(local, tmp_path, capfd):
    _, at = local
    assert not clone.clone("box", clone.Source("origin", str(tmp_path / "gone"), str(at), []))
    said = "".join(capfd.readouterr())
    assert "couldn't clone" in said and "does not exist" in said


def test_lfs_files_are_left_as_pointers_and_said_as_their_download_may_be_blocked(local, home, capfd):
    server, at = local
    assert clone.clone("box", clone.Source("origin", str(server), f"{at}-plain", []))
    assert "LFS" not in "".join(capfd.readouterr())
    (server / ".gitattributes").write_text("*.bin filter=lfs -text\n")
    (server / "a.bin").write_text("pointer\n")
    git(server, "add", ".")
    git(server, "commit", "-q", "-m", "two")
    # git-lfs as a template sets it up, its download blocked
    (home / ".gitconfig").write_text('[filter "lfs"]\n\trequired = true\n\tsmudge = "test -n \\"$GIT_LFS_SKIP_SMUDGE\\" && cat"\n')
    assert clone.clone("box", clone.Source("origin", str(server), str(at), []))
    assert (at / "a.bin").read_text() == "pointer\n" and "git lfs pull" in "".join(capfd.readouterr())


def test_a_failed_clone_over_ssh_off_github_says_ogs_keys_are_only_for_github(local, monkeypatch, capfd):
    _, at = local
    monkeypatch.setenv("GIT_SSH_COMMAND", "false")
    assert not clone.clone("box", clone.Source("origin", "git@git.example.com:me/app.git", str(at), []))
    assert "og sets ssh up for GitHub only" in "".join(capfd.readouterr())


def test_an_address_is_never_read_as_an_option(local):
    _, at = local
    assert not clone.clone("box", clone.Source("origin", "--upload-pack=touch pwned", str(at), []))


def test_ssh_keys_go_in_before_a_clone_over_ssh_and_only_then(local, monkeypatch):
    from ogun.sandbox import base
    ran = []
    monkeypatch.setattr(base, "ssh_keys", lambda sb: ran.append(sb) or True)
    monkeypatch.setattr(clone.sbx, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, "", ""))
    for url, keys in ((HTTPS, []), ("git@github.com:octocat/app.git", []), ("git@git.example.com:me/app.git", ["box"]),
                      ("ssh://git@git.example.com/me/app", ["box"])):
        ran.clear()
        assert clone.clone("box", clone.Source("origin", url, "/w", [])) and ran == keys, url
