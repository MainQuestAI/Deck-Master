# Deck Master Roadmap

Deck Master 的现行架构与合同以 [AGENTS.md](AGENTS.md) 和 [v2 架构与实现合同](docs/specs/rust-rebuild/README.md) 为准。本文记录 2.0 演进主线；包版本、已合入代码与公开 GitHub Release 分别核验，已发布版本以 [GitHub Releases](https://github.com/MainQuestAI/Deck-Master/releases) 和 [CHANGELOG.md](CHANGELOG.md) 为准。

## 当前主线：Deck Master 2.0（2026-12-01）

发布准备基线：`origin/main@92d4cbf1`。

| 阶段 | 目标 | 核心交付与状态 |
| --- | --- | --- |
| **1.1.4（已发布）** | 稳定加固补丁 | 项目格式 7、依据投影、子进程隔离、EXIF 归一、本地 HTTP 安全加固与跨平台修复（见 [1.1.4 说明](docs/releases/1.1.4.md)） |
| **2.0-α（已合入 `main`）** | 内核清理与纯 Python 原生输出 | `ops` 模块化、统一错误码与 `--error-format json`、`run start` 局部强校验与 `run call` 依据守卫、纯 Python `python-pptx` 原生生成（去除 Node.js 运行时依赖）、native+SVG 混合构建、企业 PPTX 母版主题与一等 CLI（`deck icon search` / `run crop` / `run validate` / `style theme`） |
| **2.0-β（已合入 `main`）** | WebUI 商业表达闭环 | 格式 7 意图与论证编辑、字段级冲突对照、单页 Host 交接、native 一等对照与带结论采用、构建与当前审阅分列及按 `workspace_id` 隔离的草稿连续性 |
| **2.0-rc（发版准备中）** | 分发、文档与质量验收 | 预编译包分发与 `macos-15` CI（#380）、四角色 Skill 瘦身与结构测试（#391）、v2 合同重写与历史 spec 归档（#394/#393）、可复跑合成基准与 Q1-A 盲评模板（#395/#404，含 #401）、工作区/原生输出/交付连续性审计修复（#400）、`main` push 在途 CI 保留（#402）、退出码与 CLI/HTTP 保存冲突合同对齐（#403）、独立候选说明草案（[2.0.0-rc1 说明](docs/releases/2.0.0-rc1.md)）及 `2.0.0` 发版说明（[2.0.0 说明](docs/releases/2.0.0.md)）已同步；#404 将零 SVG 备用图失败、逐页 RGBA 裁图匹配、F1/F2 原文锚点校验接入基准，移除页眉抖动并拆清视觉告警渠道与文档级字体范围；2026-12-01 本地真实工具与本地预编译包洁净安装记录保留在 [§3.2](docs/releases/2.0.0.md#32-真实工具与洁净安装执行macos-arm642026-12-01)，对应 `2.0.0-pre` 预发布源码标签。本轮 LibreOffice GUI 编辑、真实 Host 与独立 Q1-A 盲评、历史 Issue 的 PowerPoint/WPS 验收仍待完成；`v2.0.0-rc1` 候选发行与正式 `v2.0.0` 发布均须另行批复，双平台远端发行包在线安装在对应标签产包后实测 |

## 明确不做（长期边界）

以下机制已在 Rust 线退役，不在 2.0 及后续路线中加回（完整禁区见 [v2 合同 §2.1](docs/specs/rust-rebuild/README.md#21-禁区已退役不得加回)）：

- 内置 LLM Provider 或账号托管（保持 0 内置 Provider，推理与生图由外部 Host 执行）
- 旧 Python 工作台、旧 `deck-master` 命令、writer 等级、资格链与冻结方法清单
- PPTX 反向导回 deck、服务端多项目登录平台、数字比例配额门禁

## 历史记录

1.0.x 与 1.1.x 的历史发版记录保留在 [docs/releases/](docs/releases/README.md) 与 [CHANGELOG.md](CHANGELOG.md)；开发规范见 [AGENTS.md](AGENTS.md)，贡献流程见 [CONTRIBUTING.md](CONTRIBUTING.md)。
