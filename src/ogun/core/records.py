"""A sandbox's record: what it was created with, and whose GitHub token it holds,
from which 1Password item. The secret grants are applied and revoked from it
(grants.py), and attach trusts it for the token's owner (github.py), so a change
here deserves a secrets review.

One made outside og has no create record. Given a token, it gets a minimal one,
marked so: og never checked its template or mounts, so to everything but the
token it still has none."""

import contextlib
import errno
import fcntl
import json
import os
from collections.abc import Iterator
from pathlib import Path

from ogun.core import files, naming, paths


def records_dir() -> Path:
    """Where og keeps each sandbox's record: its state dir."""
    return paths.state_dir() / "sandboxes"


def record_file(name: str) -> Path:
    """A sandbox's record."""
    return records_dir() / f"{name}.json"


def _load(name: str) -> dict | None:
    try:
        r = json.loads(record_file(name).read_text())
    except (OSError, ValueError):
        return None
    return r if isinstance(r, dict) else None


def read_record(name: str) -> dict | None:
    """A sandbox's create record, or None when it's missing, unreadable or minimal."""
    r = _load(name)
    return None if r is None or r.get("minimal") else r


def has_create_record(name: str) -> bool:
    """Whether there is one, readable or not."""
    return record_file(name).is_file() and not (_load(name) or {}).get("minimal")


def unreadable(name: str) -> bool:
    """A record is there and og can't read it, so nothing may be saved over it."""
    return os.path.lexists(record_file(name)) and _load(name) is None


@contextlib.contextmanager
def _held() -> Iterator[None]:
    """The records to this og alone, from the read to the save: another run on the same
    sandbox would otherwise put back the token owner it read before this one's change."""
    d = records_dir()
    d.mkdir(0o700, parents=True, exist_ok=True)
    with open(d.with_name("sandboxes.lock"), "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def _save(name: str, rec: dict) -> None:
    files.write_json(record_file(name), rec, private=True)


def create(name: str, rec: dict) -> None:
    """A new sandbox's create record, in place of any an earlier one of its name left.
    Raises OSError."""
    with _held():
        os.chmod(records_dir(), 0o700)   # one made before og kept it private
        _save(name, rec)


def update(name: str, **fields) -> None:
    """These fields of a create record set, the others as the file has them by now.
    Raises OSError, also when there's no create record to read."""
    with _held():
        r = read_record(name)
        if r is None:
            raise OSError(errno.ENOENT, "no readable create record", str(record_file(name)))
        _save(name, {**r, **fields})


# ── the GitHub token's owner and item ──

def token(name: str) -> tuple[str, str]:
    """(owner, item) of the token og last set for a sandbox, "" for what isn't known."""
    t = (_load(name) or {}).get("token")
    owner, item = (t.get("owner"), t.get("item")) if isinstance(t, dict) else ("", "")
    return owner if isinstance(owner, str) else "", item if isinstance(item, str) else ""


def _with_token(name: str, tok: dict) -> None:
    """tok in the sandbox's record, or in a minimal one. The caller holds the records."""
    if unreadable(name):
        raise OSError(errno.EINVAL, "unreadable record", str(record_file(name)))
    _save(name, {**(_load(name) or {"version": 1, "sandbox": name, "minimal": True}), "token": tok})


def record_token(name: str, owner: str, item: str) -> None:
    """Whose token a sandbox holds now, and the item that filled it. Raises OSError."""
    with _held():
        _with_token(name, {"owner": owner, "item": item})


_NOTES = ("owner", "item")


def _notes_dir() -> Path:
    return paths.state_dir() / "tokens"


def notes(name: str) -> list[Path]:
    """The note files an earlier og kept a sandbox's token owner and item in."""
    return [f for f in (_notes_dir() / f"{name}.{kind}" for kind in _NOTES) if os.path.lexists(f)]


def fold_notes() -> None:
    """Every note moved into its sandbox's record. A record that holds a token is newer
    than its notes, so they only go: an item added to another owner would name a pair og
    never set. Notes that can't be read or saved stay for the next run."""
    found = {f.stem for kind in _NOTES for f in _notes_dir().glob(f"*.{kind}")}
    for name in sorted(n for n in found if naming.name_chars(n)):
        with contextlib.suppress(OSError), _held():
            _fold(name)


def _fold(name: str) -> None:
    its = notes(name)
    tok = {f.suffix[1:]: v for f in its if (v := f.read_text(errors="replace").strip())}
    if unreadable(name):
        return
    if tok and "token" not in (_load(name) or {}):
        _with_token(name, tok)
    for f in its:
        f.unlink(missing_ok=True)
