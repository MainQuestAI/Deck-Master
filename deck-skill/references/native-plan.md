# Native Plan v1 规范

本文件供 `deck-design` 编写单页 `plan.json` 时按需读取；逐页还原原则与并排图核对见 [native-reconstruction.md](native-reconstruction.md)。

## 顶层结构

```json
{"schema":"deck.native_plan.v1","page":"p1","canvas_px":{"w":800,"h":450},"background":"FFFFFF","ops":[]}
```

所有坐标、字号、线宽、圆角、列宽和行高均使用本页原图像素。输出物理尺寸优先取企业母版，否则取作品 `style.canvas`；独立工具未指定目标时才取首页比例。每页按 `min(slide_w / canvas_w, slide_h / canvas_h)` 等比居中适配，整套各页 `canvas_px` 可以不同。颜色为 6 位 RGB 十六进制（可带 `#`）；`background: "none"` 透出母版背景，显式 RGB 值铺满页面底色。

## 六类原语

均以 `op` 区分：

| op | 必填与常用字段 |
| --- | --- |
| `text` | `text, atom_id, bbox:[x,y,w,h], size, color, weight`（`bold` 或数值），`align`（`left`/`center`/`right`/`justify`），`valign`（`top`/`center`/`bottom`），可选 `repeat:true`、`font`（已安装字体，默认 `Noto Sans CJK SC`） |
| `shape` | `type`（OOXML 预设形状名，如 `rect`/`roundRect`/`ellipse`/`triangle`/`diamond`/`chevron`/`rightArrow`，或 `custom`），`bbox, fill`（十六进制或 `"none"`），`line:{color,width,arrowheads?}`, `transparency`（0–100），`radius, flip:{h,v}`，可选同页唯一 `id`（供直线箭头端点引用）；`custom` 另加 `points:[[x,y],...]`（bbox 内局部点）与可选 `closed:true` |
| `arrow` | `start:[x,y], end:[x,y], color, width, arrowheads:{start?,end?}`；箭头端取 `triangle`/`arrow`/`stealth`/`diamond`/`oval`/`none`；可选 `from`/`to:{ref,site?}` 显式绑定同页 `rect`/`roundRect` 的 `id`（`site` 取 `top`/`left`/`bottom`/`right`/`auto`，省略或自由线仍按坐标生成，禁止同形状自连） |
| `icon` | `icon_id:"tabler-outline/<名称>", bbox, color`；用 `deck icon search <关键词>` 检索可用名称 |
| `image` | `file`（相对 plan 所在目录的 PNG/JPEG，可用 `deck run crop` 裁自本页原图），`bbox`；不得承载正文或 atom，单张面积不超过画布 40% |
| `table` | `bbox, col_widths:[...], row_heights:[...], margin, header_style:{size,color,fill,weight,align,valign,margin}, cells:[[{text,atom_id,margin?,repeat?},...],...]`；表头算第一行，支持与 `text` 同形的文字样式及 `line:{color,width}`；`margin` 为非负数字或 `[上,右,下,左]`（原图像素），默认表头 `[5,8,5,8]`、正文 `[7,9,7,9]`，优先级为 `cell > header_style（表头）> table > 默认值` |

## Atom 绑定与省略规则

- 文本框和表格单元格的 `text` 必须与当前 `atoms.json` 逐字一致，包括空格和换行。表格行列尺寸合计须等于 `bbox`。讲稿放 `page.notes`。
- 空或只有空白的可选 atom 无需绘制；已有的空文字操作仍接受。
- 同一 atom 默认只画一次。`repeat: true` 的适用范围见 [正文来自 content](native-reconstruction.md#正文来自-content)。
- 原图未单独画出的表格列名，写入顶层 `omitted: [{atom_id, reason}]`（`reason` 非空，仅限表格列名，其他 atom 不可省略）。

## 预检与提示项（warnings）

交回前可用 `deck run validate <run> <page> <plan.json>` 预检。硬性检查通过后，以下 `warnings` 会随 `validate` 或 `run result` 返回（不改变退出码、不阻断交回或构建）：

- `repeated_atom`：去空白后不少于 8 字的 atom 被画多次且未标 `repeat: true`（列名作为每组卡片标题不报）。
- `orphan_column_label`：列名仅出现一次、该列文字分为至少两组横排且列名字号小于这些文字的中位字号。
- `canvas_not_original`：`plan.canvas_px` 与本页原图实际像素不一致。
- `shared_layout`：本 run 已有至少 3 页的标题框与第一条 `shape` 坐标完全相同；也会随 `deck build` / `deck export pptx` 返回。

裁图与图标命令示例见 [commands.md](commands.md#原图native-与构建)。
