"""Checks for scripts/install.sh: dry-run, single-pointer upgrade, conflict refusal, and post-install doctor."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "install.sh"
ROLES = ("deck-master", "deck-content", "deck-design", "deck-review")
SOURCE = REPO / "deck-skill"


def _run(args: list[str], *, env: dict[str, str] | None = None, from_source: bool = True) -> subprocess.CompletedProcess[str]:
    merged = os.environ.copy()
    if env:
        merged.update(env)
    cmd = [str(SCRIPT)]
    if from_source and "--from-source" not in args and "--archive" not in args:
        cmd.append("--from-source")
    cmd.extend(args)
    return subprocess.run(
        cmd,
        cwd=str(REPO),
        text=True,
        capture_output=True,
        env=merged,
        check=False,
    )


@pytest.fixture(autouse=True)
def isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))


def _assert_roles(root: Path) -> None:
    assert not (root / "deck").is_symlink()
    assert not (root / "deck").exists()
    for role in ROLES:
        directory = root / role
        assert directory.is_symlink() and directory.is_dir()
        target = Path(os.readlink(directory))
        assert target.parts[-3:] == ("current", "deck-skill", role)
        installation = directory.resolve().parent.parent
        assert installation.parent.name == "installations"
        assert (directory / "SKILL.md").is_file()
        assert not (directory / "SKILL.md").is_symlink()
        assert (directory / "SKILL.md").read_bytes() == (SOURCE / role / "SKILL.md").read_bytes()
        for name in ("references", "assets"):
            assert (directory / name).resolve() == installation / "deck-skill" / name


def _stub_tools(tmp_path: Path) -> Path:
    # These doubles exercise sequencing and failures, not real package provenance.
    bin_dir = tmp_path / "stub-bin"
    bin_dir.mkdir()
    (bin_dir / "npm").write_text("#!/bin/sh\nexit 0\n")
    (bin_dir / "cargo").write_text("""#!/bin/sh
while [ "$1" != "--root" ]; do shift; done
mkdir -p "$2/bin"
cat <<'DECK' > "$2/bin/deck"
#!/bin/sh
if [ "$1" = doctor ]; then
  if [ -n "${DECK_TEST_DOCTOR_CODE:-}" ]; then
    echo '{"status":"tool"}'
    exit "$DECK_TEST_DOCTOR_CODE"
  fi
  if [ "$DECK_TEST_DOCTOR_FAIL" = 1 ]; then
    echo '{"status":"needs_tool","checks":[{"name":"soffice","available":false}]}'
    exit 3
  fi
  echo '{"status":"ready","checks":[{"name":"python","available":true}]}'
  exit 0
fi
exit 0
DECK
chmod +x "$2/bin/deck"
""")
    (bin_dir / "uv").write_text(f"""#!{sys.executable}
import pathlib, sys
if sys.argv[1:3] == ['python', 'find']:
    print({sys.executable!r})
    raise SystemExit(0)
dest = pathlib.Path(sys.argv[-1]) / 'bin'
dest.mkdir(parents=True)
(dest / 'python').write_text('#!/bin/sh\\nif [ "$DECK_TEST_FAIL" = pip ] && [ "$1" = -m ]; then exit 17; fi\\nif [ "$DECK_TEST_FAIL" = validate ] && [ "$1" = -c ]; then exit 17; fi\\nexit 0\\n')
(dest / 'python').chmod(0o755)
""")
    for name in ("npm", "cargo", "uv"):
        (bin_dir / name).chmod(0o755)
    return bin_dir


def _stub_env(tmp_path: Path) -> dict[str, str]:
    return {"PATH": f"{_stub_tools(tmp_path)}:{os.environ['PATH']}"}


def test_default_dry_run_prints_four_entry_plan_without_writing(tmp_path: Path) -> None:
    prefix = tmp_path / "prefix"
    root = tmp_path / "home" / ".codex" / "skills"
    result = _run(["--dry-run", "--prefix", str(prefix)])
    assert result.returncode == 0, result.stderr
    output = result.stdout
    assert "cargo install" in output and str(REPO / "rust") in output
    assert "uv venv --python 3.12 --seed" in output or "python3.12 -m venv" in output
    assert str(prefix / "share/deck/installations") in output and "/share/deck/venv" in output
    assert "run build" in output
    assert f"deck-bin={prefix / 'bin/deck'}" in output
    assert f"skills-root={root}" in output
    assert "skill-entry=deck action=absent" in output
    assert f"dry-run: {prefix / 'bin/deck'} doctor" in output
    for role in ROLES:
        assert f"skill-entry={role} action=create" in output
        assert f"ln -s {prefix / 'share/deck/current/deck-skill' / role} {root / role}" in output
    assert not prefix.exists() and not root.exists()


def test_source_install_uses_requirements_lock_and_preserves_old_install_when_missing(tmp_path: Path) -> None:
    prefix = tmp_path / "prefix"
    roles = tmp_path / "roles"
    env = _stub_env(tmp_path)

    dry = _run(["--dry-run", "--prefix", str(prefix), "--skills-root", str(roles)], env=env)
    assert dry.returncode == 0, dry.stderr
    assert f"-m pip install -r {REPO / 'deck-tools/requirements.lock'}" in dry.stdout
    assert f"-m pip install --no-deps {REPO / 'deck-tools'}" in dry.stdout

    # First perform a valid install so we can confirm a missing lock file keeps current intact.
    ok = _run(["--prefix", str(prefix), "--skills-root", str(roles)], env=env)
    assert ok.returncode == 0, ok.stderr
    previous_current = (prefix / "share/deck/current").readlink()

    # Create a minimal synthetic checkout copy without deck-tools/requirements.lock.
    fake_repo = tmp_path / "repo-no-lock"
    (fake_repo / "scripts").mkdir(parents=True)
    shutil.copy2(SCRIPT, fake_repo / "scripts/install.sh")
    shutil.copytree(SOURCE, fake_repo / "deck-skill", symlinks=True)
    for d in ("rust", "deck-tools", "frontend"):
        (fake_repo / d).mkdir()
    merged = os.environ.copy()
    merged.update(env)
    missing = subprocess.run(
        [str(fake_repo / "scripts/install.sh"), "--from-source", "--prefix", str(prefix), "--skills-root", str(roles)],
        cwd=str(fake_repo),
        text=True,
        capture_output=True,
        env=merged,
        check=False,
    )
    assert missing.returncode == 2
    assert "requirements.lock" in missing.stderr
    assert (prefix / "share/deck/current").readlink() == previous_current
    still_runs = subprocess.run([str(prefix / "bin/deck"), "doctor"], capture_output=True, text=True, check=False)
    assert still_runs.returncode == 0, still_runs.stderr

    # Verify checked-in lock pins every runtime dependency declared in deck-tools/pyproject.toml.
    lock_names = {
        line.split("==", 1)[0].strip().lower()
        for line in (REPO / "deck-tools/requirements.lock").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    assert {"python-pptx", "pillow", "lxml"}.issubset(lock_names)


def test_script_is_executable() -> None:
    assert SCRIPT.stat().st_mode & stat.S_IXUSR


def test_removed_skill_dir_fails_without_writing(tmp_path: Path) -> None:
    result = _run(["--skill-dir", str(tmp_path / "deck")])
    assert result.returncode == 2
    assert "--skill-dir" in result.stderr and "已取消" in result.stderr
    assert not (tmp_path / "deck").exists()


@pytest.mark.parametrize("custom_root", [False, True])
def test_install_and_repeat_upgrade_switch_current_and_run_doctor(tmp_path: Path, custom_root: bool) -> None:
    root = tmp_path / "roles" if custom_root else tmp_path / "home/.codex/skills"
    prefix = tmp_path / "prefix"
    args = ["--prefix", str(prefix)]
    if custom_root:
        args += ["--skills-root", str(root) + "///"]
    env = _stub_env(tmp_path)
    first = _run(args, env=env)
    assert first.returncode == 0, first.stderr
    assert '"status":"ready"' in first.stdout
    _assert_roles(root)
    first_target = (prefix / "share/deck/current").readlink()
    before = {role: (root / role).lstat().st_ino for role in ROLES}
    plan = _run([*args, "--dry-run"], env=env)
    assert plan.returncode == 0, plan.stderr
    for role in ROLES:
        assert f"skill-entry={role} action=keep" in plan.stdout
    assert "ln -s" not in plan.stdout
    second = _run(args, env=env)
    assert second.returncode == 0, second.stderr
    assert (prefix / "share/deck/current").readlink() != first_target
    assert before == {role: (root / role).lstat().st_ino for role in ROLES}
    _assert_roles(root)


def test_post_install_doctor_missing_tool_warns_without_failing(tmp_path: Path) -> None:
    env = _stub_env(tmp_path)
    env["DECK_TEST_DOCTOR_FAIL"] = "1"
    root = tmp_path / "roles"
    result = _run(["--prefix", str(tmp_path / "prefix"), "--skills-root", str(root)], env=env)
    assert result.returncode == 0, result.stderr
    assert '"status":"needs_tool"' in result.stdout
    assert "警告" in result.stderr and "deck doctor" in result.stderr
    assert "缺少部分渲染工具" in result.stderr and "退出码 3" in result.stderr
    _assert_roles(root)


def test_post_install_doctor_other_failure_does_not_claim_missing_tools(tmp_path: Path) -> None:
    env = _stub_env(tmp_path)
    env["DECK_TEST_DOCTOR_CODE"] = "4"
    root = tmp_path / "roles"
    result = _run(["--prefix", str(tmp_path / "prefix"), "--skills-root", str(root)], env=env)
    assert result.returncode == 0, result.stderr
    assert '"status":"tool"' in result.stdout
    assert "警告" in result.stderr and "deck doctor" in result.stderr
    assert "退出码 4" in result.stderr
    assert "缺少部分渲染工具" not in result.stderr
    _assert_roles(root)


@pytest.mark.parametrize("occupancy", ["file", "directory", "symlink", "dangling"])
def test_conflict_leaves_all_paths_untouched(tmp_path: Path, occupancy: str) -> None:
    root = tmp_path / "roles"
    root.mkdir()
    occupied = root / "deck-review"
    foreign = tmp_path / "foreign-skill"
    if occupancy == "file":
        occupied.write_text("author file")
    elif occupancy == "directory":
        occupied.mkdir()
        (occupied / "NOTES").write_text("author note")
    else:
        if occupancy == "symlink":
            foreign.mkdir()
        occupied.symlink_to(foreign)
    before = {
        str(p): (os.readlink(p) if p.is_symlink() else p.read_bytes() if p.is_file() else None)
        for p in root.rglob("*")
    }
    result = _run(["--prefix", str(tmp_path / "prefix"), "--skills-root", str(root)], env=_stub_env(tmp_path))
    assert result.returncode == 2
    assert str(occupied) in result.stderr
    if occupancy in ("symlink", "dangling"):
        assert str(foreign) in result.stderr
    after = {
        str(p): (os.readlink(p) if p.is_symlink() else p.read_bytes() if p.is_file() else None)
        for p in root.rglob("*")
    }
    assert before == after
    assert not (tmp_path / "prefix").exists()


@pytest.mark.parametrize("occupancy", ["file", "directory", "symlink", "dangling"])
def test_unmanaged_deck_warns_and_preserves_entry(tmp_path: Path, occupancy: str) -> None:
    root = tmp_path / "roles"
    root.mkdir()
    deck = root / "deck"
    foreign = tmp_path / "foreign"
    if occupancy == "file":
        deck.write_text("other skill")
    elif occupancy == "directory":
        deck.mkdir()
        (deck / "NOTES").write_text("author note")
    else:
        if occupancy == "symlink":
            foreign.mkdir()
        deck.symlink_to(foreign)
    before = deck.lstat().st_ino
    result = _run(["--prefix", str(tmp_path / "prefix"), "--skills-root", str(root)], env=_stub_env(tmp_path))
    assert result.returncode == 0, result.stderr
    assert str(deck) in result.stderr and "抢触发" in result.stderr
    assert deck.lstat().st_ino == before
    for role in ROLES:
        assert (root / role).is_symlink()


@pytest.mark.parametrize("stage", ["npm", "cargo", "venv", "pip", "validate"])
def test_preparation_failure_keeps_current_and_all_entries(tmp_path: Path, stage: str) -> None:
    prefix = tmp_path / "prefix"
    root = tmp_path / "roles"
    env = _stub_env(tmp_path)
    args = ["--prefix", str(prefix), "--skills-root", str(root)]
    assert _run(args, env=env).returncode == 0
    current = prefix / "share/deck/current"
    target = current.readlink()
    entry = (prefix / "bin/deck").read_bytes()
    links = {role: (root / role).readlink() for role in ROLES}
    bin_dir = tmp_path / "stub-bin"
    if stage in ("npm", "cargo"):
        (bin_dir / stage).write_text("#!/bin/sh\nexit 17\n")
    elif stage == "venv":
        path = bin_dir / "uv"
        path.write_text(path.read_text().replace("dest = pathlib.Path", "raise SystemExit(17)\ndest = pathlib.Path"))
    else:
        env["DECK_TEST_FAIL"] = stage
    result = _run(args, env=env)
    assert result.returncode == 17, result.stderr
    assert ("validate" if stage == "validate" else "prepare") in result.stderr
    assert current.readlink() == target
    assert (prefix / "bin/deck").read_bytes() == entry
    assert {role: (root / role).readlink() for role in ROLES} == links


def test_unknown_binary_is_not_executed_or_replaced(tmp_path: Path) -> None:
    prefix = tmp_path / "prefix"
    entry = prefix / "bin/deck"
    entry.parent.mkdir(parents=True)
    marker = tmp_path / "executed"
    source = f"#!/bin/sh\ntouch '{marker}'\n"
    entry.write_text(source)
    entry.chmod(0o755)
    result = _run(["--prefix", str(prefix), "--skills-root", str(tmp_path / "roles")], env=_stub_env(tmp_path))
    assert result.returncode == 2
    assert str(entry) in result.stderr
    assert entry.read_text() == source
    assert not marker.exists()


def _uv_missing_python(tmp_path: Path, *, failure: str = "") -> Path:
    tool = tmp_path / "stub-bin/uv"
    builder = tool.with_name("uv-builder")
    tool.rename(builder)
    downloaded = tmp_path / "downloaded-python"
    tool.write_text(f'''#!{sys.executable}
import os, pathlib, sys
downloaded = pathlib.Path({str(downloaded)!r})
if sys.argv[1:3] == ['python', 'find']:
    if not downloaded.exists() or {failure == 'find'!r}:
        raise SystemExit(2)
    print({sys.executable!r})
elif sys.argv[1:3] == ['python', 'install']:
    if {failure == 'install'!r}:
        raise SystemExit(17)
    downloaded.write_text('3.12')
else:
    os.execv({str(builder)!r}, [{str(builder)!r}, *sys.argv[1:]])
''')
    tool.chmod(0o755)
    return downloaded


def test_uv_installs_missing_python_before_installing_components(tmp_path: Path) -> None:
    env = _stub_env(tmp_path)
    downloaded = _uv_missing_python(tmp_path)
    root = tmp_path / "roles"
    result = _run(["--prefix", str(tmp_path / "prefix"), "--skills-root", str(root)], env=env)
    assert result.returncode == 0, result.stderr
    assert downloaded.read_text() == "3.12"
    _assert_roles(root)


def test_dry_run_with_missing_python_never_downloads_or_writes(tmp_path: Path) -> None:
    env = _stub_env(tmp_path)
    downloaded = _uv_missing_python(tmp_path)
    prefix = tmp_path / "prefix"
    root = tmp_path / "roles"
    result = _run(["--dry-run", "--prefix", str(prefix), "--skills-root", str(root)], env=env)
    assert result.returncode == 3, result.stderr
    assert "3.12" in result.stderr and "--dry-run" in result.stderr
    assert "uv python install 3.12" in result.stderr
    assert not downloaded.exists() and not prefix.exists() and not root.exists()


@pytest.mark.parametrize("failure", ["install", "find"])
def test_python_preparation_failure_reports_phase_without_installing_entries(tmp_path: Path, failure: str) -> None:
    env = _stub_env(tmp_path)
    _uv_missing_python(tmp_path, failure=failure)
    prefix = tmp_path / "prefix"
    root = tmp_path / "roles"
    result = _run(["--prefix", str(prefix), "--skills-root", str(root)], env=env)
    assert result.returncode == (17 if failure == "install" else 3), result.stderr
    assert "prepare-python" in result.stderr
    assert not prefix.exists() and not root.exists()


def test_install_without_uv_uses_python312(tmp_path: Path) -> None:
    env = _stub_env(tmp_path)
    bin_dir = tmp_path / "stub-bin"
    builder = bin_dir / "venv-builder"
    (bin_dir / "uv").rename(builder)
    python = bin_dir / "python3.12"
    python.write_text(f'''#!{sys.executable}
import os, sys
if sys.argv[1:3] == ['-m', 'venv']:
    os.execv({str(builder)!r}, [{str(builder)!r}, 'venv', sys.argv[-1]])
os.execv({sys.executable!r}, [{sys.executable!r}, *sys.argv[1:]])
''')
    python.chmod(0o755)
    for name in ("bash", "dirname", "date", "readlink", "cat", "cmp", "mkdir", "cp", "mktemp", "env", "rm", "rmdir", "ln", "chmod"):
        executable = shutil.which(name)
        assert executable is not None
        (bin_dir / name).symlink_to(executable)
    env["PATH"] = str(bin_dir)
    root = tmp_path / "roles"
    result = _run(["--prefix", str(tmp_path / "prefix"), "--skills-root", str(root)], env=env)
    assert result.returncode == 0, result.stderr
    _assert_roles(root)


@pytest.mark.parametrize("nested", [False, True])
def test_command_substitution_failure_reports_phase_once(tmp_path: Path, nested: bool) -> None:
    env = _stub_env(tmp_path)
    failure = tmp_path / "stub-bin/mktemp"
    failure.write_text("#!/bin/sh\nexit 17\n")
    failure.chmod(0o755)
    if nested:
        startup = tmp_path / "bash-startup"
        startup.write_text('mktemp() { local result; result=$(command mktemp "$@"); printf "%s\\n" "$result"; }\n')
        env["BASH_ENV"] = str(startup)
    result = _run(["--prefix", str(tmp_path / "prefix"), "--skills-root", str(tmp_path / "roles")], env=env)
    assert result.returncode == 17, result.stderr
    assert result.stderr.count("阶段失败") == 1, result.stderr
    assert "validate" in result.stderr


def test_python312_named_shim_with_wrong_version_is_rejected(tmp_path: Path) -> None:
    env = _stub_env(tmp_path)
    bin_dir = tmp_path / "stub-bin"
    (bin_dir / "uv").unlink()
    python = bin_dir / "python3.12"
    python.write_text(f'''#!{sys.executable}
import sys
sys.version_info = (3, 13, 0)
exec(sys.argv[2])
''')
    python.chmod(0o755)
    for name in ("bash", "dirname", "date"):
        (bin_dir / name).symlink_to(shutil.which(name))
    env["PATH"] = str(bin_dir)
    prefix = tmp_path / "prefix"
    result = _run(["--prefix", str(prefix)], env=env)
    assert result.returncode == 3, result.stderr
    assert "prepare-python" in result.stderr and "Python 3.12" in result.stderr
    assert not prefix.exists()


def test_nondefault_prefix_names_its_binary_when_an_older_deck_is_first(tmp_path: Path) -> None:
    old_bin = tmp_path / "old-bin"
    old_bin.mkdir()
    old_deck = old_bin / "deck"
    old_deck.write_text("#!/bin/sh\necho old\n")
    old_deck.chmod(0o755)
    env = _stub_env(tmp_path)
    env["PATH"] = f"{old_bin}:{env['PATH']}"
    prefix = tmp_path / "prefix"
    root = tmp_path / "roles"
    result = _run(["--prefix", str(prefix), "--skills-root", str(root)], env=env)
    assert result.returncode == 0, result.stderr
    binary = str(prefix / "bin/deck")
    installed = (root / "deck-master" / "references" / "commands.md").read_text()
    assert binary in installed
    assert "<prefix>/bin/deck" not in installed
    assert "<prefix>/bin/deck" in (SOURCE / "references/commands.md").read_text()
    assert str(old_deck) in result.stdout
    assert binary in result.stdout
    source_path = (SOURCE / "references/commands.md").resolve()
    assert (root / "deck-master" / "references" / "commands.md").resolve() != source_path

    ahead = tmp_path / "ahead"
    ahead_root = tmp_path / "ahead-roles"
    ahead_env = dict(env)
    ahead_env["PATH"] = f"{ahead / 'bin'}:{env['PATH']}"
    ahead_result = _run(["--prefix", str(ahead), "--skills-root", str(ahead_root)], env=ahead_env)
    assert ahead_result.returncode == 0, ahead_result.stderr
    ahead_binary = str(ahead / "bin/deck")
    ahead_text = (ahead_root / "deck-content" / "references" / "commands.md").read_text()
    assert ahead_binary in ahead_text
    assert "<prefix>/bin/deck" not in ahead_text
    assert str(old_deck) not in ahead_result.stdout
    assert ahead_binary in ahead_result.stdout

    default = tmp_path / "home" / ".local"
    default_root = tmp_path / "default-roles"
    default_result = _run(["--prefix", str(default), "--skills-root", str(default_root)], env=env)
    assert default_result.returncode == 0, default_result.stderr
    default_text = (default_root / "deck-review" / "references" / "commands.md").read_text()
    assert default_text == (SOURCE / "references/commands.md").read_text()
    assert str(old_deck) in default_result.stdout
    assert str(default / "bin/deck") in default_result.stdout


def test_isolated_prefix_and_skills_root_dry_run_install_and_conflict_guard(tmp_path: Path) -> None:
    old_bin = tmp_path / "old-bin"
    old_bin.mkdir()
    old_deck = old_bin / "deck"
    old_deck.write_text("#!/bin/sh\necho 'format 4 only' >&2\nexit 2\n")
    old_deck.chmod(0o755)

    env = _stub_env(tmp_path)
    env["PATH"] = f"{old_bin}:{env['PATH']}"
    prefix = tmp_path / "deck-2.0"
    skills = tmp_path / "deck-2.0-skills"

    # 1. Dry-run plans without writing anything.
    dry = _run(["--prefix", str(prefix), "--skills-root", str(skills), "--dry-run"], env=env)
    assert dry.returncode == 0, dry.stderr
    assert not prefix.exists()
    assert not skills.exists()

    # 2. Isolated install keeps older PATH untouched while binding binary, venv, and 4 roles together.
    installed = _run(["--prefix", str(prefix), "--skills-root", str(skills)], env=env)
    assert installed.returncode == 0, installed.stderr
    assert old_deck.read_text() == "#!/bin/sh\necho 'format 4 only' >&2\nexit 2\n"
    binary = prefix / "bin" / "deck"
    current = (prefix / "share" / "deck" / "current").resolve()
    assert binary.is_file()
    for role in ("deck-master", "deck-content", "deck-design", "deck-review"):
        role_link = skills / role
        assert role_link.is_symlink()
        assert role_link.resolve() == current / "deck-skill" / role
        assert str(binary) in (role_link / "references" / "commands.md").read_text()

    # 3. Occupied unmanaged CLI + all four role paths exit 2 before any write and stay intact.
    busy_prefix = tmp_path / "busy-prefix"
    busy_skills = tmp_path / "busy-skills"
    (busy_prefix / "bin").mkdir(parents=True)
    (busy_prefix / "bin" / "deck").write_text("#!/bin/sh\necho unmanaged-cli\n")
    (busy_prefix / "bin" / "deck").chmod(0o755)
    busy_skills.mkdir(parents=True)
    foreign_target = tmp_path / "foreign-role"
    foreign_target.mkdir()
    for role in ("deck-master", "deck-content", "deck-design", "deck-review"):
        (busy_skills / role).symlink_to(foreign_target)

    conflict = _run(["--prefix", str(busy_prefix), "--skills-root", str(busy_skills)], env=env)
    assert conflict.returncode == 2
    assert (busy_prefix / "bin" / "deck").read_text() == "#!/bin/sh\necho unmanaged-cli\n"
    assert not (busy_prefix / "share" / "deck" / "installations").exists()
    for role in ("deck-master", "deck-content", "deck-design", "deck-review"):
        assert (busy_skills / role).is_symlink()
        assert (busy_skills / role).resolve() == foreign_target.resolve()


def test_successful_validation_removes_only_its_temporary_probe(tmp_path: Path) -> None:
    env = _stub_env(tmp_path)
    temporary = tmp_path / "temporary"
    temporary.mkdir()
    sentinel = temporary / "author.txt"
    sentinel.write_text("keep this")
    env["TMPDIR"] = str(temporary)
    result = _run(["--prefix", str(tmp_path / "prefix"), "--skills-root", str(tmp_path / "roles")], env=env)
    assert result.returncode == 0, result.stderr
    assert list(temporary.iterdir()) == [sentinel]
    assert sentinel.read_text() == "keep this"


@pytest.mark.parametrize("fail_at", ["new", "material"])
def test_validation_probe_failure_cleans_temp_dir_and_preserves_existing_install(tmp_path: Path, fail_at: str) -> None:
    prefix = tmp_path / "prefix"
    roles = tmp_path / "roles"
    ok_env = _stub_env(tmp_path)
    first = _run(["--prefix", str(prefix), "--skills-root", str(roles)], env=ok_env)
    assert first.returncode == 0, first.stderr
    previous_current = (prefix / "share/deck/current").readlink()

    # Build a failing stub cargo whose installed deck fails at either `new` or `material add`.
    fail_root = tmp_path / f"fail-{fail_at}"
    fail_root.mkdir()
    fail_bin = _stub_tools(fail_root)
    # Run real JSON parsing on the material-probe check so piping a failing deck
    # directly into python would reproduce pipefail exit-code clobbering.
    (fail_bin / "uv").write_text(
        f"""#!{sys.executable}
import pathlib, sys
if sys.argv[1:3] == ['python', 'find']:
    print({sys.executable!r})
    raise SystemExit(0)
dest = pathlib.Path(sys.argv[-1]) / 'bin'
dest.mkdir(parents=True)
(dest / 'python').write_text(
    '#!/bin/sh\\n'
    'if [ "$1" = -c ] && case "$2" in *sys.stdin*) true ;; *) false ;; esac; then\\n'
    '  exec {sys.executable} "$@"\\n'
    'fi\\n'
    'exit 0\\n',
    encoding='utf-8',
)
(dest / 'python').chmod(0o755)
""",
        encoding="utf-8",
    )
    (fail_bin / "uv").chmod(0o755)
    (fail_bin / "cargo").write_text(
        f"""#!/bin/sh
while [ "$1" != "--root" ]; do shift; done
mkdir -p "$2/bin"
cat <<'DECK' > "$2/bin/deck"
#!/bin/sh
if [ "$1" = new ] && [ "{fail_at}" = new ]; then
  echo "injected probe new failure" >&2
  exit 23
fi
if [ "$3" = material ] && [ "{fail_at}" = material ]; then
  echo "injected probe material failure" >&2
  exit 29
fi
exit 0
DECK
chmod +x "$2/bin/deck"
""",
        encoding="utf-8",
    )
    (fail_bin / "cargo").chmod(0o755)

    temporary = tmp_path / f"tmp-{fail_at}"
    temporary.mkdir()
    sentinel = temporary / "unrelated.txt"
    sentinel.write_text("do not delete", encoding="utf-8")
    fail_env = {"PATH": f"{fail_bin}:{os.environ['PATH']}", "TMPDIR": str(temporary)}

    failed = _run(["--prefix", str(prefix), "--skills-root", str(roles)], env=fail_env)
    expected_rc = 23 if fail_at == "new" else 29
    assert failed.returncode == expected_rc, failed.stderr
    assert f"injected probe {fail_at} failure" in failed.stderr
    assert "JSONDecodeError" not in failed.stderr
    assert list(temporary.iterdir()) == [sentinel]
    assert sentinel.read_text(encoding="utf-8") == "do not delete"
    assert (prefix / "share/deck/current").readlink() == previous_current
    still_runs = subprocess.run([str(prefix / "bin/deck"), "doctor"], capture_output=True, text=True, check=False)
    assert still_runs.returncode == 0, still_runs.stderr


def _make_prebuilt_bundle(tmp_path: Path, *, lock: bool = True) -> tuple[Path, Path]:
    import hashlib
    import tarfile

    stage = tmp_path / "bundle-stage"
    (stage / "bin").mkdir(parents=True)
    (stage / "wheels").mkdir(parents=True)
    deck_bin = stage / "bin/deck"
    deck_bin.write_text("#!/bin/sh\nif [ \"$1\" = doctor ]; then echo '{\"status\":\"ready\"}'; fi\nexit 0\n")
    deck_bin.chmod(0o755)
    (stage / "wheels/deck_tools-1.1.4-py3-none-any.whl").write_bytes(b"fake-wheel")
    entries = ["bin", "wheels", "deck-skill"]
    if lock:
        (stage / "requirements.lock").write_text("lxml==6.1.3\n")
        entries.append("requirements.lock")
    shutil.copytree(SOURCE, stage / "deck-skill", symlinks=True)
    archive = tmp_path / "deck-master-v1.1.4-test.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        for entry in entries:
            tar.add(stage / entry, arcname=entry)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    sha_file = tmp_path / "deck-master-v1.1.4-test.tar.gz.sha256"
    sha_file.write_text(f"{digest}  {archive.name}\n")
    return archive, sha_file


def _prebuilt_path(tmp_path: Path) -> str:
    # A PATH without cargo or npm, so a passing prebuilt install cannot be a source build.
    bin_dir = tmp_path / "no-rust-node-bin"
    bin_dir.mkdir()
    (bin_dir / "uv").write_text(f"""#!{sys.executable}
import pathlib, sys
if sys.argv[1:3] == ['python', 'find']:
    print({sys.executable!r})
    raise SystemExit(0)
dest = pathlib.Path(sys.argv[-1]) / 'bin'
dest.mkdir(parents=True)
(dest / 'python').write_text('#!/bin/sh\\nexit 0\\n')
(dest / 'python').chmod(0o755)
""")
    (bin_dir / "uv").chmod(0o755)
    for name in ("bash", "sh", "dirname", "basename", "date", "readlink", "cat", "cmp", "mkdir", "cp", "mktemp", "env", "rm", "rmdir", "ln", "chmod", "tar", "gzip", "uname", "awk", "head", "sed", "curl"):
        executable = shutil.which(name)
        assert executable is not None
        (bin_dir / name).symlink_to(executable)
    return str(bin_dir)


def test_default_install_builds_from_source(tmp_path: Path) -> None:
    prefix = tmp_path / "prefix"
    root = tmp_path / "roles"
    dry = _run(
        ["--dry-run", "--prefix", str(prefix), "--skills-root", str(root)],
        env=_stub_env(tmp_path),
        from_source=False,
    )
    assert dry.returncode == 0, dry.stderr
    assert "mode=source" in dry.stdout
    assert "cargo install" in dry.stdout
    assert "releases/download/" not in dry.stdout
    assert not prefix.exists()


def test_version_flag_plans_a_prebuilt_download(tmp_path: Path) -> None:
    dry = _run(
        ["--dry-run", "--version", "v1.1.4", "--prefix", str(tmp_path / "prefix"), "--skills-root", str(tmp_path / "roles")],
        from_source=False,
    )
    assert dry.returncode == 0, dry.stderr
    assert "mode=prebuilt" in dry.stdout
    assert "releases/download/v1.1.4/" in dry.stdout
    assert ".sha256" in dry.stdout


def test_remote_archive_without_sha256_is_rejected(tmp_path: Path) -> None:
    prefix = tmp_path / "prefix"
    result = _run(
        ["--archive", "https://example.invalid/deck.tar.gz", "--prefix", str(prefix), "--skills-root", str(tmp_path / "roles")],
        from_source=False,
    )
    assert result.returncode == 2
    assert "--sha256" in result.stderr
    assert "不能跳过校验" in result.stderr
    assert not prefix.exists()


def test_prebuilt_download_failure_names_the_archive(tmp_path: Path) -> None:
    bin_dir = tmp_path / "curl-bin"
    bin_dir.mkdir()
    (bin_dir / "curl").write_text("#!/bin/sh\nexit 22\n")
    (bin_dir / "curl").chmod(0o755)
    result = _run(
        ["--version", "v9.9.9", "--prefix", str(tmp_path / "prefix"), "--skills-root", str(tmp_path / "roles")],
        env={"PATH": f"{bin_dir}:{os.environ['PATH']}"},
        from_source=False,
    )
    assert result.returncode == 22
    assert "下载预编译包失败" in result.stderr
    assert "--from-source" in result.stderr
    assert "prepare 阶段失败" not in result.stderr


def test_prebuilt_archive_install_without_rust_or_node(tmp_path: Path) -> None:
    prefix = tmp_path / "prefix"
    root = tmp_path / "roles"
    archive, sha_file = _make_prebuilt_bundle(tmp_path)
    env = {"PATH": _prebuilt_path(tmp_path)}

    bad_sha = _run(
        ["--archive", str(archive), "--sha256", "0" * 64, "--prefix", str(prefix), "--skills-root", str(root)],
        env=env,
        from_source=False,
    )
    assert bad_sha.returncode != 0
    assert "SHA-256" in bad_sha.stderr
    assert not (prefix / "share/deck/current").exists()

    omitted = _run(
        ["--archive", str(archive), "--prefix", str(tmp_path / "local-prefix"), "--skills-root", str(tmp_path / "local-roles")],
        env=env,
        from_source=False,
    )
    assert omitted.returncode == 0, omitted.stderr
    _assert_roles(tmp_path / "local-roles")

    ok = _run(
        ["--archive", str(archive), "--sha256", str(sha_file), "--prefix", str(prefix), "--skills-root", str(root)],
        env=env,
        from_source=False,
    )
    assert ok.returncode == 0, ok.stderr
    assert '"status":"ready"' in ok.stdout
    _assert_roles(root)


def test_prebuilt_bundle_without_requirements_lock_fails(tmp_path: Path) -> None:
    prefix = tmp_path / "prefix"
    archive, sha_file = _make_prebuilt_bundle(tmp_path / "unlocked", lock=False)
    result = _run(
        ["--archive", str(archive), "--sha256", str(sha_file), "--prefix", str(prefix), "--skills-root", str(tmp_path / "roles")],
        env={"PATH": _prebuilt_path(tmp_path)},
        from_source=False,
    )
    assert result.returncode == 2
    assert "requirements.lock" in result.stderr
    assert "--no-deps" in result.stderr
    assert not (prefix / "share/deck/current").exists()


@pytest.mark.parametrize("kind", ["multi", "raw", "missing", "duplicate"])
def test_prebuilt_checksum_selects_the_exact_archive(tmp_path, kind):
    archive, checksum = _make_prebuilt_bundle(tmp_path)
    original = checksum.read_text()
    digest = original.split()[0]
    checksum.write_text({
        "multi": "0" * 64 + "  other-platform.tar.gz\n" + original,
        "raw": digest + "\n",
        "missing": "0" * 64 + "  other-platform.tar.gz\n",
        "duplicate": original + original,
    }[kind])
    prefix = tmp_path / "prefix"
    result = _run(["--archive", str(archive), "--sha256", str(checksum),
        "--prefix", str(prefix), "--skills-root", str(tmp_path / "roles")],
        env={"PATH": _prebuilt_path(tmp_path)}, from_source=False)
    if kind in ("missing", "duplicate"):
        assert result.returncode != 0
        assert not (prefix / "share/deck/current").exists()
    else:
        assert result.returncode == 0, result.stderr
        _assert_roles(tmp_path / "roles")


def test_help_and_missing_sha256_value_document_url_usage() -> None:
    help_res = subprocess.run(
        ["bash", str(SCRIPT), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert help_res.returncode == 0, help_res.stderr
    assert "--sha256 PATH|URL|HEX" in help_res.stdout
    assert "SHA256SUMS" in help_res.stdout
    assert "--from-source" in help_res.stdout

    missing_res = subprocess.run(
        ["bash", str(SCRIPT), "--sha256"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert missing_res.returncode == 2
    assert "--sha256" in missing_res.stderr
    assert "URL" in missing_res.stderr


@pytest.mark.parametrize("tag", ["v2.0.0-rc1", "v2.0.0"])
def test_release_notes_and_dry_run_paths_align_for_rc_and_ga(tmp_path: Path, tag: str) -> None:
    prefix = tmp_path / f"prefix-{tag}"
    skills = tmp_path / f"skills-{tag}"
    sums_url = f"https://github.com/MainQuestAI/Deck-Master/releases/download/{tag}/SHA256SUMS"
    result = _run(
        [
            "--version",
            tag,
            "--sha256",
            sums_url,
            "--prefix",
            str(prefix),
            "--skills-root",
            str(skills),
            "--dry-run",
        ],
        from_source=False,
    )
    assert result.returncode == 0, result.stderr
    assert "mode=prebuilt" in result.stdout
    assert f"archive=https://github.com/MainQuestAI/Deck-Master/releases/download/{tag}/deck-master-{tag}-" in result.stdout
    assert f"sha256={sums_url}" in result.stdout
    assert not prefix.exists()
    assert not skills.exists()

    notes_path = REPO / "docs" / "releases" / f"{tag.removeprefix('v')}.md"
    assert notes_path.is_file(), f"missing release notes file {notes_path}"
    notes_text = notes_path.read_text(encoding="utf-8")
    assert sums_url in notes_text
    assert f"deck-master-{tag}-darwin-arm64.tar.gz" in notes_text
    assert f"deck-master-{tag}-linux-x86_64.tar.gz" in notes_text
    assert "--from-source" in notes_text


def test_source_and_prebuilt_installs_strip_os_metadata_without_touching_source_or_other_dotfiles(
    tmp_path: Path,
) -> None:
    import hashlib
    import tarfile

    # Build a synthetic checkout copy whose deck-skill contains nested .DS_Store, ._ files, and a legitimate .keep file.
    fake_repo = tmp_path / "repo"
    (fake_repo / "scripts").mkdir(parents=True)
    shutil.copy2(SCRIPT, fake_repo / "scripts/install.sh")
    shutil.copytree(SOURCE, fake_repo / "deck-skill", symlinks=True)
    for d in ("rust", "deck-tools", "frontend"):
        (fake_repo / d).mkdir()
    shutil.copy2(REPO / "deck-tools/requirements.lock", fake_repo / "deck-tools/requirements.lock")
    junk_paths = [
        fake_repo / "deck-skill/.DS_Store",
        fake_repo / "deck-skill/deck-master/.DS_Store",
        fake_repo / "deck-skill/references/._commands.md",
    ]
    for jp in junk_paths:
        jp.write_bytes(b"junk")
    legit_hidden = fake_repo / "deck-skill/references/.keep"
    legit_hidden.write_text("keep", encoding="utf-8")

    # 1. Source install strips OS metadata from installed copy while preserving source files and .keep.
    src_prefix = tmp_path / "src-prefix"
    src_roles = tmp_path / "src-roles"
    src_stubs = tmp_path / "src-stubs"
    src_stubs.mkdir()
    merged = os.environ.copy()
    merged.update(_stub_env(src_stubs))
    src_res = subprocess.run(
        [str(fake_repo / "scripts/install.sh"), "--from-source", "--prefix", str(src_prefix), "--skills-root", str(src_roles)],
        cwd=str(fake_repo),
        text=True,
        capture_output=True,
        env=merged,
        check=False,
    )
    assert src_res.returncode == 0, src_res.stderr
    _assert_roles(src_roles)
    src_installed_skill = (src_prefix / "share/deck/current/deck-skill").resolve()
    src_names = {p.name for p in src_installed_skill.rglob("*")}
    assert ".DS_Store" not in src_names
    assert not any(name.startswith("._") for name in src_names)
    assert (src_installed_skill / "references/.keep").read_text(encoding="utf-8") == "keep"
    for jp in junk_paths:
        assert jp.exists(), "source checkout files must remain untouched"

    # 2. Prebuilt install from a dirty archive also strips OS metadata while keeping roles and .keep.
    stage = tmp_path / "dirty-bundle"
    (stage / "bin").mkdir(parents=True)
    (stage / "wheels").mkdir(parents=True)
    deck_bin = stage / "bin/deck"
    deck_bin.write_text("#!/bin/sh\nif [ \"$1\" = doctor ]; then echo '{\"status\":\"ready\"}'; fi\nexit 0\n")
    deck_bin.chmod(0o755)
    (stage / "wheels/deck_tools-2.0.0-py3-none-any.whl").write_bytes(b"fake-wheel")
    (stage / "requirements.lock").write_text("lxml==6.1.3\n")
    shutil.copytree(fake_repo / "deck-skill", stage / "deck-skill", symlinks=True)
    # Remove synthetic non-AppleDouble ._ file before tarring so macOS BSD tar extraction does not reject invalid AppleDouble headers;
    # source-install and release-assembly tests cover ._* directly, while this dirty archive tests .DS_Store / Thumbs.db.
    (stage / "deck-skill/references/._commands.md").unlink()
    (stage / "deck-skill/assets/Thumbs.db").write_bytes(b"junk")
    archive = tmp_path / "deck-master-v2.0.0-dirty.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        for entry in ("bin", "wheels", "requirements.lock", "deck-skill"):
            tar.add(stage / entry, arcname=entry)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    sha_file = tmp_path / "deck-master-v2.0.0-dirty.tar.gz.sha256"
    sha_file.write_text(f"{digest}  {archive.name}\n", encoding="utf-8")

    pre_prefix = tmp_path / "pre-prefix"
    pre_roles = tmp_path / "pre-roles"
    pre_stubs = tmp_path / "pre-stubs"
    pre_stubs.mkdir()
    pre_res = _run(
        ["--archive", str(archive), "--sha256", str(sha_file), "--prefix", str(pre_prefix), "--skills-root", str(pre_roles)],
        env={"PATH": _prebuilt_path(pre_stubs)},
        from_source=False,
    )
    assert pre_res.returncode == 0, pre_res.stderr
    _assert_roles(pre_roles)
    pre_installed_skill = (pre_prefix / "share/deck/current/deck-skill").resolve()
    pre_names = {p.name for p in pre_installed_skill.rglob("*")}
    assert ".DS_Store" not in pre_names
    assert not any(name.startswith("._") for name in pre_names)
    assert (pre_installed_skill / "references/.keep").read_text(encoding="utf-8") == "keep"


@pytest.mark.parametrize(
    "extra_args",
    [
        ["--archive", "http://example.invalid/deck.tar.gz", "--sha256", "0" * 64],
        ["--archive", "HTTP://example.invalid/deck.tar.gz", "--sha256", "0" * 64, "--dry-run"],
        ["--archive", "https://example.invalid/deck.tar.gz", "--sha256", "http://example.invalid/SHA256SUMS"],
        ["--archive", "https://example.invalid/deck.tar.gz", "--sha256", "HTTP://example.invalid/SHA256SUMS", "--dry-run"],
        ["--version", "v2.0.0-rc1", "--sha256", "http://example.invalid/SHA256SUMS"],
    ],
)
def test_plaintext_http_archive_or_sha256_is_rejected_before_curl_or_writes(
    tmp_path: Path, extra_args: list[str]
) -> None:
    prefix = tmp_path / "prefix"
    roles = tmp_path / "roles"
    marker = tmp_path / "curl-called"
    bin_dir = tmp_path / "trap-curl-bin"
    bin_dir.mkdir()
    curl_stub = bin_dir / "curl"
    curl_stub.write_text(f"#!/bin/sh\nprintf called > '{marker}'\nexit 99\n", encoding="utf-8")
    curl_stub.chmod(0o755)

    result = _run(
        [*extra_args, "--prefix", str(prefix), "--skills-root", str(roles)],
        env={"PATH": f"{bin_dir}:{os.environ['PATH']}"},
        from_source=False,
    )
    assert result.returncode == 2, result.stderr
    assert "http://" in result.stderr
    assert "https://" in result.stderr
    assert "--from-source" in result.stderr
    assert not marker.exists(), "curl must never run for rejected plaintext http:// URLs"
    assert not prefix.exists()
    assert not roles.exists()


def test_local_archive_rejects_http_sha256_and_installs_offline_without_curl(tmp_path: Path) -> None:
    archive, sha_file = _make_prebuilt_bundle(tmp_path)
    base_bin = Path(_prebuilt_path(tmp_path))
    (base_bin / "curl").unlink()

    # Local archive + plaintext http:// --sha256 must fail with exit 2 before writes.
    bad_prefix = tmp_path / "bad-prefix"
    bad_res = _run(
        [
            "--archive",
            str(archive),
            "--sha256",
            "http://example.invalid/SHA256SUMS",
            "--prefix",
            str(bad_prefix),
            "--skills-root",
            str(tmp_path / "bad-roles"),
        ],
        env={"PATH": str(base_bin)},
        from_source=False,
    )
    assert bad_res.returncode == 2
    assert "http://" in bad_res.stderr
    assert not bad_prefix.exists()

    # Local archive without curl installs cleanly offline (both with and without local sha256).
    for suffix, extra in [("no-sha", []), ("with-sha", ["--sha256", str(sha_file)])]:
        prefix = tmp_path / f"offline-{suffix}-prefix"
        roles = tmp_path / f"offline-{suffix}-roles"
        res = _run(
            ["--archive", str(archive), *extra, "--prefix", str(prefix), "--skills-root", str(roles)],
            env={"PATH": str(base_bin)},
            from_source=False,
        )
        assert res.returncode == 0, res.stderr
        _assert_roles(roles)


def test_https_archive_and_https_sha256_enforce_proto_and_preserve_current_on_bad_digest(
    tmp_path: Path,
) -> None:
    archive, sha_file = _make_prebuilt_bundle(tmp_path)
    base_bin = Path(_prebuilt_path(tmp_path))
    (base_bin / "curl").unlink()
    curl_log = tmp_path / "curl.log"
    archive_url = f"https://example.invalid/releases/{archive.name}"
    sha_url = "https://example.invalid/releases/SHA256SUMS"
    bad_sha_url = "https://example.invalid/releases/BAD_SHA256SUMS"
    bad_sha_file = tmp_path / "BAD_SHA256SUMS"
    bad_sha_file.write_text(f"{'0' * 64}  {archive.name}\n", encoding="utf-8")

    (base_bin / "curl").write_text(
        f"""#!{sys.executable}
import pathlib, shutil, sys
args = sys.argv[1:]
with open({str(curl_log)!r}, "a", encoding="utf-8") as log:
    log.write(" ".join(args) + "\\n")
assert "--proto" in args and "=https" in args, args
assert "--proto-redir" in args, args
out = args[args.index("-o") + 1]
url = next(a for a in args if a.lower().startswith("https://"))
mapping = {{
    {archive_url!r}: {str(archive)!r},
    {sha_url!r}: {str(sha_file)!r},
    {bad_sha_url!r}: {str(bad_sha_file)!r},
}}
if url not in mapping:
    raise SystemExit(22)
shutil.copyfile(mapping[url], out)
""",
        encoding="utf-8",
    )
    (base_bin / "curl").chmod(0o755)

    prefix = tmp_path / "https-prefix"
    roles = tmp_path / "https-roles"
    ok = _run(
        [
            "--archive",
            archive_url,
            "--sha256",
            sha_url,
            "--prefix",
            str(prefix),
            "--skills-root",
            str(roles),
        ],
        env={"PATH": str(base_bin)},
        from_source=False,
    )
    assert ok.returncode == 0, ok.stderr
    _assert_roles(roles)
    previous_current = (prefix / "share/deck/current").readlink()
    logged = curl_log.read_text(encoding="utf-8").splitlines()
    assert len(logged) == 2
    assert all("--proto =https --proto-redir =https" in line for line in logged)

    # Bad remote SHA-256 must fail before switching current, leaving existing install intact.
    bad = _run(
        [
            "--archive",
            archive_url,
            "--sha256",
            bad_sha_url,
            "--prefix",
            str(prefix),
            "--skills-root",
            str(roles),
        ],
        env={"PATH": str(base_bin)},
        from_source=False,
    )
    assert bad.returncode != 0
    assert "SHA-256" in bad.stderr
    assert (prefix / "share/deck/current").readlink() == previous_current
