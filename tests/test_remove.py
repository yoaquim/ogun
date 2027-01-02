"""remove: og rm, and --if-clean, which removes a sandbox only when nothing would
be lost: unsaved work, or a sandbox that doesn't answer the check, keeps it
(`kept: <why>`, exit 3, sbx rm never run); one already gone has its leftovers
cleaned. og's record of changes (og log), and the check that runs inside
the sandbox (unsafe-probe.sh), run here against real git."""

import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys

import pytest

from ogun.core import paths, records
from ogun.exchange import folders
from ogun.sandbox import remove, session

PROBE = remove.PROBE


@pytest.fixture
def sb(home, fakes, monkeypatch):
    """sbx listing run1 running and stop1 stopped (gone1 never); its exec answering
    the check as given; its rm needing --force past its y/N, refusing a name it
    doesn't know."""
    e = home / "exchange"
    e.mkdir()
    monkeypatch.setenv("OG_EXCHANGE", str(e))

    def set_(out="", code=0, delay=0, ls_fail=False, marked=False, rm_fail=False, cp=None):
        s = fakes.sbx
        s.clear()
        st = ("● running", "○ stopped") if marked else ("running", "stopped")
        s.answer(["ls"], stdout=f"NAME     STATUS   WORKSPACE\nrun1     {st[0]}  /w\nstop1    {st[1]}  /w\n", code=1 if ls_fail else 0)
        s.answer(["exec"], stdout=out and out + "\n", code=code, delay=delay)
        for n in ("run1", "stop1"):
            if rm_fail:
                s.answer(["rm", n], stdout=f"Removing sandbox {n} (sbx's own words)\n", stderr="error: it is busy\n", code=1)
            s.answer(["rm", n], stdout=f"Removing sandbox {n} (sbx's own words)\n", has="--force")
            s.answer(["rm", n], code=1)
        s.answer(["rm"], stderr="error: sandbox not found\n  try: sbx ls\n", code=1)
        if cp:
            s.answer(["cp"], **cp)
        return s

    set_()
    return e, set_


def box(name):
    assert folders.dirs(name) == ""


def boxed(e, name) -> bool:
    return (e / "boxes" / name).is_dir()


def rms(s) -> list[list[str]]:
    return [c for c in s.calls if c[:1] == ["rm"]]


def checks(s) -> list[list[str]]:
    return [[c[1], c[-1]] for c in s.calls if c[:1] == ["exec"]]


# ── --if-clean ──

def test_clean_is_removed_with_force_and_its_box_goes(og, sb):
    e, set_ = sb
    s = set_()
    box("run1")
    assert og("rm", "run1", "--if-clean")[0] == 0
    assert ["rm", "run1", "--force"] in rms(s) and not boxed(e, "run1") and checks(s) == [["run1", "--idle-ok"]]


def test_unsaved_work_is_kept_the_reasons_on_one_line_exit_3_sbx_rm_never_run(og, sb):
    e, set_ = sb
    s = set_(out="/w: 2 unpushed commit(s)\n/w: 1 uncommitted/untracked file(s)")
    box("run1")
    code, out, err = og("rm", "run1", "--if-clean")
    assert code == 3 and (out + err).strip() == "kept: /w: 2 unpushed commit(s); /w: 1 uncommitted/untracked file(s)"
    assert rms(s) == [] and boxed(e, "run1")


def test_a_sandbox_that_doesnt_answer_the_check_is_kept_never_guessed_clean(og, sb):
    e, set_ = sb
    s = set_(code=1)
    box("run1")
    code, out, err = og("rm", "run1", "--if-clean")
    assert code == 3 and (out + err).startswith("kept: it did not answer") and rms(s) == [] and boxed(e, "run1")


@pytest.mark.parametrize("name", ["run1", "r" * 70])
def test_a_removal_leaves_nothing_of_its_token_behind(home, sb, name):
    """A name past og's 61 too: plain sbx can make one, and og gives it a token."""
    _, set_ = sb
    set_().answer(["rm", name])
    records.record_token(name, "acme", "i")
    notes = home / ".local/state/ogun/tokens"
    notes.mkdir()
    for kind in ("owner", "item"):   # notes that couldn't be folded
        (notes / f"{name}.{kind}").write_text("acme\n")
    assert remove.rm_clean(name, known_gone=True)
    assert not records.record_file(name).exists() and list(notes.iterdir()) == []


def test_a_record_that_cant_be_deleted_is_said_with_the_command(home, sb, capfd, monkeypatch):
    def locked(_):
        raise PermissionError(13, "Permission denied")
    monkeypatch.setattr(records, "remove", locked)
    assert remove.rm_clean("run1")
    err = capfd.readouterr().err
    assert "couldn't delete run1's record" in err and "rm -f ~/.local/state/ogun/sandboxes/run1.json" in err


def test_already_gone_no_check_its_box_cleaned_exit_0(og, sb):
    e, set_ = sb
    s = set_()
    box("gone1")
    assert og("rm", "gone1", "--if-clean")[0] == 0 and not boxed(e, "gone1") and checks(s) == []


@pytest.mark.parametrize("args", [["run1", "--force", "--if-clean"], ["run1", "--bogus"]])
def test_force_with_if_clean_or_an_unknown_flag_is_usage_and_removes_nothing(og, sb, args):
    _, set_ = sb
    s = set_()
    assert og("rm", *args)[0] == 1 and s.calls == []


def test_a_stopped_sandbox_is_asked_only_its_git_also_when_a_newer_sbx_marks_its_status(og, sb):
    _, set_ = sb
    for marked in (False, True):
        s = set_(marked=marked)
        n = len(s.calls)
        box("stop1")
        assert og("rm", "stop1", "--if-clean")[0] == 0
        assert [[c[1], c[-1]] for c in s.calls[n:] if c[:1] == ["exec"]] == [["stop1", "--stopped"]]


def test_the_check_is_told_the_sandboxs_workspace_before_its_mode(og, sb):
    _, set_ = sb
    s = set_()
    n = len(s.calls)
    assert og("rm", "run1", "--if-clean")[0] == 0
    assert [c[-3:] for c in s.calls[n:] if c[:1] == ["exec"]] == [["--root", "/w", "--idle-ok"]]


def test_a_plain_rm_tells_the_check_the_workspace_too(sb):
    _, set_ = sb
    s = set_()
    remove.unsafe_reasons("run1")
    assert [c[-2:] for c in s.calls if c[:1] == ["exec"]] == [["--root", "/w"]]


def told(s) -> list[str]:
    """The workspace each check was given."""
    return [c[c.index("--root") + 1] for c in s.calls if c[:1] == ["exec"]]


def placed(s, where: str) -> None:
    """run1 listed with where as its workspace, and its check finding nothing."""
    s.clear()
    s.answer(["ls"], stdout=f"NAME     STATUS   WORKSPACE\nrun1     running  {where}\n")
    s.answer(["exec"])
    s.answer(["rm", "run1"], has="--force")


def test_the_check_gets_the_whole_path_of_a_workspace_with_a_space(og, sb):
    """sbx's table, read at its spaces, cuts it; og's record of the sandbox has it whole."""
    _, set_ = sb
    s = set_()
    placed(s, "/x/My Project")
    records.create("run1", {"workspace": "/x/My Project"})
    assert remove.unsafe_reasons("run1") == []
    assert og("rm", "run1", "--if-clean")[0] == 0
    assert told(s) == ["/x/My Project"] * 2 and rms(s) == [["rm", "run1", "--force"]]


def test_one_with_its_repo_cloned_inside_has_the_clone_checked_and_its_empty_folder_goes(og, sb, capfd):
    from ogun.sandbox import clone
    _, set_ = sb
    s, empty = set_(), clone.make_empty("run1")
    records.create("run1", {"workspace": "/x/app", "empty": empty, "clones": [{"folder": "/x/app", "path": "/in/app"}]})
    placed(s, empty)
    assert og("rm", "run1", "--if-clean")[0] == 0
    assert told(s) == ["/in/app"] and not os.path.exists(empty) and records.read_record("run1") is None


def test_one_cloned_whose_record_is_gone_is_kept_as_its_clone_isnt_known(og, sb):
    from ogun.sandbox import clone
    _, set_ = sb
    s = set_()
    placed(s, clone.make_empty("run1"))
    assert og("rm", "run1", "--if-clean")[0] == 3 and rms(s) == []


def test_unsaved_work_in_a_clone_is_saved_from_inside_sbx_serves_no_git_of_it(og, sb):
    from ogun.sandbox import clone
    _, set_ = sb
    s, empty = set_(), clone.make_empty("run1")
    records.create("run1", {"workspace": "/x/app", "empty": empty, "clones": [{"folder": "/x/app", "path": "/in/app"}]})
    s.clear()
    s.answer(["ls"], stdout=f"NAME     STATUS   WORKSPACE\nrun1     running  {empty}\n")
    s.answer(["exec"], stdout="/in/app: 1 unpushed commit(s)\n")
    _, out, err = og("rm", "run1")
    assert "to push its commits from inside: og sh run1" in out + err and "git fetch sandbox-" not in out + err


def test_one_with_no_record_has_the_listed_path_checked_for_inside(sb, tmp_path):
    """A folder beside it that the path could be cut from leaves it open which is meant. The
    check settles that, by what is in the sandbox."""
    _, set_ = sb
    s = set_()
    (tmp_path / "proj copy").mkdir()
    placed(s, str(tmp_path / "proj"))
    assert remove.unsafe_reasons("run1") == [] and told(s) == [str(tmp_path / "proj")]


def test_one_listed_with_no_workspace_is_kept(og, sb):
    _, set_ = sb
    s = set_()
    placed(s, "-")
    why = "sbx ls gives no workspace for run1"
    assert why in remove.unsafe_reasons("run1")[0]
    code, out, err = og("rm", "run1", "--if-clean")
    assert code == 3 and (out + err).startswith("kept: " + why) and rms(s) == []


def test_an_sbx_that_cant_list_keeps_it_gone_is_proven_never_assumed(og, sb):
    e, set_ = sb
    s = set_(ls_fail=True)
    box("run1")
    code, out, err = og("rm", "run1", "--if-clean")
    assert code == 3 and (out + err).startswith("kept: sbx ls did not answer") and boxed(e, "run1")
    assert [c for c in s.calls if c[:1] != ["ls"]] == []


def test_a_check_past_its_time_limit_keeps_it_exit_124_sbx_rm_never_run(og, sb, monkeypatch):
    e, set_ = sb
    monkeypatch.setattr("ogun.sandbox.remove.PROBE_TIMEOUT", 1)
    s = set_(delay=5)
    box("run1")
    code, out, err = og("rm", "run1", "--if-clean")
    assert code == 3 and (out + err).strip() == "kept: it did not answer the check for unsaved work (exit 124)"
    assert rms(s) == [] and boxed(e, "run1")


def test_help_anywhere_in_rm_is_help_and_removes_nothing(og, sb):
    e, set_ = sb
    s = set_()
    box("run1")
    code, out, _ = og("rm", "run1", "--force", "--help")
    assert code == 0 and out.startswith("usage: og rm ") and s.calls == [] and boxed(e, "run1")


# ── a plain rm ──

def test_a_plain_rm_with_unsaved_work_refuses_the_fix_first_each_reason_a_note(og, sb):
    e, set_ = sb
    s = set_(out="/w: 1 unpushed commit(s)")
    box("run1")
    code, out, err = og("rm", "run1")
    o = out + err
    assert code == 1 and re.search(r"'run1' has work that would be lost.*og rm run1 --force", o, re.S)
    assert "  · /w: 1 unpushed commit(s)" in o and "  · to fetch its commits on the host: git fetch sandbox-run1" in o
    assert rms(s) == [] and boxed(e, "run1")


def test_a_plain_rm_whose_check_didnt_run_refuses_too_unknown_work_is_never_none(og, sb):
    e, set_ = sb
    s = set_(code=1)
    box("run1")
    code, out, err = og("rm", "run1")
    assert code == 1 and "has work that would be lost" in out + err and "the check for unsaved work failed (exit 1)" in out + err
    assert rms(s) == [] and boxed(e, "run1")


class Terminal(io.StringIO):
    def isatty(self):
        return True


@pytest.fixture
def busy(sb):
    """sbx as it is on a Mac: a plain rm refuses a running sandbox, and the check has
    booted a stopped one by then. Given reasons, the check finds them from its second run on."""
    def set_(later=""):
        s = sb[1]()
        s.clear()
        s.answer(["ls"], stdout="NAME     STATUS   WORKSPACE\nrun1     running  /w\nstop1    stopped  /w\n")
        if later:
            s.answer(["exec"], once=True)
            s.answer(["exec"], stdout=later + "\n")
        s.answer(["rm"], has="--force")
        s.answer(["rm"], stderr="error: sandbox is running; stop it or re-run with --force\n", code=1)
        return s
    return sb[0], set_


@pytest.mark.parametrize("name", ["run1", "stop1"])
def test_a_clean_one_goes_after_a_yes_running_or_stopped(og, busy, monkeypatch, name):
    e, set_ = busy
    s = set_()
    box(name)
    monkeypatch.setattr(sys, "stdin", Terminal("y\n"))
    code, out, err = og("rm", name)
    assert code == 0 and f"removed {name}" in out + err and not boxed(e, name)
    assert rms(s) == [["rm", name, "--force"]]


@pytest.mark.parametrize("answer", ["n\n", "\n", ""])
def test_anything_but_a_yes_keeps_it(og, busy, monkeypatch, answer):
    e, set_ = busy
    s = set_()
    box("run1")
    monkeypatch.setattr(sys, "stdin", Terminal(answer))
    code, out, err = og("rm", "run1")
    assert code == 1 and "nothing removed" in out + err and rms(s) == [] and boxed(e, "run1")


def test_with_no_terminal_to_ask_at_nothing_goes_and_if_clean_is_named(og, busy):
    e, set_ = busy
    s = set_()
    box("run1")
    code, _, err = og("rm", "run1", stdin="y\n")
    assert code == 1 and re.search(r"no terminal to ask at.*og rm run1 --if-clean", err, re.S)
    assert rms(s) == [] and boxed(e, "run1")


@pytest.mark.parametrize("why", ["a terminal is open in it (attach, ogun sh or ssh)", "/w: 1 unpushed commit(s)"])
def test_what_turned_up_while_the_question_waited_keeps_it(og, busy, monkeypatch, why):
    e, set_ = busy
    s = set_(later=why)
    box("run1")
    monkeypatch.setattr(sys, "stdin", Terminal("y\n"))
    code, out, err = og("rm", "run1")
    assert code == 1 and why in out + err and rms(s) == [] and boxed(e, "run1")


def test_attachs_rm_removes_a_clean_one_without_asking_and_keeps_one_in_use(busy):
    e, set_ = busy
    s = set_()
    box("run1")
    session.remove_after("run1")
    assert rms(s) == [["rm", "run1", "--force"]] and not boxed(e, "run1")
    s = set_(later="a terminal is open in it (attach, ogun sh or ssh)")
    remove.unsafe_reasons("run1")
    n = len(rms(s))
    session.remove_after("run1")
    assert len(rms(s)) == n


def test_an_sbx_that_cant_list_keeps_it_from_a_plain_rm_and_attachs_its_workspace_unknown(og, busy, monkeypatch):
    e, set_ = busy
    s = set_()
    s.clear()
    s.answer(["ls"], code=1)
    box("run1")
    monkeypatch.setattr(sys, "stdin", Terminal("y\n"))
    code, out, err = og("rm", "run1")
    assert code == 1 and "sbx ls didn't answer" in out + err
    session.remove_after("run1")
    assert rms(s) == [] and boxed(e, "run1")


def test_attachs_rm_gets_a_reason_to_keep_it_from_the_same_failed_check(sb):
    _, set_ = sb
    set_(code=1)
    assert remove.unsafe_reasons("run1") == ["the check for unsaved work failed (exit 1)"]


def test_one_past_its_time_limit_says_the_sandbox_didnt_answer_in_time(og, sb, monkeypatch):
    e, set_ = sb
    monkeypatch.setattr("ogun.sandbox.remove.BOOT_TIMEOUT", 1)
    set_(delay=5)
    box("run1")
    code, out, err = og("rm", "run1")
    assert code == 1 and "run1 didn't answer the check for unsaved work in time" in out + err and boxed(e, "run1")


def test_one_sbx_proves_gone_has_no_check_its_leftovers_cleaned_said_as_such(og, sb):
    e, set_ = sb
    s = set_(code=1)
    box("gone1")
    code, out, err = og("rm", "gone1")
    assert code == 0 and not boxed(e, "gone1") and checks(s) == [] and rms(s) == []
    assert (out + err).strip().splitlines()[-1] == "✓ removed what gone1 left behind  shared/gone1 kept"
    assert "not found" not in out + err


@pytest.mark.parametrize("force", [False, True])
def test_a_name_sbx_doesnt_know_with_nothing_left_is_no_sandbox_refused_nothing_run(og, sb, force):
    _, set_ = sb
    s = set_()
    code, out, err = og("rm", "nosuch1", *(["--force"] if force else []))
    assert code == 1 and [c for c in s.calls if c[:1] != ["ls"]] == []
    assert re.search(r"og rm: no sandbox 'nosuch1'; to see yours, run:.*og ls", out + err, re.S) and "removed" not in out + err


def test_if_clean_and_a_forced_removal_still_succeed_there_but_claim_and_record_nothing(og, sb, capfd):
    _, set_ = sb
    set_()
    code, out, err = og("rm", "nosuch1", "--if-clean")
    assert code == 0 and "nothing to remove" in out + err and "removed" not in out + err
    capfd.readouterr()
    assert remove.rm_clean("nosuch1") and "removed" not in "".join(capfd.readouterr())
    f = paths.state_dir() / "og.log"
    assert not f.exists() or f.read_text() == ""


def test_a_removal_ends_with_one_done_line_whats_gone_and_what_stayed_sbxs_words_kept_out(og, sb):
    e, set_ = sb
    set_()
    box("run1")
    code, out, err = og("rm", "run1", "--force")
    o = out + err
    assert code == 0 and o.strip().splitlines()[-1] == "✓ removed run1  shared/run1 kept" and "  · its folder removed (" in o
    assert "sbx's own words" not in o and not boxed(e, "run1")


def test_a_folder_kept_for_the_files_in_its_out_is_named_among_what_stayed(og, sb):
    e, set_ = sb
    set_()
    box("run1")
    (e / "boxes/run1/out/report.txt").write_text("x\n")
    code, out, err = og("rm", "run1", "--force")
    assert code == 0 and (out + err).strip().splitlines()[-1] == "✓ removed run1  shared/run1 and its folder (files in out/) kept"
    assert "og take run1 --all" in out + err


def test_when_sbx_fails_what_it_said_is_under_ogs_error_and_the_box_stays(og, sb):
    e, set_ = sb
    set_(rm_fail=True)
    box("run1")
    code, out, err = og("rm", "run1", "--force")
    assert code != 0 and re.search(r"sbx couldn't remove run1:.*error: it is busy", out + err, re.S)
    assert "✓" not in out + err and boxed(e, "run1")


def test_og_rm_prints_the_sandboxs_reasons_with_control_bytes_escaped(og, sb):
    _, set_ = sb
    set_(out="/w/\x1b]0;owned\x07\x1b[2J: 1 unpushed commit(s)")
    box("run1")
    code, out, err = og("rm", "run1")
    assert code == 1 and "\\x1b]0;owned\\x07\\x1b[2J" in out + err and "\x1b" not in out + err


def test_v_shows_each_file_og_changes_on_this_mac(og, sb):
    _, set_ = sb
    set_()
    box("run1")
    code, _, err = og("-v", "rm", "run1", "--force")
    assert code == 0 and re.search(r"  file  removed .*/boxes/run1", err)


# ── og log: og's record of changes ──

def test_a_removal_is_recorded_as_typed_og_log_shows_it_to_the_second_plain_and_as_json(og, sb):
    _, set_ = sb
    set_()
    box("run1")
    og("rm", "run1", "--force")
    out = og("log")[1]
    assert re.fullmatch(r"20\d\d-\d\d-\d\d \d\d:\d\d:\d\d  run1 removed  \(og rm run1 --force\)", out.strip().splitlines()[-1])
    assert og("-v", "log")[1] == out
    last = json.loads(og("log", "--json")[1])[-1]
    assert last["cmd"] == "og rm run1 --force" and last["what"] == "run1 removed"


def test_n_picks_how_many_0_for_all(og, sb):
    _, set_ = sb
    for _ in range(3):
        set_()
        box("run1")
        og("rm", "run1", "--force")
    assert len(json.loads(og("log", "-n", "1", "--json")[1])) == 1
    assert len(json.loads(og("log", "-n", "0", "--json")[1])) >= 3


@pytest.mark.parametrize("args", [["--bogus"], ["-n"], ["-n", "abc"]])
def test_an_unknown_option_or_a_bad_count_is_usage(og, sb, args):
    code, _, err = og("log", *args)
    assert code == 1
    if args == ["-n"]:
        assert "usage: og log" in err


def test_a_record_that_cant_be_written_never_fails_the_removal_it_records(og, sb, home, monkeypatch):
    e, set_ = sb
    set_()
    box("run1")
    (home / "not-a-dir").write_text("")
    monkeypatch.setenv("XDG_STATE_HOME", str(home / "not-a-dir"))
    assert og("rm", "run1", "--force")[0] == 0 and not boxed(e, "run1")


# ── the check inside the sandbox, run here ──

PS = r"""echo "    1     0 ?        /sbin/init"
echo "  100     1 ?        claude bg-pty-host --bg-pty-host /tmp/cc/spare/a.pty.sock 200 50 -- claude"
echo "  101   100 pts/2    claude bg-spare --bg-spare /tmp/cc/spare/a.claim.sock"
echo "  110     1 ?        claude bg-pty-host --bg-pty-host /tmp/cc/pty/b.sock 200 50 -- claude"
echo "  111   110 pts/3    claude --session-id 0707f627 --agent helper"
echo "  112   111 pts/3    bash -c git status"
[ -n "$PS_TTY" ] && echo "  200     0 $PS_TTY    claude --dangerously-skip-permissions"
exit 0"""


@pytest.fixture
def probe(tmp_path, stand_in, real_git, monkeypatch):
    """The check as og rm sends it, against a pushed checkout with a Claude Code worktree
    (under OG_PROBE_ROOTS, never this machine's own), a fake HOME for the jobs,
    and ps listing Claude's own ptys (and PS_TTY, a person's terminal, when set)."""
    stand_in("ps", PS)
    for k in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{k}_NAME", "t")
        monkeypatch.setenv(f"GIT_{k}_EMAIL", "t@t")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    # origin is reached as another machine is, by an ssh that runs what it's asked to here
    ssh = tmp_path / "ssh"
    ssh.write_text('#!/bin/sh\nfor last; do :; done\nexec sh -c "$last"\n')
    ssh.chmod(0o755)
    monkeypatch.setenv("GIT_SSH", str(ssh))
    monkeypatch.setenv("GIT_SSH_VARIANT", "ssh")
    roots, origin, h = tmp_path / "roots", tmp_path / "origin.git", tmp_path / "phome"
    r = roots / "repo"

    def git(*a, at=r):
        subprocess.run(["git", "-C", str(at), *a], check=True, capture_output=True)

    subprocess.run(["git", "init", "-q", "-b", "main", str(r)], check=True)
    (r / "a").write_text("a\n")
    git("add", "a")
    git("commit", "-qm", "a")
    subprocess.run(["git", "clone", "-q", "--bare", str(r), str(origin)], check=True)
    git("remote", "add", "origin", f"github.com:{origin}")
    git("fetch", "-q", "origin")
    wt = r / ".claude/worktrees/r1"
    git("worktree", "add", "-q", "-b", "r1", str(wt))
    git("push", "-q", "origin", "r1")

    def run(*mode, jobs=(), tty="", alive=None, daemon=None, sessions=None, full_disk=False):
        """alive: whether the jobs' processes still run, as Claude records them in
        sessions/; None for a Claude that keeps no such record. full_disk: no file can be written."""
        if h.exists():
            shutil.rmtree(h)
        for i, state in enumerate(jobs, 1):
            (h / f".claude/jobs/j{i}").mkdir(parents=True)
            (h / f".claude/jobs/j{i}/state.json").write_text(json.dumps({"state": state}))
            if alive is not None:
                (h / ".claude/sessions").mkdir(exist_ok=True)
                pid = os.getpid() if alive else 2 ** 30   # past any system's highest
                (h / f".claude/sessions/{i}.json").write_text(json.dumps({"pid": pid, "jobId": f"j{i}"}))
        h.mkdir(exist_ok=True)
        if daemon:
            shutil.copytree(daemon, h / ".claude/daemon")
        if sessions:
            shutil.copytree(sessions, h / ".claude/sessions")
        env = {**os.environ, "HOME": str(h), "OG_PROBE_ROOTS": str(roots), "PS_TTY": tty}
        full = ["bash", "-c", "trap '' XFSZ; ulimit -f 0; exec \"$@\"", "_"] if full_disk else []
        return subprocess.run([*full, "bash", "-c", PROBE.read_text(), "_", *mode], capture_output=True, text=True, env=env).stdout.strip()

    return run, r, wt, git


def test_each_of_several_space_separated_roots_is_looked_in(probe, tmp_path):
    _, r, _, _ = probe
    subprocess.run(["git", "init", "-q", str(tmp_path / "second/repo")], check=True)
    (tmp_path / "second/repo/new.txt").write_text("n\n")
    env = {**os.environ, "HOME": str(tmp_path / "phome"), "PS_TTY": "", "OG_PROBE_ROOTS": f"{r.parent} {tmp_path / 'second'}"}
    out = subprocess.run(["bash", "-c", PROBE.read_text(), "_", "--stopped"], capture_output=True, text=True, env=env).stdout
    assert "/second/repo: 1 uncommitted/untracked file(s)" in out


def test_the_sandboxs_own_workspace_is_looked_in_wherever_it_lives(probe, tmp_path):
    # a workspace og mounted from outside the usual roots: its work is never missed
    ws = tmp_path / "elsewhere/proj"
    subprocess.run(["git", "init", "-q", str(ws)], check=True)
    (ws / "new.txt").write_text("n\n")
    env = {**os.environ, "HOME": str(tmp_path / "phome"), "PS_TTY": "", "OG_PROBE_ROOTS": str(tmp_path / "roots")}
    out = subprocess.run(["bash", "-c", PROBE.read_text(), "_", "--root", str(ws), "--stopped"],
                         capture_output=True, text=True, env=env).stdout
    assert f"{ws}: 1 uncommitted/untracked file(s)" in out


def test_a_root_with_no_folder_after_it_ends_rather_than_hangs(probe, tmp_path):
    env = {**os.environ, "HOME": str(tmp_path / "phome"), "PS_TTY": "", "OG_PROBE_ROOTS": str(tmp_path / "roots")}
    for args in (["--root"], ["--stopped", "--root"]):
        p = subprocess.run(["bash", "-c", PROBE.read_text(), "_", *args], capture_output=True, text=True, env=env, timeout=10)
        assert p.returncode == 0 and p.stdout == ""


def test_a_workspace_under_a_usual_root_is_reported_once(probe, tmp_path):
    _, r, _, _ = probe
    (r / "loose.txt").write_text("x\n")
    env = {**os.environ, "HOME": str(tmp_path / "phome"), "PS_TTY": "", "OG_PROBE_ROOTS": str(r.parent)}
    out = subprocess.run(["bash", "-c", PROBE.read_text(), "_", "--root", str(r), "--stopped"],
                         capture_output=True, text=True, env=env).stdout
    assert out.count(f"{r}: ") == 1


def test_a_pushed_checkout_with_only_a_claude_code_worktree_untracked_is_clean(probe):
    run, *_ = probe
    assert run("--idle-ok") == ""


def test_a_hidden_folder_is_untracked_work_like_any_other(probe):
    run, r, _, _ = probe
    (r / ".tool").mkdir(parents=True)
    (r / ".tool/notes.md").write_text("s\n")
    assert "/roots/repo: 1 uncommitted/untracked file(s)" in run("--idle-ok")


def test_but_a_real_untracked_file_beside_them_even_under_claude_is_work(probe):
    run, r, _, _ = probe
    (r / ".claude/notes.md").write_text("n\n")
    assert "/roots/repo: 1 uncommitted/untracked file(s)" in run("--idle-ok")


def test_an_edit_inside_the_worktree_is_found(probe):
    run, _, wt, _ = probe
    with open(wt / "a", "a") as f:
        f.write("edit\n")
    assert "/roots/repo/.claude/worktrees/r1: 1 uncommitted/untracked file(s)" in run("--idle-ok")


def test_a_commit_the_worktrees_branch_has_and_no_remote_does_is_found(probe):
    run, _, wt, git = probe
    (wt / "c").write_text("c\n")
    git("add", "c", at=wt)
    git("commit", "-qm", "c", at=wt)
    assert "/roots/repo: 1 unpushed commit(s)" in run("--idle-ok")


@pytest.mark.parametrize(("jobs", "tty", "want"), [
    (("idle", "completed"), "", ""),                                  # an idle or finished session is no reason
    (("idle", "working", "needs_input", "blocked"), "", "3 background Claude job(s)"),   # mid-turn or waiting on a person is
    (("idle",), "", ""),                                              # Claude's own ptys are no one
    ((), "pts/0", "a terminal is open in it"),                        # an open terminal is
])
def test_idle_ok_counts_sessions_at_work_or_a_person_never_an_idle_one(probe, jobs, tty, want):
    run, *_ = probe
    out = run("--idle-ok", jobs=jobs, tty=tty)
    assert out.startswith(want) if want else out == ""


def test_a_plain_rm_counts_an_open_terminal_too_never_claudes_own(probe):
    run, *_ = probe
    assert run() == ""
    assert run(tty="pts/0").startswith("a terminal is open in it")


@pytest.mark.parametrize("mode", [(), ("--idle-ok",)])
@pytest.mark.parametrize("ps", ["exit 127", "exit 0", 'echo "  200     0 ?    claude"; exit 1'])
def test_processes_that_cant_be_listed_keep_it_an_open_terminal_is_unknown(probe, stand_in, mode, ps):
    run, *_ = probe
    stand_in("ps", ps)
    assert "couldn't be listed" in run(*mode)


def test_an_open_terminal_is_found_with_no_disk_to_write_to(probe, stand_in):
    """Bash keeps a long here-string in a file, which a full disk refuses."""
    run, *_ = probe
    stand_in("ps", PS.replace("exit 0", "echo '  300     1 ?        " + "x" * 90000 + "'; exit 0"))
    assert "a terminal is open in it" in run(tty="pts/0", full_disk=True)


@pytest.mark.parametrize("mode", [(), ("--idle-ok",), ("--stopped",)])
def test_a_workspace_that_isnt_there_to_check_keeps_it(probe, tmp_path, mode):
    """Listed wrong, say: work in the real one would be missed."""
    run, *_ = probe
    assert f"its workspace {tmp_path}/My isn't there" in run("--root", str(tmp_path / "My"), *mode)


@pytest.mark.parametrize("mode", [(), ("--idle-ok",), ("--stopped",)])
@pytest.mark.parametrize("beside", [True, False])
def test_a_path_cut_at_a_space_has_each_folder_it_could_be_looked_in(probe, tmp_path, mode, beside):
    """A sandbox og has no record of: only the cut path is known, and a folder there may be
    another one. A clean workspace is no reason to keep it, unsaved work in it is."""
    run, *_ = probe
    ws = tmp_path / "My Project"
    subprocess.run(["git", "init", "-q", str(ws)], check=True)
    if beside:
        (tmp_path / "My").mkdir()
    cut = ("--root", str(tmp_path / "My"), *mode)
    assert str(tmp_path / "My") not in run(*cut)
    (ws / "left").write_text("x\n")
    assert f"{ws}: 1 uncommitted/untracked file(s)" in run(*cut)


def test_stopped_asks_only_git(probe):
    run, _, wt, _ = probe
    with open(wt / "a", "a") as f:
        f.write("edit\n")
    out = run("--stopped", jobs=("working",), tty="pts/0")
    assert "uncommitted" in out and "background" not in out and "terminal" not in out


@pytest.mark.parametrize(("jobs", "alive", "count"), [
    (("idle", "completed"), True, 0),              # its turn ended: nothing is lost
    (("working", "blocked"), True, 2),
    (("working", "blocked"), False, 0),            # its process is gone, whatever it last said
    (("working", "blocked"), None, 2),             # no record of processes: unknown, so it counts
    (("a state of a later Claude",), True, 1),
])
def test_plain_rm_counts_only_sessions_at_work_and_running(probe, jobs, alive, count):
    run, *_ = probe
    out = run(jobs=jobs, alive=alive)
    assert out.startswith(f"{count} background Claude job(s)") if count else out == ""


@pytest.mark.parametrize(("roster", "counted"), [
    ({"workers": {"j1": {"pid": os.getpid()}}}, True),
    ({"workers": {"j1": {"pid": 2 ** 30}}}, False),
    ({"workers": {"other": {"pid": os.getpid()}}}, False),   # in neither list: how Claude leaves a dead one
    ("cut sho", True),                                       # can't be read: unknown
])
def test_a_job_only_the_daemons_list_has_counts_while_its_process_runs(probe, tmp_path, roster, counted):
    run, *_ = probe
    d = tmp_path / "daemon"
    d.mkdir()
    (d / "roster.json").write_text(roster if isinstance(roster, str) else json.dumps(roster))
    out = run(jobs=("working",), alive=False, daemon=d)
    assert out.startswith("1 background") if counted else out == ""


def test_a_process_record_that_cant_be_read_counts_as_running(probe, tmp_path, monkeypatch):
    run, *_ = probe
    real = shutil.which("jq")
    d = tmp_path / "jqbin"
    d.mkdir()
    (d / "jq").write_text(f'#!/bin/sh\ncase "$*" in */sessions/*) exit 5;; esac\nexec {real} "$@"\n')
    (d / "jq").chmod(0o755)
    monkeypatch.setenv("PATH", f"{d}:{os.environ['PATH']}")
    assert run(jobs=("working",), alive=False).startswith("1 background")


@pytest.mark.parametrize("record", [None, {"kind": "bg", "pid": os.getpid()}])
def test_process_records_that_cant_settle_it_count_as_running(probe, tmp_path, record):
    """None at all, or a live background one that names no job."""
    run, *_ = probe
    d = tmp_path / "sessions"
    d.mkdir()
    if record:
        (d / "1.json").write_text(json.dumps(record))
    assert run(jobs=("working",), sessions=d).startswith("1 background")


@pytest.mark.parametrize("mode", [(), ("--idle-ok",)])
@pytest.mark.parametrize("state", ['{"state": "wor', ""])
def test_a_job_whose_state_cant_be_read_counts(probe, tmp_path, monkeypatch, mode, state):
    run, *_ = probe
    real = json.dumps
    monkeypatch.setattr(json, "dumps", lambda x, **k: state if "state" in x else real(x, **k))
    assert run(*mode, jobs=("working",), alive=True).startswith("1 background")


@pytest.mark.parametrize("empty", ["sessions/1.json", "daemon/roster.json"])
def test_an_empty_process_record_counts_as_running(probe, tmp_path, empty):
    run, *_ = probe
    for d, f in (("sessions", "1.json"), ("daemon", "roster.json")):
        (tmp_path / d).mkdir()
        (tmp_path / d / f).write_text("" if f"{d}/{f}" == empty else '{"pid": 1073741824, "jobId": "other"}')
    assert run(jobs=("working",), sessions=tmp_path / "sessions", daemon=tmp_path / "daemon").startswith("1 background")


def test_if_clean_counts_a_session_waiting_on_a_person_even_with_its_process_gone(probe):
    run, *_ = probe
    assert run("--idle-ok", jobs=("blocked",), alive=False).startswith("1 background")


# ── commits on GitHub, though no branch there has them ──

def commit(git, at, name) -> None:
    (at / name).write_text(f"{name}\n")
    git("add", name, at=at)
    git("commit", "-qm", f"add {name}", at=at)


@pytest.fixture
def merged(probe):
    """r1's work in a pull request, squash merged, its branch deleted there and that fetched."""
    _, _, wt, git = probe
    commit(git, wt, "c")
    git("push", "-q", "origin", "r1", "r1:refs/pull/7/head")
    git("push", "-q", "origin", "--delete", "r1")
    git("fetch", "-q", "--prune", "origin")
    return probe


def test_commits_a_pull_request_holds_are_saved_though_their_branch_is_gone(merged):
    run, _, wt, git = merged
    assert run("--stopped") == ""
    git("checkout", "-q", "--detach", at=wt)   # as a reviewer's worktree leaves it
    git("branch", "-D", "r1")
    assert run("--stopped") == ""


def test_a_commit_made_after_the_pull_requests_last_push_is_found(merged):
    run, _, wt, git = merged
    commit(git, wt, "late")
    out = run("--stopped")
    assert "/roots/repo: 1 unpushed commit(s) on r1, newest " in out and out.endswith("add late")


def test_a_branch_with_no_pull_request_is_named_and_the_saved_one_isnt(merged):
    run, r, _, git = merged
    git("checkout", "-q", "-b", "export")
    commit(git, r, "x")
    commit(git, r, "y")
    out = run("--stopped")
    assert "2 unpushed commit(s) on export, newest " in out and out.endswith("add y") and "r1" not in out


def test_a_stash_and_a_detached_head_are_named(merged):
    run, r, wt, git = merged
    (r / "a").write_text("edit\n")
    git("stash", "-q")
    git("checkout", "-q", "--detach", at=wt)
    commit(git, wt, "d")
    out = run("--stopped")
    assert " on a stash, a detached HEAD in " in out and "worktrees/r1" in out


def test_past_three_places_the_rest_are_counted(probe):
    run, r, _, git = probe
    commit(git, r, "x")
    for b in ("b1", "b2", "b3", "b4"):
        git("branch", b)
    assert "1 unpushed commit(s) on b1, b2, b3 and 2 more, newest " in run("--stopped")


def test_a_remote_that_cant_be_asked_leaves_the_commits_unpushed(merged, tmp_path):
    run, *_ = merged
    (tmp_path / "origin.git").rename(tmp_path / "away.git")
    assert "/roots/repo: 1 unpushed commit(s) on r1" in run("--stopped")


@pytest.mark.parametrize("fetched", [False, True])
@pytest.mark.parametrize("url", ["{}", "file://{}", "../../second", "near:x", "localhost:{}", "git@127.0.0.1:{}", "[::1]:{}",
                                 "ssh://git@LOCALHOST:22{}", f"ssh://{socket.gethostname()}{{}}"])
def test_a_remote_in_the_sandbox_itself_saves_nothing(merged, tmp_path, url, fetched):
    """It goes away with the sandbox, wherever in it that is, a folder or a server; near: is
    a rewrite to one."""
    run, r, _, git = merged
    commit(git, r, "x")
    second = tmp_path / "second"
    subprocess.run(["git", "clone", "-q", str(r), str(second)], check=True)
    git("config", f"url.{second}/.git.insteadOf", "near:x")
    git("remote", "add", "second", url.format(second))
    git("fetch" if fetched else "ls-remote", "-q", "second")   # it does answer
    assert "/roots/repo: 1 unpushed commit(s) on main, newest " in run("--stopped")


@pytest.mark.parametrize("url", ["172.17.0.17:{}", "ssh://git@git.example{}", "github.com.example:{}", "ssh://github.com@git.example{}"])
def test_only_github_is_asked_for_more_than_was_fetched(merged, tmp_path, url):
    """Any other server may be in the sandbox too, under an address that doesn't say so."""
    run, r, _, git = merged
    commit(git, r, "x")
    second = tmp_path / "second"
    subprocess.run(["git", "clone", "-q", str(r), str(second)], check=True)
    git("remote", "add", "second", url.format(second))
    git("ls-remote", "-q", "second")   # it does answer
    assert "/roots/repo: 1 unpushed commit(s) on main, newest " in run("--stopped")
    git("fetch", "-q", "second")
    assert run("--stopped") == ""


@pytest.mark.parametrize("url", ["ssh://git@GitHub.com{}", "ssh://git@github.com:22{}", "git@github.com:{}"])
def test_github_is_asked_however_its_url_is_written(merged, tmp_path, url):
    run, _, _, git = merged
    git("remote", "set-url", "origin", url.format(tmp_path / "origin.git"))
    assert run("--stopped") == ""


def test_a_push_that_went_to_a_folder_in_the_sandbox_saves_nothing(merged, tmp_path):
    run, r, _, git = merged
    second = tmp_path / "second.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(r), str(second)], check=True)
    git("remote", "set-url", "--push", "origin", str(second))
    commit(git, r, "x")
    git("push", "-q", "origin", "main")   # moves origin/main, though GitHub never got it
    assert "/roots/repo: 1 unpushed commit(s) on main, newest " in run("--stopped")


@pytest.mark.parametrize("name", ["second.git", "second.bundle", "a second", "second"])
def test_a_folder_in_the_sandbox_saves_nothing_however_git_finds_it(merged, tmp_path, monkeypatch, name):
    """Git takes x for x.git, a bundle for a repository, %20 for a space and ~ for home."""
    run, r, _, git = merged
    commit(git, r, "x")
    at = tmp_path / name
    if name == "second.bundle":
        git("bundle", "create", "-q", str(at), "main")
    else:
        subprocess.run(["git", "clone", "-q", "--bare", str(r), str(at)], check=True)
    monkeypatch.setenv("HOME", str(tmp_path))
    url = {"second.git": str(tmp_path / "second"), "second.bundle": str(at),
           "a second": f"file://{tmp_path}/a%20second", "second": "~/second"}[name]
    git("remote", "add", "second", url)
    git("fetch", "-q", "second")
    assert "/roots/repo: 1 unpushed commit(s) on main, newest " in run("--stopped")


@pytest.mark.parametrize("gone", ["push address", "folder"])
def test_what_was_fetched_counts_though_the_remotes_path_leads_nowhere(probe, tmp_path, gone):
    """A push address set to a word so nothing is pushed, or a folder that isn't mounted here."""
    run, r, _, git = probe
    origin = tmp_path / "origin.git"
    if gone == "push address":
        git("remote", "set-url", "origin", f"git.example:{origin}")
        git("remote", "set-url", "--push", "origin", "no_push")
    else:
        git("remote", "set-url", "origin", str(tmp_path / "not-mounted"))
    assert run("--stopped") == ""
    commit(git, r, "x")
    assert "/roots/repo: 1 unpushed commit(s) on main, newest " in run("--stopped")


def test_a_copy_behind_its_original_is_saved_by_what_the_original_has(probe, tmp_path):
    run, r, _, git = probe
    copy, other = r.parent / "copy", tmp_path / "other"
    subprocess.run(["git", "clone", "-q", str(r), str(copy)], check=True)
    subprocess.run(["git", "clone", "-q", str(tmp_path / "origin.git"), str(other)], check=True)
    commit(git, other, "theirs")
    git("push", "-q", "origin", "main", at=other)
    git("pull", "-q", "origin", "main")
    git("push", "-q", "origin", "--delete", "r1")   # only main's newer end is left to ask for
    git("fetch", "-q", "--prune", "origin")
    assert run("--stopped") == ""
    commit(git, copy, "x")
    out = run("--stopped")
    assert "/roots/copy: 1 unpushed commit(s) on main, newest " in out and "/roots/repo:" not in out


def test_a_copy_of_a_copy_is_saved_by_what_the_first_original_has(probe):
    run, r, _, git = probe
    c1, c2 = r.parent / "c1", r.parent / "c2"
    subprocess.run(["git", "clone", "-q", str(r), str(c1)], check=True)
    subprocess.run(["git", "clone", "-q", str(c1), str(c2)], check=True)
    assert run("--stopped") == ""
    commit(git, c2, "x")
    out = run("--stopped")
    assert "/roots/c2: 1 unpushed commit(s) on main, newest " in out and len(out.splitlines()) == 1


def test_two_checkouts_that_are_each_others_remote_save_nothing(probe):
    run, r, _, git = probe
    c1, c2 = r.parent / "c1", r.parent / "c2"
    subprocess.run(["git", "init", "-q", "-b", "main", str(c1)], check=True)
    commit(git, c1, "x")
    subprocess.run(["git", "clone", "-q", str(c1), str(c2)], check=True)
    git("remote", "add", "origin", str(c2), at=c1)
    git("fetch", "-q", "origin", at=c1)
    out = run("--stopped")
    assert "/roots/c1: 1 unpushed commit(s) on main" in out and "/roots/c2: 1 unpushed commit(s) on main" in out


def test_a_copy_made_in_the_sandbox_is_judged_by_what_its_original_has_saved(merged):
    run, r, wt, git = merged
    copy = r.parent / "copy"
    subprocess.run(["git", "clone", "-q", str(r), str(copy)], check=True)
    git("checkout", "-q", "r1", at=copy)   # in the original's pull request
    assert run("--stopped") == ""
    commit(git, copy, "x")
    out = run("--stopped")
    assert "/roots/copy: 1 unpushed commit(s) on r1, newest " in out and "/roots/repo:" not in out
    commit(git, wt, "late")
    git("fetch", "-q", at=copy)   # neither has it from anywhere else
    assert "/roots/repo: 1 unpushed commit(s) on r1" in run("--stopped")


@pytest.fixture
def updated(probe, tmp_path):
    """updated(): r1's commit is in a pull request whose newest commit, from GitHub's Update
    branch say, was never fetched here, and r1 is gone there."""
    _, _, wt, git = probe

    def put():
        commit(git, wt, "c")
        git("push", "-q", "origin", "r1")
        other = tmp_path / "other"
        subprocess.run(["git", "clone", "-q", "-b", "r1", str(tmp_path / "origin.git"), str(other)], check=True)
        commit(git, other, "theirs")
        git("push", "-q", "origin", "HEAD:refs/pull/7/head", at=other)
        git("push", "-q", "origin", "--delete", "r1")
        git("fetch", "-q", "--prune", "origin")
    return put


def test_a_pull_request_updated_elsewhere_still_holds_this_checkouts_commits(probe, updated):
    run, r, wt, git = probe
    updated()
    before = sorted(str(f) for f in (r / ".git").rglob("*"))
    assert run("--stopped") == ""
    assert sorted(str(f) for f in (r / ".git").rglob("*")) == before   # asking leaves nothing in the checkout
    commit(git, wt, "late")
    out = run("--stopped")
    assert "1 unpushed commit(s) on r1, newest " in out and out.endswith("add late")


def test_so_it_does_for_a_checkout_with_its_own_way_to_the_remote(probe, updated, tmp_path, monkeypatch):
    run, _, _, git = probe
    updated()
    monkeypatch.delenv("GIT_SSH")
    git("config", "core.sshCommand", str(tmp_path / "ssh"))
    assert run("--stopped") == ""


def test_and_for_a_shallow_one(probe, updated, tmp_path):
    run, r, wt, git = probe
    commit(git, r, "b")
    git("merge", "-q", "main", at=wt)
    git("push", "-q", "origin", "main", "r1")
    for c in (wt, r):   # a shallow clone in their place
        shutil.rmtree(c)
    subprocess.run(["git", "clone", "-q", "--depth", "1", "--no-single-branch", f"github.com:{tmp_path / 'origin.git'}", str(r)], check=True)
    git("worktree", "add", "-q", str(wt), "r1")
    updated()
    assert run("--stopped") == ""


def test_many_refs_and_pull_requests_take_no_more_git_calls_nor_longer_ones(merged, tmp_path, monkeypatch):
    run, r, _, git = merged
    stream = "".join(f"commit refs/tags/t{i}\ncommitter t <t@t> {i} +0000\ndata 1\nx\nfrom refs/heads/main^0\n\n" for i in range(200))
    subprocess.run(["git", "-C", str(r), "fast-import", "--quiet"], input=stream, text=True, check=True)
    git("push", "-q", "origin", "refs/tags/*:refs/pull/1*/head")
    commit(git, r, "x")
    calls = tmp_path / "calls"
    d = tmp_path / "counted"
    d.mkdir()
    (d / "git").write_text(f'#!/bin/sh\necho "$*" >> {calls}\nexec {shutil.which("git")} "$@"\n')
    (d / "git").chmod(0o755)
    monkeypatch.setenv("PATH", f"{d}{os.pathsep}{os.environ['PATH']}")
    assert "1 unpushed commit(s) on main, newest " in run("--stopped")
    got = calls.read_text().splitlines()
    assert len(got) < 20 and max(map(len, got)) < 1000


def test_a_pull_request_this_checkout_never_had_changes_nothing(merged, tmp_path):
    run, _, wt, git = merged
    other = tmp_path / "other"
    subprocess.run(["git", "clone", "-q", str(tmp_path / "origin.git"), str(other)], check=True)
    commit(git, other, "theirs")
    git("push", "-q", "origin", "HEAD:refs/pull/8/head", at=other)
    assert run("--stopped") == ""
    commit(git, wt, "late")   # what pull request 7 saved stays saved beside it
    assert "1 unpushed commit(s) on r1, newest " in run("--stopped")


def test_a_commit_on_a_detached_head_or_a_stash_counts_as_unpushed(probe):
    run, r, _, git = probe
    git("checkout", "-q", "--detach")
    (r / "d").write_text("d\n")
    git("add", "d")
    git("commit", "-qm", "d")
    assert "/roots/repo: 1 unpushed commit(s)" in run("--idle-ok")


def test_a_stash_counts_as_unpushed(probe):
    run, r, _, git = probe
    with open(r / "a", "a") as f:
        f.write("s\n")
    git("stash", "-q")
    assert re.search(r"/roots/repo:.*unpushed commit\(s\)", run("--idle-ok"))


def test_a_checkout_git_cant_read_keeps_the_sandbox(probe):
    run, r, _, _ = probe
    assert run("--idle-ok") == ""
    (r / ".git/index").write_bytes(b"not an index")
    assert "/roots/repo: git status failed" in run("--idle-ok")
