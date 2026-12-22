# Deck Master v2 架构与实现合同

本文是 Deck Master 2.0 线的现行设计与接口合同；开发规范以 [AGENTS.md](../../../AGENTS.md) 为准（冲突时以 `AGENTS.md` 优先）。历史 1.1.3 周期的 Q10 性能诊断与 Q11/Q12 实测记录已迁至 [1.1.3 版本说明](../../releases/1.1.3.md#8-历史附注113-周期的-q10-性能诊断与-q11q12-实测记录2026-11-09)。

## 1. 目标与目录边界

作者围绕一次商业任务，从本地材料得到可读稿、样页和可编辑 PPTX，并支持多轮改稿与复核。核心零内置 LLM Provider，推理与生图由外部 Host（首个 Host 为 Codex）经 Skill 调用 `deck` 完成；浏览器工作台用于看稿、改字、审阅、比对、交接与交付。

| 目录 | 职责 | 入口 |
| --- | --- | --- |
| `rust/` | 作品模型、SQLite 存储、用例（`ops/`）、CLI、本机 HTTP 服务 | `deck`、`deck serve <project>` |
| `deck-tools/` | 独立 Python 文件工具包（纯 Python `python-pptx` native 生成、SVG 编译、渲染、回读、字体、材料解析、图像归一、导出清洗） | 由 Rust 子进程按 `-P` / `PYTHONSAFEPATH=1` 调用 |
| `frontend/` | 本机 WebUI（React 18 + Vite），经 `rust/web-dist/` 嵌入二进制 | `deck serve` 提供静态文件 |
| `deck-skill/` | 四个职责 Skill（`deck-master/content/design/review`），共享 `references/` 与 `assets/` | `scripts/install.sh` 软链至 `~/.codex/skills` |

Rust 仅通过子进程数组参数调用 `deck_tools`，不嵌入 Python。方法卡 M01–M10 与案例 E01–E06 按需读取。

## 2. 边界与保护

### 2.1 禁区（已退役，不得加回）

- 资格链、方向批准、代理授权、writer 等级、冻结方法清单与 SHA 核对、方法应用证明
- 通用读集、操作信封、请求编号、通用恢复引擎、业务租约与代次、审阅 pass 汇总、审阅者独立性自动判定
- 内容寻址版本、对象仓库、跨存储事务、单写入服务、实例锁、服务发现、跨进程业务锁（SQLite 自身写锁照常使用）
- 讲稿码点分段、强制估时、`table_roles`、`design_policy`、Narrative 节点映射、材料证据等级
- 工具协议协商、插件平台、沙箱、激活状态机与自动回滚事务（仅允许本地完整安装目录与 `current` 单指针切换）
- 数字配额（模块数/行数/表格比例配额）、复杂度棘轮测试、固定中文措辞断言、整组验收硬门、build 缺页/过期硬拒

### 2.2 保护清单（每条对应一种真实故障）

| 保护 | 防止的故障 |
| --- | --- |
| 版本只追加，可 `restore` 到任一历史版本 | 丢稿 |
| 保存按单元比较基线（§4.1） | 并发覆盖他人改动 |
| run 取消后迟到结果仅保存不自动采用（§4.2） | 取消后仍生效 |
| 生图调用前登记 `run call`，设上限，记录结果未知（§4.2） | 重复外部计费消耗 |
| `run call` 登记前核对页面当前依据未漂移（§4.2） | 对已改废旧稿继续消耗外部生图 |
| 依据已变的生成结果不自动采用（§4.2） | 把旧图当成新稿 |
| 附件先完整落盘（并按 EXIF 归一），再写库引用 | 中断悬空引用或旋转错位 |
| 本机服务仅绑 `127.0.0.1` 并严校 Host / Origin（§5.2） | 跨站请求篡改本地作品 |
| 导出清洗（本机路径、内部 ID、图片元数据、Zip 上限） | 交付文件泄露本机信息或损坏 |

## 3. 存储与数据模型（格式版本 9）

项目目录固定布局：`<project>/.deck/deck.db`（SQLite WAL + `BEGIN IMMEDIATE` 短事务 + `busy_timeout`）、`.deck/files/<sha256>.<ext>`（不可变内容寻址附件）、`.deck/work/<run_id>/`（可删除 Host 工作目录）。

| 表 | 关键列 |
| --- | --- |
| `versions` | `id`（自增，最大即当前版本）、`created_at`、`summary`、`deck_json` |
| `runs` | `id`、`kind`（`image/svg/native`）、`status`（`open/done/cancelled`）、`max_calls`、`calls_used`、`start_version_id`（可空）、`created_at` |
| `run_pages` | `(run_id, page_id)`、`basis`、`status`（`pending/started/done/unadopted`）、`result_file`、`preview_file` |
| `builds` | `id`、`version_id`、`input_digest`、`pptx_file`、`findings_json`、`missing_pages`、`created_at` |
| `reviews` | `id`、`version_id`、`page_id`、`reviewer`、`method`（`self_check/other_model/human`）、`text`、`status`（`open/resolved`）、`created_at`、`resolved_at`、`record_kind`（`comment/content_review`）、`snapshot_json`、`checks_json` |

- **格式版本（`PRAGMA user_version = 9`）**：高版本拒绝并提示升级 `deck`。`<6` 打开时迁至 `6`；`6`/`7`/`8` 的读取不升级。v8 首次写事务升级到 v9，仅新增可空 `runs.start_version_id INTEGER`；v6/v7 在追加版本或启动新 run 时一并补齐既有迁移。新建与导入直接建为格式 9。迁移和业务写入同事务，失败回滚；旧 run 的起始版本为 `NULL`，不推测或回填。
- **`deck_json` 核心结构**：
  - `brief`：`title, audience, task_type, goal, constraints, page_limit, decision, concerns, narrator:{role,tone}`
  - `materials[]`：`{id, name, file, text_file, status:"read|needs_tool"}`
  - `framing`：`thesis, pillars:[{title,points}], facts, assumptions, questions, storyline`
  - `style`：`canvas`（默认 `1280×720 px` / `13.333×7.5 in`）、`palette`、`fonts`、`assets:[{id,file,pages?,source?,license?}]`、`theme?: string`（已清洗 PPTX 附件引用）
  - `pages[]`：`id, purpose, layout, content, notes, todo, refs, kind`（`judgment|explanation|reference|teaching|""`）、`argument`（`{reasons,evidence:[{text,ref?,gap?}],reasoning,rebuttal}`）、`image, svg, native, preview`
- **只读派生字段**：`get` / `show` / `GET /api/deck` 附加计算字段 `writing_brief`、`outline`、`gap_list`（证据 `gap` 在前、`todo` 在后，原文不去重），`put` 拒绝回传这三项。
- **制作依据（`BasisInput`）**：与全模型解耦的显式投影结构，素材仅按 `(id, file)` 排序投影。新 image 存 `img-v2:<sha256>`（content + layout + purpose + 投影 style）；新 svg/native 存 `svg-v3:<sha256>`（加 image 文件）。兼容旧裸 hash、`svg-v2` 与 `imported`；无法识别的前缀不崩溃，标记 `basis_unreadable: true`。

## 4. 核心用例合同

### 4.1 保存、恢复与材料

- `put --base N` 按单元三方合并：`brief`、`framing`、`style`、`order`、每页作者字段；材料与产物字段不参与覆盖。`content` 保留原文不剥空格，自动补齐/去重块与表格 ID；`evidence` 同条不得同时含非空白 `ref` 和 `gap`。无实质变化返回原版本号。CLI 冲突退出 `5`，`--error-format json` 在 `details.conflicts` 返回 `[{unit, current}]`；HTTP `PUT /api/deck?base=N` 保存冲突返回 `409`，在顶层返回 `{base, submitted, conflicts:[{unit, current}]}` 及统一错误字段（§5.1）。
- `pages[].content` 整体替换。新建或修改表格时，单元格按 `column_id` 对应列，省略时按位置补齐。列 ID 重复时可按相同位置消歧。无法对应唯一列或同一行重复指向同一列时拒绝保存，允许稀疏行和乱序引用。未改动的历史表格不触发此检查。
- `restore N` 将历史版本复制为新版本，不删文件也不回滚 run/build。
- `material add` 保存不可变原件副本后解析，缺工具记 `needs_tool`（退出 3）；`material text` 返回抽取文本 `path`、原件 `original_path` 及按需从原件恢复的看图定位（`visual_status`、`image_pages` 与可选 `visual_detail`），不新增持久字段也不写新版本；纯文本（`txt/md/json`）直接标 `plain_text`，缺解析工具或原件不可读时保留已有正文并将 `image_pages` 置 `null` 以区分未核实与已核实。`deck import <out> <new>` 只读导入已有 `legacy-export.v1` 档案。
- 普通 SVG 素材导入归一化（`deck asset add` -> `normalize-image`）允许单文件 SVG、内嵌 `data:` URI 及解析后仍位于该 SVG 所在目录内的相对路径配图；缺失配图、不可读配图、越目录（`../`、绝对路径、目录外软链接、`xml:base`）或远程/协议链接（`http(s)://`、`file://` 等）在光栅化前退出 `2` 报错，不用空白占位替代；导出清洗与企业母版清洗（`sanitize` / `sanitize-template`）保持严格自包含，不放松外部链接限制。

### 4.2 Run、Native 还原与图标/裁图

- 每类 `kind` 同时最多一个 `open` run。`run start` 仅强校验本次目标页字段（页面存在、`content.title`/`purpose`/`layout` 非空、`kind` 合法，判断页至少一条带非空白 `ref` 或 `gap` 且互斥的证据），报错返回空字段骨架不填假值；缺失 `brief`/`framing` 决策框架项不阻断，转为顶层 `warnings`。
- `run start native` 只要求目标页已有采用的原图。缺图时列出这些页，不创建任务。旧任务的启动快照缺原图时，补图后须重新启动还原。
- `run call` 仅用于 `image`：写事务内核对 run 为 `open`、未超 `max_calls`（默认页数×2）、目标页当前 `basis` 未变，已处于 `started`（结果未知）需 `--retry`。
- `run start` 在同一事务保存启动版本 `start_version_id`，原图起点和 native 正文/裁图/校验依据从该历史版本读取，不依赖可删除的 `work/` 文件。旧 run 起始版本为 `NULL` 时，生图保留候选、native 回退当前页校验。
- `run result` 交回结果：首次 `image` 在 `open`、依据未变且原图仍与启动版本一致时自动采用；重交、取消后或依据已变均保存为 `unadopted` 候选。`native` 始终保存为 `unadopted` 候选并返回 `render_png` 与并排图；`run adopt` 对 `native` 要求非空白 `--note`（纯确认语返回 `note_unspecific` 提示）。CLI 可用 `--expected-file` 指定已对照的候选，与 WebUI 共用同一检查。候选已更新时返回冲突，原有调用可省略该参数。
- `deck icon search <query>`、`deck run crop`、`deck run validate` 为一等 CLI 命令，分别封装 Tabler 图标检索、原图局部裁片与 `plan v1` 预检。`native_plan.v1` 向后兼容支持可选 `shape.id` 与直线箭头可选端点 `arrow.from`/`to`（`{ref, site?}`，`site` 取 `top/left/bottom/right/auto`，仅绑定同页 `rect`/`roundRect` 且禁止自连），生成阶段待同页形状齐备后按真实 `cNvPr/@id` 写入 OOXML `a:stCxn`/`a:endCxn`（保留层序、方向与线型，省略时自由线与旧坐标行为不变，导出清洗维持引用同步）。native 警告（`repeated_atom`/`orphan_column_label`/`canvas_not_original`/`shared_layout`/`note_unspecific`）均不阻断且不改回读 `status`。

### 4.3 构建、母版主题与审阅

- **原生与混合构建**：`deck build` 使用纯 Python `python-pptx` 原生生成（无 Node.js 依赖），按每页优先已采用 `native`、否则已采用 `svg`，只有 SVG 依据仍匹配且 native 已过期时选择 SVG 的规则支持纯 native、纯 SVG 及混合模式（`build_mode: native|svg|mixed|empty` 与 `page_modes`）；SVG 图标经 `rsvg-convert` 渲染 PNG 备用图；缺少工具或备用图渲染失败时保留 SVG 并返回 `svg_png_fallback` 警告（附来源 `page_id`、`part`、`detail`，兼容缺失 `page_id` 的历史记录）。单页预览与整套输出使用同一目标物理画布；有母版按其真实宽高，无母版按 `style.canvas`，独立工具未传目标时才沿用首页比例。每页取 `min(slide_w/canvas_w, slide_h/canvas_h)` 等比居中。各页像素尺寸无需相同。无参建页时报错不写 `builds`；`missing_pages`、`stale_pages`、`stale_images` 及 `warnings`（`stale_image`、`shared_layout`）只提示不阻断。
- **企业母版主题**：`deck style theme set <template.pptx>` 清洗模板（仅保留母版、版式、主题，剥离模板示例页与元数据）并存入项目，`build` 时优先应用；`put` 写入新主题引用也执行同一清洗；构建和预览在临时副本清洗历史主题，不原地修改旧附件。`style theme clear` 使用作品 `style.canvas` 的空白母版。native 的 `background: "none"` 不写页面底色，透出母版；RGB 值显式铺底。模板已有媒体名保留，新图标使用未占用部件名。
- **回读与预览**：混合构建在导出清洗前，对 SVG 页复用纯 SVG 的文字可见性、atom、表格归属、节点关系和越界检查；native 页沿用 native 回读，并按实际绘制顺序检查标题文本框是否被后绘制、无旋转且可确定为不透明实心填充的矩形完整遮挡（命中记 `title_occluded`，保留页、成品幻灯片序号与遮挡对象关联，不阻断编辑与导出；透明填充、底层背景、局部相交、旋转、组合与复杂透明不报警），并按最终 PPTX 物理页尺寸对直接子级的未旋转形状与表格复用 `shape_outside_slide` 越界检查（不扩大到图片、旋转或组内局部坐标，混排时相邻 SVG 页不重复报告）。WebUI 与 `get` 的预览随实际选用的产物解析，native 取包内 `render_png`，SVG 优先取所在版本保存的 SVG 预览，缺失时按文件与依据查找候选或历史预览；采用时因画布或主题变化重新生成的预览不被旧候选覆盖。缺少对应预览时不借用另一种产物的图片，也不在读取时渲染。`shared_layout` 只计算构建来源版本中实际参建的 native 页。
- **导出与出稿审稿**：`export pptx` 优先匹配当前 `build_digest` 的最新构建，否则回退最近历史成品并标 `input_changed`。`export md` 输出完整格式 7 商业字段（待决事项、讲述人、读者关注点、整稿主线、页面类型与论证结构），按对外交付执行本机路径（含 UNC `\\server\share`）、凭据样式（`Bearer` / `sk-`）与链接协议/认证信息检查，命中时拒绝导出（CLI 退出 `2`、HTTP `400`）且不回显敏感内容。`review add --method` 必填（`self_check/other_model/human`）；`--record content_review --base N` 必须传入通读稿件时返回的版本，六项结论与框架快照绑定到该版本。目标版本及以前的审稿先按稿件版本、再按记录顺序取最新一条。主张、`framing.facts`、`framing.assumptions`、`brief.constraints`、`brief.task_type`、`brief.goal` 任一项变更均需复审，沿用历史版本快照直接比对（不改 `snapshot_json` 持久结构；单改 `framing.pillars` 或预览维持已审）。PPTX 的 `content_review` 对应构建来源版本，`current_content_review` 单独描述当前稿。

### 4.4 `deck-tools` 与本地自包含安装

- `deck-tools` 入口 `python -m deck_tools <cmd> <job.json>`：支持 `read-source`、`atoms`、`normalize-image`、`check-page`、`build`、`validate-plan`、`render`、`assemble`、`crop`、`icon-search`、`sanitize-template`、`sanitize`、`doctor`。Rust 调用时隔离环境（`-P`、`PYTHONSAFEPATH=1`、临时 `cwd`、可配超时），含路径的相对 `DECK_TOOLS_PYTHON` 在切换临时工作目录前转为绝对路径，裸命令沿用 PATH；未设变量时仅定位当前真实二进制所属安装目录 venv。Zip 成员读取沿用 50 MiB 单成员、200 MiB 累计和压缩比 100 的上限，累计覆盖同一读者实际消费的部件；不读取的材料媒体不计入。
- `scripts/install.sh` 支持源码安装（默认 `--from-source`）与预编译包（`--archive` / `--version`，远程 `--archive` 与 `--sha256` 仅接受 `https://` 且禁重定向降级，明文 `http://` 在下载与写入前退出 `2` 并给出迁移提示、不自动改写地址；远程包强制 `--sha256`，本地路径保持离线安装能力；包内必含 `bin/deck`、`wheels/deck_tools-*.whl`、`requirements.lock`、`deck-skill/`）。安装到 `<prefix>/share/deck/installations/<id>` 并原子切换 `current`，将四角色目录软链到 `~/.codex/skills`（或 `--skills-root`）；非托管路径占用时写前退出 2；末尾自动跑 `deck doctor`（缺工具仅警告）。`--sha256` 接受裸摘要和单包/多包清单，按压缩包原文件名唯一匹配；缺失或重名拒绝安装。CI 覆盖 Ubuntu `core` + `render` 与 `macos-15`；`release.yml` 按 tag 构建并校验预编译包，顶层与打包 job 仅持 `contents: read`，手动 `workflow_dispatch`（含选中版本标签演练）只产出测试附件而不触发发布；发布 job 仅在 `push` 到 `refs/tags/v*` 且双平台打包成功后持 `contents: write` 运行，先校验三包版本号与 tag 主版本一致及双平台 `SHA256SUMS` 唯一覆盖，显式绑定仓库，仅在查询 Release 返回 HTTP 404 时创建，鉴权和网络错误直接失败；含预发布后缀（如 `v2.0.0-rc1`）的标签在创建与更新时显式附带 `--prerelease --latest=false` 以保留原稳定版入口，正式标签沿用稳定路径；仅当同名 `docs/releases/<tag去掉v>.md` 存在时以 `--notes-file` 写入正文（候选标签不借用正式版说明），缺失同名说明时新建回退 `--generate-notes`、更新已有发行则保留原正文。

## 5. CLI / HTTP 接口、WebUI 与错误码

### 5.1 错误与退出码

CLI 支持全局 `--error-format text|json`（默认 `text`）；`json` 与一般 HTTP 错误共用统一结构 `{code, exit_code, step, message, next, error, details?}`，HTTP 文案不夹带 CLI 参数。CLI 保存冲突在 `details.conflicts` 返回 `[{unit, current}]`，无顶层 `base` / `submitted`；无冲突条目时省略 `details`。HTTP `PUT /api/deck?base=N` 保存冲突则返回 `{code, exit_code, step, message, next, error, base, submitted, conflicts:[{unit, current}]}`，冲突字段位于顶层，不在 `details` 下。其他 HTTP `409` 中，`POST /api/runs/{id}/adopt/{page}` 候选冲突使用一般错误结构；`X-Deck-Workspace` 不匹配返回 `{code: "workspace_mismatch", error}`。

| 退出码 | HTTP | 语义 |
| --- | --- | --- |
| `0` | `200` | 成功 |
| `2` | `400` | 输入与 JSON 错误（`input`）、SVG 子集错误（`svg_subset`） |
| `2` | `404` | 目标缺失（`missing`） |
| `2` | `500` | 文件 IO 错误（`io`）、SQLite 错误（`sql`） |
| `3` | `503` | 缺工具或依赖（`soffice`、`pdftoppm`、`pdftotext`、`rsvg-convert`、字体、解释器等） |
| `4` | `500` | 外部工具执行失败 |
| `5` | `409` | 基线或候选冲突（附当前值） |
| `6` | `503` | SQLite 并发锁忙（`SQLITE_BUSY`） |
| `7` | `500` | 项目持久化数据损坏 |

非本机 Host/Origin 返回 `403`；单页原图上传超过 8 MiB 返回 `413`。

### 5.2 本机 HTTP 与 WebUI（`deck serve`）

服务仅绑 `127.0.0.1`、16 线程池、防点击劫持响应头，严校 Host / Origin（无登录与 CORS 放行）。前端由 Vite 构建到 `rust/web-dist/` 经 `build.rs` 嵌入二进制；交互与视觉基线见 [DESIGN.md](../../../DESIGN.md)。

| 端点 | 职责 |
| --- | --- |
| `GET /api/deck` | 同事务返回 `{workspace_id, version, deck, artifact_status, runs, history, reviews, open_reviews_total, content_review}` |
| `PUT /api/deck?base=N` | 裸 patch 保存；保存冲突返回 `409`，含统一错误字段及顶层 `{base, submitted, conflicts:[{unit, current}]}` |
| `GET /api/versions?before=N&limit=50`、`GET /api/runs?before=N&limit=20` | 继续读取更早版本/已结束任务，返回 `{items,next_before,workspace_id}`，单页最多 500 条，无历史总量截断 |
| `GET /api/runs/{id}` | 读取选中任务的最新候选状态 |
| `GET /api/versions/{v}` / `POST /api/restore/{v}` | 只读历史版本快照 / 恢复历史版本为新版本 |
| `GET\|POST /api/reviews`、`GET /api/reviews/{id}`、`POST /api/reviews/{id}/resolve` | 读取或添加人工意见（服务端强制 `method=human`）及标记已处理 |
| `POST /api/pages/{page}/image` | 上传单页原图（PNG/JPEG ≤ 8 MiB，EXIF 归一，不覆盖并发文本修改） |
| `POST /api/runs/{id}/cancel`、`POST /api/runs/{id}/adopt/{page}` | 取消 run / 手动采用候选（`{expected_file?, note?}`） |
| `POST /api/build`、`GET /api/builds/{id}` | 执行构建 / 读取持久化构建回读详情 |
| `GET /api/export/{md\|pptx}`、`GET /api/files/{sha}` | 默认直接下载；`Accept: application/json` 返回 `{text,status}`（MD）或 `{url,status}`（PPTX，不可变附件 URL）。`X-Deck-Status` 仅放编号、版本、模式和输入变化等短标量 |

所有 WebUI `PUT`/`POST` 请求携带读取时的 `X-Deck-Workspace`；缺失为 400，作品不匹配为 409 `workspace_mismatch`，进入用例前拒绝。可带此头约束历史读取和下载。ETag 纳入作品身份、全部 open run 与所请求的近期已结束 run 的所有页面，不以固定 100/200 条截断。工作区切换时重建界面状态、终止旧请求，旧草稿只留在旧作品存储键；旧响应不触发新作品下载或提示。干净草稿重开时读取最新正文，有改动的草稿保留；源页面已删除时保留已有草稿，供只读查看。

WebUI 覆盖意图与论证编辑、字段级冲突对照、面向 Host 的单页/整稿交接（展开时只读呈现画布、色板、字体、母版状态、生效素材及依据变更状态）、native/SVG/image 同页固定比对与带结论采用、交付连续性（历史构建审阅与当前审阅分列，默认构建与最近构建/下载快照分别收集顶层 `warnings` 与 `findings.warnings`，按构建、来源页、对象与错误类型定位并折叠同源重复项，历史缺 `page_id` 警告保留对象与次数且不猜页码，多页重复 `shared_layout` 警告聚合展示）及按 `workspace_id` 隔离的 `sessionStorage` 草稿恢复。版本和任务列表可继续加载，轮询保留已加载的旧记录；比对旧任务前刷新候选。交付页随 ETag 刷新默认构建详情，已下载快照保持原样。浏览器不直接启动生图或重建任务，外部 Host 协议见 [host-contract.md](../../host-contract.md)。

## 6. 当前未验证边界

- **桌面编辑往返**：本轮以本机 LibreOffice 实际打开、改字/移动对象/改表、保存、重开及渲染验证为准；验证版本与结果按实际执行记录。
- **真实 Host 视觉人判与跨模型盲评**：机制与渲染测试只证明程序行为，不证明商业作品质量或视觉通过。
- **边界项**：iCloud 等同步目录存放 SQLite 未做专项验证；`codex app-server` 从 WebUI 直接触发 ImageGen 未实现。
