"""Execute the documented single-installation cleanup against synthetic groups."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize("case", [
    "obsolete", "idle-host", "current", "outside", "symlink", "busy", "missing-tool", "inspection-error",
])
def test_manual_cleanup_preserves_current_and_running_installations(tmp_path: Path, case: str) -> None:
    documentation = (Path(__file__).resolve().parents[2] / "docs/getting-started.md").read_text()
    section = documentation.split("## Remove one confirmed historical installation", 1)[1]
    code = section.split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
    prefix = tmp_path / "prefix"
    root = prefix / "share/deck/installations"
    old = root / "obsolete"
    old.mkdir(parents=True)
    (old / "author-marker").write_text("old installation")
    current = root / "active"
    current.mkdir()
    (prefix / "share/deck/current").symlink_to(current)
    outside = tmp_path / "author-files"
    outside.mkdir()
    (outside / "keep.txt").write_text("author content")
    (old / "current-link").symlink_to(current)
    (old / "author-link").symlink_to(outside)
    env = os.environ.copy()
    name = old.name
    should_remove = case == "obsolete"
    if case == "current":
        name = current.name
    elif case == "outside":
        name = "../../../../author-files"
    elif case == "symlink":
        name = "linked"
        (root / name).symlink_to(outside)
    elif case in ("obsolete", "missing-tool", "inspection-error"):
        tools = tmp_path / "tools"
        tools.mkdir()
        env["PATH"] = str(tools) if case == "missing-tool" else os.pathsep.join((str(tools), env["PATH"]))
        if case != "missing-tool":
            # Both a clean negative lookup and a partial inspection can exit 1.
            lsof = tools / "lsof"
            warning = "echo 'inspection failed' >&2\n" if case == "inspection-error" else ""
            lsof.write_text(f"#!/bin/sh\n{warning}exit 1\n")
            lsof.chmod(0o755)
    if case in ("idle-host", "busy"):
        assert shutil.which("lsof"), "Install lsof to verify the documented cleanup"
    if case == "idle-host":
        # An unrelated unreachable mount can make the real inspection incomplete.
        probe = subprocess.run(["lsof", "-nP", "+D", str(old)], capture_output=True, check=False)
        assert probe.returncode == 1 and not probe.stdout.strip()
        should_remove = not probe.stderr.strip()
    process = None
    try:
        if case == "busy":
            # Multi-call coreutils selects its program from argv[0], so a copied
            # cat named deck exits before this handshake. Hold the script open
            # and exec cat; lsof +D still sees the installation directory.
            executable = old / "deck"
            executable.write_text('#!/bin/sh\nexec 3<"$0"\nexec cat\n')
            executable.chmod(0o755)
            process = subprocess.Popen([str(executable)], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
            process.stdin.write(b"ready\n")
            process.stdin.flush()
            assert process.stdout.readline() == b"ready\n"
        result = subprocess.run([sys.executable, "-c", code, str(prefix), name], env=env,
                                text=True, capture_output=True, check=False)
        assert (result.returncode == 0) == should_remove, result.stderr
        assert old.exists() == (not should_remove)
        assert current.is_dir()
        assert (prefix / "share/deck/current").resolve() == current
        assert (outside / "keep.txt").read_text() == "author content"
    finally:
        if process is not None:
            process.terminate()
            process.wait(timeout=10)
