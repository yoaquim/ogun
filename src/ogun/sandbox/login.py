"""`og login` and `og logout`: sbx's sign-in to Docker, under og's conventions.
sbx keeps the terminal, so its own prompts (a browser, a device code) show as it
prints them; og adds its done or failed line and records the change. Only the
plain forms: anything else sbx login takes stays `sbx login`."""

import sys

from ogun.core import boxes, log, sbx

LOGIN_HELP = dict(
    about="Sign this Mac's sbx in to Docker: sandboxes can't be made signed out.",
    forms=[("og login", "sbx's own sign-in, at this terminal (a browser, or a code to type)")],
    notes=["sbx's prompts show as it prints them. For any option of its own, run sbx login."],
    examples=["og login"],
)
LOGOUT_HELP = dict(
    about="Sign this Mac's sbx out of Docker.",
    forms=[("og logout", "sbx's own sign-out")],
    notes=["Sandboxes already made keep running; a new one needs og login first."],
    examples=["og logout"],
)
_DONE = {"login": "signed in to Docker", "logout": "signed out of Docker"}


def login_usage(problem: str = "", err: bool = True) -> None:
    boxes.usage("login", "", problem=problem, err=err, **LOGIN_HELP)


def logout_usage(problem: str = "", err: bool = True) -> None:
    boxes.usage("logout", "", problem=problem, err=err, **LOGOUT_HELP)


def _run(cmd: str, args: list[str]) -> int:
    if args:
        (login_usage if cmd == "login" else logout_usage)(f"og {cmd} takes no arguments; for sbx's own, run: sbx {cmd} …")
        return 1
    try:
        rc = sbx.run(cmd, show=True).returncode
    except KeyboardInterrupt:   # ^C at sbx's prompt (the browser, a code): one that didn't finish
        print(file=sys.stderr)
        rc = 130
    if rc != 0:
        log.err(f"og {cmd}: sbx {cmd} didn't finish (above); to try again, run:", fix=log.cmd(f"og {cmd}"))
        return 130 if rc == 130 else 1
    log.ok(_DONE[cmd])
    log.record(_DONE[cmd])
    return 0


def login(args: list[str]) -> int:
    return _run("login", args)


def logout(args: list[str]) -> int:
    return _run("logout", args)
