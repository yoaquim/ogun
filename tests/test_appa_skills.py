"""The skills folder OpenAPPA adds its own skill to, where sbx mounts its store there
read-only (sandbox-scripts/appa/skills.sh): covered with a writable folder of links, run as
activate.sh and ensure.sh run it. With real mounts where this machine can make them, as a
sandbox can; what happens when one can't is run everywhere, with stand-ins."""

import os
import subprocess

import pytest

from test_appa_inside import box, fix  # noqa: F401 (fixtures)


def _sudo(*cmd) -> bool:
    try:
        return subprocess.run(["sudo", "-n", *map(str, cmd)], capture_output=True).returncode == 0
    except OSError:
        return False


@pytest.fixture(scope="session")
def mounts(tmp_path_factory):
    d = tmp_path_factory.mktemp("can-mount")
    if not _sudo("mount", "--bind", d, d):
        pytest.skip("no mount can be made here")
    _sudo("umount", d)


def points(b) -> list[str]:
    """What's mounted under this sandbox's home, the newest last."""
    with open("/proc/mounts") as f:
        return [p for p in (line.split()[1] for line in f) if p.startswith(f"{b.h}/")]


class Store:
    """sbx's store on the Mac, mounted read-only at a sandbox's ~/.claude/skills."""

    def __init__(self, b):
        self.b, self.at, self.skills = b, b.h.parent / f"{b.h.name}-store", b.h / ".claude/skills"
        for name in ("outline", "review"):
            (self.at / name).mkdir(parents=True)
            (self.at / name / "SKILL.md").write_text(f"{name}\n")
        self.skills.mkdir(parents=True)
        self.start()

    def start(self) -> None:
        assert _sudo("mount", "--bind", self.at, self.skills) and _sudo("mount", "-o", "remount,bind,ro", self.skills)

    def stop(self) -> None:
        """What a sandbox's stop does to its mounts."""
        for p in reversed(points(self.b)):
            _sudo("umount", p)
        assert points(self.b) == []

    def names(self) -> list[str]:
        return sorted(os.listdir(self.skills))


@pytest.fixture
def mounted(mounts, box):  # noqa: F811
    made = []

    def make():
        made.append(Store(box()))
        return made[-1]

    yield make
    for s in made:
        s.stop()


def test_openappa_is_turned_on_over_a_read_only_store_its_skill_beside_the_stores(mounted, fix):  # noqa: F811
    s = mounted()
    with pytest.raises(OSError):
        (s.skills / "x").mkdir()
    p = s.b.activate()
    assert p.returncode == 0, p.stdout + p.stderr
    assert s.names() == ["appa-guide", "outline", "review"] and fix.healthy()
    assert (s.skills / "outline/SKILL.md").read_text() == "outline\n"
    assert sorted(os.listdir(s.at)) == ["outline", "review"]   # the Mac's own is never written to


def test_a_skill_in_the_store_stays_read_only(mounted):
    s = mounted()
    assert s.b.activate().returncode == 0
    with pytest.raises(OSError):
        (s.skills / "outline/SKILL.md").write_text("x")


def test_after_a_stop_the_next_session_has_both_again_and_the_store_as_it_is_now(mounted):
    s = mounted()
    assert s.b.activate().returncode == 0
    s.stop()
    (s.at / "fresh").mkdir()
    (s.at / "review/SKILL.md").unlink()
    (s.at / "review").rmdir()
    s.start()
    assert s.names() == ["fresh", "outline"]
    p = s.b.ensure()
    assert p.returncode == 0, p.stderr
    assert s.names() == ["appa-guide", "fresh", "outline"] and (s.skills / "appa-guide/SKILL.md").is_file()


def test_a_second_session_mounts_nothing_more_and_sees_a_skill_added_since(mounted):
    s = mounted()
    assert s.b.activate().returncode == 0
    before = points(s.b)
    (s.at / "fresh").mkdir()
    assert s.b.ensure().returncode == 0
    assert points(s.b) == before and "fresh" in s.names()


def test_sessions_started_at_once_cover_it_once(mounted):
    s = mounted()
    script = s.b.fix.appa / "skills.sh"
    ps = [subprocess.Popen(["bash", str(script)], env=s.b.env(), stderr=subprocess.PIPE, text=True) for _ in range(6)]
    assert [(p.wait(), p.stderr.read()) for p in ps] == [(0, "")] * 6
    assert len(points(s.b)) == 3 and s.names() == ["outline", "review"]
    assert (s.skills / "outline/SKILL.md").read_text() == "outline\n"


# ── no real mount needed ──

@pytest.fixture
def faked(box, tmp_path):  # noqa: F811
    """A sandbox whose skills folder says it's a read-only mount, and whose sudo refuses."""
    b = box()
    d = tmp_path / "no-mounts"
    d.mkdir()
    (d / "mountpoint").write_text('#!/bin/sh\ncase "$*" in */.claude/skills) exit 0 ;; esac\nexit 1\n')
    (d / "sudo").write_text(f'#!/bin/sh\necho "$*" >> "{d}/sudo.log"\necho "mount: permission denied" >&2\nexit 1\n')
    for f in d.iterdir():
        f.chmod(0o755)
    skills = b.h / ".claude/skills"
    skills.mkdir(parents=True)
    path = f"{d}{os.pathsep}{b.env()['PATH']}"
    yield b, skills, path, d / "sudo.log"
    skills.chmod(0o755)


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes to any folder")
def test_a_mount_that_fails_fails_activation_and_says_why(faked, fix):  # noqa: F811
    b, skills, path, _ = faked
    skills.chmod(0o555)
    p = b.activate(PATH=path)
    assert p.returncode != 0 and not fix.healthy()
    assert "activate: couldn't make ~/.claude/skills writable" in p.stderr and "permission denied" in p.stderr


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes to any folder")
def test_one_that_fails_before_a_session_is_said_and_the_protected_session_still_starts(faked, fix):  # noqa: F811
    b, skills, path, _ = faked
    assert b.activate().returncode == 0
    skills.chmod(0o555)
    p = b.ensure(PATH=path)
    assert p.returncode == 0 and fix.healthy() and "couldn't make ~/.claude/skills writable" in p.stderr


def test_a_folder_it_can_write_to_is_left_alone(faked):
    b, skills, path, log = faked
    assert b.activate(PATH=path).returncode == 0
    assert not log.exists() and os.listdir(skills) and not (b.h / ".local/share/ogun").exists()
