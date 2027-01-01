"""`og journal`: the sandboxes' journals (journals.py) as one feed, exported to a file,
removed, and turned on or off."""

import json
import os
import re
import sys
import time

from ogun.core import boxes, log, naming, sbx
from ogun.exchange import journals, screen

USAGE = ("[<name>] [--since <date>] [-n <count>] [--json] | export [<name>] [--since <date>] [--format md|json] "
         "| rm <name> | on | off | status")
HELP = dict(
    about="What each sandbox's agent wrote in its journal, if it felt like it. Off until og journal on.",
    forms=[
        ("og journal [<name>]", "the newest 20 entries, newest last: every sandbox's, or one's"),
        ("og journal --since <date>", "from that day on (2026-12-31)"),
        ("og journal -n <count>", "the newest <count>; 0 for all of them"),
        ("og journal --json", "the same, as JSON, for scripts"),
        ("og journal export [<name>]", "every entry in one file in ~/Downloads (take_dest), oldest first; --since, --format md|json"),
        ("og journal rm <name>", "delete one sandbox's journal, after asking"),
        ("og journal on | off", "for every sandbox on this Mac, running ones included; off keeps what's written"),
        ("og journal status", "on or off, and which sandboxes were made too early to have one"),
    ],
    notes=["An entry is what an agent wrote, not proof of what it felt. og rm keeps a sandbox's entries."],
    examples=["og journal", "og journal cub --since 2026-12-01", "og journal export --format json"],
)


def usage(problem: str = "", err: bool = True) -> None:
    boxes.usage("journal", USAGE, problem=problem, err=err, **HELP)


class Wrong(Exception):
    """A call og journal doesn't take; the message says why."""


def _options(args: list[str], takes: tuple[str, ...]) -> dict:
    """A name and the options given, each checked."""
    o, rest = {"name": "", "since": 0.0, "n": 20, "json": False, "format": "md"}, list(args)
    while rest:
        a = rest.pop(0)
        if not a.startswith("-"):
            if o["name"]:
                raise Wrong("og journal takes one sandbox name")
            o["name"] = a
        elif a not in takes:
            raise Wrong(f"og journal has no option {a} here")
        elif a == "--json":
            o["json"] = True
        elif not rest:
            raise Wrong(f"{a} needs a value")
        else:
            v = rest.pop(0)
            if a == "--since":
                o["since"] = _day(v)
            elif a == "-n":
                if not re.fullmatch(r"[0-9]{1,9}", v):
                    raise Wrong("-n needs a count: a number, 0 for all")
                o["n"] = int(v)
            elif v not in ("md", "json"):
                raise Wrong("--format is md or json")
            else:
                o["format"] = v
    return o


def _day(v: str) -> float:
    """The start of a day here, in seconds."""
    try:
        return time.mktime(time.strptime(v, "%Y-%m-%d"))
    except (ValueError, OverflowError):
        raise Wrong("--since needs a day, as 2026-12-31") from None


def _found(name: str) -> bool:
    """There's a journal by that name; what's wrong is said when not."""
    if not naming.name_chars(name):
        naming.bad_name("journal", name)
        return False
    if name not in journals.names():
        log.err(f"og journal: no journal with entries for '{name}'")
        return False
    return True


def _entries(o: dict) -> list[dict] | None:
    """The entries asked for, each problem said on stderr; None when the name has none."""
    if o["name"] and not _found(o["name"]):
        return None
    entries, problems = journals.feed([o["name"]] if o["name"] else journals.names(), o["since"])
    for p in problems:
        log.warn(f"  {log.WARNING} {p}", err=True)
    return entries


def _head(e: dict) -> str:
    return " · ".join(screen.shown(x) for x in (log.when(journals.epoch(e["t"])), e["sandbox"], e["repo"]) if x)


def _lines(e: dict) -> list[str]:
    return [screen.shown(x.expandtabs(4)) for x in e["text"].split("\n")]


def _json(entries: list[dict]) -> str:
    # ASCII: a control character JSON would otherwise pass as it is never reaches a terminal
    return json.dumps(entries, indent=2)


def show(args: list[str]) -> int:
    o = _options(args, ("--since", "-n", "--json"))
    entries = _entries(o)
    if entries is None:
        return 1
    entries = entries[-o["n"]:] if o["n"] else entries
    if o["json"]:
        print(_json(entries))
        return 0
    if not entries:
        log.info("no entries" + ("" if journals.on() else f"; journals are off, and {log.cmd('og journal on')} turns them on"))
    for e in entries:
        log.section(_head(e))
        for line in _lines(e):
            log.info(f"  {line}", clock="")
    return 0


def _markdown(entries: list[dict]) -> str:
    """Each entry a heading and a quote. [ and < are escaped: an entry can't make the page
    load an image (a request to a host its sandbox can't reach) or forge another entry."""
    out = ["# Journals", "", "What agents wrote, not proof of what they felt.", ""]
    for e in entries:
        out += [f"## {_safe(_head(e))}", "", *(f"> {_safe(x)}".rstrip() for x in _lines(e)), ""]
    return "\n".join(out)


def _safe(s: str) -> str:
    return re.sub(r"([\\\[<])", r"\\\1", s)


def export(args: list[str]) -> int:
    o = _options(args, ("--since", "--format"))
    entries = _entries(o)
    if entries is None:
        return 1
    if not entries:
        log.info("no entries to export")
        return 0
    text = _json(entries) + "\n" if o["format"] == "json" else _markdown(entries)
    d = screen.take_dest()
    base = "-".join(x for x in ("og-journal", o["name"], time.strftime("%Y-%m-%d")) if x) + f".{o['format']}"
    try:
        d.mkdir(parents=True, exist_ok=True)
        f = d / screen.dedupe(d, base)
        with open(os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as out:
            out.write(text)
    except OSError as e:
        log.err(f"og journal: couldn't write the export in {log.path(d)}: {e.strerror}")
        return 1
    log.ok(f"exported {_count(len(entries))}", log.path(f))
    return 0


def _count(n: int) -> str:
    return f"{n} {'entry' if n == 1 else 'entries'}"


def rm(args: list[str]) -> int:
    name = _options(args, ())["name"]
    if not name:
        raise Wrong("og journal rm needs a sandbox name")
    if not _found(name):
        return 1
    if not sys.stdin.isatty():
        log.err("og journal rm: no terminal to ask at, so nothing was removed")
        return 1
    n = len(journals.read(name).entries)
    try:
        answer = input(f"delete {name}'s journal ({_count(n)}) for good? [y/N] ")
    except EOFError:
        answer = ""
    if answer.strip().lower() not in ("y", "yes"):
        log.info("nothing removed")
        return 1
    if not journals.clear(name):
        log.err(f"og journal rm: couldn't remove all of {log.path(journals.folder(name))}")
        return 1
    log.ok(f"removed {name}'s journal")
    log.record(f"removed {name}'s journal ({_count(n)})")
    return 0


def turn(want: bool) -> int:
    word = "on" if want else "off"
    try:
        journals.turn(want)
    except OSError as e:
        log.err(f"og journal: couldn't turn journals {word}: {e.strerror}")
        return 1
    log.ok(f"journals are {word}", "every sandbox on this Mac; og journal status lists any made too early" if want
           else "what's written stays")
    log.record(f"journals turned {word}")
    return 0


def status() -> int:
    log.info(f"journals are {'on' if journals.on() else 'off'}")
    listing = sbx.ls()
    if listing is None:
        log.err("og journal: sbx ls failed, so og can't tell which sandboxes have a journal")
        return 1
    early = [n for n in sbx.names(listing) if not journals.has(n)]
    if early:
        log.note(f"made too early to have one (og rm, then og, makes it again with one): {', '.join(screen.shown(n) for n in early)}")
    return 0


def journal(args: list[str]) -> int:
    sub, rest = (args[0], args[1:]) if args else ("", [])
    try:
        if sub in ("on", "off", "status"):
            if rest:
                raise Wrong(f"og journal {sub} takes nothing after it")
            return status() if sub == "status" else turn(sub == "on")
        return export(rest) if sub == "export" else rm(rest) if sub == "rm" else show(args)
    except Wrong as e:
        usage(str(e))
        return 1
