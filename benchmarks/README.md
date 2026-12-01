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

# 快速模式（跳过 soffice 渲染，仍执行全量 plan 校验、27 页 python-pptx 组装、清洗、回读与 XML 审计；无 Noto CJK 环境可显式传 --font 指定本机已安装字体）
.venv/bin/python benchmarks/run_benchmark.py --skip-render --out benchmarks/results/quick.json

# 仅核验内容夹具冻结 SHA
.venv/bin/python benchmarks/run_benchmark.py --suite content
```

## 采集的客观指标

- **内容夹具完整性**：核验 `content-f1..f3` 下 `brief.md` 与 `material.md` 的 SHA-256 与 `case.json` 中 `frozen_input_sha256` 一致，且无本机绝对路径泄露。
- **对象数量与文本覆盖**：`object_counts` 比较计划与清洗后 PPTX 中 SVG 图标、普通图片及表格的总数，记录回读缺失 atom 数；数量比不证明对象身份或属性对应正确。`svg_png_fallback` 表示 SVG 的 PNG 伴随图栅格化失败，不是红叉计数。
- **回读发现数**：记录 `deck_tools.native.assemble` 的回读 `status`、`findings` 与 `warnings` 分布。
- **显式颜色与字体集合**：`explicit_value_sets` 记录 XML 中出现的颜色、字体、集合外值和显式字体是否存在。它不检查逐对象颜色与字体；交换两个对象的颜色仍可能通过。删除全部显式字体会使 `has_explicit_fonts=false`，工程基准失败。
- **单页与整稿耗时**：分别输出单页校验、单页渲染（完整模式）及 27 页整稿组装耗时（ms）。

指标输出为 `deck.benchmark.report.v2`；旧的 `retention`、`fidelity` 和 `zero_silent_substitution` 字段已移除，避免把数量或集合检查解释为逐对象保真。

合成参考图只绘制形状与裁图片段，没有绘制 text/icon；视觉差分会屏蔽整个 table bbox。页眉变化由脚本主动生成。因此 `missing_visual_object=0` 不证明原图图标完整，`shared_layout=0` 不证明真实 Host 会自然产出整稿变化。这两项保留为观察值，不参与工程 `passed` 判断；视觉告警从工具实际返回的 `warnings` 中计数。报告的 `measurement_scope` 同步记录这些边界。重复图标、颜色互换等反例用于验证这组指标的解释范围。

## 数据与提交边界

- 严禁提交真实客户材料、客户名称、本机绝对路径或生成的 `.pptx` / `.png` 产物。
- `benchmark_runs/`、`results/`、`private_sources/`、`workspaces/` 与 `*.local.json` 已由 `benchmarks/.gitignore` 忽略。
- 人工作品盲评按 [blind-review-template.md](blind-review-template.md) 执行，结果与机制基准分开记录。
