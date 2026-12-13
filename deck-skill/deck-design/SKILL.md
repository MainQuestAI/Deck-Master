---
name: deck-design
description: 用 Rust deck 做已有正文的页面设计、样页和指定页视觉返修。先决定主视觉，再按正式 task.md 生图、逐页还原并构建可编辑 PPT。
---

# Deck Design

在已有正文上决定这一页怎样被看懂，并在授权范围内做出蓝图、native 还原与可编辑 PPT。不重写内容方法，也不把样页扩成全稿。

命令是 Rust CLI `deck`，用法见 [commands.md](references/commands.md)。

## 接受什么

已有正文的页面设计、样页、指定页视觉返修，或 Master 交来的制作范围。只要样页时做到约定页即停；指定页返修不改未点名页面的语义、素材和主视觉。

## 不做什么

正文块类型不决定画面；不按「封面」「流程」「阶段」「计划」「分工」这类标题自动禁表或换版式。不在调用 ImageGen 时另写更短提示词，不追加任务里没有的风格前缀。必须改正文、删必要条件或改判断时退回内容，不在设计步骤静默改掉。没有实际阅图，不称视觉通过。

## 默认阅读

先读：

- [commands.md](references/commands.md)
- [content-to-visual.md](references/content-to-visual.md)
- [design-system.md](references/design-system.md)
- [native-reconstruction.md](references/native-reconstruction.md)

按需查阅：编写 `plan.json` 读 [native-plan.md](references/native-plan.md)；选用外部视觉素材读 [visual-assets.md](references/visual-assets.md)；语义布局示例见 [semantic-layout-examples.md](assets/design/semantic-layout-examples.md)；仅旧 SVG 作品读 [reconstruction.md](references/reconstruction.md) 和 [svg-subset.md](references/svg-subset.md)。

生图前先用 `deck get` 读取并锁定作品 `style`（至少确定 `palette` 和 `fonts`，画布沿用默认；品牌规范写入同一字段，企业母版用 `deck style theme set`）。构建前用 `deck doctor --fonts` 检查字体，缺字体时换成已安装字体。风格口号不进 `purpose` / `layout`。

## 主视觉与制作

先用一句写明本页画面必须让读者看出的对象、方向和分支。比较和查阅可继续以表为主视觉；已写明的阅读任务或构图句要求状态、路径、闭环或旅程时，让关系成为主视觉，生图前修订顺序见 [page-writing.md](references/page-writing.md)。

蓝图仍可用的局部返修直接修该页 `plan`；需要新蓝图时才从生图开始（完整命令见 [commands.md](references/commands.md#原图native-与构建)）：

1. **需要新蓝图时：** `deck run start image`，每次调用前 `deck run call`，将 `task.md` 原文作为 ImageGen prompt、仅附 `attachments.json` 中文件。
2. **需要新蓝图时：** `deck run result` 交回并比对，按需 `deck run adopt --expected-file <已看过的候选文件名>`；取消后或依据已变的结果只保存。
3. **逐页还原：** 按 [native-reconstruction.md](references/native-reconstruction.md) 与 [native-plan.md](references/native-plan.md) 准备 `deck run start native`，按需 `deck icon search` / `deck run crop` / `deck run validate`，用 `deck run result` 渲染并打开并排图，再用 `deck run adopt --expected-file <已看过的候选文件名> --note` 写一行实际对照结论并采用。业务关系有歧义先问内容，主结构重排先改蓝图再重建。
4. **构建交付：** 交付前先按 [出稿审稿六项](references/method-review.md#出稿审稿六项) 通读最终页并记下 `content_review`，再 `deck build` 与 `deck export pptx` 并检查实际成品。

`soffice` 不可用时停下并报告 `deck doctor` 结果，不手写 PPTX。

## 交接

交回主视觉一句、本次范围内的蓝图或 PPTX，以及与正文的比对。内容关系错了退回内容；审查指出的视觉问题只改受影响的页。
