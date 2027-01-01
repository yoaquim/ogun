"""The `files` folder in og's config folder, copied into a sandbox's home: all/ into every
sandbox, repos/<owner>/<repo>/ into that repo's, whose own file wins. Copied, never
mounted, so a sandbox holds the files named for it and nothing that sits beside them.

What's sent is the bytes og checked, read once: the folder may be in a repo some sandbox
can write to, so a file is never read again after its check."""

import io
import os
import shutil
import stat
import tarfile
import tempfile
import time
from pathlib import Path
from typing import NamedTuple

from ogun.core import config, log, paths, sbx, settings
from ogun.secrets import sshkeys

SCRIPT = "copy-files.sh"
ALL, REPOS = "all", "repos"
SSH_CONFIG = ".ssh/config"
SSH_WRITES = (".ssh", ".config/git/config")   # where sandbox-ssh.sh writes, under the home
JUNK = ".DS_Store"   # Finder leaves one in any folder it opens
BESIDE = (ALL, REPOS, JUNK, ".git", ".gitignore", "README.md")   # what the folder's top may hold


class File(NamedTuple):
    data: bytes
    mode: int


Found = dict[str, tuple[str, File]]   # by path under the home: where it is, as the user named it, and the file


class Refused(Exception):
    """Nothing may be copied; the message names the file and says why."""


def _name(f: str | Path) -> str:
    return log.shown(log.path(f))


def _unread(f: str | Path, e: OSError) -> Refused:
    return Refused(f"{_name(f)} can't be read ({e.strerror or e})")


def _open(real: str, root: str) -> int:
    """A file under root opened a folder at a time, each from the one before and none through
    a link: a folder swapped for a link since its check is refused, not followed."""
    *folders, last = os.path.relpath(real, root).split(os.sep)
    at = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for name in folders:
            below = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=at)
            os.close(at)
            at = below
        return os.open(last, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=at)
    finally:
        os.close(at)


def _read(real: str, root: str, named: str) -> File:
    """A regular file's bytes and mode, from its real path under root; a pipe is never
    waited on."""
    try:
        with open(_open(real, root), "rb") as src:
            mode = os.fstat(src.fileno()).st_mode
            if not stat.S_ISREG(mode):
                raise Refused(f"{_name(named)} isn't a file or a folder")
            return File(src.read(), mode & 0o777)
    except OSError as e:
        raise _unread(named, e) from None


def _tree(top: str, root: str, above: tuple[str, ...] = ()) -> Found:
    """Every file under top ("" when top is one itself). A link is followed only to
    something else in the files folder (root, its real path)."""
    real = os.path.realpath(top)
    if not real.startswith(root + os.sep):
        raise Refused(f"{_name(top)} leads out of {_name(config.file('files'))} through a link, and only what's in that folder is copied")
    if not os.path.exists(real):
        raise Refused(f"{_name(top)} is a link to nothing")
    if not os.path.isdir(real):
        return {"": (top, _read(real, root, top))}
    if real in above:
        raise Refused(f"{_name(top)} is a link to a folder that holds it")
    try:
        names = sorted(os.listdir(real))
    except OSError as e:
        raise _unread(top, e) from None
    return {os.path.join(n, rel) if rel else n: got for n in names if n != JUNK
            for rel, got in _tree(os.path.join(top, n), root, (*above, real)).items()}


def _folder(top: Path, root: str) -> Found:
    """_tree of a folder that may not be there. One og can't reach isn't taken for absent: a
    file in its place, or in that of a folder above it, a link there to nothing, or a folder
    og may not look in."""
    f = config.file("files")
    for at in (*(u for u in reversed(top.parents) if f in u.parents), top):
        try:
            os.lstat(at)
        except FileNotFoundError:
            return {}
        except OSError as e:
            raise _unread(at, e) from None
        if at != top and not at.exists():
            raise Refused(f"{_name(at)} is a link to nothing")
        if at != top and not at.is_dir():
            raise Refused(f"{_name(at)} is not a folder")
    got = _tree(str(top), root)
    if "" in got:
        raise Refused(f"{_name(top)} is not a folder")
    return got


def _misplaced(f: Path, own: Path | None) -> None:
    """Said once: something at the folder's top og has no meaning for, and a folder named for
    the repo alone. That one is never guessed at: repos/acme holds the repos of acme, and
    a repo that is itself called acme would get them all."""
    for n in sorted(os.listdir(f)):
        if n not in BESIDE:
            config.once(f"files/{n}", f"{_name(f / n)} isn't copied: files go in {ALL}/, or in {REPOS}/<owner>/<repo>/ (docs/customize.md)")
    if own is not None and not os.path.lexists(own):
        bare = f / REPOS / own.name
        if own.name != own.parent.name and os.path.lexists(bare):
            config.once(f"files/{REPOS}/{own.name}", f"{_name(bare)} isn't copied: this repo's files go in {_name(own)}")


def _unprotected(files: Found) -> None:
    """Refused when one of them is a key protected_keys keeps out of sandboxes."""
    if not files or not any(p.is_file() for p in sshkeys.protected_keys()):
        return
    if shutil.which("ssh-keygen") is None:
        raise Refused("ssh-keygen isn't installed, so your files can't be checked for protected keys")
    kept = sshkeys.protected_fps()
    try:
        with tempfile.TemporaryDirectory() as t:
            for n, (rel, (named, file)) in enumerate(files.items()):
                # each in a folder of its own, as `key`: a Mac's disk takes .Key and .key for one
                # file, and one would be checked in the other's place. Its .pub goes beside it,
                # which is how ssh-keygen knows a locked key
                f = Path(t, str(n), "key")
                f.parent.mkdir(mode=0o700)
                f.write_bytes(file.data)
                if f"{rel}.pub" in files:
                    f.with_name("key.pub").write_bytes(files[f"{rel}.pub"][1].data)
                why = sshkeys.barred(str(f), kept)
                if why:
                    raise Refused(f"{_name(named)} {why}")
    except OSError as e:
        raise Refused(f"your files can't be checked for protected keys ({e.strerror or e})") from None


def _own(f: Path, ws: str) -> Path | None:
    """The folder of the repo at ws, in the files folder f; None when ws isn't a placed repo."""
    return f / REPOS / paths.org_from_path(ws) / os.path.basename(paths.real(ws)) if paths.placed(ws) else None


def over_ssh(ws: str) -> bool:
    """Whether a file for ws's sandbox may land on one og's ssh setup writes there."""
    f = config.file("files")
    return any(os.path.lexists(top / p) for top in (f / ALL, _own(f, ws)) if top for p in SSH_WRITES)


def plan(ws: str) -> dict[str, File]:
    """What goes into the home of a sandbox whose workspace is ws, by its path there; {} with
    no files folder. Raises Refused, and then none of it may go."""
    f = config.file("files")
    if not f.exists():
        return {}
    if not f.is_dir():
        raise Refused(f"{_name(f)} isn't a folder")
    # all/ alone would put everyone's file over the repo's own. Not a folder: sbx.workspace cuts
    # a path short at a space
    if not os.path.isdir(ws):
        raise Refused("og can't tell which repo this sandbox is for, so not which files it gets")
    root = os.path.realpath(f)
    own = _own(f, ws)
    try:
        _misplaced(f, own)
    except OSError as e:
        raise _unread(f, e) from None
    files = _folder(f / ALL, root)
    for rel, got in (_folder(own, root) if own else {}).items():
        # the repo's own wins outright: where one has a file and the other a folder, both can't land
        files = {r: x for r, x in files.items() if not (r == rel or r.startswith(rel + "/") or rel.startswith(r + "/"))}
        files[rel] = got
    if SSH_CONFIG in files and sshkeys.login_key():
        # og's ssh setup would set it aside and write its own, one more copy at every attach
        named, _ = files.pop(SSH_CONFIG)
        config.once(f"files {SSH_CONFIG}", f"{_name(named)} isn't copied: og writes that file itself, for the keys in {_name(sshkeys.keys_dir())}")
    _unprotected(files)
    return {rel: file for rel, (_, file) in files.items()}


def check(ws: str) -> bool:
    """Whether a create from ws could copy its files, asked before anything is made."""
    try:
        plan(ws)
    except Refused as e:
        log.err(f"og: {e}; nothing was made")
        return False
    return True


def archive(files: dict[str, File]) -> bytes:
    """A tar of the files alone: a folder in it would replace a link to one inside."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as t:
        for rel, file in files.items():
            m = tarfile.TarInfo(rel)
            m.size, m.mode, m.mtime = len(file.data), file.mode, int(time.time())
            t.addfile(m, io.BytesIO(file.data))
    return out.getvalue()


def copy(sb: str, ws: str, say: bool = False) -> bool:
    """The files put in the sandbox's home, and this Mac's profile name in
    ~/.config/sbx/og-profile there, which goes in even when the files are refused: the
    provision command may run next. False (said) when they didn't all land."""
    try:
        files, ok = plan(ws), True
    except Refused as e:
        log.warn(f"  {log.WARNING} {e}; nothing was copied")
        files, ok = {}, False
    p = sbx.run("exec", "-i", sb, "bash", "-c", (paths.SCRIPTS / SCRIPT).read_text(), SCRIPT, settings.profile(),
                input=archive(files), wait="copying your files in")
    if p.returncode:
        what = f"copy every file from {_name(config.file('files'))} into {sb}" if files else f"write this Mac's profile name in {sb}"
        log.warn(f"  {log.WARNING} couldn't {what}; to try again, run:", fix=log.cmd(f"og {sb} --sync"))
        sbx.said(p)
        return False
    if say and files:
        log.note(f"{len(files)} file{'' if len(files) == 1 else 's'} copied from {_name(config.file('files'))}")
    return ok
