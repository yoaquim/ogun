"""remotes: a git remote's address as a sandbox is given it."""

import pytest

from ogun.core import remotes


@pytest.mark.parametrize(("url", "given"), [
    ("https://me:ghp_x@github.com/octocat/app.git", "https://github.com/octocat/app.git"),
    ("org-123@github.com:octocat/app.git", "git@github.com:octocat/app.git"),
    ("ssh://git@github.com:22/octocat/app.git", "git@github.com:octocat/app.git"),
    ("no-push", "no-push"),
    ("/srv/app.git", "/srv/app.git"),
])
def test_an_address_goes_in_without_its_token_and_githubs_ssh_one_way(url, given):
    assert remotes.given(url) == given


def test_with_no_ssh_to_ask_an_alias_stays(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    assert remotes.given("git@gh-work:octocat/app.git") == "git@gh-work:octocat/app.git"
