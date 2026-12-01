# Deck Master 可复跑合成基准套件（v2）

本目录提供纯合成、无真实客户数据、无本机绝对路径的可复跑基准与盲评模板，用于持续验证 Deck Master 2.0 的内容质量边界与 27 页级 native PPTX 的数量、声明属性集合与回读行为。

> 自动指标与工程基准只证明工具链与模型输出行为，不能替代真实 Host 会话、人工专业审阅或目标桌面软件（本轮为 LibreOffice）实机编辑验收。

## 目录结构

| 路径 | 用途 |
| --- | --- |
| `cases/content-f1/` | 内容对照夹具 F1：首次商业提案（「星海冷链」，含可复算样本、1 条硬缺口、1 条内部条目） |
| `cases/content-f2/` | 内容对照夹具 F2：竞标多方案同口径取舍（「青禾制造」A/B/C 方案对比） |
| `cases/content-f3/` | 内容对照夹具 F3：状态流 + 逐行查阅表混合任务（「云舟工单」） |
| `cases/native-27p/spec.json` | 27 页级纯合成 native 还原基准（7 页行图标、7 页卡片小图、7 页局部裁图插画、6 页复杂表格） |
| `run_benchmark.py` | 一键采集客观指标脚本（校验冻结 SHA、生成合成原图/裁片、校验并组装 27 页 PPTX、执行 XML 与回读审计） |
| `blind-review-template.md` | 标准化两段式 Q1-A 盲评协议与评分记录表 |

## 快速运行

在仓库根目录激活 worktree 的 `.venv` 后执行：

```bash
# 完整模式（含真实 soffice + pdftoppm + rsvg-convert 渲染与视觉漏对象检测）
.venv/bin/python benchmarks/run_benchmark.py --out benchmarks/results/latest.json

# 快速模式（跳过 soffice/pdftoppm，仍要求 rsvg-convert 零 fallback；无 Noto CJK 环境可显式传 --font 指定本机已安装字体）
.venv/bin/python benchmarks/run_benchmark.py --skip-render --out benchmarks/results/quick.json

# 仅核验内容夹具冻结 SHA、原文锚点及盲评模板路径
.venv/bin/python benchmarks/run_benchmark.py --suite content

# CI render job 对应的真实完整验证，使用默认 Noto Sans CJK SC 字体
.venv/bin/python -m pytest -q deck-tools/tests/test_benchmarks.py -m render --basetemp="$HOME/.cache/deck-pytest/bench-render"
```

`--skip-render` 仍执行全量 plan 校验、27 页 python-pptx 组装、清洗、回读与 XML 审计。缺少 `rsvg-convert` 时，62 个图标的 `svg_png_fallback_warnings` 为 62，`passed=false`，CLI 退出码为 1。

## 采集的客观指标

- **内容夹具完整性**：核验 `content-f1..f3` 下 `brief.md` 与 `material.md` 的 SHA-256 与 `case.json` 中 `frozen_input_sha256` 一致，且无本机绝对路径泄露。两组 `evaluation_anchors` 必须是非空字符串列表，逐条连续精确匹配本夹具 `material.md`；盲评模板相对路径 resolve 后必须仍在 `benchmarks/` 内且文件存在。逐 case 输出 `anchors_verified`、`missing_anchors`，总结果输出 `all_anchors_verified`；任何失配均使内容基准失败。
- **对象数量与文本覆盖**：`object_counts` 比较计划与清洗后 PPTX 中 SVG 图标、裁图及表格的数量，记录回读缺失 atom 数。按 `presentation.xml` 的页序核对逐页裁图计划（极简测试包按 slide 数字排序），由宽高及 RGBA 像素 SHA-256 一对一匹配关联媒体，兼容 PNG 元数据清洗。普通图片、错页图片、重复冒充、替换或损坏媒体计入 `unmatched_raster_images`；无有效 SVG 媒体的图标计入 `invalid_icon_media`。两者必须为 0，裁图数量比必须为 1。图标和表格数量比仍不证明逐对象身份或属性对应正确。`svg_png_fallback_warnings` 表示 SVG 的 PNG 伴随图栅格化失败，不是红叉计数；所有模式都要求为 0。
- **回读发现数**：记录 `deck_tools.native.assemble` 的回读 `status`、`findings` 与 `warnings` 分布。
- **显式颜色与字体集合**：`explicit_value_sets` 记录 XML 中出现的颜色、字体及集合外值；`has_any_explicit_font` 仅说明文档至少一处存在显式字体。`font_check_scope=document_level_presence_and_declared_set_only` 同时写入 `measurement_scope`，只检查文档级字体存在及无集合外字体，不证明逐 run 字体完整。交换两个对象的颜色仍可能通过；删除全部显式字体会使 `has_any_explicit_font=false`，工程基准失败。
- **单页与整稿耗时**：分别输出单页校验、单页渲染（完整模式）及 27 页整稿组装耗时（ms）。

指标输出为 `deck.benchmark.report.v2`；旧的 `retention`、`fidelity` 和 `zero_silent_substitution` 字段已移除，避免把数量或集合检查解释为逐对象保真。

合成参考图只绘制形状与裁图片段，没有绘制 text/icon；视觉差分会屏蔽整个 table bbox。页眉使用统一网格，不按页号微调；`readback_findings.shared_layout_warned_pages` 如实记录共用页眉的页 ID，不参与 `passed` 判断，`measurement_scope.header_layout` 说明该范围。

视觉漏对象按单页渲染报告的两个渠道分别计数：`missing_visual_object_warnings` 仅来自 `warnings`，`missing_visual_object_findings` 仅来自 `findings`；跳过渲染时两者均为 `null`。它们是观察值，不参与工程 `passed`，零值也不证明原图图标完整。非 render 机制测试中的 8×8 PNG 与 monkeypatch 只验证告警计数、渠道隔离与 fallback 失败判据，不是渲染验收证据。真实渲染由标记为 `render` 的 27 页测试覆盖。重复图标、颜色互换等反例继续说明数量和属性集合检查的范围。

## 数据与提交边界

- 严禁提交真实客户材料、客户名称、本机绝对路径或生成的 `.pptx` / `.png` 产物。
- `benchmark_runs/`、`results/`、`private_sources/`、`workspaces/` 与 `*.local.json` 已由 `benchmarks/.gitignore` 忽略。
- 人工作品盲评按 [blind-review-template.md](blind-review-template.md) 执行，结果与机制基准分开记录。
