# Install and use Deck Master 2.0.0

Deck Master 2.0.0 provides the Rust CLI `deck`, a loopback Web UI (`deck serve`),
file tools (`deck-tools`), and the Codex Skill tree in `deck-skill/`. The
default install links the complete `deck-master`, `deck-content`, `deck-design`,
and `deck-review` directories into `~/.codex/skills`. `--skills-root` changes
that directory; the compatibility entry `deck` is no longer installed.
It does not bundle a model, Codex account, image-generation service, desktop office
application, renderer binaries or fonts. A plain material directory is enough
to start; no PPT Master backend or slide library is needed.

The previous Python workbench and its official exporter have been removed.
Historical notes are in the published [1.1.0 release page](releases/1.1.0.md#upgrade-and-migration).

## Requirements

- Python 3.12 for the `scripts/install.sh` deck-tools venv. `deck-tools`
  metadata allows 3.11–3.13 and excludes 3.14. CI uses 3.12. Every install
  path needs this interpreter (or `uv`, which can prepare it).
- Rust 1.88 or later and Node 22 are required only for `--from-source` and
  for local development. Cargo enforces `rust-version` in `rust/Cargo.toml`.
  The source install runs `npm ci` and `npm run build` so the binary can
  embed the WebUI. A prebuilt `--archive` install does not need Rust or Node.
- For content and image work, an external Host (first Host: Codex). Install
  and authenticate [Codex CLI](https://developers.openai.com/codex/cli)
  separately if using the linked Skill.
- Real previews/rendering require `rsvg-convert`, LibreOffice `soffice`,
  Poppler (`pdftoppm` and `pdftotext` for PDF materials), Fontconfig `fc-match`,
  and the fonts selected by the design. `deck doctor` checks those five tools. `deck doctor --fonts "<family>"`
  also checks the named fonts. Without `--fonts`, the font line is only a
  warning and does not by itself make the status `needs_tool`.
  Compiling SVG to PPTX does not require an external PPT application.
  SVG handoff (`deck run result`) needs `soffice` for the preview. If it is
  missing, the error gives the install steps and says to stop rather than call
  `compile_job`.

CLI inspection needs no model call. Image generation uses the Host's account
and permissions.

## Install from source

`./scripts/install.sh` builds from this checkout. That is the same as
`--from-source`, and is the default regardless of published bundles. Rust
and Node are required for this path.

```bash
./scripts/install.sh                # from source (default)
./scripts/install.sh --from-source  # same as the default
```

For prebuilt bundles (`darwin-arm64` / `linux-x86_64`), check the published
assets of your target tag in
[GitHub Releases](https://github.com/MainQuestAI/Deck-Master/releases) (untested
platforms are not promised; use `--from-source` when no target-platform bundle
is available). Use `--archive` for an existing local file or `https://` URL, or
`--version <tag>` when that release ships a bundle for your platform. Remote
downloads require `https://` for both `--archive` and `--sha256` (plaintext
`http://` URLs are rejected with exit code 2 without auto-rewriting; migrate
scripts to `https://`, download externally and pass local file paths, or use
`--from-source`). Remote `--archive` downloads also require `--sha256`, which
accepts a local checksum file path, an `https://` checksum URL (such as the
tag's `SHA256SUMS`), or a 64-hex digest; a local `--archive` file installs
offline without `curl` and may omit `--sha256`. The bundle must contain
`requirements.lock`.

```bash
# Local prebuilt archive
./scripts/install.sh --archive ./deck-master.tar.gz

# Trial candidate (v2.0.0-rc1) with same-tag HTTPS SHA256SUMS in an isolated prefix
./scripts/install.sh \
  --version v2.0.0-rc1 \
  --sha256 https://github.com/MainQuestAI/Deck-Master/releases/download/v2.0.0-rc1/SHA256SUMS \
  --prefix "$HOME/deck-2.0-rc1" \
  --skills-root "$HOME/deck-2.0-rc1-skills"

# Formal release (v2.0.0, once published) with same-tag HTTPS SHA256SUMS
./scripts/install.sh \
  --version v2.0.0 \
  --sha256 https://github.com/MainQuestAI/Deck-Master/releases/download/v2.0.0/SHA256SUMS
```

The script prepares the CLI, embedded frontend, non-editable Python package and
four role resource directories together in `<prefix>/share/deck/installations/`.
A single `<prefix>/share/deck/current` link selects the completed directory.
`<prefix>/bin/deck` is the fixed entry and resolves the physical installation
before executing it. The venv is created in its final position. Failed
preparation leaves the old installation selected; old directories are retained
for existing processes. `--dry-run` prints the plan without writing.

A new shell keeps its own `PATH` and drops a temporary export from the install
session. If `command -v deck` is not `<prefix>/bin/deck`, that other `deck`
(often `~/.local/bin/deck`) is the one a new session runs. Call
`<prefix>/bin/deck`, or put `<prefix>/bin` ahead of it. For a non-default
`--prefix`, the installed copy of
[commands.md](../deck-skill/references/commands.md) names that absolute path.

### Side-by-side isolated install (coexisting with an older `deck`)

When an older `deck` (for example one limited to format 4) is already installed
on `PATH` or `~/.codex/skills`, install 2.0 into an isolated `--prefix` and
`--skills-root` without moving the older entry or editing your global `PATH`.
Dry-run first, then install (defaults to `--from-source`):

```bash
DECK_PREFIX="$HOME/deck-2.0"
DECK_SKILLS="$HOME/deck-2.0-skills"

./scripts/install.sh --prefix "$DECK_PREFIX" --skills-root "$DECK_SKILLS" --dry-run
./scripts/install.sh --prefix "$DECK_PREFIX" --skills-root "$DECK_SKILLS"
```

Verify that the CLI binary, the four role skills, and the `deck-tools` Python
interpreter all come from the same isolated installation:

```bash
command -v deck                        # shows any older deck ahead on PATH
"$DECK_PREFIX/bin/deck" --version      # expects 2.0.0
"$DECK_PREFIX/bin/deck" doctor         # python.path points under $DECK_PREFIX/share/deck/installations/
readlink "$DECK_SKILLS/deck-master"    # points through $DECK_PREFIX/share/deck/current/deck-skill/deck-master
```

In a new Host session (such as Codex), point the session at `$DECK_SKILLS`
(for example by using an isolated `CODEX_HOME` whose `skills` directory is
`$DECK_SKILLS`, or loading the four role directories from `$DECK_SKILLS`) and
use `"$DECK_PREFIX/bin/deck"` (the installed `references/commands.md` inside
`$DECK_SKILLS` already names that exact path). To confirm two-session
continuity even while an older `deck` remains first on `PATH`:

```bash
# Session 1: create a synthetic project
"$DECK_PREFIX/bin/deck" new ./isolated-demo --title '隔离安装验证'

# Session 2 (new shell with unchanged PATH): reopen and read the format-9 project
"$DECK_PREFIX/bin/deck" --project ./isolated-demo show
```

If `<prefix>/bin/deck` or any of the four role paths under `<skills-root>` is
already occupied by an unmanaged file, directory, or foreign symlink,
`scripts/install.sh` exits `2` before writing anything and leaves existing
files and links unchanged.

Skill installation:

- With no skill flag, install the four role entries `deck-master`,
  `deck-content`, `deck-design`, and `deck-review` into `~/.codex/skills`.
- `--skills-root DIR` installs the same four entries into `DIR` instead.
- Each entry is a symlink through `current/deck-skill/<role>` to the installed copy.
  Its `SKILL.md` is a regular file; relative `references` and `assets` links
  resolve to the shared method source. Codex can discover these directories.
- The compatibility entry `deck` is no longer installed. `--skill-dir` has
  been removed; use `--skills-root` to choose a skill directory.

- Any existing entry occupying a role name (file, directory, or foreign symlink)
  causes exit 2 before any writes; the script prints the path and target. Move
  that entry aside first (remove the symlink only, never its target directory),
  then rerun. An unmanaged `deck` entry is preserved with a warning that it may
  compete with the four roles for triggering; it does not block installation.
- At the end of installation, `scripts/install.sh` runs `deck doctor` to print
  local renderer availability; missing rendering tools emit a warning without
  blocking installation.

npm 12 blocks dependency install scripts unless `allowScripts` lists them, and
prints an `install-scripts` warning for the rest. `frontend/package.json`
allows the locked `esbuild` and `fsevents` versions so `npm ci` can install
esbuild's platform binary. npm 10 ignores that field and still runs the scripts.

Standard installs do not need `DECK_TOOLS_PYTHON` and survive moving the source
checkout. Use `scripts/install.sh` for upgrades. Occupied CLI entries that do
not match the managed thin wrapper are retained and reported with exit 2. Old
installations under `<prefix>/share/deck/installations/` are kept for running
processes.

For development, use an independent prefix and this worktree's Python:

```bash
uv venv --python 3.12 --seed .venv
.venv/bin/python -m pip install -e "./deck-tools[dev]"
export DECK_TOOLS_PYTHON="$PWD/.venv/bin/python"
(cd frontend && npm ci && npm test && npm run build)
cargo install --path rust --root "$PWD/.dev-prefix"
export PATH="$PWD/.dev-prefix/bin:$PATH"
```

After install:

```bash
deck new ./my-deck --title '方案标题'
deck --project ./my-deck doctor --fonts 'Source Han Sans SC'
deck serve ./my-deck
```

These three commands check that the installed CLI starts. The first draft uses the synthetic sample: open Codex in this checkout and type the one sentence in the [README Quick Start](../README.md#quick-start). It points at `examples/first-run/`.

`deck serve` prints a loopback URL and binds `127.0.0.1` only. Host or Origin
that is not this process's loopback address is rejected. Keep the URL private.
One process serves one project.
The old `/studio/` and `/v2/` addresses no longer work; use the address printed by `deck serve`.

Command examples: [deck-skill/references/commands.md](../deck-skill/references/commands.md).
Release scope: [2.0.0-rc1 trial notes](releases/2.0.0-rc1.md) · [2.0.0 notes](releases/2.0.0.md).

## Import an existing archive

The `deck-master` command and its `legacy-export` exporter have been deleted;
old projects no longer have an official exporter. `deck import <archive> <new>`
still imports an existing `legacy-export.v1` archive into a new directory.

## Upgrade

Re-running `scripts/install.sh` prepares a new complete directory under
`<prefix>/share/deck/installations/`, validates it, atomically switches
`<prefix>/share/deck/current`, and runs `deck doctor`. Existing processes
retain their old directory and tools. If `<prefix>/bin/deck` or any role link
is occupied by an unmanaged path, installation exits 2 without modifying it—back
up or move the occupying entry aside first, then rerun.

## Remove one confirmed historical installation

The installer never cleans up historical groups. Stop all Deck and tool
processes and prevent them from restarting during manual cleanup. Choose one
confirmed obsolete directory and preserve any files you added there first.
The following example rejects `current`, symlinks, paths outside the installation
root, an observed running process, and incomplete process checks. It needs
`lsof`; missing tools or inspection errors stop cleanup. The checks are a
snapshot, so keep processes stopped until the command finishes. Do not replace
the single directory name with `installations/*`.

```bash
prefix="$HOME/.local"
old_name='<confirmed-old-directory>'
"$prefix/share/deck/current/share/deck/venv/bin/python" - "$prefix" "$old_name" <<'PY'
import shutil
import subprocess
import sys
from pathlib import Path

prefix = Path(sys.argv[1]).resolve(strict=True)
root = (prefix / 'share/deck/installations').resolve(strict=True)
name = sys.argv[2]
if name in ('', '.', '..') or Path(name).name != name:
    raise SystemExit('请指定 installations 下一个已确认的旧目录名；未删除。')
old = root / name
current = (prefix / 'share/deck/current').resolve(strict=True)
if old.is_symlink() or not old.is_dir() or old.resolve().parent != root:
    raise SystemExit('目标不是 installations 下的普通目录；未删除。')
if current.parent != root or old.resolve() == current:
    raise SystemExit('不能清理 current，或无法确认 current；未删除。')
if shutil.which('lsof') is None:
    raise SystemExit('需要 lsof 检查运行进程；未删除。')
opened = subprocess.run(['lsof', '-nP', '+D', str(old)], capture_output=True, text=True, check=False)
if opened.stderr.strip() or opened.returncode not in (0, 1):
    raise SystemExit('lsof 检查不完整，请先排查挂载点或权限问题。未删除。')
if opened.returncode == 0 or opened.stdout.strip():
    raise SystemExit('目录仍被进程使用。未删除。')
processes = subprocess.run(['ps', '-axww', '-o', 'command='], capture_output=True, text=True, check=False)
if processes.returncode != 0 or processes.stderr.strip() or str(old) in processes.stdout:
    raise SystemExit('仍有进程引用该目录，或无法核对进程；未删除。')
if (prefix / 'share/deck/current').resolve(strict=True) == old.resolve():
    raise SystemExit('current 已切到该目录；未删除。')
shutil.rmtree(old)
print('已清理单个确认的历史安装目录：', old)
PY
```

## Export checks

The CLI and `GET /api/export/md` check Markdown for local paths (including UNC
paths), credential patterns and invalid link targets. If a check fails, edit
the affected text before exporting again. The CLI returns exit code 2 and the
API returns HTTP 400.

## Known limitations

- After `deck build`, `stale_pages` can still list pages whose SVG or native
  basis differs from the current content, purpose, layout, image file, or style
  (including `imported`). That does not mean the PPTX is out of date.
  `stale_images` is the same comparison for original images. `deck get`,
  `deck show`, `deck build`, and `deck export pptx` all include it. Build and
  PPTX export also list those page ids in `warnings` (`code` `stale_image`,
  `level` `warning`). The same `warnings` array includes `shared_layout` when
  at least three adopted pages share a header (title box and first shape).
  They are not folded into `stale_pages` and do not change
  the exit code or the readback status. `deck export pptx` sets `input_changed`
  only when the page files, notes, or build settings changed after that build.
- PPTX has been rechecked through LibreOffice (`soffice`) rendering in the
  tool tests. The 2026-11-04 maintainer check is in the
  [1.1.0 notes](releases/1.1.0.md#maintainer-acceptance-2026-11-04).
  Actual WPS editing was not verified on the PR125 1.0.0 observation
  because the Mac device locked.
- Native output uses editable shapes and text. Supported tables marked
  `data-native-table="true"` with complete grid and ownership bindings become
  native PPT tables; ordinary drawn tables remain shapes/text. Charts are not
  Office-native spreadsheet-backed data charts.
- `doctor` finding a font family does not prove LibreOffice can render every
  glyph. In the maintainer's macOS 27.0.1 arm64 / LibreOffice 26.8.1.1 run,
  `fc-match` found Noto CJK but default PDF rendering substituted unrelated
  fonts and produced missing Chinese glyphs. Reusing an existing Homebrew
  Fontconfig configuration for the rendering process fixed that run.
- Only if these existing Homebrew paths are readable, the following optional
  command applies the same known configuration and a task-local cache to one
  pending render operation. Use the actual complete working configuration on
  your machine; do not blindly set nonexistent paths or replace it with a
  partial font list. For UI-triggered rendering, start `deck serve` with the
  same environment; an already-running server keeps its old environment.

```bash
if [ -r /opt/homebrew/etc/fonts/fonts.conf ] && [ -d /opt/homebrew/etc/fonts ]; then
  mkdir -p ./render-cache
  FONTCONFIG_FILE=/opt/homebrew/etc/fonts/fonts.conf \
  FONTCONFIG_PATH=/opt/homebrew/etc/fonts \
  XDG_CACHE_HOME="$PWD/render-cache" \
    deck --project ./my-deck build
fi
```

These are [Fontconfig's process environment overrides](https://fontconfig.pages.freedesktop.org/fontconfig/fontconfig-user.html).
Use the same environment for `deck doctor --fonts ...` and the command that
creates the actual renders. This changes no global configuration and installs
no fonts. Inspect the resulting real previews; existing cached previews are
not automatically replaced by setting environment variables.

The maintainer's actual installed PR125 task at `d7ec4530` (Python 1.0.0 line)
passed native review, trusted native-image observations on two pages, SVG/PPT,
real rendering and formal delivery, reporting `ready` and `handoff-check verified`
with no missing Task. This is one complete observed task, not broad OS or model
certification, and it is not a 1.1.0 `deck` install observation.
Professional human review and application-specific desktop editing remain
separate observations and are never inferred from CI or a generated PPTX.

The browser does not start image or SVG runs. Hosts use `deck run` on the CLI.
`codex app-server` ImageGen from the WebUI is not claimed.

Report reproducible issues with neutral material and actual version/diagnostic
results using the [contribution guide](../CONTRIBUTING.md). Keep credentials,
private sources and internal execution logs out of public reports.
