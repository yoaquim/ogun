"""Where a sandbox's create record lives, and reading one back: the records the
secret grants are applied and revoked from."""

import json

import pytest

from ogun.core import records
from ogun.sandbox import sandboxes


@pytest.fixture
def folder(home):
    d = home / ".local/state/ogun/sandboxes"
    d.mkdir()
    return d


def test_a_record_is_named_for_its_sandbox(folder):
    assert records.record_file("web") == folder / "web.json"


def test_a_record_reads_back(folder):
    (folder / "web.json").write_text(json.dumps({"sandbox": "web", "secrets": []}))
    assert records.read_record("web") == {"sandbox": "web", "secrets": []}


@pytest.mark.parametrize("text", [None, "{broken", "[1]"])
def test_a_missing_or_unreadable_record_is_none(folder, text):
    if text is not None:
        (folder / "web.json").write_text(text)
    assert records.read_record("web") is None


def raw(name):
    return json.loads(records.record_file(name).read_text())


def test_a_tokens_source_joins_the_record_and_leaves_the_rest(folder):
    (folder / "web.json").write_text(json.dumps({"sandbox": "web", "egress": ["a.example"], "token": {"owner": "old", "item": "i"}}))
    records.record_token("web", "acme", "github-pat-acme-home")
    assert raw("web") == {"sandbox": "web", "egress": ["a.example"], "token": {"owner": "acme", "item": "github-pat-acme-home"}}
    assert records.token("web") == ("acme", "github-pat-acme-home")


def test_with_no_record_it_gets_a_minimal_one_which_is_no_create_record(home):
    records.record_token("web", "acme", "github-pat-acme-home")
    assert raw("web")["minimal"] is True and records.token("web") == ("acme", "github-pat-acme-home")
    assert records.read_record("web") is None and not records.has_create_record("web")
    f = records.record_file("web")
    assert (f.stat().st_mode & 0o777, f.parent.stat().st_mode & 0o777) == (0o600, 0o700)


def test_a_record_that_cant_be_read_is_never_written_over(folder):
    (folder / "web.json").write_text("{broken")
    with pytest.raises(OSError):
        records.record_token("web", "acme", "i")
    assert (folder / "web.json").read_text() == "{broken" and records.unreadable("web")


@pytest.mark.parametrize("token", [None, "acme", [], {"owner": 3, "item": None}])
def test_a_token_field_that_isnt_one_is_no_owner_and_no_item(folder, token):
    (folder / "web.json").write_text(json.dumps({"sandbox": "web", "token": token}))
    assert records.token("web") == ("", "")


def test_an_update_changes_only_its_own_fields_as_the_file_is_by_then(folder):
    """A rule sync reads the record, asks sbx for seconds, then saves: a token set meanwhile stays."""
    (folder / "web.json").write_text(json.dumps({"sandbox": "web", "secrets": []}))
    records.read_record("web")
    records.record_token("web", "acme", "i")
    records.update("web", lambda r: {"registry_egress": []})
    assert raw("web") == {"sandbox": "web", "secrets": [], "token": {"owner": "acme", "item": "i"}, "registry_egress": []}


def test_there_is_no_updating_a_create_record_that_isnt_there(folder):
    records.record_token("bare", "acme", "i")
    for name in ("gone", "bare"):
        with pytest.raises(OSError):
            records.update(name, lambda r: {"secrets": []})
    assert not records.record_file("gone").exists() and "secrets" not in raw("bare")


# ── the owner and item notes an earlier og kept, folded into the records ──

@pytest.fixture
def notes(home):
    """notes(name, owner=, item=): the note files an earlier og wrote."""
    d = home / ".local/state/ogun/tokens"
    d.mkdir()
    (d / "github-acme.expires").write_text("2027-01-15\n")

    def put(name, **kinds):
        for kind, v in kinds.items():
            (d / f"{name}.{kind}").write_text(v + "\n")
    yield put


def left(home):
    return sorted(f.name for f in (home / ".local/state/ogun/tokens").iterdir())


def test_notes_join_the_record_and_go_the_expiry_dates_stay(home, folder, notes):
    (folder / "web.json").write_text('{"sandbox": "web", "egress": ["a.example"]}')
    notes("web", owner="acme", item="github-pat-acme-home")
    records.fold_notes()
    assert raw("web") == {"sandbox": "web", "egress": ["a.example"], "token": {"owner": "acme", "item": "github-pat-acme-home"}}
    assert left(home) == ["github-acme.expires"]


def test_notes_with_no_record_make_a_minimal_one(home, notes):
    notes("my.web", owner="acme", item="i")
    records.fold_notes()
    assert records.token("my.web") == ("acme", "i") and records.read_record("my.web") is None
    assert left(home) == ["github-acme.expires"]


def test_no_notes_change_nothing(home, folder):
    (folder / "web.json").write_text("{}")
    records.fold_notes()
    assert raw("web") == {} and [f.name for f in folder.iterdir()] == ["web.json"]


@pytest.mark.parametrize(("half", "want"), [({"owner": "acme"}, ("acme", "")), ({"item": "i"}, ("", "i"))])
def test_half_a_pair_is_kept_as_half(home, folder, notes, half, want):
    (folder / "web.json").write_text("{}")
    notes("web", **half)
    records.fold_notes()
    assert records.token("web") == want and left(home) == ["github-acme.expires"]


@pytest.mark.parametrize("have", [{"owner": "umbrella", "item": "u"}, {"owner": "umbrella"}])
def test_a_record_that_holds_a_token_is_newer_and_no_note_mixes_into_it(home, folder, notes, have):
    (folder / "web.json").write_text(json.dumps({"token": have}))
    notes("web", owner="acme", item="i")
    records.fold_notes()
    assert raw("web") == {"token": have} and left(home) == ["github-acme.expires"]


def test_notes_beside_a_record_og_cant_read_stay_and_the_others_still_fold(home, folder, notes):
    (folder / "bad.json").write_text("{broken")
    notes("bad", owner="acme", item="i")
    notes("web", owner="acme", item="i")
    records.fold_notes()
    assert left(home) == ["bad.item", "bad.owner", "github-acme.expires"]
    assert (folder / "bad.json").read_text() == "{broken" and records.token("web") == ("acme", "i")


def test_any_og_command_folds_them(home, notes, og, fakes):
    notes("web", owner="acme", item="i")
    fakes.sbx.answer(["ls"], stdout="NAME  STATUS  WORKSPACE\n")
    assert og("ls")[0] == 0
    assert records.token("web") == ("acme", "i") and left(home) == ["github-acme.expires"]


def test_records_live_in_ogs_state_folder(home):
    assert records.records_dir() == home / ".local/state/ogun/sandboxes"


def test_protected_names_the_sandboxes_whose_record_has_openappa(folder):
    (folder / "web.json").write_text('{"appa": {"version": "1.2"}}')
    (folder / "api.json").write_text('{"appa": {"version": null}}')
    (folder / "odd.json").write_text("[1]")
    (folder / "bad.json").write_text("{broken")
    assert sandboxes.protected() == {"web"}
