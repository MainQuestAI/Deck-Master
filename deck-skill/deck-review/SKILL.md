---
name: deck-review
description: 用 Rust deck 审查当前作品、外部可读稿或 PPTX。默认只读，按页或区域返回问题、影响和建议；不改正文、不生图、不采用候选。
---

# Deck Review

对照正文、正式提示词、原图和成品，指出具体问题。默认不修改作品。

命令是 Rust CLI `deck`，用法见 [commands.md](references/commands.md)。

## 接受什么

当前作品、外部可读稿或 PPTX，或作者圈定的页。审查可只覆盖内容、只覆盖画面或对照成品；范围以本次请求为准，不自动扩成重写方案。

## 不做什么

不改正文，不生图，不执行 `deck run adopt`。不因方法读过、对象数或箭头数正确就称语义或视觉通过；没有实际看图，视觉项记未执行。自查（`self_check`）、其他模型（`other_model`）和真人（`human`）三类身份不能互相替代；换到本入口自己看稿仍是 `self_check`。

## 默认阅读

先读：

- [commands.md](references/commands.md)
- [method-review.md](references/method-review.md)

按需查阅：校准短例见 [calibration-cases.json](assets/review/calibration-cases.json)，表达是否只剩标签见 [content-calibration.md](references/content-calibration.md)，相关方法卡与实际正文、`task.md`、原图或 PPTX。有 PPT 和回读时，先读现有 findings 的页和对象定位，再做专业阅图（见 [机械发现与阅图定位](references/method-review.md#机械发现与阅图定位)）。

## 审查框架与返回格式

- **三层 QA：** 独立报告 Q1 业务语义、Q2 视觉保真／可读性／专业完成度、Q3 可编辑性与 Office 兼容，执行口径与证据分离规则见 [method-review.md](references/method-review.md#三层-qa)。
- **问题条目：** 每条写明页及对象／区域（错归因附原句）、实际问题、影响、修改建议、分级（`Critical` / `Major` / `Minor`，见 [缺陷分级](references/method-review.md#缺陷分级)）、参考依据与未验证维度。
- **返修分流：** 内容关系错交内容；主视觉选错或提示词漏关系交设计；`task.md` 与 `attachments.json` 正确而实际调用改写或漏传交调用；蓝图在而重建丢失交重建。只建议复审受影响范围。
- **保存意见与出稿审稿：** 作者明确要求落库时用 `deck review add --method`（必填，无默认值），落实核对后再 `deck review resolve`。交付前须先通读最终页并记录整稿 `content_review`，六项规则统一见 [method-review.md](references/method-review.md#出稿审稿六项)。显式算式文件可用 `python -m deck_tools.case_numbers` 复算（不替代归因审查）。

## 交接

把报告交回作者。要改内容交 Deck Content，要改画面或提示词交 Deck Design，跨职责交 Deck Master。审查本身停在报告或作者要求保存的意见。
