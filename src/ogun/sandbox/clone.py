"""A new sandbox's repo, cloned inside it from its remote, so nothing in the repo's folder on
the Mac is there but what is in git: a git-ignored .env isn't. sbx needs a folder as the
workspace all the same, so og makes an empty one for each sandbox, in its own state folder."""

import os
import re
import tempfile
from pathlib import Path
from typing import NamedTuple

from ogun.core import log, paths, records, remotes, sbx, workspaces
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


# the Mac's own name for itself, which inside is the sandbox
_LOOPBACK = re.compile(r"(?:[a-z][a-z0-9+.-]*://)?(?:[^/@]*@)?(?:localhost|127(?:\.\d+){3}|\[::1\])(?=[:/]|$)", re.I)


def _reachable(url: str) -> bool:
    """An address on a server git reaches by itself: scheme://… or host:path. A folder on the Mac
    isn't in the sandbox, nor a server there, nor the helper any other scheme needs."""
    if _LOOPBACK.match(url):
        return False
    if scheme := re.match(r"([A-Za-z][A-Za-z0-9+.-]*)://", url):
        return scheme[1].lower() in ("https", "http", "ssh", "git")
    return bool(re.match(r"[^/:-][^/:]*:(?!:)", url))


def _mac_only(url: str) -> bool:
    """A push address that is a folder on the Mac, or a server there. A word such as no-push isn't one."""
    return not _reachable(url) and ("/" in url or url.startswith(("~", ".")) or bool(_LOOPBACK.match(url)))


def _lines(d: str, *args: str) -> list[str]:
    p = init.run_git(d, *args)
    return p.stdout.splitlines() if p.returncode == 0 else []


def _remotes(d: str) -> dict[str, list[str]]:
    """Each remote's addresses as a sandbox is given them, without those sbx adds: for a sandbox
    with its own clone of this folder, a git daemon on the Mac that runs while it does."""
    said = {r: [remotes.given(u) for u in _lines(d, "remote", "get-url", "--all", r)] for r in _lines(d, "remote")}
    return {r: us for r, us in said.items() if not (r.startswith("sandbox-") and us and all(u.startswith("git://") for u in us))}


def source(d: str) -> Source | None:
    """What a sandbox for d clones: origin, else its first remote on a server; None with none.
    git gives each address as it uses it, a shorthand in the Mac's own config written out."""
    top = "".join(_lines(d, "rev-parse", "--show-toplevel"))
    said = _remotes(d)
    urls = {r: on for r, us in said.items() if (on := [u for u in us if _reachable(u)])}
    if not top or not urls:
        return None
    main = "origin" if "origin" in urls else next(iter(urls))
    more = [("url", r, u) for r, us in urls.items() for u in (us[1:] if r == main else us)]
    for r in urls:
        push = [remotes.given(u) for u in _lines(d, "remote", "get-url", "--push", "--all", r)]
        if push != said[r]:
            # one that pushes only to the Mac keeps that: with none, git would push to its server
            more += [("pushurl", r, u) for u in [x for x in push if not _mac_only(x)] or push]
    at = os.path.join(SANDBOX_HOME, os.path.basename(paths.projects().rstrip("/")), os.path.basename(top))
    who = ("".join(_lines(d, "config", "--get", f"user.{k}")) for k in ("name", "email"))
    return Source(main, urls[main][0], at, more, *who)


def warn_mounted(d: str) -> None:
    """A repo with a remote, none of them one to clone from: said, as its folder is mounted after all."""
    if _remotes(d):
        log.warn(f"  {log.WARNING} og can't clone this repo's remote inside, so its folder is mounted: files git ignores, "
                 "like a .env, can be read in the sandbox", err=True)


def warn_unpushed(d: str) -> None:
    """Commits on the Mac that no remote has, as last fetched or pushed: a clone won't have them."""
    on = [f"--remotes={r}" for r in _remotes(d)]
    n = int("".join(_lines(d, "rev-list", "--count", "HEAD", "--branches", "--not", *on)) or 0)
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


def made_on(name: str, empty: str) -> bool:
    """After a create that stopped or failed: whether sbx made the sandbox all the same, by its empty
    folder, which no other has. If not, the folder goes; when sbx doesn't say, it stays."""
    listing = sbx.ls()
    if listing is None:
        log.warn(f"  {log.WARNING} sbx ls didn't answer, so '{name}' may have been made; if og ls shows it, remove it:",
                 fix=log.cmd(f"og rm {name}"), err=True)
        return False
    if workspaces.shown(empty, name, listing):
        return True
    discard(empty)
    return False


def drop_empty(name: str) -> None:
    """The recorded sandbox's empty folder gone, once the sandbox is."""
    empty = (records.read_record(name) or {}).get("empty")
    if isinstance(empty, str):
        discard(empty)
