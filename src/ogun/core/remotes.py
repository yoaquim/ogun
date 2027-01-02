"""A git remote's address as a sandbox is given it. The clone inside and the rules for what
it may push to both go by this, so a repo that clones can be pushed to."""

import re
import subprocess


def _bare(url: str) -> str:
    """The address without the user or token an http one may hold: the sandbox would read it."""
    return re.sub(r"^(https?://)[^/@]*@", r"\1", url, flags=re.I)


def _real_host(host: str) -> str:
    """What the Mac's ssh config says the host is, "" when ssh can't be asked."""
    try:
        p = subprocess.run(["ssh", "-G", "--", host], capture_output=True, text=True)
    except OSError:
        return ""
    return next((x.split()[-1].lower() for x in p.stdout.splitlines() if x.startswith("hostname ")), "")


def _github_ssh(url: str) -> str:
    """Any ssh address of GitHub's as git@github.com:…, the one the clone takes over HTTPS: with
    another user or a port, or by a name for it in the Mac's ssh config (one per account, say),
    which means nothing inside. Another server's stays as git has it: what its template sets
    up goes by that."""
    m = re.fullmatch(r"ssh://(?:[^/@]+@)?([^/:]+)(?::\d+)?/(.+)", url) or re.fullmatch(r"(?:[^/@:]+@)?([^/:@]+):(?!//)(.+)", url)
    if not m or (m[1].lower() != "github.com" and _real_host(m[1]) not in ("github.com", "ssh.github.com")):
        return url
    return f"git@github.com:{m[2].lstrip('/')}"


def given(url: str) -> str:
    return _github_ssh(_bare(url))
