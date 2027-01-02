"""The folder on this Mac a sandbox is for. `sbx ls`, read at its spaces, cuts a path at the
first one; og's record of the sandbox has it whole, so every command asks here."""

import glob
import os
import re

from ogun.core import records, sbx


def _recorded(name: str) -> str:
    ws = (records.read_record(name) or {}).get("workspace")
    return ws if isinstance(ws, str) else ""


def _shown(ws: str, name: str, listing: str) -> bool:
    """Whether ws is the first path in the sandbox's row, up to a comma, a gap or the row's
    end. The paths after it are only mounted too, and may be another repo's."""
    row = next((x for x in listing.splitlines() if x.split()[:1] == [name]), "")
    first = re.search(r"\s(/.*)", row)
    return bool(first and re.match(re.escape(ws) + r"(?=,|\s{2,}|\s*$)", first[1]))


def folder(name: str, listing: str) -> str:
    """The sandbox's folder by sbx's list, "" when the list has none for it. One with a space
    comes whole from its record, when the list shows that path: a record may be left from an
    earlier sandbox of the name, for another folder. Else the path as listed, maybe cut."""
    listed, ws = sbx.workspace(name, listing), _recorded(name)
    return ws if listed and ws.startswith(listed + " ") and _shown(ws, name, listing) else listed


def certain(name: str, ws: str) -> bool:
    """Whether ws, from folder(), is surely whole: its record says the same, or no folder is
    there that it could be cut from."""
    return ws == _recorded(name) or not any(os.path.isdir(d) for d in glob.glob(glob.escape(ws) + " *"))
