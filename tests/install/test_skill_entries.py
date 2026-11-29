"""Structural invariants for the four role skills and shared references."""

from __future__ import annotations

import ast
import os
import re
import shlex
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SOURCE = REPO / "deck-skill"
ROLES = ("deck-master", "deck-content", "deck-design", "deck-review")
DEFAULT_READING_BUDGET_BYTES = 30 * 1024
COMMANDS_MAX_LINES = 120
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)")
FENCED_BASH = re.compile(r"```bash\n([\s\S]*?)```")
INLINE_DECK = re.compile(r"`((?:<prefix>/bin/)?deck\s+[^`]+)`")
HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*$", re.MULTILINE)
URL = re.compile(r"https?://\S+")


def _local_links(text: str) -> list[tuple[str, str | None]]:
    found: list[tuple[str, str | None]] = []
    for raw in LINK.findall(text):
        if raw.startswith(("http://", "https://", "mailto:")):
            continue
        if "#" in raw:
            path, anchor = raw.split("#", 1)
        else:
            path, anchor = raw, None
        if path:
            found.append((path, anchor))
    return found


def _heading_slug(title: str) -> str:
    lowered = title.strip().lower()
    cleaned = re.sub(r"[^\w\s-]", "", lowered, flags=re.UNICODE)
    return re.sub(r"\s+", "-", cleaned)


def _section(text: str, heading: str) -> str:
    match = re.search(
        rf"^## {re.escape(heading)}\s*$([\s\S]*?)(?=^## |\Z)",
        text,
        re.MULTILINE,
    )
    assert match, f"missing section: {heading}"
    return match[1]


def _frontmatter_name(path: Path) -> str:
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "---"
    for line in lines[1:]:
        if line == "---":
            break
        if line.startswith("name:"):
            return line.split(":", 1)[1].strip()
    raise AssertionError(f"missing name in {path}")


def _deck_binary() -> Path:
    for profile in ("debug", "release"):
        candidate = REPO / "rust" / "target" / profile / "deck"
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    subprocess.run(
        ["cargo", "build", "--manifest-path", str(REPO / "rust" / "Cargo.toml"), "--bin", "deck"],
        check=True,
    )
    candidate = REPO / "rust" / "target" / "debug" / "deck"
    assert candidate.is_file()
    return candidate


def _discover_cli_tree(deck_bin: Path) -> dict[tuple[str, ...], set[str]]:
    tree: dict[tuple[str, ...], set[str]] = {}

    def walk(path: tuple[str, ...]) -> None:
        result = subprocess.run(
            [str(deck_bin), *path, "--help"],
            capture_output=True,
            text=True,
            check=True,
        )
        children: set[str] = set()
        in_commands = False
        for line in result.stdout.splitlines():
            if line.strip() == "Commands:":
                in_commands = True
                continue
            if in_commands:
                if not line.strip():
                    in_commands = False
                    continue
                if line.startswith("  ") and not line.startswith("    "):
                    name = line.strip().split()[0]
                    if name != "help":
                        children.add(name)
        tree[path] = children
        for child in sorted(children):
            walk((*path, child))

    walk(())
    return tree


def _extract_command_tokens(commands_md: str) -> list[list[str]]:
    lines: list[str] = []
    for block in FENCED_BASH.findall(commands_md):
        for raw in block.splitlines():
            stripped = raw.strip()
            if stripped and not stripped.startswith("#"):
                lines.append(stripped)
    for snippet in INLINE_DECK.findall(commands_md):
        lines.append(snippet.strip())

    invocations: list[list[str]] = []
    for line in lines:
        try:
            tokens = shlex.split(line)
        except ValueError:
            tokens = line.split()
        if not tokens:
            continue
        head = tokens[0]
        if head not in ("deck", "<prefix>/bin/deck"):
            continue
        rest = tokens[1:]
        positionals: list[str] = []
        i = 0
        while i < len(rest):
            tok = rest[i]
            if tok in (">", ">>", "|"):
                break
            if tok in ("--project", "--error-format"):
                i += 2
                continue
            if tok.startswith("--project=") or tok.startswith("--error-format="):
                i += 1
                continue
            if tok.startswith("-") or tok.startswith("[") or tok.startswith("<") or tok.startswith("$"):
                break
            positionals.append(tok)
            i += 1
        if positionals:
            invocations.append(positionals)
    return invocations


def test_source_has_four_real_manifests_and_unique_names() -> None:
    manifests = list(SOURCE.rglob("SKILL.md"))
    assert set(manifests) == {SOURCE / role / "SKILL.md" for role in ROLES}
    assert {_frontmatter_name(path) for path in manifests} == set(ROLES)
    assert not (SOURCE / "SKILL.md").exists()
    assert not list(SOURCE.glob("deck-*.md"))
    for path in manifests:
        assert path.is_file() and not path.is_symlink()


def test_role_entries_call_rust_deck_and_use_local_shared_paths() -> None:
    for role in ROLES:
        text = (SOURCE / role / "SKILL.md").read_text(encoding="utf-8")
        assert "`deck`" in text
        for link, _ in _local_links(text):
            assert link.startswith(("references/", "assets/")), f"{role}: {link}"


def test_shared_links_resolve_from_source_and_installed_directory(tmp_path: Path) -> None:
    install = tmp_path / "skills"
    install.mkdir()
    for role in ROLES:
        source = SOURCE / role
        directory = install / role
        directory.symlink_to(source, target_is_directory=True)
        for name in ("references", "assets"):
            assert (source / name).is_symlink()
            assert os.readlink(source / name) == f"../{name}"
            assert (directory / name).resolve() == SOURCE / name
        source_text = (source / "SKILL.md").read_text(encoding="utf-8")
        for link, _ in _local_links(source_text):
            from_source = (source / link).resolve()
            assert from_source.exists(), f"{role} -> {link}"
            assert (directory / link).resolve() == from_source


def test_all_markdown_links_and_anchors_resolve() -> None:
    for path in sorted(SOURCE.rglob("*.md")):
        for link, anchor in _local_links(path.read_text(encoding="utf-8")):
            target = (path.parent / link).resolve()
            assert target.is_file() or target.is_dir(), f"{path} -> {link}"
            if anchor and target.is_file() and target.suffix == ".md":
                slugs = {
                    _heading_slug(heading)
                    for heading in HEADING.findall(target.read_text(encoding="utf-8"))
                }
                assert anchor in slugs, f"{path} -> {link}#{anchor} (available: {sorted(slugs)})"


def test_commands_reference_is_concise_and_keeps_install_prefix_contract() -> None:
    commands_path = SOURCE / "references" / "commands.md"
    text = commands_path.read_text(encoding="utf-8")
    lines = text.splitlines()
    assert len(lines) <= COMMANDS_MAX_LINES, f"commands.md has {len(lines)} lines (> {COMMANDS_MAX_LINES})"
    assert "<prefix>/bin/deck" in text, "install.sh requires <prefix>/bin/deck placeholder in commands.md"


def test_commands_reference_subcommands_exist_in_real_deck_cli() -> None:
    deck_bin = _deck_binary()
    tree = _discover_cli_tree(deck_bin)
    commands_text = (SOURCE / "references" / "commands.md").read_text(encoding="utf-8")
    invocations = _extract_command_tokens(commands_text)
    assert invocations, "no deck CLI invocations found in commands.md"

    verified_paths: set[tuple[str, ...]] = set()
    for tokens in invocations:
        path: tuple[str, ...] = ()
        for tok in tokens:
            children = tree.get(path, set())
            if not children:
                break
            assert tok in children, (
                f"commands.md references unknown CLI command: deck {' '.join((*path, tok))} "
                f"(valid under {' '.join(path) or 'root'}: {sorted(children)})"
            )
            path = (*path, tok)
        assert path, f"failed to match root subcommand for tokens: {tokens}"
        assert not tree.get(path), f"incomplete subcommand in commands.md: deck {' '.join(path)}"
        verified_paths.add(path)

    all_leaves = {path for path, children in tree.items() if path and not children}
    assert verified_paths == all_leaves, (
        f"commands.md CLI coverage mismatch; missing from commands.md: "
        f"{sorted(' '.join(p) for p in (all_leaves - verified_paths))}"
    )


def test_skill_files_exclude_internal_codes_and_retired_commands() -> None:
    banned_patterns = (
        re.compile(r"\bD03\b"),
        re.compile(r"\bD10\b"),
        re.compile(r"\bT07\b"),
        re.compile(r"\bnot_evaluated\b"),
        re.compile(r"Python\s+`?deck-master`?"),
        re.compile(r"`deck-master\s"),
        re.compile(r"python\s+-m\s+deck_master"),
        re.compile(r"python\s+-m\s+deck_tools\s+(?:validate-plan|crop)\b"),
        re.compile(r"select_icon"),
        re.compile(r"pptxgenjs", re.IGNORECASE),
        re.compile(r"soffice\s*或\s*node"),
    )
    for path in sorted(SOURCE.rglob("*.md")):
        # Strip external citation URLs (e.g. historical commit links in methods/).
        text = URL.sub("", path.read_text(encoding="utf-8"))
        for pattern in banned_patterns:
            match = pattern.search(text)
            assert match is None, f"{path.relative_to(SOURCE)} contains banned token {match.group(0)!r}"


def test_default_reading_size_within_30kb_budget_per_role() -> None:
    for role in ROLES:
        skill_path = SOURCE / role / "SKILL.md"
        section = _section(skill_path.read_text(encoding="utf-8"), "默认阅读")
        default_files: list[Path] = [skill_path.resolve()]
        seen: set[Path] = {skill_path.resolve()}
        for line in section.splitlines():
            stripped = line.strip()
            if not (stripped.startswith("- ") or re.match(r"^\d+\.\s+", stripped)):
                continue
            for link, _ in _local_links(stripped):
                target = (skill_path.parent / link).resolve()
                if target.is_file() and target not in seen:
                    seen.add(target)
                    default_files.append(target)

        assert (SOURCE / "references" / "commands.md").resolve() in seen, (
            f"{role} default reading must list commands.md"
        )
        total_bytes = sum(file.stat().st_size for file in default_files)
        assert total_bytes <= DEFAULT_READING_BUDGET_BYTES, (
            f"{role} default reading is {total_bytes} bytes (> {DEFAULT_READING_BUDGET_BYTES}): "
            + ", ".join(f"{f.name}={f.stat().st_size}B" for f in default_files)
        )


def test_documented_readback_codes_match_deck_tools() -> None:
    method = (SOURCE / "references" / "method-review.md").read_text(encoding="utf-8")
    documented = set(re.findall(r"`([a-z]+(?:_[a-z]+)+)`", method))
    codes = {
        "reversed_arrow",
        "missing_edge",
        "missing_node",
        "edge_not_connected",
        "unreadable_text",
        "hidden_or_tiny_text",
        "missing_visible_atom",
    }
    assert codes <= documented

    supported: set[str] = set()
    for name in ("render.py", "readback_text.py", "readback_relations.py"):
        tree = ast.parse((REPO / "deck-tools/src/deck_tools" / name).read_text(encoding="utf-8"))
        supported.update(
            node.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
        )
    assert codes <= supported
