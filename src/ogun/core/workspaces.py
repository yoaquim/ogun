"""The folder on this Mac a sandbox is for, and its checkout inside. `sbx ls`, read at its
spaces, cuts a path at the first one; og's record of the sandbox has it whole, so every
command asks here. A sandbox whose repo is cloned inside mounts only an empty folder og made
for it, which is all sbx lists: the record alone says which repo it is for."""

import glob
import os
import re
from pathlib import Path

from ogun.core import paths, records, sbx


def empties() -> Path:
    """Where og makes the empty folder each sandbox with a clone has as its workspace: the
    real path, as sbx lists it."""
    return Path(os.path.realpath(paths.state_dir() / "workspaces"))


def _said(name: str, key: str) -> str:
    v = (records.read_record(name) or {}).get(key)
    return v if isinstance(v, str) else ""


def _listed(name: str, listing: str) -> str:
    """The sandbox's row from its first path on. The paths after that one are only mounted
    too, and may be another repo's."""
    row = next((x for x in listing.splitlines() if x.split()[:1] == [name]), "")
    first = re.search(r"\s(/.*)", row)
    return first[1] if first else ""


def _shown(ws: str, name: str, listing: str) -> bool:
    """Whether ws is the first path in the sandbox's row, up to a comma, a gap or the row's end."""
    return bool(re.match(re.escape(ws) + r"(?=,|\s{2,}|\s*$)", _listed(name, listing)))


def _cloned(name: str, listing: str) -> bool:
    """Whether the sandbox listed is the one its record says was made with a clone. Each has
    an empty folder of its own, so a record an earlier sandbox of the name left never fits."""
    empty = _said(name, "empty")
    return bool(empty) and _shown(empty, name, listing)


def folder(name: str, listing: str) -> str:
    """The sandbox's folder on this Mac by sbx's list, "" when the list has none for it. One
    with a space comes whole from its record, when the list shows that path: a record may be
    left from an earlier sandbox of the name, for another folder. Else the path as listed,
    maybe cut. With its repo cloned inside, the record's; an empty folder of og's that no
    record fits is "", as nothing says which repo it is for."""
    ws = _said(name, "workspace")
    if _cloned(name, listing):
        return ws
    if _listed(name, listing).startswith(f"{empties()}/"):
        return ""
    listed = sbx.workspace(name, listing)
    return ws if listed and ws.startswith(listed + " ") and _shown(ws, name, listing) else listed


def inside(name: str, listing: str) -> str:
    """Where the sandbox's checkout is inside it: its clone, or the folder sbx mounts at its
    own path. "" when that isn't known."""
    if not _cloned(name, listing):
        return folder(name, listing)
    clones = (records.read_record(name) or {}).get("clones")
    first = clones[0] if isinstance(clones, list) and clones else None
    at = first.get("path") if isinstance(first, dict) else None
    return at if isinstance(at, str) and at.startswith("/") else ""


def certain(name: str, ws: str) -> bool:
    """Whether ws, from folder(), is surely whole: its record says the same, or no folder is
    there that it could be cut from."""
    return ws == _said(name, "workspace") or not any(os.path.isdir(d) for d in glob.glob(glob.escape(ws) + " *"))
