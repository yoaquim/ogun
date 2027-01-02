"""A new sandbox's repo, cloned inside it from its remote, so nothing in the repo's folder on
the Mac is there but what is in git: a git-ignored .env isn't. sbx needs a folder as the
workspace all the same, so og makes an empty one for each sandbox, in its own state folder."""

import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import NamedTuple

from ogun.core import log, paths, records, sbx, workspaces
from ogun.sandbox import init

SCRIPT = "clone-repo.sh"
SANDBOX_HOME = "/home/agent"   # the sandbox user's home, the same in every image


class Source(NamedTuple):
    """What to clone: the remote, its address, where it goes inside, the Mac's other
    addresses for it, each (url or pushurl, remote, address), and who commits there, "" when
    the Mac's git doesn't say."""
    remote: str
    url: str
    path: str
    more: list[tuple[str, str, str]]
    name: str = ""
    email: str = ""


def _reachable(url: str) -> bool:
    """An address on a server: scheme://… or host:path. A folder on the Mac isn't in the sandbox."""
    if re.match(r"[A-Za-z][A-Za-z0-9+.-]*://", url):
        return not url.lower().startswith("file:")
    return bool(re.match(r"[^/:-][^/:]*:(?!:)", url))


def _bare(url: str) -> str:
    """The address without the user or token an http one may hold: the sandbox would read it."""
    return re.sub(r"^(https?://)[^/@]*@", r"\1", url, flags=re.I)


def _github_alias(url: str) -> str:
    """An ssh address whose host is a name for GitHub in the Mac's ssh config (one per account,
    say) as GitHub's own, since the name means nothing inside. Another server's stays as git
    has it: what its template sets up goes by that."""
    m = re.fullmatch(r"ssh://(?:[^/@]+@)?([^/:]+)(?::\d+)?/(.+)", url) or re.fullmatch(r"(?:[^/@:]+@)?([^/:@]+):(?!//)(.+)", url)
    if not m or m[1].lower() == "github.com":
        return url
    try:
        p = subprocess.run(["ssh", "-G", "--", m[1]], capture_output=True, text=True)
    except OSError:
        return url
    host = next((x.split()[-1].lower() for x in p.stdout.splitlines() if x.startswith("hostname ")), "")
    return f"git@github.com:{m[2].lstrip('/')}" if host in ("github.com", "ssh.github.com") else url


def _given(url: str) -> str:
    return _github_alias(_bare(url))


def _lines(d: str, *args: str) -> list[str]:
    p = init.run_git(d, *args)
    return p.stdout.splitlines() if p.returncode == 0 else []


def source(d: str) -> Source | None:
    """What a sandbox for d clones: origin, else its first remote on a server; None with none.
    git gives each address as it uses it, a shorthand in the Mac's own config written out."""
    top = "".join(_lines(d, "rev-parse", "--show-toplevel"))
    urls = {r: [_given(u) for u in _lines(d, "remote", "get-url", "--all", r) if _reachable(u)] for r in _lines(d, "remote")}
    urls = {r: us for r, us in urls.items() if us}
    if not top or not urls:
        return None
    main = "origin" if "origin" in urls else next(iter(urls))
    more = [("url", r, u) for r, us in urls.items() for u in (us[1:] if r == main else us)]
    for r, us in urls.items():
        push = [_given(u) for u in _lines(d, "remote", "get-url", "--push", "--all", r)]
        more += [("pushurl", r, u) for u in push if push != us]
    at = os.path.join(SANDBOX_HOME, os.path.basename(paths.projects().rstrip("/")), os.path.basename(top))
    who = ("".join(_lines(d, "config", "--get", f"user.{k}")) for k in ("name", "email"))
    return Source(main, urls[main][0], at, more, *who)


def warn_unpushed(d: str) -> None:
    """Commits on the Mac that no remote has, as last fetched or pushed: a clone won't have them."""
    n = int("".join(_lines(d, "rev-list", "--count", "HEAD", "--branches", "--not", "--remotes")) or 0)
    if n:
        it = "it" if n == 1 else "them"
        log.warn(f"  {log.WARNING} {n} commit{' here is' if n == 1 else 's here are'} on no remote, so the sandbox's clone "
                 f"won't have {it}; push first to have {it} inside", err=True)


def clone(sb: str, src: Source) -> bool:
    """The repo cloned inside the sandbox, with what it has by then: its GitHub token, its
    secret grants, its egress. Git's own reason is said when it fails."""
    from ogun.sandbox import base
    log.step(f"clone {log.shown(src.url)} into {src.path}, at its default branch")
    ssh = not re.match(r"https?://", src.url, re.I) and not re.match(r"(ssh://)?git@github\.com[:/]", src.url)
    if ssh and not base.ssh_keys(sb):
        return False
    # sbx takes the name and email from the workspace's git config, and an empty folder has none
    who = [("user", k, v) for k, v in (("name", src.name), ("email", src.email)) if v]
    p = sbx.run("exec", sb, "bash", "-lc", (paths.SCRIPTS / SCRIPT).read_text(), SCRIPT, src.path, src.remote, src.url,
                *(x for m in [*src.more, *who] for x in m), wait="cloning the repo")
    if p.returncode:
        log.err(f"og: couldn't clone {log.shown(src.url)} inside '{sb}':")
        sbx.said(p)
        if ssh:
            log.note("og sets ssh up for GitHub only: for another server, its template has to, or use an https address", err=True)
        return False
    for line in (p.stdout or "").splitlines():
        log.note(log.shown(line))
    return True


# ── the empty folder sbx gets as the workspace ──

def env_file(empty: str) -> Path:
    """The sandbox's environment file: beside its empty folder, as one in it would be inside."""
    return Path(f"{empty}.sbxenv.yaml")


def make_empty(name: str) -> str:
    """A new empty folder for the sandbox, "" when it can't be made (said). Never one used
    before: sbx lists it, and og knows by it which record is this sandbox's."""
    home = workspaces.empties()
    try:
        home.mkdir(0o700, parents=True, exist_ok=True)
        d = tempfile.mkdtemp(prefix=f"{name}.", dir=home)
        os.chmod(d, 0o755)   # the sandbox's own user reads it
    except OSError as e:
        log.err(f"og: couldn't make an empty folder in {log.path(home)} for '{name}': {e.strerror}")
        return ""
    return d


def discard(empty: str) -> None:
    """An empty folder gone, with its environment file. One that has something in it by now
    is kept, and said."""
    if os.path.dirname(empty) != str(workspaces.empties()) or os.path.basename(empty) in ("", ".", ".."):
        return
    env_file(empty).unlink(missing_ok=True)
    try:
        os.rmdir(empty)
    except FileNotFoundError:
        return
    except OSError:
        log.warn(f"  {log.WARNING} kept {log.path(empty)}, the sandbox's empty folder: something was written in it", err=True)


def drop_empty(name: str) -> None:
    """The recorded sandbox's empty folder gone, once the sandbox is."""
    empty = (records.read_record(name) or {}).get("empty")
    if isinstance(empty, str):
        discard(empty)
