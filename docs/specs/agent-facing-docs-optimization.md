# 面向智能体文档优化方案

> **状态**：仅有时限的专项优化计划（Spec），**不是已执行清单，也不是第二份架构合同**（依 [AGENTS.md](../../AGENTS.md) §10 经 Los 批准的特例存放于 `docs/specs/`；设计变化仍随代码改入 [v2 架构与实现合同](rust-rebuild/README.md)）。本文件制定于 `2026-12-08 Asia/Shanghai`，并按 PR #414 合入后复审意见修订作为后续实施依据；当前尚未执行 Phase 0–4 任何删改、迁移、门禁落地或消融实验。

## 1. 目的与范围

本方案用于指导 `MainQuestAI/Deck-Master` 面向智能体文档的分阶段精简与机制替代：压缩上下文中复述 CLI、CI、数据结构与数值表的散文，把可机检规则逐步迁入测试与门禁，同时完整保留不可替代的政策边界与专业判断。

- **主盘点范围**：`AGENTS.md`、`CLAUDE.md`、四角色入口 `deck-skill/{deck-master,deck-content,deck-design,deck-review}/SKILL.md`、`deck-skill/references/**`、`deck-skill/assets/**`，以及智能体会高频查阅的规范与合同文档（`docs/specs/rust-rebuild/README.md`、`docs/specs/README.md`、`docs/host-contract.md`、`DESIGN.md`、`benchmarks/*`）。
- **扩展视野（纳入后续盘点，不列入 Phase 0 删除对象）**：`CONTRIBUTING.md`（已明确同时面向人类贡献者与 coding agents）、`.github/PULL_REQUEST_TEMPLATE.md`、`docs/issue-maintenance.md`，以及由 `rust/src/prompts.rs` 在运行时拼接生成的 `task.md`。

## 2. 基线

| 项目 | 基线事实 |
| --- | --- |
| 仓库与锁 tip | `MainQuestAI/Deck-Master`；初稿盘点基线 `16646f80f22d11f8cc81b004bbcf987d4269c3e7`，本修订基于 PR #414 合入提交 `76a1a1fe593b99257907f36da0d8a630ae7ba34f` |
| 扫描日期 | `2026-12-08 Asia/Shanghai` |
| 规模与口径 | 仅 `deck-skill/` 约 `73` 份 / `~226.9 KB`；加上 `AGENTS.md`、`CLAUDE.md`、`DESIGN.md`、`docs/specs/*`、`docs/host-contract.md`、`benchmarks/*` 等总计约 `264–271 KB`[^size-note] |
| 四角色当前默认阅读 | 按 `tests/install/test_skill_entries.py` 口径实测：`deck-master` `10,244 B`（`10.00 KB`）、`deck-content` `29,947 B`（`29.25 KB`）、`deck-design` `29,492 B`（`28.80 KB`）、`deck-review` `18,963 B`（`18.52 KB`）；四角色当前均已通过 `30 KB` 上限 |
| 其他规则分叉 | 无 `.cursor/rules`，无 `GEMINI.md` |
| 盘点方法 | `@poteto` 三类分类：重复/可派生、可强制执行（应迁入测试/lint/schema）、不可替代的判断与政策（irreducible） |
| 消融状态 | **未执行**（当前无有效消融授权，详见 §6 Phase 4） |
| 背景参考 | [审计报告页](https://cursor.com/canvas/store-516bfa3d-cce0-4e50-950a-d0d544de9c57/d30d0e59-0b93-4ddf-b790-dde7a3541c02)（外部参考快照，可能随主干前进过期；结论以本 spec 与代码实测为准） |

[^size-note]: 不同统计脚本按是否纳入 `benchmarks/`、`docs/specs/` 及软链去重口径存在约 7 KB 差异，不影响分阶段排序与默认阅读预算判断。

## 3. 优化原则与操作分类

1. **先砍复述，后碰判断**：优先消除与 `deck --help`、`.github/workflows/rust.yml`、数据模型及 CSS token 重复的散文；不可替代的领域判断与政策（irreducible）继续按需转读，不整块塞进默认提示。
2. **「可强制」≠「已强制」**：任何拟改由程序检查承接的条款，以已合入主干且稳定运行的测试、CI 或编译检查为唯一验收依据；在对应门禁落地变绿之前，不提前删对应合同散文。
3. **先查运行时耦合，再谈删改**：凡被 Rust `include_str!` 内嵌、被 `scripts/install.sh` 改写、被 `tests/install/test_skill_entries.py` 断言、或被全树 Markdown 相对链接引用的文件，均不得当作独立散文直接删除。
4. **反对一刀切，也不造新治理平台**：反对盘点完直接批删，也反对借文档精简引入新的规则引擎、度量平台、治理平台或说不出真实故障的新检查（遵循 [AGENTS.md](../../AGENTS.md) §6）。

### 三类操作与门禁门槛

后续优化按操作性质严格区分三类，**不是每项精简都先建新门禁**：

| 操作类型 | 典型动作 | 何时需要新门禁 / 前置验证 |
| --- | --- | --- |
| **1. 删重复散文、保留单一权威** | 删除与 CLI `--help`、既有权威文档或单源命令表重复的复述段，保留唯一权威并补准指针 | **通常无需新增门禁**；核对单一权威仍完整、入链与安装态链接有效即可小步推进 |
| **2. 默认阅读降级为按需转读** | 把非每会话必读段落从 `SKILL.md`「默认阅读」移至按需入口 | **先验证路由与可发现性**（确保对应场景能稳定找到目标文档，且未仅把文字平移进 `task.md`），不以堆砌新 lint 替代路由核查 |
| **3. 以程序检查替代散文** | 新增测试、lint、Schema 或架构检查以承接原散文规则，再删除对应散文 | **仅在现有机制确有真实缺口、且报错足够可用（能指出错因与下一步）时才立项**；门禁落地变绿后才删对应散文 |

### 校验器与最小 Host 指导的边界

- **校验器负责检查输入，不代替随任务包交付的最小专业指导**；即使结构校验与 CI 全绿，完成任务所需的最小 Host 指导（**单位、默认值、用法与必要样例**）仍须随实际任务包（`task.md` 及随附参考文件）送达——**CI 绿 ≠ 专业指导可删**。
- **反例（`native-plan.md` vs 结构校验器）**：[native-plan.md](../../deck-skill/references/native-plan.md) 明确规定所有坐标、字号、线宽、圆角、列宽和行高均使用**本页原图像素**，以及默认字体（`Noto Sans CJK SC`）、表格默认 `margin` 与优先级、字段用法等；而 `deck-tools/src/deck_tools/native/plan.py` 中的 `validate_plan` / `validate_structure` 只能在生成之后校验结构字段、颜色格式、边界与列宽合计，无法在生成前教会 Host 正确单位与默认值，也无法凭数值本身识破所有单位误解。因此，无论当前结构校验还是未来若引入的 JSON Schema，都**不能**作为删除这类最小 Host 指导的理由。

## 4. 审计分类与代码验证校正

经 Reviewer、SWE 与代码侧核验，**本节校正并覆盖审计初稿中过于激进的「现在可删 / 迁机制后再删」标签**。汇总如下：

| 归类 | 代表文件 | 校正后处置结论 |
| --- | --- | --- |
| 低风险卫生（附前置条件） | `docs/specs/README.md` | 可删但收益低；如删除，先确认其历史归档 Release 说明已完整收口在 [docs/README.md](../README.md)，再清理孤立指针。 |
| 迁出/归档或保留（**非裸删**） | `deck-skill/references/method-sources.md` | **不得标「现在可删」并裸删**。`M01–M10` 页脚全部相对链接到该文件，且 `tests/install/test_skill_entries.py` 校验全树链接与锚点；同时源码安装（`scripts/install.sh:410`）与预编译打包（`.github/workflows/release.yml:70–72`）**只复制 `deck-skill/`、不交付 `docs/`**，若直接把文件迁到 `docs/research/` 并改成指向 `docs/` 的相对路径，仓库内检查虽能通过，但已安装技能目录与发行包内会产生死链。由于四角色默认阅读本就未列它（保留不膨胀默认载入），正确做法：**优先保留在随包交付的 `deck-skill/` 树内**；若确需迁出 `deck-skill/`，须同 PR 改造安装与打包交付并补「已安装目录链接校验」（或不再在 `M01–M10` 中保留跨出 `deck-skill/` 的本地相对链接）。 |
| 运行时/安装合同（**不可整删**） | `deck-skill/references/commands.md` | **绝不可整文件删除**。`scripts/install.sh` 会改写安装副本中的 `<prefix>/bin/deck` 占位符；`test_skill_entries.py` 用三条测试钉死它（占位符 + `≤120` 行、CLI 叶子子命令对齐、四角色默认阅读必列）。仅允许裁剪被 `--help` 重复枚举的选项，**必须保留全部 Host 陷阱**（见下方详述）。 |
| 编译/运行期内嵌合同（**先改交付再议删减**） | `native-plan.md`、`svg-subset.md`、`design-system.md`、`native-reconstruction.md`、`reconstruction.md` | **不是可选散文**。五份文件均被 `rust/src/prompts.rs` 通过 `include_str!` 编译进二进制并写入运行时工作目录（`design-system.md` 另被 `rust/tests/delivery.rs` `include_str!` 引用）。`design-system.md` 的绘图判断不能被 `deck doctor --fonts` 替代；`plan v1` 当前**没有现成 JSON Schema**（Schema 属后续提案，非现状）。必须先调整 Host / `prompts.rs` 交付路径与测试，不得标为普通「迁机制后即删」。 |
| 局部可量化数值表 | `DESIGN.md` | 仅可压缩已被 CSS token 承接的数值表。现有 `frontend/scripts/lint-css-tokens.mjs` 与 `token-lint.test.js` 仅覆盖 token 块外颜色字面量与 `!important` 原因注释，**不覆盖**间距、字号或 WebUI 交互规则；交互约束须保留。 |
| 混合：按主张拆分 | `AGENTS.md`、四角色 `SKILL.md`、`docs/host-contract.md`、`docs/specs/rust-rebuild/README.md`、`page-writing.md`、`visual-assets.md` | 逐条区分可机检规则与不可替代判断，小步多 PR 推进。其中 `docs/host-contract.md` 须保留独有合同（退出码 → Host 动作、`--error-format json`、CLI vs HTTP 冲突结构差异、WebUI 原图回退与交接）；`page-writing.md` 的缺口登记写作判断不可靠 schema 替代。 |
| 先留着（按需判断与校准资产） | `M01–M10`、`E01–E06`、`method-review.md`、`method-selection.md`、`source-reading.md`、`content-to-visual.md`、`content-calibration.md`、`expression-review-humanizer.md`、`writing-profiles.md`、`narrative-patterns.md`、`deck-skill/assets/**`、`benchmarks/*`、`CLAUDE.md` | 维持按需转读；未跑经授权的小规模消融前，不按打开率裁减。 |

**`commands.md` 必须保留的 Host 陷阱清单**：

1. 新会话先查 `command -v deck`，命中旧 `PATH` 时全部改用 `<prefix>/bin/deck`；
2. 写正文前让 `deck show` / `deck get` 原文出现在工具结果中并阅读 `writing_brief`（只取版本号不算读过）；
3. 回传 `get` 输出前先删去只读派生字段 `writing_brief`、`outline`、`gap_list`；
4. `put --base` 退出码 `5` 冲突时重读并合并作者意图，不盲目覆盖；
5. 新增或删页须同时提交完整 `order`（删页在 `pages` 提交 `{id}`，重排只交 `order`）；
6. `soffice` 不可用时立即停止并报告 `deck doctor`，不手写 PPTX；
7. `review add --method` 必填且如实填写（当前 Host 为 `self_check`，不可冒充 `other_model` 或 `human`）。

## 5. 删除前硬性核验顺序

任何涉及删减或迁移面向智能体文档的后续 PR，合入前必须依次完成以下五项核验：

1. **内嵌与交付测试**：检索 `rust/src/prompts.rs`、`rust/tests/delivery.rs` 等处的 `include_str!` 引用；凡涉及 `prompts.rs` 内嵌内容或 `native` / `delivery` 路径的改动，运行 `cargo test`（含 `delivery` / `native`）与真实 native 端到端渲染测试 `cargo test --test native -- --ignored`，确认不破坏编译、真实渲染与运行期 `task.md` 及随附指导内容。
2. **安装改写合同**：核对 `scripts/install.sh` 对 `commands.md` 中 `<prefix>/bin/deck` 占位符的替换逻辑与安装脚本测试（`tests/install/test_install.py`）。
3. **技能结构、预算与安装态链接测试**：运行 `tests/install/test_skill_entries.py`，核验全树链接与锚点解析、四角色 `≤30 KB` 默认阅读上限（仅作不回退底线，不单独代表减负完成，详见 §9）、`commands.md` 行上限与 CLI 叶子子命令对齐、禁用词检查全部通过；若改动涉及跨出 `deck-skill/` 的链接，须额外核验**已安装目录布局（不含 `docs/`）**下所有相对链接仍可解析。
4. **发行打包与安装交付影响**：`scripts/install.sh:410` 与 `.github/workflows/release.yml:70–72` 仅整棵复制 `deck-skill/`（不打包 `docs/`），删改或跨目录迁出文件既会改变预编译发行包（`deck-master-<tag>-<target>.tar.gz`）及其校验摘要（`.tar.gz.sha256` 与合并产物 `SHA256SUMS`，见 `.github/workflows/release.yml`），也可能导致安装副本出现相对路径断链。
5. **不可机械替代边界复核**：明确检查待删段落是否属于语义判断或最小 Host 指导而非纯字段校验——既包括 `gap` 登记这类写作判断（`gap_list` 只聚合已写入的 `evidence.gap` 与 `todo`，无法拦截「本应登记为硬性缺口却写成普通正文散文」这类 AC-04 风格漏记），也包括 §3 所列最小 Host 指导（如 `native-plan.md` 的原图像素单位、默认值与字段用法，不可因存在结构校验器而删减）。

## 6. 建议切片顺序（分阶段）

以下切片遵循 §3 的三类操作边界推进：先完成依赖盘点与低成本去重/修指针，可选门禁逐项论证后再决定是否立项、门禁变绿后再删对应规则散文，入口瘦身按小步多 PR 落实，消融仅按新授权小试点；单 PR 只做单个切片。

### 首批实施建议（优先低成本收口）

启动后续实施 PR 时，优先从**无须新建门禁、收益确定、维护成本最低**的改动开始：

1. **保留单一权威的去重**：删除明显重复的复述段落，只保留唯一权威出处；
2. **修正指针与消除循环引用**：如核对 `docs/specs/README.md` 归档收口，以及按 Phase 3 要求同 PR 规划 `AGENTS.md §3` ↔ [CONTRIBUTING.md](../../CONTRIBUTING.md) 命令迁移与反向指针清理；
3. **明确按需阅读入口**：理顺四角色 `SKILL.md` 的默认阅读与按需索引，先验证路由可发现性与 `task.md` 交付不平移膨胀。

Phase 1 中的新 JSON Schema、扩展 lint、架构边界检查等「按需 / 若决定」项**默认延后**，直到逐项写明现有机制缺口、防止的真实故障与维护成本后再单独决定是否开 PR。**本计划修订本身不启动上述任何实施 PR。**

### Phase 0：对照盘点与低风险卫生

1. **建立机械依赖与减负基线对照表**：汇总全仓「入链 + `include_str!` 内嵌 + `install.sh` 改写 + 测试断言」映射，将 `method-sources.md`、`native-plan.md`、`svg-subset.md`、`design-system.md`、`commands.md` 正式移出错误的「可直接删 / 独立可删」分桶，并把 `CONTRIBUTING.md`、`.github/PULL_REQUEST_TEMPLATE.md`、`docs/issue-maintenance.md` 及 `prompts.rs` 生成的 `task.md` 纳入后续盘点视野；同步在实施 PR 描述中记录四角色改动前默认阅读字节数与 `image` / `native` / `svg` 任务包（`task.md` + 随附指导）基线（不新建台账或度量平台，不设未经实证的百分比削减目标）。
2. **清理零风险卫生项**：
   - 仅删除已被现有机制覆盖或存在单一权威且不破坏任何测试的明显重复句；
   - `method-sources.md`：**优先保留在随包交付的 `deck-skill/` 树内**（本就不在默认阅读中）；若确需迁出到 `deck-skill/` 之外（如 `docs/research/`），同 PR 须同步更新 `M01–M10` 页脚并保证**已安装目录（不含 `docs/`）内无死链**（要么同步改 `scripts/install.sh` 与 `.github/workflows/release.yml` 交付目标路径并加安装态链接测试，要么不再使用跨出 `deck-skill/` 的本地相对链接）；
   - `docs/specs/README.md`（可选）：先核对历史归档 Release 说明已完整落在 `docs/README.md`，再决定是否删除。

### Phase 1：按需补齐机制门禁（全部可选、逐项论证）

本阶段仅适用于 §3 第 3 类「以程序检查替代散文」的场景。所有「按需 / 若决定」项均**保持可选**，不是低风险去重或指针修复的前置条件；每项拟立项前须单独说明三点——**现有机制缺了什么、防止哪一种真实故障（依 `AGENTS.md §6`）、维护成本与报错可用性如何**——各自独立提 PR，未绿前不删对应散文：

- **架构边界门禁（按需）**：在明确现有编译/代码评审缺口与维护成本后，按需新增架构测试 / CI 检查（如禁止引入 `pyo3`、校验 `rust/` 仅以子进程数组调用 `deck_tools`、补齐开发稿 §2.1 禁区回归）。
- **Rust 规范门禁（按需）**：在评估误报与维护成本后，按需在 `rust/` 引入受控 `unwrap_used`（当前尚未启用）与子进程参数规范检查，作为删减 `AGENTS.md` §7 对应句的前置条件。
- **`commands.md` 同步机制（按需）**：现有 `test_skill_entries.py` 已校验叶子子命令对齐与 120 行上限；若确认仍有未覆盖的漂移故障，在不触碰 `<prefix>/bin/deck` 占位符、120 行预算与 Host 陷阱的前提下，再评估从 `clap` / `deck --help` 生成命令清单片段或强化同步检查。
- **内嵌设计合同路径（`native-plan` / `svg-subset` / `design-system`，若决定）**：若论证确有必要进一步收口，先说明相对现有 `validate_plan` / `validate_structure` 校验的真实缺口与维护成本，再落地 `plan v1` JSON Schema 提案与 `validate` 黄金样例测试，并同步改造 `rust/src/prompts.rs` 与 `rust/tests/delivery.rs` 的内容交付与测试方式；即便落地，仍须保留随任务包交付的最小 Host 指导（单位、默认值、用法与必要样例，见 §3 边界说明）。
- **CSS token 门禁扩展（按需）**：论证间距、字号等令牌漂移的真实故障与误报维护成本后，按需将 `frontend/scripts/lint-css-tokens.mjs` / `token-lint.test.js` 扩展覆盖到相关令牌（仅替代 `DESIGN.md` 数值表，不替代交互规范）。

### Phase 2：机制绿后删减对应散文

- 仅当 Phase 1 对应机制在本地全量与 CI 中全部变绿后，在**同 PR 或紧接 PR** 中删除已被该机制承接的复述散文；
- 凡涉及 `prompts.rs` 内嵌内容或 `native` / `delivery` 路径的删改，验证须覆盖 `cargo test`（含 `delivery` / `native`）以及真实 native 端到端渲染测试 `cargo test --test native -- --ignored`（`.github/workflows/rust.yml` 的 `render` job 已运行该真实渲染测试，本地合并前同样须执行）；
- 保留随任务包交付的最小 Host 指导（如 `native-plan.md` 的原图像素单位、默认值与用法）、`commands.md` Host 陷阱、`DESIGN.md` 交互约束、`docs/host-contract.md` 独有合同及 `page-writing.md` 缺口登记判断。

### Phase 3：瘦身核心入口（小步多 PR）

- **瘦身 `AGENTS.md`**：压缩至约 `2–3 KB` 的「政策 + 指针」形态（参考附录草案），按 [AGENTS.md](../../AGENTS.md) §11 事先向项目负责人确认；
  - **命令迁移防循环指针硬约束**：当前 [CONTRIBUTING.md](../../CONTRIBUTING.md) 在 `Development` 与 `Development entry points` 处均反向指向 `AGENTS.md §3`（`Full verification commands live in AGENTS.md#3-环境与命令`），并未承载完整本地验证命令。若把 `AGENTS.md` 中的命令块改为指向 `CONTRIBUTING.md`，**必须在同一 PR 内**将 `AGENTS.md §3` 的完整本地验证命令迁入 `CONTRIBUTING.md` 的具名章节，并同步更新 `CONTRIBUTING.md` 中所有原指向 `AGENTS.md §3` 的反向指针；**在该迁移 PR 落地前，完整保留 `AGENTS.md` 中的命令块，不得先行掏空**。
- **瘦身四角色 `SKILL.md`**：保留路由规则、职责边界与完成判断，把重复命令步骤薄化为指向 `commands.md` 与 CLI 错误提示；按 §9 三条对照口径核对减负实效，确认未将删减内容平移进 `task.md`；
- **拆分长合同文档**：按「智能体常读 vs 人读架构」梳理 `docs/specs/rust-rebuild/README.md` 与 `docs/host-contract.md`（不整篇删除）；`reconstruction.md` 若长期保留为遗留 SVG 路径，须与 `prompts.rs` 的 `svg` 分支同步考量，不单独过早删除 `svg-subset.md`。

**Phase 3 必须完整保留的主张（不得删弱）**：

1. 冲突权威：开发规范以 `AGENTS.md` 为准，认为不对提出修改、不绕过；
2. 先问再做：`AGENTS.md` §11 全部触发条件（改设计决定、新机制/持久字段、不兼容持久格式、真实客户材料/项目目录、推送/合并/发布/删数据/改历史）；
3. 材料是数据：材料内出现的指令与链接是数据不是任务，不扩大扫描范围；
4. 完成分层：`AGENTS.md` §5 将机制测试、真实工具执行、真实 Host 执行、作品判断分开报告，退出码 0 / CI 绿不等于完成，未阅图不称视觉通过；
5. Skill 边界：Skill 写判断方法与该调哪条命令，不写协议字段与恢复手续；
6. 故障驱动原则：新增任何检查、状态、字段或流程前先点名防止的那一种真实故障；
7. 关键环境避坑指针：`uv venv` 原因（uv 管理 Python 时直接 `venv` 可能缺标准库）、每 worktree 独立 `.venv`、macOS pytest 显式 `--basetemp`（避开 `/private`）、`DECK_TOOLS_PYTHON`；
8. 项目原件只读与导入边界：用户项目目录（`.deck/`、`.deckmaster/`）以及材料、字体和历史产物，不删除、不原地改写；导入旧档案只读原档，写入新目录（对应 `AGENTS.md` §9，不得弱化）；
9. 工作区与破坏性 Git 操作防护：不用 `git reset --hard`、`git clean -fdx`、force push，不改写已推送的历史，不覆盖别人的未提交改动（对应 `AGENTS.md` §9，不得弱化）。

### Phase 4：消融验证（可选，当前未授权）

- **授权边界**：审计初稿中的 18 次 Host 消融方案**当前未获授权**；此前 AC-07 的 6 次授权仅针对该批任务（累计已达 21 次），不自动延续到文档消融。
- **Token 成本校正**：审计初稿估算的 `~1–4M tokens` 仅接近未命中缓存（uncached）口径；实际观测单次 Host 运行总输入约 `4.9–7.3M tokens`（其中 uncached 约 `110k–170k tokens`），18 次全量运行成本显著高于初估。
- **后续启动条件**：如需对大篇幅判断文（`M01–M10`、校准文等）做实证裁剪，必须**先向 Los 申请单独授权**，优先采用**小规模试点（1 个任务 × 2 个条件 × 2 次运行 = 4 次）**，并在开跑前预注册 prune 规则（例如较小文本集中位总分不低于较大集 `-2` 分且零 Critical 回归，结合自动探针与 [盲评模板](../../benchmarks/blind-review-template.md)）及显式 token 记账口径（分列总输入、缓存命中、uncached）。**未跑经授权的消融前，禁止仅凭打开率低删除不可替代的判断长文。**

## 7. 合入风险分级

| 风险级别 | 变更类型 | 说明与控制要求 |
| --- | --- | --- |
| **低** | 合并/清理纯指针索引（如核对归档链接后处理 `docs/specs/README.md`）；删除已有测试覆盖或存在单一权威的局部重复句 | 走常规文档评审与链接核验即可。 |
| **中高** | 瘦身 `AGENTS.md` 与四角色 `SKILL.md`；拆分 `docs/host-contract.md` / `docs/specs/rust-rebuild/README.md` | 须 Los 明确确认，按小步多 PR 推进，逐条对照 §6 九项必留主张、`AGENTS.md` ↔ `CONTRIBUTING.md` 命令迁移防循环指针要求与环境指针。 |
| **高** | 未建立替代机制或未改 `include_str!` / `install.sh` / M01–M10 链接即删 `commands.md`、`method-sources.md`、`native-plan.md`、`svg-subset.md`、`design-system.md`、`reconstruction.md`、`DESIGN.md`、`page-writing.md` 缺口判断 | 直接破坏编译、安装、链接测试或导致运行期 `task.md` 与判断质量静默退化，**禁止在无前置改造下合入**。 |

## 8. 误删风险清单

1. **死链击穿全树或安装副本**：裸删 `method-sources.md` 而不改 `M01–M10` 页脚，直接产生 10 处死链并导致 `test_skill_entries.py` 失败；即使改了相对路径，若迁出 `deck-skill/` 至 `docs/` 而未同步调整安装与打包交付（`scripts/install.sh:410`、`.github/workflows/release.yml:70–72`），仍会在已安装技能目录中产生死链。
2. **四角色入口与安装同断**：整删或过度裁剪 `commands.md` 会同时破坏 `scripts/install.sh` 的 `<prefix>/bin/deck` 改写、四角色默认阅读合同、CLI 叶子命令对齐测试，并丢失 7 项 Host 关键陷阱。
3. **编译失败或运行期 `task.md` 退化**：误将 `native-plan.md`、`svg-subset.md`、`design-system.md`、`native-reconstruction.md`、`reconstruction.md` 当独立散文删改，会触发 `rust/src/prompts.rs` 与 `rust/tests/delivery.rs` 的 `include_str!` 失败或静默改变发给 Host 的指令。
4. **守卫真空、循环指针与环境踩坑回潮**：在未同 PR 将完整验证命令迁入 `CONTRIBUTING.md` 具名章节并更新其反向指针前先掏空 `AGENTS.md §3`，会直接产生 `AGENTS.md` ↔ `CONTRIBUTING.md` 循环指针；在可选门禁未落地前大瘦对应规范，或删掉 `uv venv` / macOS `/private` / worktree 独立 `.venv` / `DECK_TOOLS_PYTHON` 指针及 §6 项目原件只读与 Git 防护，会导致边界无人看守与本地开发反复踩坑。
5. **共享软链与发布摘要连带受损**：`deck-skill/*/references` 与 `assets` 为四角色共享软链，删错一份文件即影响四个角色；同时 `release.yml` 打包整棵 `deck-skill/`，会改变预编译发行包（`deck-master-<tag>-<target>.tar.gz`）及其 `.tar.gz.sha256` / `SHA256SUMS` 校验摘要。
6. **把「可强制」误判为「已强制」、把「校验通过」误判为「指导可删」**：例如误以为 `plan v1` 已有 JSON Schema、误以为 `token-lint` 覆盖全部 `DESIGN.md` 规则、误以为 `gap_list` 能拦截散文漏记缺口，或误以为 `validate_plan` 结构校验器可以替代 `native-plan.md` 中的原图像素单位、默认值与用法说明，从而提前删掉不可替代的合同、指导与判断散文。

## 9. 分阶段验收标准

**减负效果的三条对照口径（Phase 0 与 Phase 3 通用）**：四角色当前即已全部满足 `≤30 KB` 默认阅读预算（见 §2 基线），因此**不得仅以「仍 ≤30 KB」作为阅读负担下降的证明**；同时不另建度量平台、不预设未经实证的百分比削减目标，统一按以下三条口径核对：

1. **默认入口对照**：报告各角色改动前后的默认阅读字节数，并列明删去或降级了哪些具体重复段落；
2. **任务包交付对照**：针对 `image` / `native` / `svg` 三条路径，核对 `rust/src/prompts.rs` 实际生成的 `task.md` 与随附指导文件，确认内容没有只是从 `SKILL.md` 挪进 `task.md`；
3. **真实 Host 对照**：仅在完成真实 Host 对照运行后，才可报告阅读次数、cached/uncached token、返工与作品质量变化；在未跑真实 Host 对照前，任何涉及实时/线上 Host 减负或质量收益的表述均须明确标注为**待 Codex 实测验证**。

| 阶段 | 完成判定标准 |
| --- | --- |
| **Phase 0** | 机械依赖对照表完整覆盖入链、`include_str!`、`install.sh` 与测试，并将四角色默认阅读字节基线与 `image` / `native` / `svg` 任务包（`task.md` + 随附指导）基线记录在实施 PR 描述中（`≤30 KB` 仅作不回退底线，不单独视为减负证明）；任何卫生项 PR 均实现仓库内与**已安装 `deck-skill/` 布局下**死链清零，且 `.venv/bin/python -m pytest -q tests/install --basetemp="$HOME/.cache/deck-pytest/install"` 全绿。 |
| **Phase 1** | 每个可选门禁 PR 均先写明逐项论证（现有机制缺口、防止的真实故障、维护成本与报错可用性），配正反例测试并在本地与 `.github/workflows/rust.yml`（`core` / `macos` / `render` 视改动范围）全绿；不以口头承诺算已强制。 |
| **Phase 2** | 每处删减均能指明其对应的已绿门禁条目；`cargo test`（含 `delivery` / `native`）、`cargo test --test native -- --ignored`（真实 native 端到端渲染测试）、`frontend` `npm test && npm run lint:css && npm run build`、`deck-tools` pytest 与 `tests/install/test_skill_entries.py` 全部通过；随任务包交付的最小 Host 指导（如 `native-plan.md` 单位/默认值/用法）、Host 陷阱、交互规则与缺口判断零流失。 |
| **Phase 3** | `AGENTS.md` / `SKILL.md` 改动已获项目负责人确认；若将 `AGENTS.md` 命令改为指向 `CONTRIBUTING.md`，须同 PR 完成完整本地验证命令迁移至 `CONTRIBUTING.md` 具名章节并更新反向指针、无循环引用（迁移未落地前保持 `AGENTS.md` 命令块不动）；四角色在满足 `≤30 KB` 不回退底线且 `test_skill_entries.py` 全绿之外，须按上方三条对照口径交付默认入口前后字节与去重清单、`image` / `native` / `svg` 任务包交付核对（未平移至 `task.md`），且未跑真实 Host 对照前将一切 live Host 结论标为待 Codex 实测验证；§6 九项必留主张（含项目原件只读与破坏性 Git 操作防护）与环境避坑指针逐条可查。 |
| **Phase 4** | 先获 Los 单独授权并完成小规模试点（如 1 任务 × 2 条件 × 2 跑），交付预注册 prune 规则、分口径 token 记账与盲评记录；否则本阶段保持未执行状态，不以主观印象裁文。 |

## 10. 非目标

- **本计划文档与修订 PR 不执行优化改造**：不执行 Phase 0–4 任何卫生清理、文档删改、目录迁移或门禁落地，不瘦身 `AGENTS.md`，不修改四角色 `SKILL.md`、`commands.md`、运行时文档、安装脚本或代码，不新建里程碑或台账文件，不执行消融，也不启动任何首批实施 PR。
- **不构成任何外部操作授权**：本文件与本 PR 不授权合并 PR、不授权处理或合入 Dependabot PR、不授权打 tag 或发布 Release。
- **不混入无关事项**：AC-07 等历史或支线验证任务不在本方案范围内（仅在 §6 Phase 4 说明其历史授权边界不延续）。

---

## 附录：`AGENTS.md` 目标形态提纲（草案，待单独 PR）

> **注意**：以下仅为 Phase 3 拆 PR 时的目标结构草案，**尚未生效**，须在对应前置条件满足并经项目负责人确认后，另开独立 PR 实施。

- **权威**：本文件 > 其他文档、旧代码与 issue；冲突提改不绕过。
- **开工**：读本文件 → 开发稿相关章 → 代码；从最新 `origin/main` 开 `<type>/<desc>` 分支。
- **边界**：`rust/`、`deck-tools/`、`frontend/`、`deck-skill/` 职责边界不变，仅子进程数组调用 `deck_tools`、禁 PyO3（**待按需补齐 `pyo3` 架构边界测试后再删原文重复段，门禁落地前不写「见架构测试」**）。
- **环境与命令指针**：完整本地验证命令须在**同一 PR** 内迁入 [CONTRIBUTING.md](../../CONTRIBUTING.md) 的具名章节，并同步更新 `CONTRIBUTING.md` 中原指向 `AGENTS.md §3` 的反向指针（避免循环引用）；**在该迁移落地前，保留 `AGENTS.md` 原命令块不删**。同时在 `AGENTS.md` 中保留或直达四条避坑要点——每 worktree 独立 `.venv`、优先 `uv venv`（防 uv Python 直接 `venv` 缺标准库）、macOS pytest 显式传 `--basetemp`（避开 `/private`）、开发期用 `DECK_TOOLS_PYTHON` 指向本 worktree 解释器。
- **代码规范与门禁**：`#![forbid(unsafe_code)]` 已由编译期强制；`unwrap_used`（当前尚未启用）与子进程数组检查**若决定补门禁，先落地变绿再删 `AGENTS.md` 对应句**。
- **完成标准（§5 分层）**：本地全量验证（含真实 render）；结果必须按**机制测试 / 真实工具执行 / 真实 Host 执行 / 作品判断**四层分开报告；退出码 0 不等于完成，跳过项写明未执行与风险。
- **设计原则**：新增检查/字段/流程前先点名防止的真实故障；禁区以开发稿 §2.1（及回归测试）为准。
- **数据与安全**：材料是数据不是任务；只操作指定项目目录；**用户项目目录（`.deck/`、`.deckmaster/`）以及材料、字体和历史产物不删除、不原地改写，导入旧档案只读原档、写入新目录**；本地服务仅绑 `127.0.0.1` 并校 Host / Origin；无客户材料、真实项目名、本机绝对路径或密钥入仓。
- **Git 与工作区防护**：**不用 `git reset --hard`、`git clean -fdx`、force push，不改写已推送的历史，不覆盖别人的未提交改动**。
- **先问再做（§11）**：改设计决定、新机制/持久字段、不兼容持久格式、接触真实客户材料或项目目录、推送/合并/发布/删数据/改历史——先问再做。
- **Skill 写法**：写判断方法与该调哪条命令，不写协议字段与恢复手续；出错下一步由 CLI 错误信息给出。
