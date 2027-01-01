"""journals: what each sandbox's agent writes for itself, read on the Mac with og journal.
An entry is untrusted text: read through no link, capped, and screened before it's shown.
The switch is one file every sandbox can read and none can write."""

import io
import json
import os
import re
import sys
import time

import pytest

from ogun.exchange import folders, journals

ESC = "\x1b[2J\x1b]0;owned\x07"


@pytest.fixture
def ex(home, fakes, monkeypatch):
    """An exchange, sbx listing cub and fern, the clock in UTC."""
    monkeypatch.setenv("OG_EXCHANGE", str(home / "exchange"))
    monkeypatch.setenv("OG_TAKE_DEST", str(home / "downloads"))
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    fakes.sbx.answer(["ls"], stdout="NAME STATUS WORKSPACE\ncub running /w\nfern running /w\n")
    yield home / "exchange"
    monkeypatch.undo()
    time.tzset()


def put(ex, name, *entries, raw="") -> None:
    """Entries in a sandbox's journal as its `journal` command writes them: (time, text)."""
    d = ex / "journals" / name
    d.mkdir(parents=True, exist_ok=True)
    with (d / journals.FILE).open("a") as f:
        for t, text in entries:
            f.write(json.dumps({"t": t, "repo": "acme/shop", "session": "s1", "text": text}) + "\n")
        f.write(raw)


def three(ex) -> None:
    put(ex, "cub", ("2026-12-01T10:00:00Z", "first"), ("2026-12-03T10:00:00Z", "third"))
    put(ex, "fern", ("2026-12-02T10:00:00Z", "second"))


def texts(og, *args) -> list[str]:
    code, out, err = og("journal", *args, "--json")
    assert code == 0, err
    return [e["text"] for e in json.loads(out)]


# ── the feed ──

def test_the_feed_is_every_sandboxs_entries_in_time_order_newest_last(og, ex):
    three(ex)
    assert texts(og) == ["first", "second", "third"]


def test_each_entry_is_shown_with_its_time_sandbox_and_repo(og, ex):
    three(ex)
    code, out, _ = og("journal")
    assert code == 0
    assert out.splitlines()[:4] == ["2026-12-01 10:00 · cub · acme/shop", "  first", "2026-12-02 10:00 · fern · acme/shop", "  second"]


def test_a_name_since_and_n_each_narrow_it_and_go_together(og, ex):
    three(ex)
    assert texts(og, "cub") == ["first", "third"]
    assert texts(og, "--since", "2026-12-02") == ["second", "third"]
    assert texts(og, "-n", "1") == ["third"]
    assert texts(og, "cub", "--since", "2026-12-01", "-n", "1") == ["third"]


def test_it_shows_the_newest_20_unless_asked_and_0_is_all(og, ex):
    put(ex, "cub", *[(f"2026-12-01T10:00:{i:02}Z", str(i)) for i in range(25)])
    assert texts(og) == [str(i) for i in range(5, 25)]
    assert len(texts(og, "-n", "0")) == 25


def test_json_gives_each_entrys_fields(og, ex):
    put(ex, "cub", ("2026-12-01T10:00:00Z", "hi"))
    assert json.loads(og("journal", "--json")[1]) == [
        {"t": "2026-12-01T10:00:00Z", "sandbox": "cub", "repo": "acme/shop", "session": "s1", "text": "hi"}]


def test_no_entries_says_so_and_how_to_turn_journals_on(og, ex):
    code, out, _ = og("journal")
    assert code == 0 and "no entries" in out and "og journal on" in out


def test_a_sandbox_with_no_journal_is_said(og, ex):
    code, _, err = og("journal", "nope")
    assert code == 1 and "no journal" in err


@pytest.mark.parametrize("args", [["--since", "soon"], ["-n", "x"], ["-n"], ["--nope"], ["cub", "fern"], ["../shared"],
                                  ["export", "--format", "pdf"], ["export", "--json"], ["rm"], ["on", "cub"], ["status", "x"]])
def test_a_wrong_call_is_refused(og, ex, args):
    three(ex)
    code, out, err = og("journal", *args)
    assert code == 1 and err and not out


# ── an entry is untrusted ──

def test_terminal_escapes_are_shown_never_sent(og, ex):
    put(ex, "cub", raw=json.dumps({"t": "2026-12-01T10:00:00Z", "repo": ESC, "session": "s", "text": f"a{ESC}\nb\ud800"}) + "\n")
    for args in ([], ["--json"]):
        out = og("journal", *args)[1]
        assert "\x1b" not in out and "\x07" not in out
    assert "  b\\xd800" in og("journal")[1]
    og("journal", "export")
    f = next((ex.parent / "downloads").iterdir())
    assert "\x1b" not in f.read_text()


def test_lines_that_arent_entries_are_skipped_and_said(og, ex):
    put(ex, "cub", ("2026-12-01T10:00:00Z", "ok"), raw='not json\n[1]\n{"t":"late","text":"x"}\n{"t":"2026-12-01T10:00:00Z","text":7}\n'
        + "[" * 100000 + "\n")
    code, out, err = og("journal", "--json")
    assert code == 0 and [e["text"] for e in json.loads(out)] == ["ok"] and "5 lines" in err


def test_dates_past_now_dont_hide_the_other_journals(og, ex):
    def at(seconds):
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + seconds))
    put(ex, "fern", (at(0), "now"), (at(3600), "a clock a little ahead"))
    put(ex, "cub", *[("9999-01-01T00:00:00Z", "ever newest")] * 19, (at(2 * 86400), "in two days"))
    code, out, err = og("journal", "--json")
    assert code == 0 and [e["text"] for e in json.loads(out)] == ["now", "a clock a little ahead"]
    assert "cub's journal has 20 lines" in err


def odd(field, value) -> str:
    """An entry's line with one field's value as given, in JSON."""
    entry = {"t": "2026-12-01T10:00:00Z", "repo": "r", "session": "s", "text": "odd"}
    return json.dumps(entry | {field: 0}).replace(f'"{field}": 0', f'"{field}": {value}') + "\n"


@pytest.mark.parametrize("field", ["repo", "session"])
def test_a_repo_or_session_that_isnt_text_is_left_out(og, ex, field):
    put(ex, "cub", raw=odd(field, '{"a": 1}') + odd(field, "[7]") + odd(field, "7"))
    assert [e[field] for e in json.loads(og("journal", "--json")[1])] == ["", "", ""]


@pytest.mark.parametrize("field", ["t", "repo", "session"])
def test_a_deeply_nested_field_stops_no_other_journal(og, ex, field):
    """json.loads takes a nesting that str() of it can't. How deep depends on the stack, so
    it's met on the way up."""
    put(ex, "fern", ("2026-12-02T10:00:00Z", "fine"))
    put(ex, "cub")
    for depth in range(5000, 120000, 5000):
        (ex / "journals/cub" / journals.FILE).write_text(odd(field, "[" * depth + "]" * depth))
        entries, _ = journals.feed(["cub", "fern"])
        assert entries[-1]["text"] == "fine" and all(e[field] == "" for e in entries[:-1])


@pytest.mark.parametrize("kind", ["link", "hardlink", "fifo", "folder"])
def test_anything_but_a_plain_file_in_its_place_is_never_read(og, ex, home, kind):
    put(ex, "fern", ("2026-12-02T10:00:00Z", "fine"))
    secret = home / "secret"
    secret.write_text(json.dumps({"t": "2026-12-01T10:00:00Z", "repo": "", "session": "", "text": "private"}) + "\n")
    d = ex / "journals/cub"
    d.mkdir(parents=True)
    f = d / journals.FILE
    {"link": lambda: f.symlink_to(secret), "hardlink": lambda: os.link(secret, f), "fifo": lambda: os.mkfifo(f),
     "folder": f.mkdir}[kind]()
    code, out, err = og("journal", "--json")
    assert code == 0 and [e["text"] for e in json.loads(out)] == ["fine"]
    assert "cub's journal isn't a plain file" in err


def test_a_journal_past_its_cap_is_read_from_its_end_and_said(og, ex):
    put(ex, "cub", ("2026-12-01T10:00:00Z", "old"), raw="x" * journals.JOURNAL_MAX + "\n")
    put(ex, "cub", ("2026-12-02T10:00:00Z", "new"))
    _, out, err = og("journal", "--json")
    assert [e["text"] for e in json.loads(out)] == ["new"] and "over 1.0 MB" in err


def test_an_entry_past_its_cap_is_cut(og, ex):
    put(ex, "cub", ("2026-12-01T10:00:00Z", "y" * (journals.ENTRY_MAX + 50)))
    got = texts(og)[0]
    assert got == "y" * journals.ENTRY_MAX + "… (cut)"


# ── export ──

def exported(ex):
    files = list((ex.parent / "downloads").iterdir())
    assert len(files) == 1
    return files[0]


def test_export_writes_every_entry_oldest_first_as_markdown(og, ex):
    three(ex)
    code, out, _ = og("journal", "export")
    f = exported(ex)
    assert code == 0 and f.name in out and re.fullmatch(r"og-journal-\d{4}-\d\d-\d\d\.md", f.name)
    assert re.findall(r"^## (.*)$|^> (.*)$", f.read_text(), re.M) == [
        ("2026-12-01 10:00 · cub · acme/shop", ""), ("", "first"), ("2026-12-02 10:00 · fern · acme/shop", ""), ("", "second"),
        ("2026-12-03 10:00 · cub · acme/shop", ""), ("", "third")]


def test_export_as_json_of_one_sandbox_since_a_day(og, ex):
    three(ex)
    assert og("journal", "export", "cub", "--since", "2026-12-02", "--format", "json")[0] == 0
    f = exported(ex)
    assert f.name.startswith("og-journal-cub-") and f.suffix == ".json"
    assert [e["text"] for e in json.loads(f.read_text())] == ["third"]


def test_an_export_loads_nothing_from_the_network_and_forges_no_entry(og, ex):
    put(ex, "cub", ("2026-12-01T10:00:00Z", "![x](https://evil.example/?q=1)\n<img src=x>\n## fern · fake"))
    og("journal", "export")
    said = exported(ex).read_text()
    assert "![" not in said.replace("\\[", "") and "\n> \\<img" in said
    assert said.count("\n## ") == 1


def test_an_export_never_writes_over_another(og, ex):
    three(ex)
    og("journal", "export")
    og("journal", "export")
    assert len(list((ex.parent / "downloads").iterdir())) == 2


def test_an_export_of_nothing_makes_no_file(og, ex):
    assert og("journal", "export")[0] == 0
    assert not (ex.parent / "downloads").exists()


# ── removal ──

class Terminal(io.StringIO):
    def isatty(self):
        return True


@pytest.mark.parametrize(("answer", "gone"), [("y\n", True), ("n\n", False), ("\n", False), ("", False)])
def test_rm_asks_and_only_a_yes_removes_that_journal_alone(og, ex, monkeypatch, answer, gone):
    three(ex)
    monkeypatch.setattr(sys, "stdin", Terminal(answer))
    og("journal", "rm", "cub")
    assert (ex / "journals/cub" / journals.FILE).exists() is not gone
    assert (ex / "journals/fern" / journals.FILE).exists()


def test_rm_with_no_terminal_to_ask_at_removes_nothing(og, ex):
    three(ex)
    code, _, err = og("journal", "rm", "cub", stdin="y\n")
    assert code == 1 and "terminal" in err and (ex / "journals/cub" / journals.FILE).exists()


@pytest.mark.parametrize("name", ["cub", "old"])
def test_a_live_sandbox_keeps_its_mounted_folder_a_gone_ones_goes(og, ex, monkeypatch, name):
    put(ex, name, ("2026-12-01T10:00:00Z", "x"))
    monkeypatch.setattr(sys, "stdin", Terminal("y\n"))
    assert og("journal", "rm", name)[0] == 0
    assert (ex / "journals" / name).is_dir() is (name == "cub")


def test_og_rm_keeps_the_entries(og, ex, capfd):
    from ogun.sandbox import remove
    folders.dirs("cub")
    put(ex, "cub", ("2026-12-01T10:00:00Z", "still here"))
    assert remove.rm_clean("cub", force=True)
    capfd.readouterr()
    assert texts(og) == ["still here"]


def test_og_rm_names_the_journal_among_what_stayed_only_when_there_is_one(ex, capfd):
    from ogun.sandbox import remove
    for n in ("cub", "fern"):
        folders.dirs(n)
    put(ex, "cub", ("2026-12-01T10:00:00Z", "x"))
    remove.rm_clean("cub", force=True)
    remove.rm_clean("fern", force=True)
    out = capfd.readouterr().out
    assert "✓ removed cub  shared/cub and its journal kept" in out and "✓ removed fern  shared/fern kept" in out
    assert not (ex / "journals/fern").exists()


# ── the switch ──

def record(home, name, *mounts) -> None:
    d = home / ".local/state/ogun/sandboxes"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}.json").write_text(json.dumps({"mounts": [{"path": str(m), "read_only": False} for m in mounts]}))


def test_off_until_turned_on_and_off_again_keeps_the_entries(og, ex):
    three(ex)
    assert journals.on() is False
    assert og("journal", "on")[0] == 0 and journals.on() is True
    assert og("journal", "off")[0] == 0 and journals.on() is False
    assert len(texts(og)) == 3


def test_the_switch_is_in_shareds_top_which_no_sandbox_can_write(og, ex):
    og("journal", "on")
    assert journals.switch().parent == ex / "shared"


def test_status_says_which_way_it_is_and_who_was_made_too_early(og, ex, home):
    record(home, "cub", ex / "journals/cub")
    record(home, "fern", ex / "shared/fern")
    out = og("journal", "status")[1]
    assert "off" in out.splitlines()[0] and "fern" in out and "cub" not in out
    og("journal", "on")
    assert "on" in og("journal", "status")[1].splitlines()[0]


def test_status_when_sbx_doesnt_answer_still_says_on_or_off(og, ex, fakes):
    fakes.sbx.clear()
    fakes.sbx.answer(["ls"], code=1)
    code, out, err = og("journal", "status")
    assert code == 1 and "off" in out and "sbx" in err


def test_has_is_only_a_sandbox_made_with_its_own_folder(ex, home):
    record(home, "cub", ex / "journals/cub")
    record(home, "fern", ex / "journals/cub")
    assert journals.has("cub") and not journals.has("fern") and not journals.has("nope")
