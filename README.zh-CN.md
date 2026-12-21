# Deck Master

[English](README.md) | [简体中文](README.zh-CN.md)

Deck Master 是面向商业方案创作与表达的 AI 原生工作台，帮助解决方案架构师、提案者和演讲者，将复杂材料组织成清晰、连贯、有真实业务依据的 deck。

## 核心理念

一份好的 deck，始于对业务的理解与判断：这次要讲清什么，为什么值得讲，各部分如何构成一个整体。我们希望帮助作者理清问题、提炼能够统领方案的主线，并将它展开为完整的说明，把复杂的事情讲简单，把抽象的事情讲具体。

产品围绕三个原则发展：

- **以任务决定表达。** 作者的商业任务决定主张、重点和内容取舍；受众的知识与经验决定如何讲清楚。
- **以理解组织内容。** 有解释力的业务框架连接需求、能力与场景，并贯穿整套方案和讲述过程。
- **让视觉承担说明。** 文字、图形与实例共同呈现关系、过程和取舍，文件形式与制作工具服务于表达目的。

这些原则指导产品发展。当前工作台通过 `deck` 命令和本机 Web UI 连接内容策划、可编辑 native/SVG PPTX 制作、审查与修改。现阶段的实现范围见[能力边界](#能力边界)，2.0 演进计划见[路线图](ROADMAP.md)。

**源码版本：** `2.0.0`；已发布版本与可用安装包见 [GitHub Releases](https://github.com/MainQuestAI/Deck-Master/releases)。源码版本、构建产物、当前安装和公开 GitHub Release 分别记录。使用前请阅读[安装与首次运行指南](docs/getting-started.md)。本版改动、分层验证记录与已知限制见[2.0.0 发版说明](docs/releases/2.0.0.md)与[路线图](ROADMAP.md)。**许可证：** Apache-2.0。

现行作者路径是 `rust/` 核心、`deck-tools/` 生产工具、`frontend/` 中由 `deck serve` 提供的 WebUI，以及 `deck-skill/` 中的 Codex Skill。从普通材料目录即可开始，无须 PPT Master 后端或页面库。旧 Python 工作台与官方导出器已移出仓库。

## 适用人群

Deck Master 服务于需要讲清商业方案的人：解决方案架构师、顾问、提案者、竞标者和演讲者。工作流程覆盖材料理解、主线组织、制作、审查与改稿。

## 安装

生产工具使用 Python 3.11 或 3.12（CI 与 `scripts/install.sh` 使用 3.12）。`deck-tools` 的包元数据允许 3.13，排除 3.14。Rust 1.88（最低版本由 Cargo 检查）和 Node 只在 `--from-source` 与本地开发时需要。

`./scripts/install.sh` 默认从当前 checkout 编译安装，与 `--from-source` 相同，不下载 Release。目标版本和平台已有预编译包时，可用 `--archive` 或 `--version` 安装；远程下载必须同时给出 `--sha256`，本地压缩包可以省略。

```bash
./scripts/install.sh
```

脚本先在 `<prefix>/share/deck/installations/` 准备完整组件目录：含内嵌前端的 CLI、
非 editable 的 deck-tools venv、四个职责 Skill 及共享资源副本。`<prefix>/share/deck/current`
指向选中的目录，`<prefix>/bin/deck` 解析一次物理目录后执行真实二进制。
准备失败不切换当前安装，旧进程继续使用旧目录工具；venv 在最终位置创建，不移动。
安装不依赖源码 checkout；Python、字体、渲染器和外部 Host 仍需环境提供。

默认把 `deck-master`、`deck-content`、`deck-design`、`deck-review` 四个完整职责目录
软链接到 `~/.codex/skills`，让 Codex 能发现入口。每个目录有真实的 `SKILL.md`，
并链接到共享 `references/` 与 `assets/`。`--skills-root DIR` 更换技能根目录，
`--prefix DIR` 指定 CLI 安装根，`--dry-run` 只打印计划、不写入。
不再安装兼容入口 `deck`，`--skill-dir` 已取消。

再次安装会准备新的完整目录并切换 `<prefix>/share/deck/current`，不迁移旧入口或旧二进制。
若 `<prefix>/bin/deck` 或任一职责入口已被非托管路径占用（文件、目录或外来软链接），
脚本在任何写入前退出 2，并打印路径和目标。请先移走该项（若为软链接，只删链接，
不删它指向的目录）再安装。非本源管理的技能入口 `deck` 会保留，并提示可能抢触发，
不阻断安装。
新开的会话沿用自己的 PATH。`command -v deck` 若不是 `<prefix>/bin/deck`，请直接运行 `<prefix>/bin/deck`，或把 `<prefix>/bin` 放到那个结果之前。非默认 prefix 会把这个绝对路径写进安装后的 commands.md。步骤见
[安装说明](docs/getting-started.md#install-from-source)。

### 新旧版本并存的隔离安装

如果本机已有旧版 `deck`（如只支持旧项目格式）或已有 `~/.codex/skills` 入口，可在不移动旧入口、不改写全局 `PATH` 的前提下，同时指定独立 `--prefix` 和 `--skills-root`（保持默认源码安装），先演练再安装：

```bash
DECK_PREFIX="$HOME/deck-2.0"
DECK_SKILLS="$HOME/deck-2.0-skills"

./scripts/install.sh --prefix "$DECK_PREFIX" --skills-root "$DECK_SKILLS" --dry-run
./scripts/install.sh --prefix "$DECK_PREFIX" --skills-root "$DECK_SKILLS"
```

核对新会话所用的命令路径、版本、四职责链接和 `doctor` 报告的 Python 均来自同一隔离安装，并在保留旧版 `PATH` 的新会话里验证建稿与重开：

```bash
command -v deck                        # 确认 PATH 上是否仍有旧版 deck
"$DECK_PREFIX/bin/deck" --version      # 应为 2.0.0
"$DECK_PREFIX/bin/deck" doctor         # python.path 位于 $DECK_PREFIX/share/deck/installations/ 下
readlink "$DECK_SKILLS/deck-master"    # 指向 $DECK_PREFIX/share/deck/current/deck-skill/deck-master

# 会话 1：新建合成项目
"$DECK_PREFIX/bin/deck" new ./isolated-demo --title '隔离安装验证'
# 会话 2（新开终端、PATH 未改）：使用同一前缀重开格式 9 项目
"$DECK_PREFIX/bin/deck" --project ./isolated-demo show
```

在新 Codex 会话中，使用该 `$DECK_SKILLS` 下的四个职责（例如独立 `CODEX_HOME` 指向该目录）并执行 `"$DECK_PREFIX/bin/deck"`（该前缀安装的 `references/commands.md` 已自动写入此路径）。若目标 `<prefix>/bin/deck` 或任一职责目录已被非托管文件或链接占用，安装脚本在写入前退出 2，原有文件与链接保持不变。详例见[并存隔离安装说明](docs/getting-started.md#side-by-side-isolated-install-coexisting-with-an-older-deck)。

安装后按[快速开始](#快速开始)制作第一份方案。

标准安装和升级都使用 `scripts/install.sh`，不用设置 `DECK_TOOLS_PYTHON`。
安装结束后会运行 `deck doctor`，只打印本机渲染环境，不阻断安装。
旧安装目录留给仍在运行的进程；不自动迁移，也不自动删除。

在 worktree 中开发（不要共用另一个 checkout 的 venv）：

```bash
uv venv --python 3.12 --seed .venv
.venv/bin/python -m pip install -e "./deck-tools[dev]"
export DECK_TOOLS_PYTHON="$PWD/.venv/bin/python"
(cd frontend && npm ci && npm test && npm run build)
cargo install --path rust --root "$PWD/.dev-prefix"
export PATH="$PWD/.dev-prefix/bin:$PATH"
(cd rust && cargo test)
```

## 导入已有档案

旧 Python 工作台、`deck-master` 命令及其 `legacy-export` 导出器已删除，旧项目不再提供官方导出。历史说明见已发布的 [1.1.0 发版页](docs/releases/1.1.0.md#upgrade-and-migration)。

`deck import <archive> <new>` 仍可把已有的 `legacy-export.v1` 档案导入新目录，不改写档案。

## 快速开始

1. 在本仓库目录运行 `bash scripts/install.sh` 安装，详见[安装](#安装)和[安装指南](docs/getting-started.md#install-from-source)。确保 `deck` 已在 PATH 中。
2. 在本仓库目录打开 Codex，输入：

   > 请用 Deck Master 在 ./first-deck 新建可继续编辑的项目。按 examples/first-run/zh/brief.md 的要求，用 examples/first-run/zh/material.md 写 6 页方案和逐页讲稿。先交付能用 deck serve ./first-deck 打开的可读稿，本轮不生图、不构建 PPTX。

   [样例](examples/first-run/README.md)使用合成材料。
3. 运行 `deck serve ./first-deck` 查看草稿。打开终端打印的 `127.0.0.1` 地址。

看完正文和讲稿，打开一页，点击「交给 Host」，把交接意图选为「制作原图」。点击「写入意见并生成 Host 指令」，把指令复制到 Codex 试做样页。

回到工作台查看样页。原图显示「已采用」时，直接看图并给出反馈。若新图只保存为候选，到「任务与交付」点击「比对与采用」，决定是否使用新图。满意后，再在这页的「交给 Host」中选择「按原图制作可编辑页」。

`deck-master`、`deck-content`、`deck-design`、`deck-review` 共用同一份
`references/` 和 `assets/`，都调用 `deck`。其余命令见
[commands.md](deck-skill/references/commands.md)。

## 工作台

`deck serve <project>` 为该项目启动本机界面，打印回环地址，并提供嵌入的 WebUI。
Host 或 Origin 不是本次进程的本机地址时一律拒绝。不设登录或会话。

界面提供总览与画廊（原图、native/SVG 预览、过期标记）、意图／论证／正文与讲稿编辑、
字段级冲突对照、待处理意见与单页 Host 交接、run 状态与停止、同页候选比对与手动采用
（native 采用附对照结论）、构建与 Markdown/PPTX 下载（构建来源审阅与当前审阅分列）
以及版本恢复。浏览器不启动生图、native 或 SVG 任务；Host 在 CLI 上使用 `deck run`。
一次 `deck serve` 只服务一个项目，没有项目列表。

请保管打印出的地址。服务只绑定 `127.0.0.1`。

## 能力边界

1. 生成的 PPTX 使用纯 Python `python-pptx` 原生渲染（无 Node.js 运行时依赖），支持按页混合 native 与 SVG 构建，并可通过 `deck style theme set` 套用企业 `.pptx` 母版主题。图表不保证成为 Office 原生数据图表。
2. 不完整作品可以保存、导出 Markdown 并构建。缺页或依据已变的页列在下载旁，不拦截导出。
3. 取消后的结果、以及依据已变的结果只保存、不自动采用。同一 run 页的后续结果作为显式候选。
4. 渲染器与字体缺口以退出码 3（`needs_tool`）报告实际原因。
5. 意见绑定添加时的版本。界面写入人工意见；CLI 的 `self_check` 只表示当前 Host 自检。

2026-11-04 维护者核对见[1.1.0 发版说明](docs/releases/1.1.0.md#maintainer-acceptance-2026-11-04)。

## 诊断

```bash
deck doctor --fonts 'Source Han Sans SC'
```

检查 deck-tools 解释器、`rsvg-convert`、`soffice`、`pdftoppm`、`fc-match` 和指定字体。缺工具时保留实际原因，不回退到测试 fixture。

## 项目文档

从[文档导航](docs/README.md)与[路线图](ROADMAP.md)查看使用说明与演进主线。

- [安装、首次运行、Host 要求与已知限制](docs/getting-started.md)
- [2.0.0 发版说明](docs/releases/2.0.0.md)（上一版：[1.1.4](docs/releases/1.1.4.md)）
- [v2 架构与实现合同](docs/specs/rust-rebuild/README.md)
- [路线图](ROADMAP.md)
- [核心理念：从业务判断到商业表达](docs/product-philosophy.md)
- [Web UI 设计与交互基线](DESIGN.md)
- [Host 最小执行协议](docs/host-contract.md)
- [Agent 入口](AGENTS.md)
- [deck-master](deck-skill/deck-master/SKILL.md)、[deck-content](deck-skill/deck-content/SKILL.md)、[deck-design](deck-skill/deck-design/SKILL.md)、[deck-review](deck-skill/deck-review/SKILL.md)
- [支持与反馈](SUPPORT.md)
- [Issue 维护](docs/issue-maintenance.md)
- [贡献指南](CONTRIBUTING.md)
- [安全政策](SECURITY.md)
