"""login: og login and og logout are sbx login and sbx logout under og's
conventions. sbx keeps the terminal, so its own prompts (a browser, a device
code) show as it prints them; og adds its done or failed line, and a line in its
record of changes, around them. They take no arguments: anything more is a
usage error that runs nothing."""

import pytest


def changes_log(home) -> str:
    f = home / ".local/state/ogun/og.log"
    return f.read_text() if f.exists() else ""


@pytest.mark.parametrize("cmd, done, logged", [
    ("login", "✓ signed in to Docker", "signed in to Docker"),
    ("logout", "✓ signed out of Docker", "signed out of Docker"),
])
def test_it_runs_sbxs_own_and_says_it_is_done(og, home, fakes, cmd, done, logged):
    code, out, _ = og(cmd)
    assert code == 0
    assert fakes.sbx.calls == [[cmd]]
    assert done in out
    assert logged in changes_log(home)


def test_sbxs_own_prompt_shows_as_it_printed_it(og, fakes):
    fakes.sbx.answer(["login"], stdout="Your one-time device confirmation code is: WDJB-MJHT\n")
    out = og("login")[1]
    assert "Your one-time device confirmation code is: WDJB-MJHT" in out


@pytest.mark.parametrize("cmd", ["login", "logout"])
def test_one_that_fails_says_so_names_the_retry_and_records_nothing(og, home, fakes, cmd):
    fakes.sbx.answer([cmd], code=1, stderr="sbx: something went wrong\n")
    code, out, err = og(cmd)
    assert code == 1
    assert "didn't finish" in err and f"og {cmd}" in err.split("didn't finish", 1)[1]
    assert "✓" not in out and changes_log(home) == ""


@pytest.mark.parametrize("cmd", ["login", "logout"])
def test_ctrl_c_at_sbxs_prompt_is_one_that_didnt_finish_not_a_traceback(og, home, monkeypatch, cmd):
    from ogun.core import sbx

    def interrupted(*args, **kw):
        raise KeyboardInterrupt
    monkeypatch.setattr(sbx, "run", interrupted)
    code, out, err = og(cmd)
    assert code == 130
    assert "didn't finish" in err and f"og {cmd}" in err.split("didn't finish", 1)[1] and "Traceback" not in err
    assert "✓" not in out and changes_log(home) == ""


@pytest.mark.parametrize("args", [["login", "--force"], ["login", "me"], ["logout", "now"]])
def test_an_argument_is_a_usage_error_that_runs_nothing(og, fakes, args):
    code, _, err = og(*args)
    assert code == 1 and err.startswith(f"usage: og {args[0]}") and fakes.sbx.calls == []


@pytest.mark.parametrize("cmd", ["login", "logout"])
def test_og_help_names_it(og, cmd):
    assert f"usage: og {cmd}" in og("help", cmd)[1]
