# 文档导航

按要完成的事情选择现行入口；包版本、源码提交、发行包与用户安装分别核验，已发布版本以 [GitHub Releases](https://github.com/MainQuestAI/Deck-Master/releases) 为准。

## 使用 Deck Master

现行作者入口为 Rust CLI `deck`、本机 WebUI（`deck serve`）与四个职责 Skill（[Master](../deck-skill/deck-master/SKILL.md)、[Content](../deck-skill/deck-content/SKILL.md)、[Design](../deck-skill/deck-design/SKILL.md)、[Review](../deck-skill/deck-review/SKILL.md)）。

1. [安装与首次运行](getting-started.md)：`scripts/install.sh`、`deck serve`、Host 与渲染依赖、已知限制。
2. [README Quick Start](../README.md#quick-start)：安装后通过 `examples/first-run` 首跑，命令参考见 [commands.md](../deck-skill/references/commands.md)。
3. [Host 最小执行协议](host-contract.md)：外部 Host 通过 `deck` 驱动项目的顺序、退出码与单页原图上传。
4. 已有 `legacy-export.v1` 档案可用 `deck import` 导入；旧 Python 工作台与官方导出器已移除（历史见 [1.1.0 发版页](releases/1.1.0.md#upgrade-and-migration)）。

## 架构、规范与发布

| 目的 | 入口 | 说明 |
| --- | --- | --- |
| 架构与接口合同 | [v2 架构与实现合同](specs/rust-rebuild/README.md) | 现行 Rust 核心、`deck-tools`、WebUI 与 CLI/HTTP 合同 |
| 演进路线 | [ROADMAP](../ROADMAP.md) | 2.0 路线图与长期不做边界 |
| 产品理念 | [核心理念](product-philosophy.md) | 商业表达任务与有效加工标准 |
| UI 视觉与交互 | [DESIGN](../DESIGN.md) | 本机工作台视觉规则与现行交互约束 |
| 开发规范 | [AGENTS](../AGENTS.md) | 最高开发规范、命令与验证标准 |
| 智能体文档优化计划 | [面向智能体文档优化方案](specs/agent-facing-docs-optimization.md) | `AGENTS`、四角色 Skill 与共享参考文档的分阶段精简与门禁替代计划（仅计划，未执行） |
| 贡献与维护 | [CONTRIBUTING](../CONTRIBUTING.md)、[Issue 维护](issue-maintenance.md)、[SUPPORT](../SUPPORT.md)、[SECURITY](../SECURITY.md) | 提交规范、分流流程与安全报告 |
| 发版记录 | [releases](releases/README.md)、[CHANGELOG](../CHANGELOG.md) | 各版本变更与已知限制（[2.0.0 准备记录](releases/2.0.0.md)；已发布版本与附件见 [GitHub Releases](https://github.com/MainQuestAI/Deck-Master/releases)） |
| 质量基准 | [benchmarks](../benchmarks/README.md)、[盲评模板](../benchmarks/blind-review-template.md) | 纯合成内容夹具 F1–F3、27 页 native 基准与两段式 Q1-A 盲评协议 |

## 历史文档归档

v1.x 周期的 19 个历史 `docs/specs/*` 目录、退役运维文档与历史验证目录已按原字节打成离线压缩包并从工作树移出，可在 GitHub Release 下载或通过 git 历史检出：

- 2026-11-29 归档（v1.x specs、退役运维与历史目录，SHA-256 `9a5577e92c9c3f59d75d1ada6f9267a9970519ebd89e37347f5697a94faf0509`）：[docs-history-archive-20261129](https://github.com/MainQuestAI/Deck-Master/releases/tag/docs-history-archive-20261129)
- 2026-10-30 归档（早期 documents bundle，SHA-256 `2d7d6c704e4bce869edc62687cabae114dd3a7427f9a99de613d7519a9838317`）：[docs-history-archive-20261030](https://github.com/MainQuestAI/Deck-Master/releases/tag/docs-history-archive-20261030)
