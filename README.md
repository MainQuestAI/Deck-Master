# Deck Master

[English](README.md) | [简体中文](README.zh-CN.md)

Deck Master is an AI-native workbench for developing and presenting business
solutions. It helps solution architects, proposal authors and presenters turn
complex material into clear, coherent decks grounded in real requirements and
product capabilities.

## Philosophy

A strong deck starts with business judgment: what needs to be said, why it
matters for this task, and how the parts fit together. Our aim is to help authors
understand the problem, find an organizing idea, and develop it into an
explanation that makes complex ideas clear and abstract ideas concrete.

Three principles guide the product:

- **Purpose shapes the story.** The author's task determines the central message,
  emphasis and content choices; the audience's knowledge guides how to explain them.
- **Understanding gives content its structure.** A useful business framework
  connects requirements, capabilities and scenarios, and carries through the
  whole deck and its spoken delivery.
- **Visuals do explanatory work.** Words, diagrams and examples make
  relationships, processes and tradeoffs visible. Formats and production tools
  serve that purpose.

These principles guide product development. The current workbench connects
content planning, editable native/SVG PPTX production, review and revision through the
`deck` CLI and a local Web UI. See the [capability boundaries](#capability-boundaries)
for current implementation limits and the [roadmap](ROADMAP.md) for the 2.0 release track.

**Source version:** `2.0.0`. Published versions and available bundles are listed in
[GitHub Releases](https://github.com/MainQuestAI/Deck-Master/releases).
Source version, built artifacts, an active install and a published GitHub
Release are separate facts. Start with the
[installation and first-run guide](docs/getting-started.md). See
[2.0.0 release notes](docs/releases/2.0.0.md) and [ROADMAP.md](ROADMAP.md) for status and limits. **License:** Apache-2.0.

The current authoring path is the Rust core in `rust/`, file tools in
`deck-tools/`, the WebUI in `frontend/` served by `deck serve`, and the Codex
Skill in `deck-skill/`. A plain material directory is enough to start; no PPT
Master backend or slide library is required. The previous Python workbench
and its official exporter have been removed from the repository.

## Who It Is For

Deck Master is built for people who explain business solutions: solution
architects, consultants, proposal authors, bidders and presenters. It supports
their work from understanding source material and shaping the narrative to
producing, reviewing and revising the deck.

## Install

Rust 1.88 or later is required; Cargo checks the declared minimum. File tools
use Python 3.11 or 3.12 (3.12 in CI and in `scripts/install.sh`). Package
metadata for `deck-tools` allows 3.13 and excludes 3.14.

From a source checkout. This is the default: `./scripts/install.sh` builds
from this repository (`--from-source`) and does not download a release. Rust
and Node are required for this default and for local development. If a bundle
is available for your release and platform, use `--archive` or `--version`
with `--sha256`; prebuilt installation does not need Rust or Node.

```bash
./scripts/install.sh
```

The script prepares a complete directory under `<prefix>/share/deck/installations/`:
the CLI with embedded WebUI, a non-editable deck-tools venv, and copies of all
four role Skills and shared resources. `<prefix>/share/deck/current` selects
that directory; `<prefix>/bin/deck` resolves it once and executes its real binary.
Preparation failures leave the current installation selected. Upgrades retain
old directories, so existing processes keep their tools. The venv is created
in its final location and never moved. This installation is independent of the
source checkout; Python itself, fonts, renderers and the external Host remain
system prerequisites.

By default the script links `deck-master`, `deck-content`, `deck-design`, and
`deck-review` into `~/.codex/skills`. Each link points to a complete role
directory in `current/deck-skill/`, with a regular `SKILL.md` and links to shared
`references` / `assets`, so Codex can discover it. `--skills-root DIR` changes
the skill directory. `--prefix DIR` sets the CLI install root; `--dry-run`
prints the plan without writing. The compatibility entry `deck` is no longer
installed, and `--skill-dir` has been removed.

Rerunning prepares a new directory and switches `<prefix>/share/deck/current`.
It does not migrate old entries or binaries. If `<prefix>/bin/deck` or a role
entry is already occupied by an unmanaged path (file, directory, or foreign
symlink), the script exits 2 before any writes and prints the path and target.
Move that entry aside first (if it is a symlink, remove only the link, never
its target directory), then rerun. An unmanaged skill entry named `deck` is
preserved with a warning that it may compete with the four role entries for
triggering; it does not block installation.
A new shell keeps its own PATH. If `command -v deck` is not `<prefix>/bin/deck`, call `<prefix>/bin/deck` or put `<prefix>/bin` ahead of the other entry. A non-default prefix writes that absolute path into the installed commands.md.
Steps are in the [install guide](docs/getting-started.md#install-from-source).

After install, follow the [Quick Start](#quick-start) to make your first deck.

Standard installation and upgrades use `scripts/install.sh`, without
`DECK_TOOLS_PYTHON`. After install, the script runs `deck doctor` and prints
local renderer availability; that check does not block installation. Old
installation directories stay in place for running processes. Nothing is
migrated or deleted automatically.

Development in a worktree (do not reuse another checkout's venv):

```bash
uv venv --python 3.12 --seed .venv
.venv/bin/python -m pip install -e "./deck-tools[dev]"
export DECK_TOOLS_PYTHON="$PWD/.venv/bin/python"
(cd frontend && npm ci && npm test && npm run build)
cargo install --path rust --root "$PWD/.dev-prefix"
export PATH="$PWD/.dev-prefix/bin:$PATH"
(cd rust && cargo test)
```

## Import an existing archive

The old Python workbench, the `deck-master` command and its `legacy-export`
exporter have been removed. There is no longer an official exporter for old
projects. Historical instructions are in the published
[1.1.0 release notes](docs/releases/1.1.0.md#upgrade-and-migration).

`deck import <archive> <new>` still imports an existing `legacy-export.v1`
archive into a new directory. The archive is read without modification.

## Quick Start

1. From this checkout, install with `bash scripts/install.sh`; see [Install](#install)
   and the [install guide](docs/getting-started.md#install-from-source). Ensure `deck` is on `PATH`.
2. Open Codex in this checkout and type:

   > Create an editable Deck Master project in ./first-deck. Use examples/first-run/en/material.md and follow examples/first-run/en/brief.md to write a six-page proposal with speaker notes for each page. I want to open the draft with deck serve ./first-deck. Stop before generating images or building a PPTX.

   The [sample](examples/first-run/README.md) uses synthetic materials.
3. View the draft with `deck serve ./first-deck`. Open the local `127.0.0.1` URL printed in the terminal.

After reading the draft and notes, open one page and choose **交给 Host** (Host handoff). Select **制作原图** (create an image), generate the instruction, and paste it into Codex.

Back in the workbench, review the sample. If it is already in use, give feedback directly. If it was saved as a candidate, open **任务与交付** (tasks and delivery) and choose **比对与采用** (compare and adopt) to decide whether to use it. Once satisfied, choose **按原图制作可编辑页** in the page’s Host handoff to reconstruct it as editable objects.

`deck-master`, `deck-content`, `deck-design`, and `deck-review` share
`references/` and `assets/` and call `deck`. Further commands are in
[deck-skill/references/commands.md](deck-skill/references/commands.md).

## Workbench

`deck serve <project>` starts the local UI for that one project, prints a
loopback URL, and serves the embedded WebUI. Host or Origin that is not this
process's loopback address is rejected. There is no login or session token.

The UI shows the overview and gallery (originals, native/SVG previews, stale
marks), intent/argument/copy/speaker-notes editing, field-level conflict
resolution, open reviews and Host handoff, run status and cancel, same-page
candidate comparison and manual adopt (with comparison notes for native pages),
build and Markdown/PPTX download (separating build-source and current content
reviews), and version restore. The browser does not start image, native, or SVG
runs; the Host uses `deck run` on the CLI. The UI does not list every project:
one `deck serve` process serves one project.

Keep the printed URL private. The server binds `127.0.0.1` only.

## Capability Boundaries

1. Produced PPTX uses pure-Python `python-pptx` for native plans (no Node.js
   runtime dependency) and supports per-page mixed native + SVG builds as well
   as corporate `.pptx` template themes (`deck style theme set`). Charts are
   not Office-native spreadsheet-backed data charts.
2. Incomplete work can be saved, exported as Markdown, and built. Missing or
   stale pages are listed next to download; export is not blocked.
3. Cancelled runs and results whose page basis has changed are stored and not
   adopted automatically. A later result for the same run page is an explicit
   candidate.
4. Renderer and font gaps surface as exit code 3 (`needs_tool`) with the
   actual reason.
5. Reviews are stored on the version at add time. The UI writes human reviews;
   CLI `self_check` is the current Host's own check.

The 2026-11-04 maintainer check is in the
[1.1.0 release notes](docs/releases/1.1.0.md#maintainer-acceptance-2026-11-04).

## Diagnostics

```bash
deck doctor --fonts 'Source Han Sans SC'
```

Checks the deck-tools interpreter, `rsvg-convert`, `soffice`, `pdftoppm`,
`fc-match`, and the named fonts. Missing tools keep the real reason; nothing
falls back to a fixture.

## Project Docs

Start with the [documentation index](docs/README.md) and the [roadmap](ROADMAP.md).

- [Installation, first run, Host requirements and known limitations](docs/getting-started.md)
- [2.0.0 release notes](docs/releases/2.0.0.md) (and [1.1.4](docs/releases/1.1.4.md))
- [v2 Architecture and Implementation Contract](docs/specs/rust-rebuild/README.md)
- [Roadmap](ROADMAP.md)
- [Product Philosophy (Chinese)](docs/product-philosophy.md)
- [Web UI Design & Interaction Baseline](DESIGN.md)
- [Host Contract](docs/host-contract.md)
- [Agent entry](AGENTS.md)
- [deck-master](deck-skill/deck-master/SKILL.md), [deck-content](deck-skill/deck-content/SKILL.md), [deck-design](deck-skill/deck-design/SKILL.md), [deck-review](deck-skill/deck-review/SKILL.md)
- [Support and Feedback](SUPPORT.md)
- [Issue Maintenance](docs/issue-maintenance.md)
- [Contributing](CONTRIBUTING.md)
- [Security](SECURITY.md)
