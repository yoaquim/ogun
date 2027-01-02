"""The folder on this Mac a sandbox is for. `sbx ls`, read at its spaces, cuts a path at the
first one; og's record of the sandbox has it whole, so every command asks here."""

import glob
import os

from ogun.core import records, sbx


def whole(name: str, listed: str) -> str:
    """listed, as sbx's list gave it for sandbox name, whole; "" when og can't tell. Its
    record settles it. With none, a folder listed could be cut from leaves it open."""
    rec = (records.read_record(name) or {}).get("workspace")
    if isinstance(rec, str) and (rec == listed or (listed and rec.startswith(listed + " "))):
        return rec
    return "" if any(os.path.isdir(d) for d in glob.glob(glob.escape(listed) + " *")) else listed


def folder(name: str, listing: str) -> str:
    """The sandbox's folder by sbx's list: whole where og can tell, else as listed; "" when
    the list has none for it."""
    listed = sbx.workspace(name, listing)
    return listed and (whole(name, listed) or listed)
