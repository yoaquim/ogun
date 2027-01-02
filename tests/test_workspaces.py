"""workspaces: the folder a sandbox is for, whole. `sbx ls`, read at its spaces, cuts a path
at the first one; og's record of the sandbox has all of it, and every command reads it there."""

import re

import pytest

from ogun.core import records, workspaces
from ogun.net import policy
from test_layout import SRC


def listing(ws) -> str:
    return f"SANDBOX  AGENT  STATUS  WORKSPACE\nbox  claude  running  {ws}\n"


def record(ws) -> None:
    records.create("box", {"version": 1, "sandbox": "box", "workspace": str(ws)})


def test_a_path_with_a_space_comes_whole_from_the_record(home):
    record("/x/My Project")
    assert workspaces.folder("box", listing("/x/My Project")) == "/x/My Project"


@pytest.mark.parametrize("recorded", [None, "/x/other", "/x/Mybook"], ids=["no record", "another folder's", "one that only starts alike"])
def test_a_record_that_doesnt_fit_the_list_is_not_believed(home, recorded):
    if recorded:
        record(recorded)
    assert workspaces.folder("box", listing("/x/My")) == "/x/My"


@pytest.mark.parametrize("now", ["/x/My", "/x/My Other", "/x/My Projects"])
def test_a_record_left_by_an_earlier_sandbox_of_the_name_is_not_believed(home, now):
    """Removed with plain sbx and made again for another folder: that one's rules, not the old one's."""
    record("/x/My Project")
    assert workspaces.folder("box", listing(now)) == "/x/My"


@pytest.mark.parametrize("now", ["/x/My, /x/My Project", "/x/My Other, /x/My Project", "/x/My Other,  /x/My Project  8080/tcp"])
def test_a_record_naming_only_a_second_mount_is_not_believed(home, now):
    """The old folder mounted beside the new one: the first is the one the sandbox is for."""
    record("/x/My Project")
    assert workspaces.folder("box", listing(now)) == "/x/My"


def test_ports_listed_before_the_path_dont_hide_it(home):
    record("/x/My Project")
    assert workspaces.folder("box", listing("8080/tcp, 9090/tcp  /x/My Project, /w/other")) == "/x/My Project"


@pytest.mark.parametrize("after", [", /w/other", "  8080/tcp", " "])
def test_what_follows_the_path_in_its_row_doesnt_hide_it(home, after):
    record("/x/My Project")
    assert workspaces.folder("box", listing("/x/My Project" + after)) == "/x/My Project"


def test_one_sbx_doesnt_list_or_lists_with_no_folder_has_none(home):
    record("/x/My Project")
    assert workspaces.folder("gone", listing("/x/My Project")) == "" and workspaces.folder("box", "box  claude  running  -\n") == ""


def test_with_no_record_the_listed_path_is_used_and_certain_says_it_may_be_cut(home):
    """Most commands go on with the best known path; one that would do harm with a wrong one
    (the files copied in) asks certain() and stops."""
    (home / "proj copy").mkdir()
    ws = str(home / "proj")
    assert workspaces.folder("box", listing(ws)) == ws and not workspaces.certain("box", ws)
    record(ws)
    assert workspaces.certain("box", ws) and workspaces.certain("other", str(home / "proj copy"))


# ── one whose repo is cloned inside: sbx lists only the empty folder og made for it ──

def cloned(ws="/x/app", folder="box.a1", at="/home/agent/Projects/app") -> str:
    """The record of a sandbox with its repo cloned inside; the empty folder sbx lists for it."""
    empty = str(workspaces.empties() / folder)
    records.create("box", {"version": 1, "sandbox": "box", "workspace": ws, "empty": empty,
                           "clones": [{"folder": ws, "remote": "https://github.com/octocat/app.git", "path": at}]})
    return empty


@pytest.mark.parametrize("ws", ["/x/app", "/x/My App"])
def test_a_cloned_ones_folder_is_the_macs_and_its_checkout_the_clone(home, ws):
    at = cloned(ws)
    assert workspaces.folder("box", listing(at)) == ws
    assert workspaces.inside("box", listing(at)) == "/home/agent/Projects/app"
    assert workspaces.certain("box", ws)


def test_ogs_state_folder_may_have_a_space_in_its_path(home, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(home / "my state"))
    at = cloned()
    assert " " in at and workspaces.folder("box", listing(at + ", /w/other")) == "/x/app"


def test_an_empty_folder_no_record_matches_names_no_repo(home):
    """Another sandbox's, or a record lost: og's own folder is never taken for the repo's."""
    at = cloned()
    for other in (at + "b", at + " b"):
        assert workspaces.folder("box", listing(other)) == "" == workspaces.inside("box", listing(other))
    records.record_file("box").unlink()
    assert workspaces.folder("box", listing(at)) == "" == workspaces.inside("box", listing(at))


def test_a_record_of_a_clone_isnt_believed_of_a_sandbox_made_again_outside_og(home):
    cloned("/x/app")
    assert workspaces.folder("box", listing("/x/app")) == "/x/app" == workspaces.inside("box", listing("/x/app"))


def test_a_mounted_ones_checkout_is_its_folder(home):
    record("/x/My Project")
    assert workspaces.inside("box", listing("/x/My Project")) == "/x/My Project"


@pytest.mark.parametrize("clones", [None, [], "x", [{}], [{"path": 3}], [{"path": "relative"}]])
def test_a_clone_whose_record_gives_no_path_has_no_known_checkout(home, clones):
    at = cloned()
    records.update("box", lambda _: {"clones": clones})
    assert workspaces.inside("box", listing(at)) == ""


def test_og_policy_sets_the_rules_of_the_whole_folder(home):
    record("/x/My Project")
    assert policy.sandboxes(listing("/x/My Project")) == [("box", "/x/My Project")]


def test_no_command_reads_the_cut_path_itself():
    """Only a template build may: its sandbox has no record, and it only compares the path."""
    reads = {str(f.relative_to(SRC)) for f in SRC.rglob("*.py") if re.search(r"\bsbx\.workspace\(", f.read_text())}
    assert reads == {"core/workspaces.py", "sandbox/template.py"}
