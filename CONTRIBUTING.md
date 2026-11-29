# Contributing

Contributions to Deck Master 1.x are welcome when they keep the local-first
workflow reliable, verifiable, and clear for outside users. The project is
licensed under [Apache-2.0](LICENSE); commits require the DCO sign-off below.
Use the [support guide](SUPPORT.md) and structured Issue forms for bugs, content
quality, feature proposals and documentation feedback. Follow the
[maintenance guide](docs/issue-maintenance.md) for triage, version selection and
Issue → PR → release tracking, and the
[security policy](SECURITY.md) for sensitive reports.

## Development

[AGENTS.md](AGENTS.md) is the single source of development rules: setup, test
commands, branch and PR scope, verification, data safety and when to ask first.
It applies to human contributors and coding agents alike.

The core and backend live in `rust/`, production tools in the standalone
Python package `deck-tools/`, WebUI in `frontend/`, and the four role Skills
in `deck-skill/`; see the [v2 architecture contract](docs/specs/rust-rebuild/README.md).
The previous Python workbench and official old-project exporter have been removed.
`deck import` still accepts existing `legacy-export.v1` archives.

[`rust.yml`](.github/workflows/rust.yml) runs Rust checks, deck-tools tests,
WebUI checks and install-script checks on pull requests and main pushes, with
a manual entry. Run the commands in AGENTS.md section 3 locally; core CI excludes render tests and an independent Ubuntu render job runs them;
local full rendering verification remains required.

## DCO

This project uses Developer Certificate of Origin sign-off. Add a sign-off to each commit:

```bash
git commit -s -m "type: concise summary"
```

The sign-off means you have the right to submit the contribution under the project license.

## Pull Request Expectations

Every PR should include:

1. What changed.
2. Why it matters to the user.
3. Verification commands and results.
4. Known limitations or follow-up work.

Do not include private customer data, local absolute paths, credentials, logs, build outputs, or internal agent scratch files.

For a bug report, include the package version, relevant `doctor` result,
operating system and external Host/tool versions, plus a small neutral example.
Distinguish an unavailable Host, model account, renderer or font from a core
regression. Keep exact retries and project originals intact while investigating.


## Issue-linked changes

Link the actual Issue when one exists; a small documentation fix does not need
a placeholder Issue. Explain the root cause (or why still unknown), scope,
non-goals, verification, compatibility and documentation effects. Partial work
uses `Refs #<issue>`; use `Fixes #<issue>` only for a complete resolution targeting
the default branch. A merged PR is not a published release. Record the actual
release tag and associated Issue/PR links when the change ships.

For content quality, preserve authorized, sanitized input and before/after
outputs with version/Host/model settings and professional review reasons.
Automated checks are supporting evidence, not user acceptance. Reuse existing
[benchmark guidance](benchmarks/README.md) when promoting a representative case;
do not commit customer originals.

## Development entry points

Install the file tools and local CLI in a dedicated worktree environment (do not share a `.venv` across checkouts):

```bash
uv venv --python 3.12 --seed .venv
.venv/bin/python -m pip install -e "./deck-tools[dev]"
(cd frontend && npm ci && npm run build)
cargo install --path rust --root "$PWD/.dev-prefix"
export PATH="$PWD/.dev-prefix/bin:$PATH"
export DECK_TOOLS_PYTHON="$PWD/.venv/bin/python"
mkdir -p ~/.codex/skills
for role in deck-master deck-content deck-design deck-review; do
  ln -s "$PWD/deck-skill/$role" "$HOME/.codex/skills/$role"
done
```

For standard user installations and upgrades, use `scripts/install.sh` (which installs into `~/.local` and links the four role directories into `~/.codex/skills` by default, supports `--prefix` and `--skills-root`, refuses to overwrite unmanaged paths with exit code 2, and runs `deck doctor` at the end). Full verification commands live in [AGENTS.md](AGENTS.md#3-环境与命令).

## Retired container entry point

The legacy Dockerfile and Dev Container configuration are removed for 1.0.0.
Their [last mainline versions](https://github.com/MainQuestAI/Deck-Master/tree/44e9dd8bd96b9e52ac0acc4174b87f677d3c9bf6) remain in Git history.
They referenced the retired preview server and did not install the rebuilt
src-layout package correctly. A replacement image has not passed an actual
build and runtime check, so container support is not part of this release.
Use the source-install instructions in [README](README.md#install)
and the [first-run guide](docs/getting-started.md) for the supported local CLI
and loopback Workbench. CI installs the dependencies listed in `rust.yml`.
A future container entry must validate installation, CLI startup and its stated
renderer/browser scope before it is offered as a supported path.
