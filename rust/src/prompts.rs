use crate::error::Result;
use crate::model::{Block, Deck, Page};
use crate::store::Store;
use serde_json::json;
use std::fmt::Write as _;
use std::path::Path;

const IMAGE_GUIDANCE: &str = "让读者从主视觉看出上述信息关系。正文块的分组用于组织内容，版式由阅读任务决定。比较和查阅可用表格，流程用明确的方向和分支，分工可用分区或泳道。
逐字呈现可见文字，保留事实、数字、单位和限定。Markdown 标记只表示层次。短名贴在对应节点，说明靠近相关对象，出处放在页脚。图中已有的文字不要另排成清单。
正文里已有的「待补：…」逐字画上，不删改、不挪到页脚、不在画面上再写一次，也不新写正文里没有的「待补」。不编造数字、日期或客户数据，不画示意数据。
让主要文字、连线和业务对象可以分开重建。照片、标志和复杂插画可放在边界清晰的区域。
不要为了方便转 SVG 先画成扁平色块；不要把整页当成最后必须压成零张图，pictures=0 不是目标，也不是失败。";

const DESIGN_RULES: &str = include_str!("../../deck-skill/references/design-system.md");

fn image_prompt(deck: &Deck, page: &Page, context: &str) -> String {
    let mut prompt = format!(
        "生成一张演示文稿页面原图。\n{context}\n{IMAGE_GUIDANCE}\n\n## 绘图规则\n{DESIGN_RULES}\n"
    );
    for (name, values) in [("色板", &deck.style.palette), ("字体", &deck.style.fonts)] {
        if !values.is_empty() {
            let _ = writeln!(prompt, "{name}　{}", values.join("、"));
        }
    }
    prompt.push_str("只使用 attachments.json 中已随附的文件，素材 ID 不能代替附件。\n");
    if deck
        .style
        .assets
        .iter()
        .any(|asset| asset.is_effective_for(&page.id))
    {
        prompt.push_str("使用随附的素材文件表达对应的图片或标志。\n");
    }
    if page.image.is_some() {
        prompt.push_str("最后一份附件是上一版原图，作为改版参考。\n");
    }

    let mut units = String::new();
    for (block_index, block) in page.content.body_blocks.iter().enumerate() {
        if let Block::Table { columns, rows, .. } = block {
            for (row_index, row) in rows.iter().enumerate() {
                for (column_index, column) in columns.iter().enumerate() {
                    if let Some(unit) = row
                        .cells
                        .iter()
                        .find(|cell| cell.column_id == column.id)
                        .and_then(|cell| cell.unit.as_deref())
                        .filter(|unit| !unit.is_empty())
                    {
                        let _ = writeln!(
                            units,
                            "- 正文块 {} 的表格，第 {} 行第 {} 列，单位 {unit}",
                            block_index + 1,
                            row_index + 1,
                            column_index + 1
                        );
                    }
                }
            }
        }
    }
    if !units.is_empty() {
        let _ = write!(prompt, "\n## 表格单位（用于理解显示文字）\n{units}");
    }

    let _ = write!(prompt, "\n## 可见文字\n\n# {}\n\n", page.content.title);
    crate::export::page_content(&mut prompt, &page.content, false);
    prompt
}

fn original_pixel_sentence(path: &Path, filename: &str) -> String {
    // A failed read must not cancel the run; the host can still measure the file.
    let Ok(info) = crate::tools::invoke("image-info", &json!({"path": path})) else {
        return String::new();
    };
    let Some(width) = info.get("width").and_then(serde_json::Value::as_u64) else {
        return String::new();
    };
    let Some(height) = info.get("height").and_then(serde_json::Value::as_u64) else {
        return String::new();
    };
    format!("本页原图 {filename} 为 {width}×{height} px，plan.canvas_px 用这个尺寸。\n")
}

pub fn write(store: &Store, deck: &Deck, page: &Page, kind: &str, directory: &Path) -> Result<()> {
    std::fs::create_dir_all(directory)?;
    std::fs::write(
        directory.join("content.json"),
        serde_json::to_vec_pretty(&page.content)?,
    )?;
    std::fs::write(
        directory.join("style.json"),
        serde_json::to_vec_pretty(&deck.style)?,
    )?;
    let mut attachments = Vec::new();
    for asset in deck
        .style
        .assets
        .iter()
        .filter(|asset| asset.is_effective_for(&page.id))
    {
        let name = format!("asset-{}", asset.file);
        std::fs::copy(store.file(&asset.file)?, directory.join(&name))?;
        attachments.push(json!({"id": asset.id, "file": name}));
    }
    if let Some(image) = &page.image {
        let name = format!("original-{}", image.file);
        std::fs::copy(store.file(&image.file)?, directory.join(&name))?;
        attachments.push(json!({"role": "original", "file": name}));
    }
    std::fs::write(
        directory.join("attachments.json"),
        serde_json::to_vec_pretty(&attachments)?,
    )?;
    let context = format!(
        "画布 {}×{} px，物理尺寸 {}×{} in。\n本页目的：{}\n信息关系：{}\n",
        deck.style.canvas.width_px,
        deck.style.canvas.height_px,
        deck.style.canvas.slide_width_in,
        deck.style.canvas.slide_height_in,
        page.purpose,
        page.layout
    );
    let text = if kind == "native" {
        let atoms = crate::tools::invoke("atoms", &json!({"page": page}))?;
        std::fs::write(
            directory.join("atoms.json"),
            serde_json::to_vec_pretty(&atoms)?,
        )?;
        std::fs::write(
            directory.join("native-reconstruction.md"),
            include_str!("../../deck-skill/references/native-reconstruction.md"),
        )?;
        std::fs::write(
            directory.join("native-plan.md"),
            include_str!("../../deck-skill/references/native-plan.md"),
        )?;
        let theme_sentence = if deck.style.theme.is_some() {
            "已设置企业母版：普通内容页用 background: \"none\" 透出母版背景，深色封面或反色页写显式色值。\n"
        } else {
            ""
        };
        let size_sentence = if let Some(image) = &page.image {
            let name = format!("original-{}", image.file);
            original_pixel_sentence(&directory.join(&name), &name)
        } else {
            String::new()
        };
        format!(
            "{context}\n{theme_sentence}{size_sentence}按 native-reconstruction.md 逐页还原，正文取 content.json，文字绑定 atoms.json，坐标取 attachments.json 的已采用原图。\n"
        )
    } else if kind == "svg" {
        let atoms = crate::tools::invoke("atoms", &json!({"page": page}))?;
        std::fs::write(
            directory.join("atoms.json"),
            serde_json::to_vec_pretty(&atoms)?,
        )?;
        std::fs::write(
            directory.join("svg-subset.md"),
            include_str!("../../deck-skill/references/svg-subset.md"),
        )?;
        std::fs::write(
            directory.join("reconstruction.md"),
            include_str!("../../deck-skill/references/reconstruction.md"),
        )?;
        format!(
            "{context}正文取 content.json，逐字上屏，不增删事实、数字或单位。不编造数字、日期或客户数据。content.json 里已有的「待补：…」逐字上屏，不删改、不挪到页脚、不在画面上再写一次，也不新写正文里没有的「待补」。todo 不写进画面。\n风格取 style.json。只使用 attachments.json 中已随附的原图和素材文件，素材 ID 不能代替附件。\n主要文字、节点、连线、分区、表格和标签必须成为可编辑对象；插画、质感、人物、复杂曲线可保留为有边界的图，照片和标志也须有清楚的边界，图片不能承载唯一正文。\n禁止把整页原图或蓝图当背景；禁止为了方便转 SVG 先压成扁平色块；禁止为了零张图（pictures=0）把流线或空间关系改成普通矩形或默认流程图。pictures=0 不是目标，也不是失败；对象计数、图片数不能代表质量。\n流程图、架构图、路径图只用于还原阶段的空间锚点和标签避让，不是规划菜单，也不替代构图句。\n\n还原要点（详见随附 reconstruction.md）：\n- 按原图对象、布局、层级和关系重建；不按 content.json 正文块套默认卡片、默认表或默认清单。说明文字、模块标题或箭头句不能代替控件或节点。\n- 界面：按原图分区画出点名内容及控件，不留空白线框；框架和关键字不足以还原。说明放外侧标注并绑定原 atom，内部控件与文字分别可编辑，不要求拆改 atom。句子保持完整；多个入口、按钮、步骤节点分别可见。\n- 局部素材：头像、图标宫格、商品图、内容图、状态栏用 SVG 子集重画或有边界的局部 PNG/JPEG；先 deck asset add 登记，再用 image 引用素材 ID。补裁图后重新准备 SVG 任务取得新附件。关键文字须可编辑；生成或截取界面标明示意属性，不能冒充真实产品截图。\n- 顾客旅程：保留步骤空间顺序及人物、动作、场景层；不能只剩同尺寸模块卡片，除非原图如此。有方向的步骤保留节点边界、连线端点、方向、分支、回流；不收成箭头句或无空间方向的两列清单，原图本就是逐行核对的查阅清单时例外。\n错漏文字、局部排版和依据明确的连线可沿用原图，依据正式正文和信息关系直接修 SVG；业务关系有歧义先问内容，主结构需要重排时先更新蓝图再重建。正文取 content.json，文字元素本身绑定 atoms.json 的 data-atom-id。对应 content.labels（含 children）中标签的节点必须写 data-node-ref，值为该标签 id；有向连线必须写 data-edge-ref。先读 svg-subset.md 和 reconstruction.md。\n字号 pt = font-size × 元素及祖先 transform 缩放 × k × 0.75；k = min(slide_width_in × 96 / width_px, slide_height_in × 96 / height_px)。低于 6pt 不可读。\n验收要点：\n- 实际打开预览 PNG 与原图；已有原图／编译预览对照功能时使用它。核对屏内身份／资产、分入口、内容区可视物、服务或操作入口；旅程步骤空间顺序及动作／场景层；路径节点、端点、方向、分支、回流、层级、侧栏与阅读顺序。\n- 记录对象缺失或被说明文字、默认卡片、清单替代的位置，按原图修正重交。文字回读、字符串齐全、对象计数、图片数或机械 findings 均不能代替对照原图；回读不代替视觉比对。未比对对象与关系，记重建未完成。\n- 机械回读中的视觉复核与桌面编辑仍记为未执行，不改成自动通过。\n"
        )
    } else {
        image_prompt(deck, page, &context)
    };
    std::fs::write(directory.join("task.md"), text)?;
    Ok(())
}

pub fn append_native_commands(directory: &Path, run_id: i64, page_id: &str) -> Result<()> {
    use std::io::Write as _;

    let commands = format!(
        "常用命令（非默认安装前缀或多版本并存时，把下方 deck 换成本次使用的 <prefix>/bin/deck，并按需带 --project <项目目录>）：\n\
         - 检索图标：deck icon search <关键词> [--limit 12]\n\
         - 裁剪局部图：deck run crop {run_id} {page_id} --bbox x,y,w,h --name <名称>（写入本页 assets/<名称>.png）\n\
         - 预检 plan：deck run validate {run_id} {page_id} <plan.json>（不提交结果）\n\
         - 交回候选：deck run result {run_id} {page_id} <plan.json>（记录返回的 file，并查看返回的并排图）\n\
         - 对照后采用：deck run adopt {run_id} {page_id} --expected-file <file> --note '<对照原图的具体结论，例如：标题位置与主结构对齐原图，文字和底注完整>'\n\
         - 候选文件名来源：本次交回取 run result 返回的 file；续作先运行 deck run show {run_id} 取该页的 result_file。若采用时报候选冲突（退出码 5），说明候选已更新，请重新查看最新并排图后再用新文件名采用。\n"
    );
    let mut file = std::fs::OpenOptions::new()
        .append(true)
        .open(directory.join("task.md"))?;
    file.write_all(commands.as_bytes())?;
    Ok(())
}
