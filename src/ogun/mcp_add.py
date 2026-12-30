"""`og mcp add`: register a gateway MCP server and give it to sandboxes: one
repo's (its registry entry's `mcp` list, under the owner gate), or with --all
every sandbox on this profile's Macs (the top-level list). Whatever can refuse
is checked before sbx registers anything, so a refused add leaves the gateway
and the registry as they were (docs/appendix/mcp-gateway.md)."""

import sys

from ogun import mcp
from ogun.core import config, log, paths, registry, sbx


def _parse(rest: list[str]) -> tuple[str, str | None, str | None, bool] | None:
    """(server, url, repo folder, all) from og mcp add's arguments; None after
    saying what's wrong."""
    server, opts, every = None, {"--url": None, "--repo": None}, False
    i = 0
    while i < len(rest):
        a = rest[i]
        if a in opts:
            if opts[a] is not None or i + 1 >= len(rest) or not rest[i + 1]:
                mcp.usage(f"og mcp add takes {a} once, with a value")
                return None
            opts[a], i = rest[i + 1], i + 2
            continue
        if a == "--all" and not every:
            every = True
        elif a.startswith("--") or server is not None:
            mcp.usage(f"og mcp add takes one server, then --url, --repo or --all; not {a}")
            return None
        else:
            server = a
        i += 1
    if server is None:
        mcp.usage("og mcp add takes a server")
        return None
    if every and opts["--repo"] is not None:
        mcp.usage("og mcp add takes --repo or --all, not both")
        return None
    return server, opts["--url"], opts["--repo"], every


def _repo_list(d: dict, entry: str, org: str) -> tuple[str, dict, bool, list]:
    """(key, entry, whether it's new, its mcp list) for org's repo in d; Refused
    when the entry isn't this repo's (registry.owned_entry) or its mcp isn't a list."""
    key, e, new = registry.owned_entry(d, entry, org)
    have = e.get("mcp") or []
    if not isinstance(have, list):
        raise registry.Refused(f"'{key}'s mcp in {paths.registry_file().name} isn't a list — fix it first")
    return key, e, new, have


def _top_list(d: dict) -> list:
    top = d.setdefault("mcp", [])
    if not isinstance(top, list):
        raise registry.Refused(f"the top-level mcp in {paths.registry_file().name} isn't a list — fix it first")
    return top


def grant_repo(entry: str, org: str, server: str) -> bool:
    """Put the server on this repo's entry's `mcp` list; False when it was
    already there."""
    f, d = registry.read_for_change()
    key, e, new, have = _repo_list(d, entry, org)
    if server in have:
        log.info(f"{key} already gets {server}: nothing to change")
        return False
    if new:
        log.info(f"new entry '{key}' in {f.name}, owner {org}")
    e["mcp"] = [*have, server]
    registry.save(f, d, f"{key} gets mcp {server}")
    log.ok(f"{entry}'s sandboxes get {server}")
    return True


def grant_every(server: str, profile: str) -> bool:
    """Put the server on the top-level `mcp` list, for this profile's Macs only
    (a registry may serve several, and the server is registered on this one);
    with no profile, for every Mac. False when every sandbox here already gets it."""
    f, d = registry.read_for_change()
    top = _top_list(d)
    who = f"every sandbox under profile {profile}" if profile else "every sandbox"
    g = next((g for g in top if isinstance(g, dict) and g.get("name") == server), None)
    if server in top or (profile and g is not None and profile in config.profiles_of(g)):
        log.info(f"{who} already gets {server}: nothing to change")
        return False
    if not profile:
        top.append(server)
    elif g is None:
        top.append(dict(name=server, profiles=[profile]))
    else:   # written as profiles, machines being its old name
        g["profiles"] = [*config.profiles_of(g), profile]
        g.pop("machines", None)
    registry.save(f, d, f"{who} gets mcp {server}")
    log.ok(f"{who} gets {server}")
    return True


def _login_if_needed(server: str) -> tuple[bool, bool]:
    """(logged in just now, a login failed): a server whose login isn't
    "authorized" opens the browser at a terminal, else says how."""
    st = mcp.auth_status()
    if st is None:
        log.info(f"couldn't check {server}'s login; og mcp shows it")
        return False, False
    s = st.get(server, "")
    if not s or s == "authorized":   # no OAuth login, or a good one
        return False, False
    if not sys.stdin.isatty():
        log.info(f"{server}: {s} — log in: {log.cmd(f'og mcp auth {server}')}")
        return False, False
    log.step(f"{server}: logging in (browser)")
    if not mcp.login(server):
        log.err(f"og mcp: the login to {server} didn't finish; to try again, run:", fix=log.cmd(f"og mcp auth {server}"))
        return False, True
    log.record(f"logged in to {server}")
    return True, False


def _checked(server: str, url: str | None, repo: str | None, every: bool) -> tuple | None:
    """(repo root, owner, entry, profile) for the grant, once everything that can
    refuse has passed, sbx not yet changed; None after saying why not."""
    if not mcp.NAME.fullmatch(server):
        log.err(f"og mcp: '{server}' isn't a server name (letters, digits, . _ - only)")
        return None
    if url is not None and not url.startswith("https://"):
        log.err(f"og mcp: {server}'s url must start with https://")
        return None
    try:   # the registry's checks run on a copy now, so a refusal comes before sbx registers anything
        if every:
            _top_list(registry.read_for_change()[1])
            target = (None, None, None, config.label())
        else:
            root, org, entry = registry.receiver(repo or ".")
            _repo_list(registry.read_for_change()[1], entry, org)
            target = (root, org, entry, "")
    except registry.Refused as e:
        log.err(f"og mcp: {e}")
        return None
    known = mcp.registered()
    if known is None:
        log.err("og mcp: sbx couldn't list its MCP servers, so nothing was done")
        return None
    if url is not None and server in known:
        log.err(f"og mcp: {server} is already registered; to give it to sandboxes, leave out --url")
        return None
    if url is None and server not in known:
        log.err(f"og mcp: {server} isn't registered with the gateway; give its address:",
                fix=log.cmd(f"og mcp add {server} --url <its /mcp url>"))
        return None
    return target


def add(rest: list[str]) -> int:
    args = _parse(rest)
    target = args and _checked(*args)
    if not target:
        return 1
    server, url, _, every = args
    root, org, entry, profile = target
    if url is not None:
        if sbx.run("mcp", "add", server, "--url", url, wait=f"registering {server}").returncode != 0:
            log.err(f"og mcp: sbx couldn't register {server}, so no sandbox got it; to see why, run:",
                    fix=log.cmd(f"sbx mcp add {server} --url {url}"))
            return 1
        log.ok(f"registered {server}", url)
        log.record(f"registered mcp {server} ({url})")
    try:
        changed = grant_every(server, profile) if every else grant_repo(entry, org, server)
    except registry.Refused as e:
        log.err(f"og mcp: {e}")
        return 1
    if not changed and url is None:
        return 0
    fresh, rc = _login_if_needed(server)
    # a new login reaches every sandbox using it; a grant only the ones it's for
    users = mcp.reload_users(server, None if fresh or every else root)
    if users is None:
        log.err(f"og mcp: sbx couldn't list its sandboxes, so {server} wasn't loaded into any; "
                "each gets it at its next attach, or now:", fix=log.cmd("og mcp load <name>"))
        return 1
    done, failed = users
    if done:
        log.ok(f"loaded {server} into {', '.join(done)}")
    elif not failed:
        log.info("no running sandbox to load it into: each gets it at its next attach")
    for n in failed:
        log.err(f"og mcp: couldn't load {server} into {n}; to try again, run:", fix=log.cmd(f"og mcp load {n}"))
    return 1 if rc or failed else 0
