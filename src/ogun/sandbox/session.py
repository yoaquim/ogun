"""Attaching to a sandbox: the upkeep every attach runs first, the session
(plain claude, or clappa where OpenAPPA protects it), and what's said after
it. `og attach <name>` runs here, and the bare `og` (bare.py) calls the same
steps through session()."""

import shlex
from pathlib import Path

from ogun import mcp
from ogun.core import boxes, config, log, paths, sbx, settings, workspaces
from ogun.exchange import folders, journals, scan
from ogun.net import baseline, egress, pushrules
from ogun.sandbox import appa, base, guide, homefiles, remove, sandboxes

ATTACH_USAGE = "<name>"
ATTACH_HELP = dict(
    about="Start a Claude session in a sandbox that already exists, from any folder. Leaving the session "
          "only detaches: the sandbox stays until og rm.",
    forms=[("og attach <name>", "refresh the sandbox's config and rules, then start its session")],
    notes=["To create a sandbox, or to attach with --sync, --rm or a new token, run a bare og in the repo."],
    examples=["og attach cub"],
)


def attach_usage(problem: str = "", err: bool = True) -> None:
    boxes.usage("attach", ATTACH_USAGE, problem=problem, err=err, **ATTACH_HELP)


def provision_command() -> str:
    """provision, a leading ~/ made your Mac's home: sbx mounts host folders at
    their own paths, so that's where they are inside the sandbox too. "" unset."""
    cmd = settings.get("provision")
    return f"{Path.home()}/{cmd[2:]}" if cmd.startswith("~/") else cmd


def provision(sb: str, at: str = ""):
    """The provision command run inside the sandbox, at create and on every attach
    (it must be safe to run again), in the checkout: at, where the repo is cloned inside, as sbx
    would start it in the empty folder; None when none is set, said once. Callers
    decide whether a failure is fatal."""
    cmd = provision_command()
    if not cmd:
        config.once("provision", "no provision command (provision): nothing of yours run inside")
        return None
    if at:
        cmd = f"cd -- {shlex.quote(at)} 2>/dev/null; {cmd}"
    return sbx.run("exec", sb, "bash", "-lc", cmd, wait="provisioning")


def in_sandbox(sb: str, name: str, *args: str, wait: str):
    """One of og's own scripts (sandbox-scripts/<name>), sent in as text and run
    there, so it needs nothing of og's mounted in the sandbox."""
    return sbx.run("exec", sb, "bash", "-lc", (paths.SCRIPTS / name).read_text(), name, *args, wait=wait)


def docker_relay(sb: str):
    """Docker in the sandbox reaching the internet (og's sandbox-docker.sh): a
    relay to sbx's proxy. A restart stops it, so every attach runs it again;
    it's quick when the relay is already up."""
    return in_sandbox(sb, "sandbox-docker.sh", wait="starting the docker relay")


# The proxy injects the GitHub token on HTTPS only and there are no SSH keys
# inside, so an SSH remote can neither fetch nor push: github.com remotes are
# rewritten to HTTPS, fetch and push URLs alike (several of each, possibly), and a
# rewrite rule added, since sbx puts the host's remotes back at every start.
_HTTPS = r'''cd "$1" 2>/dev/null || exit 0
https() { case "$1" in git@github.com:*) echo "https://github.com/${1#git@github.com:}" ;; ssh://git@github.com/*) echo "https://github.com/${1#ssh://git@github.com/}" ;; *) echo "$1" ;; esac; }
for r in $(git remote 2>/dev/null); do
  for k in url pushurl; do
    if us=$(git config --get-all "remote.$r.$k"); then
      git config --unset-all "remote.$r.$k"
      printf "%s\n" "$us" | while IFS= read -r u; do
        n=$(https "$u"); git config --add "remote.$r.$k" "$n"
        if [ "$n" != "$u" ]; then if [ "$k" = url ]; then echo "$r: ssh -> https"; else echo "$r (push): ssh -> https"; fi; fi
      done
    fi
  done
done
for b in git@github.com: ssh://git@github.com/; do
  git config --get-all url.https://github.com/.insteadOf 2>/dev/null | grep -qxF "$b" \
    || git config --add url.https://github.com/.insteadOf "$b"
done
exit 0'''


def https_remotes(sb: str, d: str, say: bool = True) -> bool:
    p = sbx.run("exec", sb, "bash", "-lc", _HTTPS, "_", d, wait="checking the git remotes")
    if say:
        for line in (p.stdout or "").splitlines():
            if line.strip():
                log.note(log.shown(line.strip()))
    return p.returncode == 0


SHIP_SCRIPT = "workflow-push-request.sh"   # og ship's sandbox half, which the agent runs


def ship_script(sb: str) -> bool:
    """og's own copy of og ship's sandbox half, put on the sandbox's PATH
    (~/.local/bin) whole, so the agent can hand a workflow push to the Mac. A
    failure warns: the rest of a sandbox's setup doesn't need it."""
    p = sbx.run("exec", "-i", sb, "bash", "-c",
                f"mkdir -p ~/.local/bin && cat > ~/.local/bin/{SHIP_SCRIPT}.new && chmod 755 ~/.local/bin/{SHIP_SCRIPT}.new "
                f"&& mv -f ~/.local/bin/{SHIP_SCRIPT}.new ~/.local/bin/{SHIP_SCRIPT}",
                input=(paths.SCRIPTS / SHIP_SCRIPT).read_bytes(), wait="putting og ship's script in place")
    if p.returncode:
        log.warn(f"  {log.WARNING} couldn't put og ship's script in {sb}, so a workflow push can't be handed over; "
                 "to try again, run:", fix=log.cmd(f"og {sb} --sync"))
    return p.returncode == 0


def journal(sb: str) -> bool:
    """The journal command and its reminder's hook put in a sandbox that has a journal
    folder, whether journals are on or off: a session reads its hooks when it starts, and
    both look at the switch each time they run. A failure warns."""
    if not journals.has(sb):
        return True
    p = sbx.run("exec", "-i", sb, "bash", "-c", (paths.SCRIPTS / "journal-install.sh").read_text(), "journal-install.sh",
                journals.invitation(), input=(paths.SCRIPTS / "journal.sh").read_bytes(), wait="putting the journal command in place")
    if p.returncode:
        log.warn(f"  {log.WARNING} couldn't put the journal command in {sb}; the next attach tries again")
        sbx.said(p)
    return p.returncode == 0


def upkeep(sb: str, ws: str, at: str, existed: bool) -> None:
    """What every attach refreshes before the session (ws: its folder on the Mac, which the
    registry goes by; at: its checkout inside): the exchange folders, og's
    guide for the agent, your files (homefiles), the provision command (what it sets up may
    have changed since its create), ssh after copied files, the remotes a restart put back, its push rules and egress as the registry says now, the
    docker relay, og ship's script, the journal command, and, on a sandbox that was already there, its MCP logins. Each
    is best effort: a failure warns, and the session still starts. But with files to copy, a
    protected_keys file og can't read or identify stops og here too (settings.Unreadable)."""
    why = folders.dirs(sb)
    if why:
        log.warn(f"  {log.WARNING} {why}", err=True)
    scan.scan(quiet=True)
    guide.write(sb)
    _, sent = homefiles.send(sb, ws)
    p = provision(sb, at if at != ws else "")
    if p is not None and p.returncode:
        log.warn(f"  {log.WARNING} the provision command failed (provision), so the sandbox may be missing what it sets up; "
                 "to set it up again, run:", fix=log.cmd(f"og {sb} --sync"))
    if homefiles.over_ssh(sent):   # not at every attach: it takes the keys away and puts them back, and another session may be using them
        base.ssh_keys(sb)
    if at:
        https_remotes(sb, at, say=False)
    if ws:
        pushrules.push_rules(sb, ws, say=False, quiet=True)   # again: a remote added since gets its rule
        egress.egress_sync(sb, ws)
    relay = docker_relay(sb)
    if relay.returncode:
        log.warn(f"  {log.WARNING} the docker relay isn't running, so the sandbox's containers can't download; "
                 "to set it up again, run:", fix=log.cmd(f"og {sb} --sync"))
        sbx.said(relay)
    ship_script(sb)
    journal(sb)
    # after the config refresh: that exec has woken a stopped sandbox, and a load wants it running
    if existed and ws:
        mcp.refresh(sb, ws)


def who(cmd: str) -> str:
    """The start of an error line: og attach's, or the bare og's."""
    return f"og {cmd}" if cmd else "og"


def guard(cmd: str) -> bool:
    """An sbx upgrade since the last create may have put back a broad default
    rule; one that can't be removed stops the attach (fail closed)."""
    if baseline.default_rules_off("an sbx upgrade restored it"):
        return True
    log.err(f"{who(cmd)}: not attaching while one of sbx's broad default rules is on; remove it by hand (the line above), "
            "then attach again")
    return False


def start(sb: str, ws: str, at: str, cmd: str) -> int:
    """The session, in the checkout: clappa where OpenAPPA protects the sandbox
    (checked first, or no session), plain claude everywhere else. Its exit
    status, or 1 when it didn't start: with no checkout known, it would be in og's empty folder."""
    if not at:
        log.err(f"{who(cmd)}: can't tell where the repo is inside '{sb}' (its record is gone, or sbx ls didn't answer), so no "
                "session was started; to look inside:", fix=log.cmd(f"og sh {sb}"))
        return 1
    if sb in sandboxes.protected():
        if not appa.ensure(sb, ws, at, cmd):
            return 1
        with sbx.foreground():
            rc = sbx.run("exec", "-it", sb, "bash", "-lc", 'cd "$1" 2>/dev/null; exec "$HOME/.local/bin/clappa"', "_", at,
                         show=True).returncode
    else:
        # sbx starts it in the workspace, which is empty when the repo is cloned elsewhere inside
        where = ["--workdir", at] if at != ws else []
        with sbx.foreground():
            rc = sbx.run("run", "--name", sb, *where, "claude", show=True).returncode
    return rc


def remove_after(sb: str) -> None:
    """--rm: the sandbox removed once its session ends, only when nothing would
    be lost (remove.unsafe_reasons: a check that didn't run is a reason)."""
    why = remove.unsafe_reasons(sb)
    if why:
        log.step(f"--rm skipped: '{sb}' isn't safe to remove:")
        for line in why:
            log.note(log.shown(line))
        log.info(f"  sort that out, then: {log.cmd(f'og rm {sb}')}")
        return
    log.step(f"removing '{sb}' (--rm)")
    remove.rm_clean(sb)


def attach(args: list[str]) -> int:
    if len(args) != 1 or not args[0] or args[0].startswith("-"):
        attach_usage("og attach takes one sandbox name")
        return 1
    found = sandboxes.find("attach", args[0], "nothing was started")
    if found is None:
        return 1
    sb = args[0]
    ws, at = workspaces.folder(sb, found.text), workspaces.inside(sb, found.text)
    upkeep(sb, ws, at, True)
    if not guard("attach"):
        return 1
    return start(sb, ws, at, "attach")


def session(sb: str, existed: bool, rm_after: bool) -> int:
    """The bare `og` path's attach, after its token and --sync steps: the same
    upkeep and session as og attach, then --rm. Its default-rules check already
    ran (an existing sandbox) or the create applied the baseline."""
    listing = sbx.ls()
    ws, at = workspaces.folder(sb, listing or ""), workspaces.inside(sb, listing or "")
    upkeep(sb, ws, at, existed)
    rc = start(sb, ws, at, "")
    if rm_after:
        remove_after(sb)
    return rc
