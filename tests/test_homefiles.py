"""homefiles: the `files` folder in og's config folder, copied into a sandbox's home and
never mounted. all/ goes to every sandbox, repos/<owner>/<repo>/ to that repo's, which
wins at the same path. A link out of the folder or a protected key stops the whole copy.
Then og's copy-files.sh, the half that runs inside, run here against a scratch HOME."""

import io
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

from conftest import use_profile
from ogun.core import config, paths, records, settings
from ogun.sandbox import base, create, homefiles, session
from ogun.secrets import sshkeys

SCRIPT = paths.SCRIPTS / "copy-files.sh"


@pytest.fixture
def box(fakes, home, registry, monkeypatch):
    """Sandbox box of acme/cub, reaching no agent, with no key folder and a provision command."""
    monkeypatch.setattr("ogun.secrets.sshkeys.ssh_dir", lambda: home / "ssh")
    monkeypatch.setenv("OG_EXCHANGE", str(home / "exchange"))
    monkeypatch.setenv("OG_PROVISION", "run-me")
    (home / "Projects/acme/cub").mkdir(parents=True)
    fakes.sbx.answer(["exec", "box"], stdout="agent:none\n", has=sshkeys.PROBE)
    return fakes.sbx


@pytest.fixture
def cub(home) -> str:
    return str(home / "Projects/acme/cub")


@pytest.fixture
def put(home):
    """put("all/.npmrc", "text"): a file in the files folder."""
    def write(rel: str, text: str = "x\n", mode: int = 0o644) -> Path:
        f = home / ".config/ogun/files" / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
        f.chmod(mode)
        return f
    return write


def copies(s) -> list[int]:
    return [i for i, c in enumerate(s.calls) if "copy-files.sh" in c]


def sent(s, i: int = -1) -> dict[str, tuple[str, int]]:
    """What a copy carried: each path under the home, its text and its mode."""
    with tarfile.open(fileobj=io.BytesIO(s.stdin[copies(s)[i]].encode())) as t:
        return {m.name: (t.extractfile(m).read().decode(), m.mode) for m in t.getmembers()}


def texts(s) -> dict[str, str]:
    return {k: v[0] for k, v in sent(s).items()}


def said(capfd) -> str:
    return "".join(capfd.readouterr())


# ── what goes where ──

def test_a_file_for_every_sandbox_goes_to_its_path_under_the_home_keeping_its_mode(box, cub, put):
    put("all/.config/tool/config.toml", "a = 1\n", 0o600)
    put("all/bin/hello", "#!/bin/sh\n", 0o755)
    assert homefiles.copy("box", cub)
    assert sent(box) == {".config/tool/config.toml": ("a = 1\n", 0o600), "bin/hello": ("#!/bin/sh\n", 0o755)}


def test_the_repos_own_file_wins_and_the_rest_of_both_go(box, cub, put):
    put("all/.npmrc", "everyone\n")
    put("all/.both", "all\n")
    put("repos/acme/cub/.npmrc", "cub\n")
    put("repos/acme/cub/.only", "cub\n")
    assert homefiles.copy("box", cub)
    assert texts(box) == {".npmrc": "cub\n", ".both": "all\n", ".only": "cub\n"}


@pytest.mark.parametrize("everyone,own", [("all/.tool", "repos/acme/cub/.tool/config"), ("all/.tool/config", "repos/acme/cub/.tool")],
                         ids=["a folder over a file", "a file over a folder"])
def test_the_repos_own_wins_where_one_has_a_folder_and_the_other_a_file(box, cub, put, everyone, own):
    put(everyone, "everyone\n")
    put(own, "cub\n")
    assert homefiles.copy("box", cub)
    assert texts(box) == {own.removeprefix("repos/acme/cub/"): "cub\n"}


def test_another_repos_files_never_go_nor_a_same_named_repos_of_another_owner(box, home, put):
    put("repos/acme/cub/.npmrc", "cub\n")
    put("repos/acme/widgets/.npmrc", "widgets\n")
    for d in ("personal/cub", "acme/acme"):
        (home / "Projects" / d).mkdir(parents=True)
        assert homefiles.copy("box", str(home / "Projects" / d))
        assert sent(box) == {}


def test_a_folder_that_isnt_a_placed_repo_gets_only_everyones(box, home, put):
    put("all/.a")
    put("repos/personal/cub/.b")
    (home / "elsewhere/cub").mkdir(parents=True)
    assert homefiles.copy("box", str(home / "elsewhere/cub"))
    assert set(sent(box)) == {".a"}


def test_with_no_known_workspace_nothing_is_copied_lest_everyones_file_replace_the_repos(box, put, capfd):
    assert homefiles.copy("box", "") and said(capfd) == ""   # no files folder: nothing to say
    put("all/.npmrc", "everyone\n")
    refused(box, "", capfd, "which repo")


def test_a_workspace_that_isnt_a_folder_is_not_known_either(box, home, put, capfd):
    # sbx's list is read at its spaces: a repo in "My Projects" comes back cut short
    put("all/.npmrc", "everyone\n")
    refused(box, str(home / "My"), capfd, "which repo")


def test_a_repo_with_a_space_in_its_path_never_gets_everyones_file_over_its_own(box, home, og, registry, put, monkeypatch):
    from ogun.secrets import github
    monkeypatch.setattr(github, "token_refresh", lambda *a: True)
    monkeypatch.setattr(create, "skills", lambda: True)
    d = home / "My Projects/cub"
    d.mkdir(parents=True)
    registry({"cub": {"owner": "acme", "path": str(d)}})
    put("all/.npmrc", "everyone\n")
    put("repos/acme/cub/.npmrc", "cub\n")
    box.answer(["ls"], stdout=f"SANDBOX  AGENT  STATUS  WORKSPACE\nbox  claude  running  {d}\n")
    monkeypatch.chdir(home)
    og("box", "--sync", "--no-attach")
    assert copies(box) and all(sent(box, i) == {} for i in range(len(copies(box))))


@pytest.mark.parametrize("beside", [True, False], ids=["with a folder at the cut path", "with none"])
def test_a_path_that_may_be_cut_is_refused_and_the_whole_one_gets_its_own_repos_files(box, home, put, cub, beside, capfd):
    d = home / "Projects/acme/cub extra"
    d.mkdir()
    if not beside:
        Path(cub).rmdir()
    put("repos/acme/cub/.npmrc", "cub\n")
    put("repos/acme/cub extra/.npmrc", "extra\n")
    records.create("box", {"version": 1, "sandbox": "box", "workspace": str(d)})
    refused(box, cub, capfd, "which repo")
    assert homefiles.copy("box", str(d)) and texts(box) == {".npmrc": "extra\n"}


def test_with_no_record_a_workspace_that_may_be_cut_at_a_space_is_refused(box, home, put, cub, capfd):
    put("repos/acme/cub/.npmrc", "cub\n")
    (home / "Projects/acme/cub extra").mkdir()
    refused(box, cub, capfd, "which repo")
    records.create("box", {"version": 1, "sandbox": "box", "workspace": cub})
    assert homefiles.copy("box", cub) and texts(box) == {".npmrc": "cub\n"}


def test_a_file_beside_the_repo_leaves_its_path_clear(box, put, cub):
    put("repos/acme/cub/.npmrc", "cub\n")
    Path(f"{cub} notes.txt").write_text("x\n")
    assert homefiles.copy("box", cub) and texts(box) == {".npmrc": "cub\n"}


def test_a_files_folder_thats_a_link_to_nothing_stops_the_copy(box, home, cub, capfd):
    f = home / ".config/ogun/files"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.symlink_to(home / "moved-away")
    refused(box, cub, capfd, "files is a link to nothing")


def test_an_attach_stops_at_a_protected_key_og_cant_identify(box, home, cub, put, monkeypatch):
    put("all/.npmrc")
    (home / "mine").write_text("not a key\n")
    monkeypatch.setenv("OG_PROTECTED_KEYS", str(home / "mine"))
    with pytest.raises(settings.Unreadable, match="mine"):
        session.upkeep("box", cub, cub, existed=True)
    assert not copies(box)


def test_a_repo_the_registry_places_by_path_gets_its_owners_folder(box, home, registry, put):
    (home / "elsewhere/cub").mkdir(parents=True)
    registry({"cub": {"owner": "acme", "path": "~/elsewhere/cub"}})
    put("repos/acme/cub/.b")
    assert homefiles.copy("box", str(home / "elsewhere/cub"))
    assert set(sent(box)) == {".b"}


def test_files_put_where_og_doesnt_look_are_said_once(box, cub, put, capfd):
    put(".npmrc")
    put("repos/cub/.npmrc")
    put("all/.DS_Store")
    put(".DS_Store")
    assert homefiles.copy("box", cub) and homefiles.copy("box", cub)
    assert sent(box) == {}
    out = said(capfd)
    assert out.count("files/.npmrc isn't copied") == 1 and out.count("files/repos/cub isn't copied") == 1
    assert "files/repos/acme/cub" in out and "DS_Store" not in out


# ── links and keys: nothing copied ──

def refused(box, cub, capfd, name: str) -> str:
    """The copy refused naming the file, and nothing sent."""
    assert homefiles.copy("box", cub) is False
    assert all(sent(box, i) == {} for i in range(len(copies(box))))
    out = said(capfd)
    assert name in out and "nothing was copied" in out
    return out


@pytest.mark.parametrize("target", ["file", "folder", "the repo's folder"])
def test_a_link_out_of_the_folder_stops_the_copy(box, cub, home, put, capfd, target):
    put("all/.fine")
    (home / "outside/cub").mkdir(parents=True)
    (home / "outside/secret").write_text("s\n")
    files = home / ".config/ogun/files"
    if target == "the repo's folder":
        (files / "repos").mkdir()
        (files / "repos/acme").symlink_to(home / "outside")
        refused(box, cub, capfd, "files/repos/acme/cub")
        return
    (files / "all/.leak").symlink_to(home / "outside" / ("secret" if target == "file" else ""))
    refused(box, cub, capfd, "files/all/.leak")


@pytest.mark.parametrize("at", ["repos", "repos/acme", "repos/acme/cub"])
@pytest.mark.parametrize("what", ["a link to nothing", "a file"])
def test_a_repos_folder_og_cant_reach_stops_the_copy_never_taken_for_absent(box, cub, home, put, capfd, at, what):
    put("all/.npmrc", "everyone\n")
    f = home / ".config/ogun/files" / at
    f.parent.mkdir(parents=True, exist_ok=True)
    if what == "a file":
        f.write_text("x\n")
    else:
        f.symlink_to("gone")
    refused(box, cub, capfd, f"files/{at} is")


def test_a_repos_folder_og_may_not_look_in_stops_the_copy(box, cub, home, put, capfd):
    put("all/.npmrc", "everyone\n")
    put("repos/acme/cub/.npmrc", "cub\n")
    shut = home / ".config/ogun/files/repos"
    shut.chmod(0)
    try:
        refused(box, cub, capfd, "files/repos")
    finally:
        shut.chmod(0o755)


def test_a_link_to_a_folder_beside_it_whose_name_starts_the_same_is_outside(box, cub, home, put, capfd):
    put("all/.fine")
    (home / ".config/ogun/files-old").mkdir()
    (home / ".config/ogun/files-old/x").write_text("x\n")
    (home / ".config/ogun/files/all/.leak").symlink_to("../../files-old/x")
    refused(box, cub, capfd, "files/all/.leak")


@pytest.mark.parametrize("swapped", ["all/nested", "all"])
def test_a_folder_swapped_for_a_link_after_its_check_is_never_read_through(box, cub, home, put, capfd, monkeypatch, swapped):
    put("all/nested/config", "mine\n")
    outside = home / "outside"
    (outside / "nested").mkdir(parents=True)
    for f in (outside / "config", outside / "nested/config"):
        f.write_text("the Mac's\n")
    folder, read = home / ".config/ogun/files" / swapped, homefiles._read

    def swap_then_read(*args):
        folder.rename(home / "moved")
        folder.symlink_to(outside)
        return read(*args)

    monkeypatch.setattr(homefiles, "_read", swap_then_read)
    refused(box, cub, capfd, "files/all/nested/config")


def test_a_link_inside_the_folder_is_copied_as_what_it_points_to(box, cub, home, put):
    put("all/.real", "text\n")
    (home / ".config/ogun/files/all/.link").symlink_to(".real")
    assert homefiles.copy("box", cub)
    assert texts(box) == {".real": "text\n", ".link": "text\n"}


def test_the_files_folder_may_itself_be_a_link(box, cub, home):
    (home / "dotfiles/og-files/all").mkdir(parents=True)
    (home / "dotfiles/og-files/all/.a").write_text("a\n")
    (home / ".config/ogun/files").symlink_to(home / "dotfiles/og-files")
    assert homefiles.copy("box", cub)
    assert texts(box) == {".a": "a\n"}


@pytest.mark.parametrize("target", ["nothing", "."], ids=["to nothing", "to a folder that holds it"])
def test_a_link_that_cant_be_copied_stops_it(box, cub, home, put, capfd, target):
    put("all/.fine")
    (home / ".config/ogun/files/all/.odd").symlink_to(target)
    refused(box, cub, capfd, "files/all/.odd")


def test_something_that_isnt_a_file_stops_it_never_waits_on_it(box, cub, home, put, capfd):
    put("all/.fine")
    os.mkfifo(home / ".config/ogun/files/all/.pipe")
    refused(box, cub, capfd, "files/all/.pipe")


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads everything")
def test_a_file_og_cant_read_stops_it(box, cub, put, capfd):
    put("all/.fine")
    put("all/.shut", mode=0)
    refused(box, cub, capfd, "files/all/.shut")


def keygen(f: Path) -> None:
    f.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(f)], check=True)


@pytest.mark.parametrize("half", ["", ".pub"], ids=["private", "public"])
def test_a_protected_key_stops_the_copy_whatever_its_called(box, cub, home, put, capfd, monkeypatch, half):
    keygen(home / "ssh/signer")
    monkeypatch.setenv("OG_PROTECTED_KEYS", str(home / "ssh/signer"))
    put("all/.fine")
    shutil.copy(f"{home}/ssh/signer{half}", put("repos/acme/cub/.notes"))
    assert "protected_keys" in refused(box, cub, capfd, "files/repos/acme/cub/.notes")


def test_a_key_git_trusts_is_protected_with_nothing_set_another_key_goes(box, cub, home, put, capfd):
    keygen(home / "ssh/signer")
    keygen(home / "ssh/other")
    pub = (home / "ssh/signer.pub").read_text()
    (home / "ssh/allowed_signers").write_text(f"me@example.com {pub}")
    shutil.copy(home / "ssh/other", put("all/.key"))
    assert homefiles.copy("box", cub) and set(sent(box)) == {".key"}
    box._calls.unlink()
    shutil.copy(home / "ssh/signer", put("all/.key"))
    refused(box, cub, capfd, "files/all/.key")


def test_each_file_is_checked_apart_from_one_whose_path_differs_only_in_case(box, cub, home, put, capfd, monkeypatch):
    # a Mac's disk takes .Notes and .notes for one file; a check that laid them out together
    # would read one in the other's place
    keygen(home / "ssh/signer")
    monkeypatch.setenv("OG_PROTECTED_KEYS", str(home / "ssh/signer"))
    shutil.copy(home / "ssh/signer", put("all/.Notes"))
    put("repos/acme/cub/.notes", "harmless\n")
    put("repos/acme/cub/.Tool")
    put("all/.tool/config")
    seen, barred = [], sshkeys.barred

    def look(f, kept):
        seen.append(os.path.dirname(f))
        return barred(f, kept)

    monkeypatch.setattr(sshkeys, "barred", look)
    refused(box, cub, capfd, "files/all/.Notes")
    (home / ".config/ogun/files/all/.Notes").unlink()
    seen.clear()
    assert homefiles.copy("box", cub)
    assert len(seen) == 3 and len(set(seen)) == 3


def locked_pem(f: Path) -> None:
    f.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ssh-keygen", "-q", "-t", "rsa", "-b", "2048", "-m", "PEM", "-N", "a passphrase", "-f", str(f)], check=True)


def test_a_locked_key_ssh_keygen_cant_name_stops_it_until_its_pub_is_beside_it(box, cub, home, put, capfd):
    keygen(home / "ssh/signer")
    (home / "ssh/allowed_signers").write_text(f"me@example.com {(home / 'ssh/signer.pub').read_text()}")
    locked_pem(home / "ssh/locked")
    shutil.copy(home / "ssh/locked", put("all/.key"))
    assert ".pub" in refused(box, cub, capfd, "files/all/.key")
    shutil.copy(home / "ssh/locked.pub", put("all/.key.pub"))
    assert homefiles.copy("box", cub) and set(sent(box)) == {".key", ".key.pub"}


def test_a_protected_key_og_may_not_look_for_stops_it(box, cub, home, put, monkeypatch):
    put("all/.fine")
    shut = home / "shut"
    shut.mkdir(mode=0)
    monkeypatch.setenv("OG_PROTECTED_KEYS", str(shut / "mine"))
    try:
        with pytest.raises(settings.Unreadable, match="mine"):
            homefiles.copy("box", cub)
    finally:
        shut.chmod(0o755)
    assert not copies(box)


def test_what_openappa_keeps_in_the_home_stays_out_said_once(box, cub, put, capfd):
    # og's rules are in its policy, and its hooks are put back from a file of its own
    for f in (".config/appa/appa.toml", ".local/share/appa/ogun-hooks.json", ".config/ogun/appa"):
        put(f"all/{f}")
    put("repos/acme/cub/.config/appa/more.toml")
    for f in (".config/ogun/appa-statusline", ".config/appalling", ".claude/settings.json"):
        put(f"all/{f}")
    assert homefiles.copy("box", cub) and homefiles.copy("box", cub)
    assert set(sent(box)) == {".config/ogun/appa-statusline", ".config/appalling", ".claude/settings.json"}
    out = said(capfd)
    assert out.count("files/all/.config/appa/appa.toml isn't copied") == 1 and "OpenAPPA" in out


@pytest.mark.parametrize("at", [".config/appa", ".local/share/appa"])
def test_nor_a_file_where_openappa_has_a_folder(box, cub, put, at):
    put(f"all/{at}")
    assert homefiles.copy("box", cub) and sent(box) == {}


@pytest.mark.parametrize("rel", [".local/bin/clappa", ".config/sbx/og-profile", ".config/sbx/exchange-shared-root"])
def test_nor_a_file_og_runs_or_writes_there_itself(box, cub, put, capfd, rel):
    put(f"all/{rel}")
    put("all/.local/bin/mine")
    assert homefiles.copy("box", cub) and set(sent(box)) == {".local/bin/mine"}
    assert f"files/all/{rel} isn't copied" in said(capfd)


def test_without_ssh_keygen_nothing_is_copied_past_a_protected_key(box, cub, home, put, capfd, monkeypatch):
    keygen(home / "ssh/signer")
    monkeypatch.setenv("OG_PROTECTED_KEYS", str(home / "ssh/signer"))
    put("all/.fine")
    monkeypatch.setattr("ogun.sandbox.homefiles.shutil.which", lambda _: None)
    refused(box, cub, capfd, "ssh-keygen")


# ── no folder; the profile's name ──

def test_with_no_files_folder_nothing_is_copied_or_said(box, cub, capfd):
    assert homefiles.copy("box", cub, say=True)
    assert sent(box) == {} and said(capfd) == ""


def test_the_profile_name_goes_in_with_or_without_files_and_empty_for_none(box, cub, home):
    assert homefiles.copy("box", cub)
    assert box.calls[-1][-1] == ""
    use_profile(home, "work")
    assert homefiles.copy("box", cub)
    assert box.calls[-1][-1] == "work"


def test_the_profile_goes_in_even_when_the_files_are_refused(box, cub, home, put):
    use_profile(home, "work")
    put("all/.fine")
    (home / ".config/ogun/files/all/.odd").symlink_to("/etc/hosts")
    assert homefiles.copy("box", cub) is False
    assert box.calls[-1][-1] == "work" and sent(box) == {}


# ── when: create, attach and --sync, before the provision command ──

def order(s) -> list[str]:
    return ["copy" if "copy-files.sh" in c else "provision" for c in s.calls if "copy-files.sh" in c or c[-1] == "run-me"]


def test_setup_copies_before_the_provision_command_runs(box, cub, put, capfd):
    put("repos/acme/cub/.npmrc", "cub\n")
    assert base.setup("box", cub)
    assert order(box) == ["copy", "provision"] and texts(box) == {".npmrc": "cub\n"}
    assert "1 file" in said(capfd)


def test_every_attach_copies_before_the_provision_command_runs(box, cub, put):
    put("repos/acme/cub/.npmrc", "cub\n")
    session.upkeep("box", cub, cub, existed=True)
    assert order(box) == ["copy", "provision"] and texts(box) == {".npmrc": "cub\n"}


def test_an_attach_that_copies_files_sets_ssh_up_again_after_them(box, cub, home, put):
    # the ssh setup adds signing to ~/.config/git/config, which a copied one replaces
    keygen(home / "ssh/sandbox/deploy")
    session.upkeep("box", cub, cub, existed=True)
    assert not any("sandbox-ssh.sh" in c for c in box.calls)   # no files folder: as it was
    put("all/.config/git/config", "[user]\n")
    session.upkeep("box", cub, cub, existed=True)
    ssh = [i for i, c in enumerate(box.calls) if "sandbox-ssh.sh" in c]
    assert len(ssh) == 1 and ssh[0] > max(i for i, c in enumerate(box.calls) if c[-1] == "run-me") > copies(box)[-1]


@pytest.mark.parametrize("rel,again", [("all/.npmrc", False), ("repos/acme/widgets/.ssh/known_hosts", False),
                                       ("all/.ssh/known_hosts", True), ("repos/acme/cub/.config/git/config", True)])
def test_an_attach_sets_ssh_up_again_only_when_a_copied_file_is_one_it_writes(box, cub, home, put, rel, again):
    # it takes the keys away and puts them back, which another session there may be using
    keygen(home / "ssh/sandbox/deploy")
    put(rel)
    session.upkeep("box", cub, cub, existed=True)
    assert any("sandbox-ssh.sh" in c for c in box.calls) is again


def test_an_ssh_config_stays_out_when_og_writes_its_own_said_once(box, cub, home, put, capfd):
    put("all/.ssh/config", "Host x\n")
    assert homefiles.copy("box", cub) and set(sent(box)) == {".ssh/config"}
    keygen(home / "ssh/sandbox/signing")   # signs only: og writes no config for it
    assert homefiles.copy("box", cub) and set(sent(box)) == {".ssh/config"} and said(capfd) == ""
    keygen(home / "ssh/sandbox/deploy")
    assert homefiles.copy("box", cub) and homefiles.copy("box", cub)
    assert sent(box) == {} and said(capfd).count("files/all/.ssh/config isn't copied") == 1


def test_an_ssh_config_left_out_sets_nothing_up_again(box, cub, home, put):
    put("all/.ssh/config", "Host x\n")
    keygen(home / "ssh/sandbox/deploy")
    session.upkeep("box", cub, cub, existed=True)
    assert sent(box) == {} and not any("sandbox-ssh.sh" in c for c in box.calls)


@pytest.mark.parametrize("mounted", [True, False])
def test_an_ssh_config_goes_to_a_sandbox_made_without_the_keys_folder(box, cub, home, put, mounted):
    # og can't write one there: the keys folder isn't mounted in it
    put("all/.ssh/config", "Host x\n")
    keygen(home / "ssh/sandbox/deploy")
    folder = [{"path": str(home / "ssh/sandbox"), "read_only": True}] if mounted else []
    records.create("box", {"version": 1, "sandbox": "box", "mounts": [{"path": "/x", "read_only": True}, *folder]})
    assert homefiles.copy("box", cub)
    assert set(sent(box)) == (set() if mounted else {".ssh/config"})


def test_a_refused_copy_stops_setup_and_only_warns_on_an_attach(box, cub, home, put, capfd):
    put("all/.fine")
    (home / ".config/ogun/files/all/.leak").symlink_to("/etc/hosts")
    assert base.setup("box", cub) is False
    assert order(box) == ["copy"]
    session.upkeep("box", cub, cub, existed=True)
    assert order(box) == ["copy", "copy", "provision"]
    assert said(capfd).count("files/all/.leak") == 2


def test_a_copy_that_fails_inside_says_why_and_stops_setup(box, cub, put, capfd):
    put("all/.fine")
    box.answer(["exec", "-i", "box"], stderr="tar: .fine: Cannot open: Is a directory\n", code=2, has="copy-files.sh")
    assert base.setup("box", cub) is False
    out = said(capfd)
    assert "Is a directory" in out and "og box --sync" in out and order(box) == ["copy"]


def test_a_create_refuses_before_anything_is_made(recipes, stub, put, capfd):
    s = stub("ogun-home")
    put("all/.fine")
    (recipes / ".config/ogun/files/all/.leak").symlink_to("/etc/hosts")
    d = recipes / "Projects/personal/plain"
    assert not create.create("plain", "personal", str(d))
    out = said(capfd)
    assert "files/all/.leak" in out and "nothing was made" in out
    assert not any(c[:2] == ["env", "create"] for c in s.calls) and not (d / ".sbxenv.yaml").exists()


def test_a_create_copies_the_repos_files(recipes, stub, put):
    s = stub("ogun-home")
    put("repos/personal/plain/.npmrc", "plain\n")
    create.create("plain", "personal", str(recipes / "Projects/personal/plain"))
    assert texts(s) == {".npmrc": "plain\n"}


def test_sync_copies_the_files_of_the_sandboxs_own_repo(box, cub, home, og, put, monkeypatch):
    from ogun.secrets import github
    monkeypatch.setattr(github, "token_refresh", lambda *a: True)
    monkeypatch.setattr(create, "skills", lambda: True)
    put("repos/acme/cub/.npmrc", "cub\n")
    box.answer(["ls"], stdout=f"SANDBOX  AGENT  STATUS  WORKSPACE\nbox  claude  running  {cub}\n")
    monkeypatch.chdir(home)
    og("box", "--sync", "--no-attach")
    assert order(box) == ["copy", "provision"] and texts(box) == {".npmrc": "cub\n"}


def test_files_is_one_of_the_config_folders_names():
    assert "files" in config.NAMED


# ── inside: og's copy-files.sh ──

class Inside:
    def __init__(self, home: Path):
        self.home = home
        home.mkdir()

    def run(self, files: dict[str, tuple[str, int]], profile: str = "") -> subprocess.CompletedProcess:
        archive = homefiles.archive({k: homefiles.File(v.encode(), m) for k, (v, m) in files.items()})
        return subprocess.run(["bash", "-c", SCRIPT.read_text(), SCRIPT.name, profile], input=archive, capture_output=True,
                              env={"HOME": str(self.home), "PATH": os.environ["PATH"]}, check=False)


@pytest.fixture
def inside(tmp_path):
    return Inside(tmp_path / "sandbox-home")


def test_inside_files_land_with_their_modes_over_what_was_there(inside):
    (inside.home / ".npmrc").write_text("old, and longer\n")
    p = inside.run({".npmrc": ("new\n", 0o600), "a b/deep/é.txt": ("t\n", 0o644), "bin/x": ("#!/bin/sh\n", 0o755)})
    assert p.returncode == 0, p.stderr
    assert (inside.home / ".npmrc").read_text() == "new\n" and (inside.home / ".npmrc").stat().st_mode & 0o777 == 0o600
    assert (inside.home / "a b/deep/é.txt").read_text() == "t\n" and os.access(inside.home / "bin/x", os.X_OK)


def test_inside_a_files_mode_is_kept_whole_whatever_the_umask(inside):
    was = os.umask(0o077)
    try:
        assert inside.run({".shared": ("x\n", 0o664)}).returncode == 0
    finally:
        os.umask(was)
    assert (inside.home / ".shared").stat().st_mode & 0o777 == 0o664


def test_inside_a_link_at_the_path_is_replaced_never_written_through(inside, tmp_path):
    (tmp_path / "mounted").write_text("the Mac's\n")
    (inside.home / ".npmrc").symlink_to(tmp_path / "mounted")
    assert inside.run({".npmrc": ("mine\n", 0o644)}).returncode == 0
    assert (tmp_path / "mounted").read_text() == "the Mac's\n" and (inside.home / ".npmrc").read_text() == "mine\n"


@pytest.mark.skipif(sys.platform != "linux", reason="a sandbox has GNU tar; the Mac's replaces a linked folder")
@pytest.mark.parametrize("to", ["relative", "a full path", "out of the home"])
def test_inside_a_folder_reached_through_a_link_stays_one(inside, tmp_path, to):
    real = (tmp_path if to == "out of the home" else inside.home) / "real"
    real.mkdir()
    (inside.home / ".tool").symlink_to("real" if to == "relative" else real)
    p = inside.run({".tool/c": ("c\n", 0o644)})
    assert p.returncode == 0, p.stderr
    assert (inside.home / ".tool").is_symlink() and (real / "c").read_text() == "c\n"


def test_inside_a_file_that_cant_land_fails(inside):
    (inside.home / ".npmrc/held").mkdir(parents=True)
    assert inside.run({".npmrc": ("x\n", 0o644)}).returncode != 0


@pytest.mark.parametrize("was,now", [(".tool", ".tool/config"), (".tool/config", ".tool")], ids=["a file, now a folder", "a folder, now a file"])
def test_inside_a_path_that_changed_between_a_file_and_a_folder_fails_saying_to_remove_it(inside, was, now):
    assert inside.run({was: ("old\n", 0o644)}).returncode == 0
    p = inside.run({now: ("new\n", 0o644)})
    assert p.returncode != 0 and b".tool" in p.stderr and b"remove it in the sandbox" in p.stderr
    assert (inside.home / was).read_text() == "old\n"


@pytest.mark.parametrize("profile", ["work", ""])
def test_inside_a_link_at_the_profiles_place_is_replaced_never_written_through(inside, tmp_path, profile):
    f = inside.home / ".config/sbx/og-profile"
    f.parent.mkdir(parents=True)
    (tmp_path / "theirs").write_text("theirs\n")
    f.symlink_to(tmp_path / "theirs")
    assert inside.run({}, profile).returncode == 0
    assert (tmp_path / "theirs").read_text() == "theirs\n" and not f.is_symlink() and f.exists() is bool(profile)


def test_inside_the_profile_is_written_and_goes_when_there_is_none(inside):
    f = inside.home / ".config/sbx/og-profile"
    assert inside.run({}, "work").returncode == 0 and f.read_text() == "work\n"
    assert inside.run({}, "").returncode == 0 and not f.exists()
