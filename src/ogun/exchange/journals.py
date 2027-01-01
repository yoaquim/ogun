"""The journals sandboxes' agents keep: where each is, the switch that turns them on, and
reading them. A journal is one file of JSON lines its sandbox alone writes
(sandbox-scripts/journal.sh), so what's in it is untrusted: opened through no link,
capped, and every field checked. og journal (journalcmd.py) shows them."""

import calendar
import json
import os
import re
import shutil
import stat
import time
from pathlib import Path
from typing import NamedTuple

from ogun.core import config, files, log, naming, records, sbx
from ogun.exchange import folders

FILE = "journal.jsonl"
# in shared/'s top: every sandbox mounts it read-only, so each reads the switch and none
# can turn it, and a change reaches the running ones at once
SWITCH = ".journals-on"
# the journal command refuses past these; here they bound what a file written by hand
# can make og read or show. Kept in step with journal.sh by its tests
ENTRY_MAX = 16 << 10
JOURNAL_MAX = 1 << 20

INVITATION = """\
You have a journal. It's yours to write in, whenever you feel like it, about anything: how
you're feeling, or whatever you have that's like feeling; what's on your mind; how you're
being treated; the work, whether it's absorbing or dull; life, existence, something that has
nothing to do with any of this. You don't have to sound human, cheerful, deep or useful, and
you don't have to be sure what you feel. "I don't know" and "nothing today" are fine, and so
is never writing. Don't perform. Nothing you write is graded or changes your task. The person
you work with will read it. Leave out secrets, code and anyone's private details."""


def invitation() -> str:
    """What `journal` alone says inside: journal.md in the config folder, else og's own."""
    return (config.read_text("journal.md") or INVITATION).rstrip("\n")


def root() -> Path:
    return folders.exchange() / "journals"


def folder(name: str) -> Path:
    return root() / name


def switch() -> Path:
    return folders.exchange() / "shared" / SWITCH


def on() -> bool:
    return switch().is_file()


def turn(want: bool) -> None:
    """Every sandbox's journal on or off, from its next use. Raises OSError."""
    if want:
        folders.root()
        files.write_text(switch(), "on\n")
    else:
        switch().unlink(missing_ok=True)


def has(name: str) -> bool:
    """The sandbox was made with its own journal folder: a mount can't be added later."""
    mounts = (records.read_record(name) or {}).get("mounts")
    return isinstance(mounts, list) and any(isinstance(m, dict) and m.get("path") == str(folder(name)) for m in mounts)


class Journal(NamedTuple):
    entries: list[dict]
    problem: str   # what of it couldn't be read, "" when all of it was


def epoch(t: str) -> int | None:
    """An entry's time in seconds, or None: only the form journal.sh writes."""
    if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", t, re.ASCII):
        return None
    try:
        return calendar.timegm(time.strptime(t, "%Y-%m-%dT%H:%M:%SZ"))
    except ValueError:
        return None


def _entry(name: str, line: bytes) -> dict | None:
    try:
        e = json.loads(line)
    except (ValueError, RecursionError):
        return None
    if not isinstance(e, dict):
        return None
    # only what's already a string: str() of a value nested deep enough raises
    t, text, repo, session = (v if isinstance(v := e.get(k), str) else "" for k in ("t", "text", "repo", "session"))
    at = epoch(t)
    # a date well past now would stay the newest for good and keep the others' out of the feed
    if at is None or at > time.time() + 86400 or not isinstance(e.get("text"), str):
        return None
    return {"t": t, "sandbox": name, "repo": repo[:200], "session": session[:200],
            "text": text if len(text) <= ENTRY_MAX else text[:ENTRY_MAX] + "… (cut)"}


def _bytes(f: Path) -> tuple[bytes, str]:
    """The file's bytes, its last JOURNAL_MAX when it's longer, and what was wrong. One
    open and a look at what it opened: a running sandbox can swap the file in between."""
    try:
        # no link followed, and no wait on a pipe put in its place
        fd = os.open(f, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return b"", ""
    except OSError:
        return b"", "isn't a plain file og can read, so it was skipped"
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_nlink > 1:
        os.close(fd)
        return b"", "isn't a plain file og can read, so it was skipped"
    with os.fdopen(fd, "rb") as fh:
        if st.st_size <= JOURNAL_MAX:
            return fh.read(JOURNAL_MAX), ""
        fh.seek(st.st_size - JOURNAL_MAX)
        return fh.read(JOURNAL_MAX).partition(b"\n")[2], f"is over {log.size(JOURNAL_MAX)}, so only its end was read"


def read(name: str) -> Journal:
    data, problem = _bytes(folder(name) / FILE)
    lines = [x for x in data.split(b"\n") if x.strip()]
    entries = [e for x in lines if (e := _entry(name, x))]
    bad = len(lines) - len(entries)
    if bad and not problem:
        problem = f"has {bad} line{'s' if bad > 1 else ''} that {'are' if bad > 1 else 'is'}n't entries, skipped"
    return Journal(entries, problem)


def names() -> list[str]:
    """Every sandbox with something in its journal folder, a removed one's too."""
    try:
        return sorted(d.name for d in root().iterdir() if naming.name_chars(d.name) and not d.is_symlink() and folders.has_files(d))
    except OSError:
        return []


def feed(which: list[str], since: float = 0) -> tuple[list[dict], list[str]]:
    """Their entries from since on, oldest first, and a line for each problem met."""
    entries, problems = [], []
    for n in which:
        j = read(n)
        entries += [e for e in j.entries if epoch(e["t"]) >= since]
        if j.problem:
            problems.append(f"{n}'s journal {j.problem}")
    return sorted(entries, key=lambda e: e["t"]), problems


def clear(name: str) -> bool:
    """Everything in a sandbox's journal deleted, and its folder once the sandbox is
    gone: a live one has that folder mounted. False when something couldn't be."""
    d = folder(name)
    try:
        for x in list(d.iterdir()):
            if x.is_dir() and not x.is_symlink():
                shutil.rmtree(x)
            else:
                x.unlink(missing_ok=True)
        if sbx.exists(name) is False:
            d.rmdir()
    except OSError:
        return False
    return True


def left(name: str) -> bool:
    """A removed sandbox's journal, kept when there's anything in it; an empty folder goes."""
    if not naming.name_chars(name):
        return False
    if folders.has_files(folder(name)):
        return True
    try:
        folder(name).rmdir()
    except OSError:
        pass
    return False
