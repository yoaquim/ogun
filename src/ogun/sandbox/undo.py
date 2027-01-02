"""A create that can't be finished, undone: the sandbox removed after a step that failed, or
after Ctrl-C at one that no later command makes up for."""

from collections.abc import Iterator
from contextlib import contextmanager

from ogun.core import log
from ogun.sandbox import clone


def fail_removed(name: str) -> None:
    from ogun.sandbox import remove
    if not remove.rm_clean(name):
        log.warn(f"  {log.WARNING} could not remove '{name}'; do it now:", fix=log.cmd(f"og rm {name} --force"))


def remove_stopped(name: str, ws: str) -> None:
    log.err(f"og: stopped before '{name}' was ready — removing it")
    fail_removed(name)
    clone.discard(ws)


@contextmanager
def gone_if_stopped(name: str, unready: bool, ws: str = "") -> Iterator[None]:
    """Ctrl-C or an error in here removes the sandbox when it is unready: nothing clones its repo later,
    and until its record names OpenAPPA its next attach would start plain claude."""
    try:
        yield
    except BaseException:
        if unready:
            remove_stopped(name, ws)
        raise
