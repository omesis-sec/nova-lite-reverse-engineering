"""THIRD_PARTY.md names every third-party file of the release zip, and the license texts it cites exist."""
import fnmatch
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
# A task worktree (.worktrees/<id>) has no builds: they stay in the main checkout
MAIN = ROOT.parents[1] if ROOT.parent.name == ".worktrees" else ROOT


def table():
    rows = [line for line in (ROOT / "THIRD_PARTY.md").read_text("utf-8").splitlines() if line.startswith("| ")]
    return [re.findall(r"`([^`]+)`", row) for row in rows[1:]]


def patterns():
    return [name for row in table() for name in row if not name.startswith(("licenses/", "LICENSE"))]


def newest_build():
    def version(folder):
        return tuple(int(x) for x in folder.parent.name.split(".") if x.isdigit())
    builds = sorted((MAIN / "releases").glob("*/NovaLite"), key=version)
    return builds[-1] if builds else None


def test_license_texts_exist():
    texts = [name for row in table() for name in row if name.startswith(("licenses/", "LICENSE"))]
    assert texts
    for name in texts:
        assert (ROOT / name).is_file(), name


def test_every_binary_of_the_newest_build_is_listed():
    build = newest_build()
    if build is None:
        pytest.skip("no build in releases/")
    names = patterns()
    binaries = [f for f in build.rglob("*") if f.suffix.lower() in (".dll", ".pyd", ".exe")]
    assert binaries
    for f in binaries:
        path = f.relative_to(build / "_internal" if "_internal" in f.parts else build).as_posix()
        assert any(fnmatch.fnmatch(path, p) or fnmatch.fnmatch(f.name, p) for p in names), f"{path} is not in THIRD_PARTY.md"
