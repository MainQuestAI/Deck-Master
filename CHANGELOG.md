# Changelog

## 2.0.0-rc1 — 2026-12-24

See [2.0.0-rc1 release notes](docs/releases/2.0.0-rc1.md) for trial scope,
layered verification records, and known limitations. Source versions remain
`2.0.0` across Rust `deck`, `deck-tools`, and WebUI; published as a GitHub
prerelease (`v2.0.0-rc1`, `--prerelease --latest=false`) without changing the
stable `v1.1.4` entry.

- **Native 生成、连接线与回读**：`native_plan.v1` 向后兼容支持可选 `shape.id` 与直线箭头 `from`/`to` 矩形端点绑定（输出 `a:stCxn`/`a:endCxn`，保留纯坐标自由线与旧计划，#491）；回读新增标题完全遮挡检查（含 2-EMU 容差，#474、#483）与直接子级形状/表格越界检查（#475）；native 与混合构建的 `svg_png_fallback` 警告定位至具体页面并在 WebUI 分列默认构建与下载快照告警（#460）；补齐 native 计划可选字段校验、报错定位与不完整渲染清理（#430、#435、#440、#445、#476、#487）。
- **素材、存储与审稿一致性**：普通 SVG 素材归一化入库前校验相对本地配图（允许同目录有效配图，拦截缺图、越界、`xml:base` 与远程链接，#490）；出稿审阅失效检测纳入 `framing.facts`、`framing.assumptions`、`brief.constraints`、`brief.task_type`、`brief.goal` 与 `thesis` 变化并绑定审阅版本（#420、#473）；`material text` 按需恢复图文页定位（#462）；加固 `style.canvas`、新增/变更 `style.assets` 唯一性与页绑定校验、入库扩展名小写归一与 HTTP 媒体类型大小写无关匹配（#418、#419、#421、#422、#467、#477、#478、#485）。
- **WebUI、CLI 与 Skill 协作**：WebUI 完成暗色对比度、总览信息架构、页附带原图交接、评论审阅者展示与网页可执行错误提示优化（#406–#409、#417、#423、#429、#444、#449、#453、#479）；native `task.md` 写入当前 `run_id`/`page_id` 与 `--expected-file` 采用示例（#461）；补齐面向智能体的 CLI/Skill 写作与交接清晰度优化并去重四职责共享命令指引（#414、#415、#424–#428、#431–#434、#436–#439、#441–#443、#446–#448、#450–#452、#464）。
- **安装、渲染诊断与发布护栏**：`scripts/install.sh` 停用远程明文 `http://` 下载并启用仅 HTTPS 重定向，保留本地路径离线安装（#492）；源码安装改用 `requirements.lock` 对齐预编译依赖、验证失败自动清理临时探测目录并保留退出码，安装与打包剥离平台元数据文件（#416、#463、#480–#482、#484）；渲染失败与超时统一回传脱敏诊断（含非 ASCII 路径与 Rust 兜底诊断，#465、#486）；发布工作流隔离手动演练权限、校验三包版本与双平台唯一 `SHA256SUMS`、区分 prerelease 标记与同名发版说明（#459、#469–#471）；CI 接入 CSS token lint 与隔离浏览器冒烟，消除 Pillow 像素遍历弃用警告（#466、#468、#472）。
- **依赖更新**：`sha2` 0.11.3（#410）、`serde` 1.0.230（#455）、`serde_json` 1.0.157（#454）、`jsdom` 31.3.0（#458）、`playwright` 1.66.1（#397、#413、#456、#489）。

## 2.0.0 — preparation record, 2026-12-01

See [2.0.0 release notes](docs/releases/2.0.0.md) for full details, layered
verification records (mechanism / real tools / real Host / unexecuted items),
and the open-issue triage list. Rust `deck`, `deck-tools`, and WebUI source
versions are `2.0.0`. The authorized prerelease source tag is `2.0.0-pre`,
to be created after this PR merges; it does not trigger the `v*` release workflow.
The final `v2.0.0` tag and GitHub Release bundles require separate maintainer
authorization. Preparation baseline:
`origin/main@92d4cbf1` (2026-12-01).

- **Rust 核心与合同重构（W1）**：`ops` 按领域拆分为独立模块并引入强类型状态枚举（#363）；SQLite 开启 WAL 模式并确保单调材料/块 ID；引入显式 `BasisInput`（`img-v2` / `svg-v3`）黄金哈希合同与不可读前缀兜底（#365）；统一错误模型与 v2 退出码 `0/2/3/4/5/6/7` + `--error-format json`（#366）；`run start` 强校验收敛至本次目标页字段并将缺失框架项改为 `warnings`，`run call` 写事务内增加依据守卫（#367）；`GET /api/deck` 支持 `ETag`/`304` 轮询与分页，`/api/files/{sha}` 支持不可变缓存（#368）。
- **纯 Python 原生输出、混合构建与企业母版（W2）**：`python-pptx` 替代 Node.js / PptxGenJS 成为原生 PPTX 渲染引擎（去除 Node 运行时依赖，#369/#372）；新增一等 CLI 子命令 `deck icon search`、`deck run crop`、`deck run validate`（#370）；抽出统一 `readback_core` 并新增非阻断 `missing_visual_object` 告警（#371）；支持按页 `native + svg` 混合构建并跳过默认组装冗余渲染（#372）；新增清洗式企业 `.pptx` 母版主题 `deck style theme set/clear` 与格式版本 `8`（#373）。
- **WebUI 商业表达与改稿闭环（W3）**：统一字段注册表与完整格式 7 意图/论证编辑（#374）；新增字段级三方冲突对照、单页/总览 Host 交接与真实审阅角标（#375）；支持 native 任务停止、固定同页比对与带结论采用（#376）；交付面板分列构建来源审阅与当前作品审阅，新增 `deck serve --port/--open` 与按 `workspace_id` 隔离的草稿连续性（#377）；清理旧原型死代码与未用 CSS token（#378）。
- **安装、预编译分发与 Host 接入（W4）**：移除旧布局 `entry-migrations` 迁移分支，安装末尾自动执行 `deck doctor`（#379）；新增 `release.yml` 预编译打包工作流、`macos-15` CI、锁定依赖 `requirements.lock` 与 macOS Fontconfig 自动探测（#380）；发布 `docs/host-contract.md` 最小协议并新增单页原图上传接口 `POST /api/pages/{page}/image`（#381）。
- **Skill 瘦身、v2 合同与仓库清理（W5）**：四职责 Skill 规则单一归属且默认读物全压至 ≤ 30 KB，`commands.md` 压至 93 行，重写 `test_skill_entries.py` 为 9 项结构测试（#391）；重写 `docs/specs/rust-rebuild/README.md` 为 130 行 v2 合同并统一 `ROADMAP.md` / `DESIGN.md` / `README`（#394）；19 个历史 spec 目录与根目录残留产物打包归档至 Release `docs-history-archive-20261129` 并移出工作树（#393）。
- **可复跑合成基准与盲评模板（W6，#395，含 #401）**：新增纯合成内容夹具 `content-f1..f3`、27 页 native 基准 `native-27p`、`benchmarks/run_benchmark.py` 指标脚本与标准化两段式 Q1-A 盲评模板 `benchmarks/blind-review-template.md`。
- **v2 审计修复（#400）**：工作区身份与请求隔离、run 启动版本持久化（项目格式 `9`）、原生输出画布与母版媒体保留、预览与构建选择一致性，以及历史列表、草稿与交付连续性修复。
- **CI 与错误合同对齐（#402/#403）**：`main` 分支 `push` 不再取消在途检查；CLI 退出码 `2` 按错误类型对应 HTTP `400/404/500`；CLI 保存冲突使用 `details.conflicts`，HTTP `PUT /api/deck` 使用顶层 `{base, submitted, conflicts}`。
- **基准审计加固（#404）**：所有模式要求 `svg_png_fallback_warnings = 0` 并接入 `render` CI job；裁图按页以 RGBA 指纹一对一核验；修正 F1/F2 原文锚点并校验连续精确匹配；页眉回到统一网格，如实记录 `shared_layout`；分列 `missing_visual_object_warnings` / `missing_visual_object_findings`，明确 `has_any_explicit_font` 只证明文档级存在显式字体。合成基准与模板不替代真实 Host 或桌面人工验收。
- **依赖更新**：`actions/download-artifact` v8（#382）、`rusqlite` 0.40.2（#383）、`clap` 4.6.10（#384）、`sha2` 0.11.1（#385）、`jsdom` 31.0.1（#389）。

## 1.1.4 — 2026-11-26

See [1.1.4 release notes](docs/releases/1.1.4.md) for the changes merged after
`v1.1.3` (`718fdc01`) through `main` after #361 (`31ca2881`). Rust `deck`,
`deck-tools` and WebUI source versions are `1.1.4`.

- 项目格式 6 → 7：新增 `brief.decision`、`brief.concerns`、`brief.narrator`、`framing.storyline`、`pages[].kind`、`pages[].argument` 及出稿审稿记录（`review add --record content_review`、`review list --record content_review|all`、`review get <id>`），修复导出审稿版本绑定、删除/重排后审稿过期判断及重复 `cNvPr` ID 回退名更新。(#353)
- `calculate_basis` 将本页有效素材投影为 `{id, file}`，素材元数据或新增页绑定不再误令既有页过期。(#354)
- WebUI 总览支持展示格式 7 字段，保存冲突改为键级合并保留并发修改的 v7 字段，历史对比纳入全部 v7 字段。(#355)
- 加固 native plan 图片素材路径边界（限定当前任务目录内相对路径 + PNG/JPEG 格式）与 `deck-tools` 子进程隔离（`-P`、`PYTHONSAFEPATH=1`、临时 `cwd` 及可配置超时）。(#356, #357)
- 新增 `deck-tools normalize-image` 在素材/生图/native 入口统一执行 EXIF 方向转正、去元数据与像素上限校验，SVG 素材转 PNG 收口到 `deck-tools`。(#358)
- 本地服务增加防点击劫持头（`X-Frame-Options: DENY`、`CSP: frame-ancestors 'none'`）、8 MiB 请求体上限、JSON `Content-Type` 校验与 16 线程池；Vite 代理仅放行本机 Origin。(#359)
- 修复 macOS `token-lint` 符号链接路径测试、`browser-smoke.mjs` 格式 7 适配与若干文档断链。(#360)
- 加固 `deck-tools` 颜色/字体/Zip 压缩比与 SVG DOCTYPE/曲线细分/压缩弧线校验，下沉纯 XML 回读测试的 `render` 标记进默认 PR CI。(#361)
- CI 将 `actions/upload-artifact` 从 4 升到 7。(#342)

## 1.1.3 — 2026-11-12

See [1.1.3 release notes](docs/releases/1.1.3.md) for the changes merged after
`v1.1.2` (`1f61c28e`) through `main` after #340 (`b62ce271`). Rust
`deck`, `deck-tools` and WebUI source versions are `1.1.3`. The previous
Python `deck-master` package was removed in #309. The release PR prepares
these notes; tag `v1.1.3` and the GitHub Release follow separately after
merge. Published status is recorded on
[GitHub Releases](https://github.com/MainQuestAI/Deck-Master/releases), with no
PyPI publication implied.

- 默认安装四个职责入口到 `~/.codex/skills`，不再安装 `deck` 入口；每个入口改为整个职责目录的软链接；`--skills-root` 可更换目录，`--skill-dir` 已取消。(#308)
- 旧 Python 工作台（`src/deck_master/`、`skills/deck-*`、旧线测试与 `rebuild.yml`）已移出仓库。删除 `deck-master` 命令及其 `legacy-export`，旧项目不再提供官方导出。Rust `deck import` 仍可导入已经存在的 `legacy-export.v1` 档案。(#309)
- 项目格式 4 → 5 → 6：两次均只提升 user_version，保留历史数据与文件；格式 6 新增可选 native 产物引用。旧程序会提示升级或拒绝打开；不提供原地降级。(#310, #324)
- 编辑、回读与安装：`GET /api/builds/{id}`；嵌套文字进入回读；材料保留不可变原件；svg-v2 依据；三类编辑共用 dirty 判断；安装改为完整目录与 `current` 指针，首次迁移中断可凭 `entry-migrations` 重试；CI 增加 render job 与浏览器冒烟脚本。(#310)
- native 逐页还原接入 `deck run`、`deck build` 与 `deck export pptx`；候选须用非空 `--note` 明确采用，包含 Tabler outline 图标与局部裁图。(#323, #324)
- 只含图标的 native 页面可以组装；`deck build` / `deck export pptx` 报告 `stale_image`；回读按对象扣减正文，短 atom 只出现在更长句子里时记 `missing_visible_atom`。(#328)
- native 组装用 rsvg-convert 渲染 SVG 的 PNG 备用图，替换红叉占位；渲染失败时保留原占位并记 `svg_png_fallback` 警告，构建照常完成。(#339)
- native 交回、采用和构建可给出警告，不改变退出码，也不把回读 status 从 pass 改成 fail：`shared_layout`、`canvas_not_original`、`note_unspecific`（#340）；`repeated_atom`、`orphan_column_label`（#334）。空白 `--note` 仍拒绝。警告不写入 native 包。
- **行为变更**：`deck put` 按原文存储正文，不再清理数字与汉字之间的空格，以及只垫在标点旁的空格；已存储的版本不会被改写。(#333)
- **行为变更**：`deck review add` 的 `--method` 改为必填，不再默认 `human`；漏写时报错并列出 `self_check`、`other_model`、`human`。(#320)
- 非默认 `--prefix` 不改登录 shell 的 PATH；安装副本的 commands.md 写上这次的绝对路径；`command -v deck` 若指向别处，安装结束时打印那个路径。(#336)
- 删除已无法运行的旧线示例，新增合成样例 `examples/first-run/`；README 快速开始改为安装、在 Codex 中指向该样例、再用 `deck serve` 查看。(#321, #335)
- WebUI 样式收进设计变量并加上 token 检查；旧 `/studio/`、`/v2/` 地址不可用，请使用 `deck serve` 打印的地址。(#322)
- 57 MiB 历史归档包移出工作树，保留为 release asset。(#247)
- CI 将 `actions/setup-node` 从 4 升到 7。(#270)
- 视觉人判仍由人做，`visual_review` 和 `desktop_editing` 不自动通过。真实 Host / ImageGen、PPTX → deck 导入本版不声称已完成或通过。内部 27 页还原验收，commit `b62ce271` 第 1 轮 sim_v3 平均 0.674，命中 27/27，红叉占位 0；视觉由人判，不标通过。

## 1.1.2 — 2026-11-09

See [1.1.2 release notes](docs/releases/1.1.2.md) for the changes merged after
`v1.1.1` (`542e1bce`) through `main` after #306 (`32c66bad`). Python
`deck-master`, Rust `deck`, `deck-tools` and WebUI source versions are `1.1.2`.
The release PR prepares these notes; tag `v1.1.2` and the GitHub Release follow
separately after merge. Published status is recorded on
[GitHub Releases](https://github.com/MainQuestAI/Deck-Master/releases), with no
PyPI publication implied.

- Authoring UI: edit task/framing, move/delete pages, edit blocks/bullets/tables,
  read historical versions and compare with current; retain drafts on 409
  without automatic replay (#279–#288).
- Skills: four role entries share one method source; page logic, composition,
  visual systems, reconstruction choices, page-scoped assets and SVG relation
  checks guide production (#289–#293, #295–#296, #298–#299).
- Delivery and revision: fix native-table borders, table letter spacing and
  backtracking curves; add three-layer QA, scoped repair, same-page original /
  compiled-preview comparison and reconstruction object preservation; tighten
  lookup-table success to genuine row-by-row reading tasks whose layout names
  the table as the main visual (#297, #300–#304).
- Follow-ups: refine method guidance and comparison/asset behavior; reject empty
  `--page`, scope tests to the relevant behavior, and avoid new orphan files
  when a page is deleted during conversion (#305–#306).
- D13 has not started; T07 visual human judgment remains open. `visual_review`
  and `desktop_editing` do not auto-pass. Desktop WPS/PowerPoint, officecli,
  full real-install acceptance, the 22-page sample, real Host/ImageGen, browser
  adopt and MA02/MA03 are not claimed verified. LibreOffice cannot replace WPS.
  PPTX-to-deck import remains unimplemented.

## 1.1.1 — 2026-11-05

See [1.1.1 release notes](docs/releases/1.1.1.md).

Follow-ups from the 2026-11-04 maintainer acceptance
([#274](https://github.com/MainQuestAI/Deck-Master/issues/274)).

- `scripts/install.sh` still exits 2 with `已存在且指向其他位置` when the skill
  symlink points elsewhere, and the message now says to remove only that symlink.
  A finished install always prints `<prefix>/bin/deck`; if `deck` is on `PATH`
  it also prints that path, otherwise it says there is no `deck` on `PATH`.
- `deck doctor` now checks `rsvg-convert`. Without `--fonts`, the font line is
  only a warning and does not by itself turn `ready` into `needs_tool`.
- `legacy-export` now lists in `unmapped` any `visual_spec.intent` that differs
  from the page purpose, and every old revision except the current one.
- `stale_pages` and `stale_images` mean the SVG or original-image basis differs
  from the current page. A successful build does not clear them.
- `frontend/package.json` `allowScripts` now lists the locked esbuild and fsevents
  versions, so npm 12 no longer blocks their install scripts.
- When `soffice` is missing, the error gives the install step and says not to
  bypass `deck build` / `deck export pptx` by calling `compile_job`.

- Record the 2026-11-04 maintainer acceptance in the
  [1.1.0 release notes](docs/releases/1.1.0.md#maintainer-acceptance-2026-11-04).
  Follow-ups: #274.

## 1.1.0 — 2026-11-04

Source versions: Python package `deck-master` `1.1.0`, Rust crate `deck` `1.1.0`,
file-tools package `deck-tools` `1.1.0`, WebUI package `1.1.0`. Tag `v1.1.0`
is `292fb60a`. Basis is `main` after PR #272 (`abb785eb`), which that tag
contains.

The authoring path is the Rust CLI `deck`, the standalone `deck-tools` Python
package, `deck serve` with the embedded WebUI in `frontend/`, and the Codex
Skill in `deck-skill/`. The previous Python workbench (`src/deck_master/`,
`skills/`) stays in the tree for maintenance only.

See [1.1.0 release notes](docs/releases/1.1.0.md), including the
[2026-11-04 maintainer acceptance](docs/releases/1.1.0.md#maintainer-acceptance-2026-11-04).

### Rust rebuild

- **S1 core** (PR #252): `deck new`, `material add` / `material text`, `show`,
  `get`, `put --base`, `restore`, and `export md`. Works live in
  `<project>/.deck/` (SQLite + content-addressed files). Partial `put` merges
  by unit; conflicts exit 5 and leave the current version unchanged.
- **S2 content skill** (PR #256): `deck-skill/` content workflow for brief,
  framing and page copy, calling the S1 commands.
- **S3 tools and delivery** (PR #258): `deck-tools` compile / render / readback
  / sanitize / doctor; `deck run` (image and svg), `deck build`,
  `deck export pptx`, `deck doctor`, `deck asset add`. Late results after
  cancel, and results whose page basis has changed, are stored and not adopted
  automatically. Author spacing is applied on save and delivery (Humanizer);
  semantic wording stays with the Host.
- **S4 serve, API and WebUI** (PR #259, #250, #257, #260): `deck serve <project>`
  binds `127.0.0.1` only and rejects non-local Host / Origin. HTTP covers deck
  read/write, runs, build, file download, Markdown/PPTX export, restore, and
  static assets. The #250 React 18 + Vite WebUI in `frontend/` is embedded by
  `rust/build.rs` and shipped with the binary. Overview, gallery, copy/notes
  editing, run status and cancel, build/download, and version restore are
  wired to live project state. Browser storage failure does not block cancel.
- **S5 page reviews and manual adoption** (PR #261): `deck review add` / `list`
  / `resolve`; HTTP `GET|POST /api/reviews` and resolve. The WebUI lists open
  reviews on the overview and on the page, saves human reviews, and marks them
  resolved. Same-page image or SVG candidate comparison and `run adopt` are
  available from the UI; adoption re-reads the candidate inside the write
  transaction.
- **S6 migration and install** (PR #262): `deck-master legacy-export` writes a
  `legacy-export.v1` archive outside the old project; `deck import` creates a
  new `.deck` project. The old directory is not modified. `scripts/install.sh`
  builds the WebUI, installs `deck`, creates a dedicated deck-tools venv, and
  links `deck-skill/` for Codex. It does not activate or roll back a managed
  Python release.

Slice design remains in the [Rust rebuild plan](docs/specs/rust-rebuild/README.md).

### Fixes

- **#263**: new pages no longer reuse deleted page ids.
- **#264**: a second result for the same run page is kept as an explicit
  candidate instead of replacing the first.
- **#265**: export sanitizer treats ordinary public URL paths (for example
  `/home/products`) as public instead of local paths.
- **#266**: native-table readback checks cell visibility and non-empty titles
  against declared content.
- **#267**: build input digest includes compiler settings, so a settings-only
  change is reported as `input_changed`.
- **#268**: run listing reuses per-page basis digests within one poll instead
  of recomputing them for every historical run.
- **#269**: WebUI connects reviews and fixed left/right candidate comparison
  (current work on the left, selected candidate on the right). Polling does
  not replace an open comparison.
- **#272** (R1–R6):
  - candidate comparison shows compiled previews instead of raw SVG;
  - candidate comparison prompts a reopen when that page's production basis
    changes (image: content/layout/purpose/style; svg: content/image/style);
  - export sanitizer rejects credential-bearing URLs, including credentials
    split across styled runs, and single-slash `file:` / forward-slash drive
    URLs embedded in public links;
  - native tables that leave the slide are reported on readback;
  - presentation mode ends when its page is gone, and Space stays with the
    focused presentation controls.

### CI and cleanup

- **#251**: `AGENTS.md` is the single development standard; rust-rebuild plan
  v1.2 is in-tree.
- **#253**: routine legacy CI is scoped and the default matrix is reduced.
- **#254**: automatic legacy checks run after `main` updates, not on every
  feature-branch push.
- **#255**: `rust.yml` checks the new line on pull requests.
- **#249**: remove byte-identical spec schema mirrors (overdefense P0).

Two workflows: [`rust.yml`](.github/workflows/rust.yml) covers `rust/` and
`deck-tools/` on pull requests and `main`; `rebuild.yml` (removed in #309)
covers the Python line on `main` only. Render tests that need
rsvg-convert/soffice stay local (`-m "not render"` in CI).

### Also on this source line (after v1.0.0, Python workbench)

These landed on `main` after `v1.0.0` and remain in the maintenance Python
line; they are not the 1.1.0 authoring path.

- PR #189 integration closeout; PR #209 performance v1.2; PR #211 optional
  Humanizer review; PR #197 verified Pillow 13.
- PR #212 content-completion handoff; PR #213 reap owned runtime; PR #214
  content delivery guidance; PR #215 main iteration 2026-10-27; PR #216
  business-expression suite v0.2.

### Known limitations

- UNC paths (`\\server\share`) are not covered by local-path sanitization.
- `GET /api/export/md` does not run the export credential check used on PPTX
  slide text.
- PPTX has been rechecked through LibreOffice rendering in the tool tests.
  `scripts/install.sh` runs on Linux CI (`ubuntu-latest`). The 2026-11-04
  maintainer check is in the
  [1.1.0 release notes](docs/releases/1.1.0.md#maintainer-acceptance-2026-11-04).
- The legacy test
  `test_small_json_cache_detects_corruption_and_returns_independent_objects`
  can fail on Linux: the cache signature includes ctime and the test rewrites
  the file within one clock tick. It is a test-timing issue in the old line and
  was not changed here.
- Native editable PPT still uses shapes and text. Tables and charts are
  composed shapes/text, not Office-native spreadsheet-backed objects.
- `doctor` finding a font family does not prove LibreOffice can render every
  glyph. Fontconfig/LibreOffice Chinese glyph substitution remains as
  documented in the [first-run guide](docs/getting-started.md#known-limitations).

## 1.0.0 — release preparation, 2026-10-21

Python package `1.0.0`; intended tag `v1.0.0`. Publication and final candidate
validation remain separate from this source preparation.

- Integrate the RC5 content-method catalog, bounded Host resource selection,
  dependency expansion and frozen Task methods from PR127.
- Add structured support/feedback and contribution guidance from PR128.
- Clarify current documentation and preserve dated evidence through the
  documentation and archive indexes from PR129.
- Replace retired Make/script entry points with the rebuilt CLI and current
  checks; retire the unvalidated legacy Docker/Dev Container entry and document
  the supported local Python installation instead.

- Integrate PR130's fixed-revision content/method reading, narrative comparison,
  direction adoption recovery, source evidence and bounded review handoffs.
- Preserve image request ownership when aborting, replacing or removing queued
  image work; release active leases synchronously on cancellation.

Exact-source validation and release assets are tracked in the
[release preparation record](docs/releases/1.0.0-preparation.md). Historical observations
below retain their original version and scope. Font rendering, professional
human review and desktop editing limitations remain in the first-run guide.

## 1.0.0rc4 — candidate, 2026-10-20

Release candidate of the rebuilt, local-first Deck Master core. Python
package version `1.0.0rc4`; proposed prerelease tag `v1.0.0-rc4`. The earlier
1.0.0 source preparation was not published; its formal release is cancelled.
This candidate supersedes the historical
v0.9 preview architecture; old project formats require the documented migration.

- One `deck-master` CLI and loopback Workbench for source-backed content,
  scoped design, editable SVG/PPT production, review, recovery and delivery.
- Four managed Codex Skills share one canonical method source; new Tasks
  freeze their exact ordered methods and applicable content policy.
- Recoverable input receipts and installation transactions preserve exact
  retries, interrupted work, cancellation and current authorization.
- Negotiated `work_context.v2` supports full context and bounded deduplication;
  history queries preserve committed ancestry and unknown outcomes.
- Normal installed native independent review uses an actual fresh Codex
  session and the existing authenticated receipt path. Literal MCP server names,
  including dots, quotes and Unicode, remain disabled in that session.
- Release installation, external Host requirements, first use, upgrade,
  font configuration limits and contribution guidance are documented.

The functional baseline PR125 (`d7ec4530`) passed both 7-job CI runs. The
maintainer's actual installed Host task completed native review, native-image
observations on two pages, real SVG/PPT rendering and formal delivery with
`handoff-check verified`. Chinese LibreOffice rendering required an existing
process-scoped Fontconfig configuration. Actual WPS editing was not verified
because the device locked. These observations are not a general desktop,
professional-review or operating-system certification.

See [first run and known limitations](docs/getting-started.md). Publishing a
tag/Release and activating a user's installation are separate operations.

## Pre-rebuild unreleased notes (historical)

These entries belong to the retired preview architecture and are retained as
history; its RC Gate and companion setup are not current release requirements.

- Enforce final artifact approval at every client export entry.
- Return a failing process status when RC Gate is blocked or failed.
- Preserve fixture run mode across state and routing commands.
- Package Skill OS registries and expand isolated release smoke coverage.
- Require delivery-grade evidence before benchmark reports qualify for RC.

## v0.9.14-preview.4

Status: Technical Preview (agent-operable).

Version mapping: GitHub release label `v0.9.14-preview.4` maps to Python
package version `0.9.14a4`. Skill Suite contract version remains `1.1.0`.
This patch preview supersedes `v0.9.14-preview.3` without changing the
high-density content or rendering behavior.

This patch fixes release-runtime packaging and capability discovery:

- Installed releases discover v2 high-density contracts from the canonical
  release `contracts/` directory as well as the source `docs/contracts/`
  directory.
- Python entrypoints inside the moved release virtual environment are
  repaired to point at the active release path instead of the staging path.
- Added regression coverage for installed contract discovery and moved
  virtual-environment launchers.

Validation includes the full release-runtime and high-density regression set:
`110 passed`, `4 subtests passed`, Ruff, compile checks, and `git diff --check`.

## v0.9.14-preview.3

Status: Technical Preview (agent-operable).

Version mapping: GitHub release label `v0.9.14-preview.3` maps to Python
package version `0.9.14a3`. Skill Suite contract version remains `1.1.0`.
This preview does not claim production readiness.

This preview adds the independently installable High-Density Builder route:

- MBB content enrichment with storyline selection, evidence binding, SCR, and
  page-level content planning.
- Content-safe ImageGen blueprint generation with page-number and internal-label
  prohibitions.
- Native SVG reconstruction with controlled icon, curve, table, text, and
  visual-registration gates.
- SVG-authoritative DrawingML PPTX compilation, readback, trace, and visual
  parity checks.
- Fail-closed migration handling for retired content-planning artifacts and
  release evidence that accurately reports unavailable private benchmarks.

Validation for this preview includes `1399 passed` and `105 subtests passed`,
Python 3.11/3.12 compile checks, Ruff, JSON contract validation, release smoke,
and local installation verification.

The fresh provider smoke, six-page external icon acceptance, and 73-page
external benchmark remain release gates and are not represented as completed
in this preview.

## v0.9.14-preview.2

Status: Technical Preview (agent-operable).

Version mapping: GitHub release label `v0.9.14-preview.2` maps to Python
package version `0.9.14a2`. This preview does not claim production readiness.

This preview carries the final release hygiene patch after
`v0.9.14-preview.1`, including Python 3.12 CI coverage, release checklist
closure, PPT Library handback wording cleanup, and refreshed Agent QA routing.

## v0.9.14-preview.1

Status: Technical Preview (agent-operable).

Version mapping: GitHub release label `v0.9.14-preview.1` maps to Python
package version `0.9.14a1`. This preview does not claim production readiness.

This preview focuses on open-source readiness:

1. Apache-2.0 project license.
2. Standard editable install through `pyproject.toml`.
3. Public first-run fixture demo and Review Desk path.
4. Backend readiness transparency when production companions are not configured.
5. M1 `preview-gate` separated from M2 `rc-gate`.
6. Review Desk local write protection with token and same-origin guard.
7. Source checkout verification commands that do not assume `deck-master` is already on PATH.

This preview does not carry formal GA support guarantees.
