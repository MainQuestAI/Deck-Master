# Deck CLI 命令参考

先用 `command -v deck` 核对本次安装的 `<prefix>/bin/deck`（默认 `~/.local/bin/deck`，可用 `--prefix` 更改）。路径不同时，下文均用本次安装的完整路径。源码安装见 `CONTRIBUTING.md`。

`$DECK_PROJECT` 为作者指定的作品目录，`$SOURCE_FILE` 为作者指定的原材料；不扫描 HOME 或相邻目录。全局可用 `--project <目录>` 与 `--error-format json`（需要程序解析错误时使用）。

## 新建与读材料

```bash
deck new "$DECK_PROJECT" --title '方案标题'
deck --project "$DECK_PROJECT" material add "$SOURCE_FILE"
deck --project "$DECK_PROJECT" material text m1
```

`material text` 返回抽取文本 `path` 和项目内原件副本 `original_path`（解析未完成报 `needs_tool`）。须实际读取该文件，含图、扫描 PDF 或演示稿按任务查看原件；编号以命令返回为准。

## 读取与保存（brief / framing / pages / style）

```bash
deck --project "$DECK_PROJECT" show
deck --project "$DECK_PROJECT" get [--pages p1,p2]
deck --project "$DECK_PROJECT" put --base <version> <patch.json>
deck --project "$DECK_PROJECT" restore <version>
```

- 写正文前须先让 `deck show` 或 `deck get` 的原文出现在本次工具结果中，阅读其中的 `writing_brief`（讲述人、语气、待决事项与关注点），再动笔；仅提取版本号不算读过。
- 空稿先看 `deck put --help` 的框架、判断页和表格示例。沿用结构，按材料写内容。用 Python 生成中文补丁时，脚本首行写 `# coding: utf-8`，避免旧版误读长行。把 JSON 以 UTF-8 写入文件，写入成功后再提交。
- `brief`、`framing`、`style`、`pages[].content` 按完整单元覆盖。只改标题也要先读取该页，保留其余正文再提交。不改的单元省略。回传 `get` 输出前先删去只读计算字段 `writing_brief`、`outline`、`gap_list`。
- `put --base` 冲突时退出 5 并列出冲突单元，先重读并合并作者意图再保存。`restore N` 整稿恢复为新版，保留历史。
- 局部改稿：`get --pages p2` 只取目标页；只改讲稿时仅提交 `{id, notes}`；新增或删页须同时提交完整 `order` 和 `pages` 中对应的页；删页在 `pages` 中提交被删页的 `{id}`；重排只交 `order`。
- 页型与论证：承担判断/建议的页写 `kind: "judgment"` 并手写 `argument`，硬性缺口与内部条目规则见 [page-writing.md](page-writing.md#硬性缺口与内部条目)。
- 企业母版主题与字体检查：

```bash
deck --project "$DECK_PROJECT" style theme set <template.pptx>
deck --project "$DECK_PROJECT" style theme clear
deck doctor --fonts "Noto Sans CJK SC"
```

## 原图、native 与构建

内容完成不自动进入本节，由 `deck-design` 在授权范围内执行。

```bash
# 登记外部素材（省略 --page 全稿可用，同 ID 整条替换）。重绘自动附上本页原图，无需另加。
deck --project "$DECK_PROJECT" asset add <素材ID> <文件> --page p1 --source <来源> --license <许可>

# 1. 生图：每次外部调用前先登记 run call，原文提交 task.md 与 attachments.json
deck --project "$DECK_PROJECT" run start image --pages p1,p2 [--max-calls N]
deck --project "$DECK_PROJECT" run call <run> p1 [--retry]
deck --project "$DECK_PROJECT" run result <run> p1 <图片文件>
# 仅在比对后要换用候选时执行
deck --project "$DECK_PROJECT" run adopt <run> p1 --expected-file <已看过的候选文件名>

# 2. native 逐页还原，仅选择已采用原图的页面（plan v1 见 native-plan.md）
deck --project "$DECK_PROJECT" run start native --pages p1,p2
deck icon search <关键词> --limit 12
deck --project "$DECK_PROJECT" run crop <run> p1 --bbox x,y,w,h --name <名称>
deck --project "$DECK_PROJECT" run validate <run> p1 <plan.json>
deck --project "$DECK_PROJECT" run result <run> p1 <plan.json>
deck --project "$DECK_PROJECT" run adopt <run> p1 --expected-file <已看过的候选文件名> --note '<对照原图的一行实际结论>'

# 用预览对应的 run result.file，续接取 run show 的 result_file。候选更新后重新看图。
# 3. 任务查看与取消（旧 SVG 作品用 run start svg）
deck --project "$DECK_PROJECT" run show [<run>]
deck --project "$DECK_PROJECT" run cancel <run>

# 4. 构建、导出与本机查看
deck --project "$DECK_PROJECT" build
deck --project "$DECK_PROJECT" export pptx
deck --project "$DECK_PROJECT" export md > "$DECK_PROJECT/manuscript.md"
deck serve "$DECK_PROJECT" [--port 0] [--open]
```

- `run start` 生成工作目录，含 `task.md`、`content.json`、`style.json`、`attachments.json`（native/svg 另含 `atoms.json` 与方法文档）。
- image 任务仍 `open`、依据和原图未变时，每页首次交回自动写入。以 `get` 的 `image.file` 为准。写入不代表作者认可，等反馈时保留现稿。
- 取消后、依据已变或重交不同图片只存候选。native 须看并排图并用非空 `--note` 采用（纯确认语提示 `note_unspecific`）。
- `build` 只收已采用页面；`missing_pages` 为未完成页，`stale_pages` 为页面依据已变，`stale_images`（及 `warnings` 中的 `stale_image`、`shared_layout`）不阻断构建。`export pptx` 优先取当前输入匹配成品，否则返回最近历史成品并标 `input_changed`。
- `soffice` 不可用时停止并报告 `deck doctor`，不手写 PPTX。

## 意见与出稿审稿

```bash
deck --project "$DECK_PROJECT" review list [--status open|resolved] [--page p3] [--record comment|content_review|all]
deck --project "$DECK_PROJECT" review get <记录ID>
deck --project "$DECK_PROJECT" review add --method self_check|other_model|human [--page p3] '意见内容'
deck --project "$DECK_PROJECT" review resolve <记录ID>
deck --project "$DECK_PROJECT" review add --record content_review --base <version> --method self_check --checks <checks.json> '简短说明'
```

- `--method` 必填且如实填写（当前 Host 始终为 `self_check`，另一模型为 `other_model`，真人为 `human`）。
- 交付或导出前须用 `deck get` 通读最终页，以这次读取的 `version` 作为 `--base` 记录整稿 `content_review`（六项口径见 [method-review.md](method-review.md#出稿审稿六项)），改稿后重记；无记录导出不阻断，但状态标 `unreviewed`。导出后须打开检查实际成品，不用当前稿或缩略图替代。

## 辅助工具

- 复算案例或作者显式算式文件（只读，不作为通过门槛）：`python -m deck_tools.case_numbers <numbers.json>`
- 导入旧版导出档案：`deck import <旧导出目录> <新作品目录>`
