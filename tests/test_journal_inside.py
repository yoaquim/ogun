"""journal: the command og puts in a sandbox (sandbox-scripts/journal.sh), run here as its
agent runs it: an entry added and read back, the switch obeyed each time, the sizes it
refuses, and the one reminder its hook gives in a long session. Then how og installs it."""

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from ogun.core import paths, settings
from ogun.exchange import journals
from ogun.sandbox import base, create, envfile, guide, session
from ogun.secrets import sshkeys

SCRIPT, INSTALL = paths.SCRIPTS / "journal.sh", paths.SCRIPTS / "journal-install.sh"
pytestmark = pytest.mark.skipif(not shutil.which("jq"), reason="jq isn't installed (brew install jq)")


class Inside:
    """A sandbox named cub, as the journal command sees one: its home, the exchange where
    og recorded it, and its own journal folder."""

    def __init__(self, tmp):
        self.home, self.ex, self.cwd = tmp / "box-home", tmp / "ex", tmp / "shop"
        self.cwd.mkdir()
        (self.ex / "shared").mkdir(parents=True)
        self.dir = self.ex / "journals/cub"
        self.dir.mkdir(parents=True)
        self.file = self.dir / journals.FILE
        (self.home / ".config/sbx").mkdir(parents=True)
        (self.home / ".config/sbx/exchange-shared-root").write_text(f"{self.ex}/shared\n")
        (self.home / ".local/share/ogun").mkdir(parents=True)
        (self.home / ".local/share/ogun/journal.md").write_text("You have a journal.\n")
        self.turn(True)

    def turn(self, want):
        f = self.ex / "shared" / journals.SWITCH
        f.write_text("on\n") if want else f.unlink(missing_ok=True)

    def run(self, *args, text="", session="s-1"):
        env = {"PATH": os.environ["PATH"], "HOME": str(self.home), "SANDBOX_NAME": "cub", "CLAUDE_CODE_SESSION_ID": session}
        return subprocess.run(["bash", str(SCRIPT), *args], input=text, capture_output=True, text=True, env=env, cwd=self.cwd)

    def tool(self, session="s-1", **more):
        """One tool call in the session, as the hook hears of it: what it says to the agent."""
        p = self.run("remind", text=json.dumps({"session_id": session, "hook_event_name": "PostToolUse", **more}))
        assert p.returncode == 0 and p.stderr == ""
        return json.loads(p.stdout)["hookSpecificOutput"]["additionalContext"] if p.stdout else ""

    def hours_pass(self, hours, session="s-1"):
        f = self.home / ".local/state/ogun/journal" / session
        f.write_text(f"{int(time.time() - hours * 3600)}\n")

    def entries(self):
        return [json.loads(x) for x in self.file.read_text().splitlines()] if self.file.exists() else []


@pytest.fixture
def cub(tmp_path):
    return Inside(tmp_path)


# ── writing and reading ──

def test_text_piped_in_becomes_an_entry_og_can_read(cub, monkeypatch):
    assert cub.run(text='It\'s "fine".\n\nTwo lines, ünïcode.\n').returncode == 0
    monkeypatch.setenv("OG_EXCHANGE", str(cub.ex))
    got = journals.read("cub")
    assert got.problem == "" and len(got.entries) == 1
    e = got.entries[0]
    assert e["text"] == 'It\'s "fine".\n\nTwo lines, ünïcode.' and e["session"] == "s-1" and e["sandbox"] == "cub"
    assert abs(journals.epoch(e["t"]) - time.time()) < 60


@pytest.mark.parametrize(("url", "repo"), [("https://user:secret@github.com/acme/shop.git", "acme/shop"),
                                           ("git@github.com:acme/shop.git", "acme/shop"), ("", "shop"),
                                           ("https://user:secret@git.example/till.git", "till"),
                                           ("https://secret@git.example:8443/till.git/", "till"),
                                           ("https://user:sec/ret@git.example/till.git", "till"),
                                           ("https://git.example/group/acme/till.git", "acme/till"),
                                           ("git@git.example:/till.git", "till"), ("/srv/git/till.git", "git/till"),
                                           ("https://git.example/acme/till.git?token=sec/ret", "acme/till"),
                                           ("https://git.example/acme/till.git/#secret", "acme/till"),
                                           # where the login ends can't be told, so it's the folder's name
                                           ("https://git.example/acme/till.git?token=sec@ret", "shop"),
                                           ("https://user:sec#ret@git.example/acme/till.git", "shop")])
def test_an_entry_names_its_repo_never_a_secret_in_its_url(cub, url, repo):
    subprocess.run(["git", "init", "-q", str(cub.cwd)], check=True)
    if url:
        subprocess.run(["git", "-C", str(cub.cwd), "remote", "add", "origin", url], check=True)
    cub.run(text="x")
    assert cub.entries()[0]["repo"] == repo


def test_run_alone_it_shows_the_invitation_and_how_to_use_it(cub):
    p = cub.run()
    assert p.returncode == 0 and "You have a journal." in p.stdout and "journal read" in p.stdout
    assert cub.entries() == []


def test_read_shows_this_sandboxs_own_entries_newest_last(cub):
    for t in ("one", "two", "three"):
        cub.run(text=t)
    out = cub.run("read", "2").stdout
    assert "one" not in out and out.index("two") < out.index("three")


@pytest.mark.parametrize("arg", ["write", "today was fine"])
def test_an_unknown_word_is_refused_and_says_nothing_was_written(cub, arg):
    p = cub.run(arg, text="hello")
    assert p.returncode == 1 and arg in p.stderr and "nothing was written" in p.stderr and p.stdout == ""
    assert cub.entries() == []


@pytest.mark.parametrize("arg", ["help", "-h", "--help"])
def test_help_is_the_invitation(cub, arg):
    p = cub.run(arg)
    assert p.returncode == 0 and "You have a journal." in p.stdout


def test_an_entry_after_a_write_cut_short_is_kept(cub, monkeypatch):
    cub.run(text="one")
    with cub.file.open("a") as f:
        f.write('{"t":"2026-12-01T10:00')
    assert cub.run(text="two").returncode == 0 and cub.run(text="three").returncode == 0
    monkeypatch.setenv("OG_EXCHANGE", str(cub.ex))
    got = journals.read("cub")
    assert [e["text"] for e in got.entries] == ["one", "two", "three"] and "1 line that" in got.problem
    assert "\n\n" not in cub.file.read_text()


def test_an_entry_over_its_cap_is_refused_whole(cub):
    p = cub.run(text="y" * (journals.ENTRY_MAX + 1))
    assert p.returncode == 1 and "too long" in p.stderr and cub.entries() == []
    assert cub.run(text="y" * journals.ENTRY_MAX).returncode == 0


def test_a_full_journal_takes_no_more(cub):
    cub.file.write_text("x" * (journals.JOURNAL_MAX - 10) + "\n")
    p = cub.run(text="one more")
    assert p.returncode == 1 and "full" in p.stderr and cub.file.stat().st_size < journals.JOURNAL_MAX


def test_many_at_once_each_land_whole(cub):
    env = {"PATH": os.environ["PATH"], "HOME": str(cub.home), "SANDBOX_NAME": "cub"}
    ps = [subprocess.Popen(["bash", str(SCRIPT)], stdin=subprocess.PIPE, env=env, cwd=cub.cwd) for _ in range(8)]
    for i, p in enumerate(ps):
        p.communicate((str(i) * 9000).encode())
    assert sorted(e["text"][0] for e in cub.entries()) == list("01234567")


# ── the switch, checked every time ──

def test_off_it_says_so_and_writes_nothing_and_on_again_it_writes(cub):
    cub.turn(False)
    p = cub.run(text="x")
    assert p.returncode == 1 and "off" in p.stderr and cub.entries() == []
    cub.turn(True)
    assert cub.run(text="x").returncode == 0 and len(cub.entries()) == 1


def test_a_sandbox_made_without_a_journal_folder_says_so(cub):
    cub.dir.rmdir()
    p = cub.run(text="x")
    assert p.returncode == 1 and "no journal" in p.stderr


# ── the reminder ──

def test_a_long_session_with_no_entry_gets_one_reminder_never_a_second(cub):
    assert cub.tool() == ""
    cub.hours_pass(1.9)
    assert cub.tool() == ""
    cub.hours_pass(2.1)
    said = cub.tool()
    assert "journal" in said and "ignore" in said and "\n" not in said
    cub.hours_pass(9)
    assert cub.tool() == ""


def test_a_session_with_an_entry_gets_none_and_anothers_entry_doesnt_count(cub):
    cub.tool()
    cub.tool("s-2")
    cub.run(text="mine")
    for s in ("s-1", "s-2"):
        cub.hours_pass(3, s)
    assert cub.tool() == "" and cub.tool("s-2") != ""


def test_off_it_stays_quiet_and_the_reminder_isnt_spent(cub):
    cub.tool()
    cub.hours_pass(3)
    cub.turn(False)
    assert cub.tool() == ""
    cub.turn(True)
    assert cub.tool() != ""


def test_a_subagents_tool_call_doesnt_spend_it(cub):
    cub.tool()
    cub.hours_pass(3)
    assert cub.tool(agent_id="a1") == "" and cub.tool() != ""


@pytest.mark.parametrize("heard", ["", "not json", "{}", '{"session_id":"../../x"}'])
def test_whatever_it_hears_it_never_fails_or_speaks(cub, heard):
    p = cub.run("remind", text=heard)
    assert (p.returncode, p.stdout, p.stderr) == (0, "", "")


# ── installing it ──

def install(cub, tmp_path, text="Hello."):
    return subprocess.run(["bash", str(INSTALL), text, str(tmp_path / "etc")], input=SCRIPT.read_text(), capture_output=True,
                          text=True, env={"PATH": os.environ["PATH"], "HOME": str(cub.home)})


def test_the_installer_puts_the_command_its_invitation_and_the_hook_in_place(cub, tmp_path):
    (tmp_path / "etc").mkdir()
    for text in ("old", "Hello."):
        p = install(cub, tmp_path, text)
        assert p.returncode == 0, p.stderr
    exe = cub.home / ".local/bin/journal"
    assert exe.read_text() == SCRIPT.read_text() and os.access(exe, os.X_OK)
    assert (cub.home / ".local/share/ogun/journal.md").read_text() == "Hello.\n"
    hooks = json.loads((tmp_path / "etc/managed-settings.d/og-journal.json").read_text())["hooks"]
    assert list(hooks) == ["PostToolUse"]
    assert hooks["PostToolUse"][0]["hooks"][0]["command"] == '"$HOME/.local/bin/journal" remind'


def test_the_installer_never_writes_through_a_link(cub, tmp_path):
    (tmp_path / "theirs").mkdir()
    (tmp_path / "etc").symlink_to(tmp_path / "theirs")
    p = install(cub, tmp_path)
    assert p.returncode != 0 and "is a link" in p.stderr and list((tmp_path / "theirs").iterdir()) == []


@pytest.fixture
def box(fakes, home, monkeypatch):
    monkeypatch.setattr("ogun.secrets.sshkeys.ssh_dir", lambda: home / "ssh")
    monkeypatch.setenv("OG_EXCHANGE", str(home / "exchange"))
    fakes.sbx.answer(["exec", "box"], stdout="agent:none\n", has=sshkeys.PROBE)
    d = home / ".local/state/ogun/sandboxes"
    d.mkdir(parents=True)
    (d / "box.json").write_text(json.dumps({"mounts": [{"path": str(home / "exchange/journals/box"), "read_only": False}]}))
    return fakes.sbx


def sent(s) -> list[tuple[str, str]]:
    return [(c[-1], s.stdin[i]) for i, c in enumerate(s.calls) if "journal-install.sh" in c]


def test_setup_and_every_attach_install_it_whether_journals_are_on_or_off(box):
    assert base.setup("box")
    journals.turn(True)
    session.upkeep("box", "", "", existed=True)
    assert sent(box) == [(journals.INVITATION, SCRIPT.read_text())] * 2


def test_a_sandbox_made_too_early_gets_none_of_it(box, home):
    (home / ".local/state/ogun/sandboxes/box.json").write_text('{"mounts": []}')
    journals.turn(True)
    session.upkeep("box", "", "", existed=True)
    assert sent(box) == [] and "`journal`" not in guide.text("box")


def test_a_file_in_the_config_folder_replaces_the_invitation(box, home):
    (home / ".config/ogun/journal.md").write_text("Write if you like.\n")
    session.upkeep("box", "", "", existed=True)
    assert sent(box)[0][0] == "Write if you like."


def test_a_create_refuses_an_unreadable_invitation_before_anything_is_made(stub, recipes):
    s = stub()
    (recipes / ".config/ogun/journal.md").write_bytes(b"\xff\xfe")
    with pytest.raises(settings.Unreadable, match=r"journal\.md"):
        create.create("box", "personal", str(recipes / "Projects/personal/plain"))
    assert not [c for c in s.calls if c[:2] == ["env", "create"]]
    assert not (recipes / "exchange/boxes/box").exists()


def test_an_install_that_fails_warns_and_the_rest_goes_on(box, capfd):
    box.answer(["exec", "-i", "box"], code=1, has="journal-install.sh")
    assert base.setup("box")
    assert "couldn't put the journal command in box" in "".join(capfd.readouterr())


def test_the_guide_mentions_it_in_a_line_only_while_journals_are_on(box):
    off = guide.text("box")
    journals.turn(True)
    on = guide.text("box")
    assert "`journal`" in on and "`journal`" not in off
    assert len(on.split()) - len(off.split()) <= 20
    journals.turn(False)
    assert guide.text("box") == off


def test_a_new_sandbox_mounts_its_own_journal_folder_writable_and_no_others(home, monkeypatch):
    monkeypatch.setenv("OG_EXCHANGE", "/x/ex")
    lines = envfile.env_yaml("ef", str(home / "ef"), Path("/x/ex/boxes/ef")).splitlines()
    i = lines.index('  - path: "/x/ex/journals/ef"')
    assert lines[i + 1] != "    readOnly: true"
    assert [x for x in lines if "journals" in x] == [lines[i]]
