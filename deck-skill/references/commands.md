# Deck CLI 命令参考

先用 `command -v deck` 核对本次安装的 `<prefix>/bin/deck`（默认 `~/.local/bin/deck`，可用 `--prefix` 更改）。路径不同时，下文均用本次安装的完整路径。源码安装见 `CONTRIBUTING.md`。

`$DECK_PROJECT` 为作者指定的作品目录，`$SOURCE_FILE` 为作者指定的原材料；不扫描 HOME 或相邻目录。全局可用 `--project <目录>` 与 `--error-format json`（需要程序解析错误时使用）。

## 新建与读材料

```bash
deck new "$DECK_PROJECT" --title '方案标题'
deck --project "$DECK_PROJECT" material add "$SOURCE_FILE"
deck --project "$DECK_PROJECT" material text m1
```

`material text` 返回正文 `path` 和原件 `original_path`（未解析报 `needs_tool`）；须实际读取，含图、扫描 PDF 或演示稿按任务看原件。

## 读取与保存（brief / framing / pages / style）

```bash
deck --project "$DECK_PROJECT" show
deck --project "$DECK_PROJECT" get [--pages p1,p2]
deck --project "$DECK_PROJECT" put --base <version> <patch.json>
deck --project "$DECK_PROJECT" restore <version>
```

- 动笔前须让 `deck show` 或 `deck get` 原文出现在本次工具结果中并阅读 `writing_brief`（仅取版本号不算读过）。
- 空稿先看 `deck put --help` 的框架、判断页与表格示例。Python 写中文补丁时首行加 `# coding: utf-8`，UTF-8 落盘后再提交。
- `brief`、`framing`、`style`、`pages[].content` 按整单元覆盖，不改则省略；只改标题也要先读该页保留其余正文。回传 `get` 前删去只读字段 `writing_brief`、`outline`、`gap_list`。
- `put --base` 冲突退出 5 时先重读合并作者意图，不盲目覆盖。`restore N` 恢复整稿为新版并保留历史。
- 局部改稿：`get --pages p2` 仅取目标页；只改讲稿仅交 `{id, notes}`；新增或删页须同时交完整 `order` 与对应 `pages`（删页交 `{id}`）；重排只交 `order`。
- 判断页写 `kind: "judgment"` 并手写 `argument`，缺口与内部条目见 [page-writing.md](page-writing.md#硬性缺口与内部条目)。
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

- `run start` 生成 `task.md`、`content.json`、`style.json`、`attachments.json`（native/svg 另含 `atoms.json` 与指导文档）。image 任务 `open` 且依据/原图未变时首交自动写入，其余情况只存候选；以 `get` 的 `image.file` 为准。
- native 须看并排图并带非空 `--note` 采用（纯确认语提示 `note_unspecific`）。`build` 仅收已采用页，`missing_pages`/`stale_pages`/`stale_images` 及警告不阻断；`export pptx` 优先返回当前输入匹配成品，否则回退历史并标 `input_changed`。
- `soffice` 不可用时立即停止并报告 `deck doctor`，不手写 PPTX。

## 意见与出稿审稿

```bash
deck --project "$DECK_PROJECT" review list [--status open|resolved] [--page p3] [--record comment|content_review|all]
deck --project "$DECK_PROJECT" review get <记录ID>
deck --project "$DECK_PROJECT" review add --method self_check|other_model|human [--page p3] '意见内容'
deck --project "$DECK_PROJECT" review resolve <记录ID>
deck --project "$DECK_PROJECT" review add --record content_review --base <version> --method self_check --checks <checks.json> '简短说明'
```

- `--method` 必填且如实填写（当前 Host 始终为 `self_check`，另一模型为 `other_model`，真人为 `human`）。
- 交付前先 `deck get` 通读最终页，按 [method-review.md](method-review.md#出稿审稿六项) 以该版本 `--base` 记录 `content_review`（改稿后重记；未记不阻断但标 `unreviewed`），导出后实际打开检查成品。

## 辅助工具

- 复算案例或作者显式算式文件（只读，不作为通过门槛）：`python -m deck_tools.case_numbers <numbers.json>`
- 导入旧版导出档案：`deck import <旧导出目录> <新作品目录>`
