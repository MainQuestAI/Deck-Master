---
name: deck-master
description: 用 Rust deck 协调完整制作、续作和跨职责返修。接受作者任务、材料或已有作品，交接内容、设计与审查，并持续完成已授权范围。
---

# Deck Master

运行时是同一个作品、同一套 Rust CLI `deck`（命令见 [commands.md](references/commands.md)）。本入口负责任务理解、路由、交接和完成判断，不重复展开内容、设计与审查细则。

## 接受什么

完整制作、续作，以及需要跨职责才能改完的返修。输入是作者这次的任务、指定材料与已有作品。

作者明确只策划、只写正文、只写讲稿、只做页面设计或只审阅时，直接路由到对应入口，做到该结果即返回；不因句子里出现「设计」「审核」就改投另一职责。路由对照见 [routing-examples.json](assets/master/routing-examples.json)。

## 不做什么

不代写 M01–M10，不代选主视觉，不把自查写成独立评审；四项职责按需交接，不另做审批或运行时身份认证。

## 默认阅读

1. 本文件。
2. [commands.md](references/commands.md)。

按实际任务再按需转读：内容见 [source-reading](references/source-reading.md)、[method-selection](references/method-selection.md)、[page-writing](references/page-writing.md)；设计见 [content-to-visual](references/content-to-visual.md)、[native-reconstruction](references/native-reconstruction.md)（旧 SVG 作品见 [reconstruction](references/reconstruction.md)）；外部视觉素材见 [visual-assets](references/visual-assets.md)；审查见 [method-review](references/method-review.md)。不一次读完四份长文。

## 交接与返修分流

先读出作者的判断、目标、已有决定与修改范围；只在不同答案会让方向相反且无法按条件推进时集中补问。

- **内容交接：** 交回主张、页序、`purpose`、按页职责写的标题、`layout` 与按结构组织的正文（规则与「待补」／内部条目边界见 [page-writing.md](references/page-writing.md)）。缺项先补写；内容完成不自动生图。
- **设计交接：** 生图前锁定作品 `style`（字体缺项用 `deck doctor --fonts` 核对），按 `run start image` 生成的 `task.md` 原文与 `attachments.json` 提交 ImageGen，不另写短提示词。重建默认走 [native 还原](references/native-reconstruction.md)，每页看并排图并带 `--note` 采用；只要样页就不扩成全稿；正文必须改时退回内容。
- **审查交接：** 默认只读，按 [method-review.md](references/method-review.md#三层-qa) 独立报告问题、影响、建议与未验证维度；作者要求入库时用 `deck review add --method` 如实记录（`self_check` / `other_model` / `human`）。审查不改正文、不生图、不采用候选。

将用户或审查指出的问题落到页及对象／区域、参考依据和动作，按原因分流，修复后只复审受影响范围：

- 内容：正文、`purpose`、`layout` 或 `notes` 要改时交内容，用 `deck put --base` 保存，不自动生图。
- 设计：主视觉决定或视觉计划要改时交设计，必要时再进入调用。
- 调用：需要新蓝图时用 `deck run start image --pages <页ID>`，按 `task.md` 原文与 `attachments.json` 提交。
- 重建：蓝图仍可用时按 [native-reconstruction.md](references/native-reconstruction.md) 直接修该页 `plan` 并重渲染（旧作品修 SVG）；主结构要重排时先更新蓝图再重建。

## 完成

交付前先用 `deck get` 通读最终页并按 [出稿审稿六项](references/method-review.md#出稿审稿六项) 执行 `deck review add --record content_review --base <version>`（含「待补」与内部条目核对，规则见 [page-writing.md](references/page-writing.md#硬性缺口与内部条目)），再将 `export md`、`build` 或 `export pptx` 视作交付。可读稿检查不代替 PPTX 画面还原与视觉人判；没有实际阅图不称视觉通过。

说明完成了哪一范围、做了哪些取舍、还有什么未验证；已授权的整项任务在内容、设计与必要审查之间持续推进。出错时按 CLI 错误信息处理，不用占位产物代替失败。
