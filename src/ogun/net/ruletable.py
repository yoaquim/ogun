"""sbx's network rules as og reads and changes them: the rules sbx lists (`sbx policy ls
--json`), what a rule covers and narrows, removing one, and sbx calls whose failure is said."""

import fnmatch
import json
import re
import shlex
import subprocess

from ogun.core import log, sbx
from ogun.core.log import shown


def sbx_said(p: subprocess.CompletedProcess) -> None:
    """The last lines sbx printed, as notes under og's own line about its failure."""
    for line in sbx.tail(p):
        log.note(shown(line.strip()), err=True)


def run_quiet(cmd: str, what: str, *args: str) -> bool:
    """Run `sbx <args>` with og's own line in place of sbx's; a failure is og's
    error, with what sbx said under it."""
    p = sbx.run(*args, wait=what)
    if p.returncode == 0:
        return True
    log.err(f"og {cmd}: {what} failed (exit {p.returncode})")
    sbx_said(p)
    return False


def _failed(p: subprocess.CompletedProcess, what: str) -> None:
    log.warn(f"  {log.WARNING} {what} failed (exit {p.returncode})", err=True)
    sbx_said(p)


def allow_twice(*args: str) -> bool:
    """One rule, tried again once if sbx refuses it (a daemon mid-restart), the
    second failure shown."""
    p = sbx.run(*args)
    if p.returncode:
        p = sbx.run(*args)
    if p.returncode:
        _failed(p, "sbx " + " ".join(args))
    return p.returncode == 0


# ── sbx's rules ──

_DECISIONS = ("allow", "deny")
_FALLBACK = "default-deny-all"


def _strings(v: object) -> bool:
    return isinstance(v, list) and bool(v) and all(isinstance(x, str) and x for x in v)


def _rule(raw: object) -> dict | bool | None:
    """One rule of sbx's JSON as og holds it; None for one of a type og doesn't read
    (a filesystem rule); False for one og can't place."""
    if not isinstance(raw, dict):
        return False
    id_, scope, type_, decision = (raw.get(k) for k in ("id", "applies_to", "resource_type", "decision"))
    prov = raw.get("provenance", {})   # sbx's own last rule, the deny of everything else, has none
    if not (all(isinstance(x, str) and x for x in (id_, scope, type_, decision)) and _strings(raw.get("resources"))
            and isinstance(prov, dict) and isinstance(prov.get("created_via", "-"), str)
            and (scope == "all" or scope.startswith("sandbox:")) and decision in _DECISIONS):
        return False
    # sbx's own deny when no rule decides: any allow wins over it, so it is no block of yours
    if type_ not in ("network", "http") or (id_ == _FALLBACK and "provenance" not in raw):
        return None
    method = path = "-"
    if type_ == "http":
        targets = raw.get("http_targets")
        if not (_strings(raw.get("methods")) and isinstance(targets, list) and targets
                and all(isinstance(t, dict) and isinstance(t.get("path"), str) and t["path"] for t in targets)):
            return False
        # og sets a rule with one path, and removes or sets it again by that one
        paths = {t["path"] for t in targets}
        if len(paths) != 1:
            return False
        method, path = ",".join(raw["methods"]), paths.pop()
    return {"scope": scope, "via": prov.get("created_via", "-"), "id": id_, "type": type_, "method": method, "path": path,
            "decision": decision, "res": list(raw["resources"])}


def read_rules() -> list[dict] | None:
    """Every network rule sbx lists (`policy ls --json`): of type network (a host)
    or http (a host limited to a method and a path: a read-only allow, a push),
    with its id, scope (all or sandbox:<name>), how it came (default, provisioned
    with the sandbox's kit, added, approval), decision, method, path and resources;
    None when sbx didn't answer or what it printed can't be placed. sbx's JSON, never
    the table it prints for a reader, whose columns and lines it changes. Output that
    isn't that JSON, or one rule without a field og reads or with one of another kind,
    is rules og can't read, never an empty list, which would read as no rule at all.
    Only no output, or an empty list of rules, is no rules."""
    p = sbx.run("policy", "ls", "--json")
    if p.returncode != 0:
        return None
    if not (p.stdout or "").strip():
        return []
    try:
        got = json.loads(p.stdout)
    except ValueError:
        return None
    if not (isinstance(got, dict) and isinstance(got.get("rules"), list)):
        return None
    out = [_rule(raw) for raw in got["rules"]]
    if any(r is False for r in out):
        return None
    return [r for r in out if r]


def rm_cmd(who: str, res: str) -> str:
    """The og net --rm line that removes a rule, for a message."""
    return log.cmd(f"og net {who} {shlex.quote(res)} --rm")


def _name(pattern: str) -> str:
    """A host or pattern as it is compared: lowercase, its scheme, a trailing slash and a port off."""
    d = re.sub(r"^[a-z]+://", "", pattern.strip().lower()).removesuffix("/")
    return re.sub(r":\d+$", "", d)


def _covers(host: str, res: str) -> bool:
    h = host.lower()
    return fnmatch.fnmatchcase(h, res.lower()) or fnmatch.fnmatchcase(h, res.removesuffix(":443"))


def rule_notes(kind: str, sb: str, hosts: list[str]) -> bool:
    """After `og allow`, one line for each host an existing rule undercuts.
    blocked: a block (for every sandbox, or this one) also covers it, and a block
    wins over an allow. full: a --read-only allow, but the same scope already
    allows the whole host. Says how to fix it; removes nothing. False when sbx's
    rules couldn't be read (said): nothing was checked, and a second kind needn't try."""
    rules = read_rules()
    if rules is None:
        log.warn(f"  {log.WARNING} couldn't read sbx's rules, so whether another rule undercuts {', '.join(hosts)} wasn't checked", err=True)
        return False
    rows = [(r["scope"], res, sbxs_own(r)) for r in rules
            if (r["decision"] == "deny" if kind == "blocked" else r["type"] == "network" and r["decision"] == "allow")
            for res in r["res"]]
    for h in hosts:
        for scope, res, sbxs in rows:
            if kind == "blocked":
                if not (scope == "all" or (sb and scope == f"sandbox:{sb}")):
                    continue
            elif not ((sb and scope == f"sandbox:{sb}") or (not sb and scope == "all")):
                continue
            if sbxs and kind == "full":
                # the rule that came with the sandbox's kit: sbx's own, so no removal is named; and
                # a pattern typed over one of its hosts lets as much through to that host
                typed, theirs = _name(h), _name(res)
                if typed == theirs or fnmatch.fnmatchcase(typed, theirs):
                    log.warn(f"  {log.WARNING} {h} is one sbx itself gives {sb} in full, so reading only has no effect", err=True)
                elif fnmatch.fnmatchcase(theirs, typed):
                    log.warn(f"  {log.WARNING} {h} covers {theirs}, which sbx itself gives {sb} in full, so reading only has no effect there",
                             err=True)
                continue
            if not _covers(h, res):
                continue
            rm = rm_cmd("--all" if scope == "all" else sb, res)
            if kind == "blocked":
                log.warn(f"  {log.WARNING} {h} is also blocked, and a block wins over an allow — to unblock it:", err=True, fix=rm)
            else:
                log.warn(f"  {log.WARNING} {h} is also allowed for everything{f' for {sb}' if sb else ''}, so reading only has no effect — to leave only reading:",
                         err=True, fix=f"{rm}, then {log.cmd(f'og net {sb or "--all"} {shlex.quote(h)} --read-only')}")
    return True


def sbxs_own(r: dict) -> bool:
    """A rule sbx provisioned with the sandbox's kit (the agent's own hosts): never one og removes."""
    return r["via"] == "provisioned"


# ── og allow ──

def covers_github(pattern: str) -> bool:
    """Would an allow for this domain pattern let traffic to github.com through?
    The scheme, a trailing slash and a port aside, it is matched as sbx matches a
    rule's resource: `*github.com`, `*.com`, `git*` and `**` all cover it. A
    whole-host github.com allow undoes the push limit (a POST to any repo's
    git-receive-pack), so no pattern may cover it."""
    d = _name(pattern)
    return any(fnmatch.fnmatchcase(h, d) for h in ("github.com", "www.github.com"))


PUSH_PATH = re.compile(r"/([A-Za-z0-9-]+/[A-Za-z0-9._-]+?)(?:\.git)?/git-receive-pack")


def is_github(res: str) -> bool:
    return res.lower().removesuffix(":443") == "github.com"


def has_value(v: str) -> bool:
    return v not in ("-", "")


def narrows(path: str) -> bool:
    """A path that narrows a rule: sbx writes /** for the whole site."""
    return has_value(path) and path != "/**"


def push_of(r: dict) -> str | None:
    """The repo a rule grants a push to, or None: an ALLOW on a receive-pack path
    (a block on one is a block, never a push)."""
    m = PUSH_PATH.fullmatch(r["path"]) if r["decision"] == "allow" else None
    return m.group(1) if m else None


def rm_rule(cmd: str, r: dict, keep: list[str]) -> bool:
    """Remove one rule by its id, with no y/N: typing og net … --rm is the
    decision. A rule can hold several hosts (og allow a.com b.com is one rule):
    keep names those that stay, set again as they were."""
    # a sandbox's own rule is found by its id only with that sandbox named
    scope = [] if r["scope"] == "all" else ["--sandbox", r["scope"].removeprefix("sandbox:")]
    if not run_quiet(cmd, f"removing rule {r['id'][:8]}", "policy", "rm", "network", "--id", r["id"], *scope, "--force"):
        return False
    if keep:
        how = ["--method", r["method"]] if has_value(r["method"]) else []
        how += ["--path", r["path"]] if narrows(r["path"]) else []
        verb = "deny" if r["decision"] == "deny" else "allow"
        if not run_quiet(cmd, f"adding back {', '.join(keep)}", "policy", verb, "network", *scope, ",".join(keep), *how):
            # set again as they were: a block stays a block, reading only stays reading only
            again = " --deny" if verb == "deny" else " --read-only" if set(r["method"].split(",")) <= {"GET", "HEAD"} and has_value(r["method"]) else ""
            log.err(f"og {cmd}: {', '.join(keep)} shared that rule and weren't added back — set them again:",
                    fix=log.cmd(f"og net {r['scope'].removeprefix('sandbox:') if r['scope'] != 'all' else '--all'} {' '.join(keep)}{again}"))
            return False
    return True
