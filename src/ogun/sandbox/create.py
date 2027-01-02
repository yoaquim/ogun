"""A new sandbox (docs/sandboxes.md, docs/templates.md): the checks
before anything is made, which template it starts from and why, the plugin
marketplaces and other folders it mounts, its .sbxenv.yaml (envfile.py), `sbx env create`,
the runtime egress its template asks for, the record og keeps of all of it, and
the setup after. A repo with a remote is cloned inside and none of its folder on the Mac
mounted (clone.py); one with none is mounted, as sbx's own clone. A folder that isn't a repo
yet is offered one first (init.py). The bare og (bare.py) calls create()."""

import os
import re
import subprocess
from pathlib import Path

from ogun.core import boxes, config, log, naming, sbx, settings
from ogun.net import baseline, egress, pushrules
from ogun.sandbox import appa, choose, clone, envfile, facts, guide, homefiles, template
from ogun.sandbox.undo import fail_removed, gone_if_stopped, remove_stopped

# ── the create itself ──

# sbx signed out of Docker (a new Mac, an expired login) fails a create halfway,
# after the plan prints, with "401 Unauthorized: user is not authenticated to
# Docker … not signed in" and a `sbx env rm` hint that does not apply; signed out,
# `sbx template ls` also reads empty, so a built template looks missing. So a
# create asks first. Only that sbx answer stops it: sbx down or any other
# failure is left to the steps that already report it.
SIGNED_OUT_RE = re.compile(r"not signed in|not authenticated|401 Unauthorized", re.I)


def _signed_out_hint() -> None:
    log.err("og: sbx is not signed in to Docker on this Mac; sign in, then retry:", fix=log.cmd("og login"))


def signed_in() -> bool:
    p = sbx.run("ls")
    if p.returncode == 0 or not SIGNED_OUT_RE.search((p.stdout or "") + (p.stderr or "")):
        return True
    _signed_out_hint()
    return False


def skills_store() -> Path:
    """sbx's shared skills store, which every sandbox mounts."""
    return Path.home() / "Library/Application Support/com.docker.sandboxes/sandboxes/agent-skills"


def skills_dir() -> str:
    """skills_dir, the folder mirrored into sbx's skills store ("" unset)."""
    v = settings.get("skills_dir")
    return str(Path(v).expanduser()) if v else ""


def left_out(src: str) -> list[tuple[str, str]]:
    """What the skills mirror can't copy, relative to src as rsync sees it, and why: a
    link to nothing, and a link to a folder that holds it (a loop). Checked under every
    name a folder is reached by, since rsync copies each."""
    out = []

    def walk(d: str, rel: str, above: frozenset) -> None:
        try:
            entries = sorted(os.scandir(d), key=lambda e: e.name)
        except OSError:
            return
        for e in entries:
            r = os.path.join(rel, e.name) if rel else e.name
            if e.is_symlink() and not os.path.exists(e.path):
                out.append((r, "links to nothing"))
            elif e.is_dir():
                real = os.path.realpath(e.path)
                if real in above:
                    out.append((r, "links to a folder that holds it"))
                else:
                    walk(e.path, r, above | {real})

    walk(src, "", frozenset({os.path.realpath(src)}))
    return sorted(out)


def skills() -> bool:
    """The skills folder (skills_dir) mirrored into the shared store every
    sandbox mounts; unset, none, said once. The store is ALWAYS left read-only:
    sandboxes mount it rw, and read-only file modes are the only thing stopping
    one sandbox from planting a skill for the rest. This mirror is the sole
    writer; it unlocks, syncs, and relocks."""
    src = skills_dir()
    if not src:
        config.once("skills", "no skills folder (skills_dir): none mirrored into sbx's skills store")
        return True
    if not os.path.isdir(src):
        log.err(f"og: the skills folder (skills_dir) {log.path(src)} isn't a folder")
        return False
    store = skills_store()
    if store.is_dir():
        subprocess.run(["chmod", "-R", "u+w", str(store)], stderr=subprocess.DEVNULL)
    try:
        store.mkdir(parents=True, exist_ok=True)
    except OSError:
        log.err(f"og: couldn't make the skills store at {log.path(store)}")
        return False
    # --copy-links: every link arrives as what it points to, resolved where it is on the
    # Mac (a skill linked in from elsewhere, its own ../ links), never a link to a path no
    # sandbox has. One rsync can't copy would fail the whole mirror: said, and left out;
    # --delete-excluded drops what an earlier mirror copied of it
    skip = []
    for rel, why in left_out(src):
        log.warn(f"  {log.WARNING} {log.path(os.path.join(src, rel))} {why}; left out of the skills store", err=True)
        skip += ["--exclude", "/" + re.sub(r"([*?\[\\])", r"\\\1", rel)]
    synced = subprocess.run(["rsync", "-a", "--copy-links", *skip, "--delete", "--delete-excluded", f"{src}/",
                             f"{store}/"]).returncode == 0
    # locked again whatever the copy did: a failed one must not leave the store writable
    if not (subprocess.run(["chmod", "-R", "a-w", str(store)]).returncode == 0 and synced):
        log.err(f"og: couldn't mirror {log.path(src)} into sbx's skills store (above)")
        return False
    n = sum(1 for x in store.iterdir() if x.is_dir() and not x.is_symlink())
    log.step(f"skills store: {n} skills")
    return True


def name_refused(name: str) -> bool:
    """A name og won't make a sandbox under, said with why."""
    from ogun.exchange import folders
    if not naming.name_ok(name):
        log.err(f"og: invalid sandbox name '{log.shown(name)}' — it must start with a letter or digit, then letters, "
                "digits, . _ -, at most 61 characters: it names exchange folders (a leading dot would hide them from "
                "og scan), a hostname and an ssh alias")
        return True
    if naming.reserved(name):
        log.err(f"og: '{name}' is a reserved exchange name (see docs/exchange.md); pick another with --name")
        return True
    # golden-<recipe> is a template build's own sandbox, and a build removes a
    # leftover one with sbx rm --force: og never makes one, in any case (the
    # Mac folds it). Only a recipe's name: a repo called golden-gate is not one
    for r in template.recipes():
        if name.lower() == f"golden-{r}":
            log.err(f"og: '{name}' — golden-{r} is the template build's own sandbox (og template {r}), which removes "
                    "a leftover one; pick another with --name")
            return True
    conflict = folders.case_conflict(name)
    if conflict:
        log.err(f"og: '{name}' case-folds to the existing exchange dir '{conflict}' — on this filesystem they would "
                "share directories; pick another name with --name")
        return True
    return False


def recipe_appa(decision: dict) -> tuple[int, str]:
    """template_appa of the chosen template's recipe; (1, "") with no such recipe."""
    tn = decision.get("name") or ""
    if tn and template.NAME_RE.fullmatch(tn) and (template.recipes_dir() / f"{tn}.sh").is_file():
        return template_appa(template.recipes_dir() / f"{tn}.sh")
    return 1, ""


def env_create(name: str, env: Path) -> bool:
    # the FILE is named, not its directory: sbx resolves a directory only to
    # `sbxenv.yaml` but reads a named file by any name, so the hidden, git-excluded
    # file stays. --force (v0.49's name for --auto-approve): sbx asks [y/N] over an
    # "environment plan" that is this file, which og just wrote from its own rules,
    # so it is approved; sbx's output shows only on failure (or at -vv). The flag
    # follows the path, as sbx's synopsis has it: `create [PATH...] [flags]`
    p = sbx.run("env", "create", str(env), "--force", wait=f"creating '{name}'")
    if p.returncode:
        # a sign-in that lapsed since signed_in() gets the same hint, not sbx's `sbx env rm`
        if SIGNED_OUT_RE.search((p.stdout or "") + (p.stderr or "")):
            _signed_out_hint()
        else:
            log.err(f"og: sbx couldn't create '{name}':")
            sbx.said(p)
        return False
    sbx.remember_one(name)   # tab completion offers it now, attached or not (--no-attach)
    return True


def allow_runtime_egress(name: str, decision: dict) -> list[str]:
    """What its template needs at runtime (`# runtime-egress:`), for this sandbox
    alone — `sbx rm` drops a sandbox's own rules, so nothing is left to clean.
    What was allowed: none when sbx refused."""
    regress = choose.runtime_egress(decision)
    if regress:
        joined = ",".join(regress)
        log.step(f"runtime egress of its template ({name} only): {joined}")
        if sbx.run("policy", "allow", "network", "--sandbox", name, joined).returncode:
            log.warn(f"  {log.WARNING} could not allow it; by hand:", fix=log.cmd(f"og allow {name} {' '.join(regress)}"))
            return []
    return regress


def turn_on_appa(name: str, org: str, item: str, d: str, rel: list[str], at: str = "") -> bool:
    """Fails closed: a sandbox that asked for OpenAPPA and didn't get it is removed,
    never left looking as if it had it. Its token comes first: the policy asks
    GitHub whether the origin is private (og's appa/policy.py). at: its clone inside, which
    needed the token before this."""
    from ogun.secrets import github
    if not ((at or github.set_token(name, org, item)) and appa.install(name)):
        fail_removed(name)
        return False
    if not appa.activate(name, d, at or d, rel):
        log.err(f"og: OpenAPPA couldn't be turned on in '{name}' (above) — removing it")
        fail_removed(name)
        return False
    if not facts.record_appa(name):
        log.warn(f"  {log.WARNING} OpenAPPA is on, but the sandbox's record doesn't say so: its attach starts plain claude")
    return True


def ready(name: str, d: str, item: str) -> bool:
    """Every refusal that needs no question and no plan, before anything is made."""
    from ogun.exchange import journals
    from ogun.secrets import github, sshkeys
    # the name, sign-in and ssh-agent refusals come before anything is reserved,
    # and so does the check of the ssh-keys folder every sandbox will mount
    if name_refused(name) or not signed_in() or not baseline.ssh_agent_off(name) or not sshkeys.keys_check():
        return False
    # the token step comes last, and an item it can't name would leave the sandbox
    # made and set up but without a token: refuse while nothing is made
    if not item and not github.token_name():
        log.err("og: no profile and no token_name, so og can't name this Mac's GitHub token items; nothing was made. "
                "Choose a profile (OG_PROFILE, or ~/.config/ogun/profile) or set token_name (docs/appendix/flags-and-env.md)")
        return False
    if not item:
        github.endings()        # token items og can't tell apart stop here, not with the sandbox made and no repo in it
    baseline.baseline_lists()   # a [baseline] og can't read stops here, not with the sandbox half set up
    guide.on()                  # and so does an agent_guide that's neither on nor off
    journals.invitation()       # and a journal.md og can't read
    return homefiles.check(d)   # nor files it couldn't copy in


def create(name: str, org: str, d: str, kind: str = "session", item: str = "", appa_on: bool = False) -> bool:
    """.sbxenv.yaml, `sbx env create`, its record, setup, and its token. Every
    refusal comes before anything is made."""
    from ogun import mcp
    from ogun.core import registry
    from ogun.exchange import folders
    from ogun.secrets import approval, sshkeys
    if not ready(name, d, item):
        return False
    src = clone.source(d)
    (clone.warn_unpushed if src else clone.warn_mounted)(d)
    # secret grants: asked about before anything exists, so a "no" leaves no half-made sandbox
    given = approval.approved(d)
    sshkd = sshkeys.keys_dir()
    # always regenerated at creation: the file is local, deterministic, and the
    # related mounts / MCP set may have changed since it was last written
    rel = [x for x in registry.related(d) if x and x != d]
    envfile.listed("related, mounted read-only:", rel)
    envfile.listed("MCP servers (register with 'sbx mcp add' first):", mcp.servers(d))
    mkt, links = envfile.mount_plan(d, rel, sshkd, mounted=src is None)
    img, decision = choose.choose_template(d)
    rc, v = recipe_appa(decision)
    if rc == 2:
        log.err(f"og: template '{decision.get('name')}' declares appa '{log.shown(v)}' — the only value is on")
        return False
    appa_on = appa_on or rc == 0
    # a failed reservation (case-fold conflict won by a concurrent create, or a
    # lock timeout) must abort creation, not mount someone else's directories
    why = folders.dirs(name)
    if why:
        log.err(f"og: couldn't make the folders for '{name}': {why}; pick another name with --name")
        return False
    box = folders.box(name)
    if box is None:
        log.err(f"og: no exchange box for '{name}' after reservation")
        return False
    ws = clone.make_empty(name) if src else d
    if not ws:
        return False
    yaml = envfile.env_yaml(name, ws, box, rel, mkt, sshkd, img, mounted=src is None)
    env = envfile.write(clone.env_file(ws), yaml) if src else envfile.write_env(d, yaml)
    if env is None or not skills() or not _sbx_made(name, f"{org}, {kind}", env, ws if src else ""):
        clone.discard(ws)
        return False
    # what was decided for it — template, mounts as this create wrote them (another
    # create from the same workspace may write over the file meanwhile), runtime
    # egress; one that could not be written is warned, and fatal only with the repo cloned
    # inside, as nothing else says which repo the sandbox is for
    with gone_if_stopped(name, bool(src or appa_on), ws):
        clone.drop_empty(name)   # of an earlier sandbox of the name, removed outside og
        inside = {"empty": ws, "clones": [{"folder": d, "remote": src.url, "path": src.path}]} if src else {}
        recorded = facts.record(name, kind, d, decision, yaml, allow_runtime_egress(name, decision), links, inside)
    if not recorded and src:
        log.err(f"og: with no record, og couldn't tell which repo '{name}' is for (above) — removing it")
        fail_removed(name)
        clone.discard(ws)
        return False
    return finish(name, org, item, d, rel, given, appa_on, src)


def _sbx_made(name: str, what: str, env: Path, empty: str) -> bool:
    """empty: the folder og made for it, if it has a repo to clone."""
    log.step(f"create sandbox '{name}' ({what})")
    try:
        if env_create(name, env):
            return True
        if empty and clone.made_on(name, empty):
            fail_removed(name)
        return False
    except KeyboardInterrupt:
        if empty and clone.made_on(name, empty):
            remove_stopped(name, empty)
        raise


def finish(name: str, org: str, item: str, d: str, rel: list[str], given: list, appa_on: bool,
           src: clone.Source | None = None) -> bool:
    """Everything after sbx made it: the agent's absence proved, its MCP servers, network
    baseline, setup, OpenAPPA, remotes, push rules, grants, egress, token. With a repo to
    clone, what reaches it (the last four) and the clone come before the setup, whose
    provision command may need the checkout; one that can't be cloned is removed."""
    from ogun.sandbox import base, session
    from ogun.secrets import github
    at = src.path if src else d
    with gone_if_stopped(name, bool(src or appa_on)):
        begun = _begin(name, org, item, d, given, src)
    if not begun:
        fail_removed(name)
        return False
    with gone_if_stopped(name, appa_on):
        if not base.setup(name, d, at):
            if appa_on:   # its record doesn't name OpenAPPA yet: kept, its next attach would start plain claude
                log.err(f"og: '{name}' was to have OpenAPPA, and its setup failed before that (above) — removing it")
                fail_removed(name)
            return False
        if appa_on and not turn_on_appa(name, org, item, d, rel, src.path if src else ""):
            return False
    log.step("remotes")
    session.https_remotes(name, at)
    if not src:
        access(name, d, given)
    if appa_on:
        return True
    if not src and not github.set_token(name, org, item):
        return False
    appa_remind(name, at)
    return True


def _begin(name: str, org: str, item: str, d: str, given: list, src: clone.Source | None) -> bool:
    """finish()'s steps up to the clone. False: the sandbox isn't to be kept."""
    from ogun import mcp
    from ogun.secrets import github, sshkeys
    # the saved setting passed before; the sandbox proves the daemon applied it.
    # One that still sees the agent is removed (its box with it) before
    # anything runs in it.
    if not sshkeys.agent_absent(name):
        return False
    mcp.refresh(name, d)
    log.step("network baseline")
    if not baseline.baseline():
        log.warn(f"  {log.WARNING} could not apply baseline policy")
    if not src:
        return True
    access(name, d, given)
    return github.set_token(name, org, item) and clone.clone(name, src)


def access(name: str, d: str, given: list) -> None:
    """What the sandbox may reach: its repos' pushes, its secret grants, its registry
    domains. One that can't be set warns."""
    from ogun.secrets import grants
    if not pushrules.push_repos(d):
        log.step("GitHub pushes: none (no GitHub remote)")
    elif not pushrules.push_rules(name, d, say=False):
        log.warn(f"  {log.WARNING} could not allow every push rule; by hand:", fix=log.cmd("og policy"))
    if not grants.give(name, given):
        log.warn(f"  {log.WARNING} not every secret grant was applied (above)")
    if not egress.egress_sync(name, d):
        log.warn(f"  {log.WARNING} not every domain its registry entry lists was allowed (above)")


_GITHUB_ORIGIN = re.compile(r"(https://github\.com/|git@github\.com:)([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)")


def appa_remind(sb: str, ws: str) -> None:
    """One block when an unprotected sandbox's repo is a private GitHub one, asked
    from inside it (its token can read the repo). Silent when it can't tell: not
    GitHub, or no answer."""
    p = sbx.run("exec", sb, "git", "-C", ws, "remote", "get-url", "origin")
    m = _GITHUB_ORIGIN.fullmatch((p.stdout or "").rstrip("\n")) if p.returncode == 0 else None
    if not m:
        return
    slug = m.group(2).removesuffix(".git")
    q = sbx.run("exec", sb, "gh", "api", f"repos/{slug}", "--jq", ".private")
    if (q.stdout or "").rstrip("\n") == "true":
        boxes.callout("NO OPENAPPA ON A PRIVATE REPO",
                    [f"{slug} is private, and '{sb}' runs without OpenAPPA: nothing stops its agent",
                     f"from copying it to a public repo. To protect it: og rm {sb}, then og --appa",
                     "(docs/appa.md)."])


def template_appa(recipe: Path) -> tuple[int, str]:
    """0 when the recipe's header says `appa: on`, 1 when it says nothing, 2 (and
    the value) when it says anything else."""
    v = " ".join(template.header(recipe, "appa"))
    return (1, "") if not v else (0, v) if v == "on" else (2, v)
