use deck::{
    model::{Artifact, Patch},
    ops,
    store::{self, Store},
};
use serde_json::{Value, json};
use std::path::Path;
use std::process::Command;

fn lower_hex(bytes: impl AsRef<[u8]>) -> String {
    bytes
        .as_ref()
        .iter()
        .map(|byte| format!("{byte:02x}"))
        .collect()
}

fn setup(path: &Path) {
    ops::new(path, "合成技术方案".into()).unwrap();
    let patch: Patch = serde_json::from_value(json!({"order":["p1","p2"],"pages":[{"id":"p1","content":{"title":"Decision"}},{"id":"p2","content":{"title":"Next"}}]})).unwrap();
    ops::put(path, 1, patch).unwrap();
}
fn edit(path: &Path, value: Value) {
    let base = Store::open(path).unwrap().current().unwrap().version;
    ops::put(path, base, serde_json::from_value(value).unwrap()).unwrap();
}
fn png(path: &Path) {
    let python = std::env::var_os("DECK_TOOLS_PYTHON").expect("install this worktree's deck-tools");
    assert!(Command::new(python).args(["-c", "from PIL import Image; import sys; Image.new('RGB',(16,16),'teal').save(sys.argv[1])"]).arg(path).status().unwrap().success());
}
fn allow_runs(path: &Path) {
    let store = Store::open(path).unwrap();
    let snapshot = store.current().unwrap();
    let mut deck = snapshot.deck;
    let mut changed = false;
    if deck.brief.audience.trim().is_empty() {
        deck.brief.audience = "业务负责人".into();
        changed = true;
    }
    if deck.brief.decision.trim().is_empty() {
        deck.brief.decision = "是否采用该方案".into();
        changed = true;
    }
    if deck
        .brief
        .concerns
        .iter()
        .all(|item| item.trim().is_empty())
    {
        deck.brief.concerns = vec!["成本是否可控".into()];
        changed = true;
    }
    if deck.brief.narrator.role.trim().is_empty() {
        deck.brief.narrator.role = "项目负责人".into();
        changed = true;
    }
    if deck.brief.narrator.tone.trim().is_empty() {
        deck.brief.narrator.tone = "直接说明判断".into();
        changed = true;
    }
    if deck
        .framing
        .storyline
        .iter()
        .all(|item| item.trim().is_empty())
    {
        deck.framing.storyline = vec!["先说明问题，再给出判断".into()];
        changed = true;
    }
    // Fill generation-required page fields for non-gate delivery fixtures.
    for page in &mut deck.pages {
        if page.content.title.trim().is_empty() {
            page.content.title = format!("{} 标题", page.id);
            changed = true;
        }
        if page.purpose.trim().is_empty() {
            page.purpose = format!("说明 {}", page.id);
            changed = true;
        }
        if page.layout.trim().is_empty() {
            page.layout = "左右分栏".into();
            changed = true;
        }
        if page.kind.trim().is_empty() {
            page.kind = "explanation".into();
            changed = true;
        }
    }
    if changed {
        store
            .connection
            .execute(
                "UPDATE versions SET deck_json=?1 WHERE id=?2",
                rusqlite::params![serde_json::to_string(&deck).unwrap(), snapshot.version],
            )
            .unwrap();
    }
}

fn guarded_run(
    path: &Path,
    kind: &str,
    ids: &[String],
    max_calls: Option<i64>,
) -> deck::error::Result<Value> {
    allow_runs(path);
    ops::run_start(path, kind, ids, max_calls)
}

fn start(path: &Path, max: i64) -> i64 {
    guarded_run(path, "image", &["p1".into()], Some(max)).unwrap()["runs"][0]["id"]
        .as_i64()
        .unwrap()
}

fn available_font() -> String {
    let font = Command::new("fc-match")
        .args(["-f", "%{family}", "sans-serif"])
        .output()
        .unwrap();
    assert!(font.status.success());
    let families = String::from_utf8(font.stdout).unwrap();
    families.split(',').next().unwrap().trim().to_string()
}

fn put_available_build_font(path: &Path) {
    let snapshot = Store::open(path).unwrap().current().unwrap();
    let mut style = serde_json::to_value(&snapshot.deck.style).unwrap();
    style["fonts"] = json!([available_font()]);
    ops::put(
        path,
        snapshot.version,
        serde_json::from_value(json!({"style": style})).unwrap(),
    )
    .unwrap();
}
#[test]
fn cancelled_late_result_is_saved_and_manual_adoption_keeps_author_edits() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    setup(path);
    let image = path.join("result.png");
    png(&image);
    let id = start(path, 2);
    ops::run_call(path, id, "p1", false).unwrap();
    ops::run_cancel(path, id).unwrap();
    assert!(ops::run_call(path, id, "p1", true).is_err());
    edit(path, json!({"pages":[{"id":"p1","notes":"作者新讲稿"}]}));
    let result = ops::run_result(path, id, "p1", &image).unwrap();
    assert_eq!(result["adopted"], false);
    let store = Store::open(path).unwrap();
    assert!(
        store
            .file(result["file"].as_str().unwrap())
            .unwrap()
            .is_file()
    );
    assert!(store.current().unwrap().deck.pages[0].image.is_none());
    assert_eq!(result["run"]["runs"][0]["pages"][0]["status"], "unadopted");
    ops::run_adopt(path, id, "p1").unwrap();
    let page = &Store::open(path).unwrap().current().unwrap().deck.pages[0];
    assert!(page.image.is_some());
    assert_eq!(page.notes, "作者新讲稿");
}
#[test]
fn changed_basis_is_not_adopted_but_notes_alone_do_not_stale_images() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    setup(path);
    let image = path.join("result.png");
    png(&image);
    let id = start(path, 2);
    ops::run_call(path, id, "p1", false).unwrap();
    edit(path, json!({"pages":[{"id":"p1","layout":"新布局"}]}));
    assert_eq!(
        ops::run_result(path, id, "p1", &image).unwrap()["adopted"],
        false
    );
    assert!(
        Store::open(path).unwrap().current().unwrap().deck.pages[0]
            .image
            .is_none()
    );
    ops::run_cancel(path, id).unwrap();
    let id = start(path, 2);
    ops::run_call(path, id, "p1", false).unwrap();
    edit(path, json!({"pages":[{"id":"p1","notes":"只改讲稿"}]}));
    assert_eq!(
        ops::run_result(path, id, "p1", &image).unwrap()["adopted"],
        true
    );
    let version = Store::open(path).unwrap().current().unwrap().version;
    ops::run_result(path, id, "p1", &image).unwrap();
    assert_eq!(
        Store::open(path).unwrap().current().unwrap().version,
        version
    );
    assert_eq!(
        ops::run_show(path, Some(id)).unwrap()["runs"][0]["status"],
        "done"
    );
}
#[test]
fn open_multi_page_run_keeps_replacements_and_delayed_results_as_candidates() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    setup(path);
    let a = path.join("a.png");
    let b = path.join("b.png");
    png(&a);
    let python = std::env::var_os("DECK_TOOLS_PYTHON").expect(
        "DECK_TOOLS_PYTHON must be set to this worktree's .venv/bin/python (see AGENTS.md §3)",
    );
    assert!(
        Command::new(python)
            .args([
                "-c",
                "from PIL import Image; import sys; Image.new('RGB',(8,8),'navy').save(sys.argv[1])"
            ])
            .arg(&b)
            .status()
            .unwrap()
            .success()
    );
    let id =
        guarded_run(path, "image", &["p1".into(), "p2".into()], Some(4)).unwrap()["runs"][0]["id"]
            .as_i64()
            .unwrap();
    ops::run_call(path, id, "p1", false).unwrap();
    let first = ops::run_result(path, id, "p1", &a).unwrap();
    assert_eq!(first["adopted"], true);
    assert_eq!(first["run"]["runs"][0]["status"], "open");
    let original = ops::get(path, None).unwrap();
    ops::run_result(path, id, "p1", &a).unwrap();
    assert_eq!(ops::get(path, None).unwrap(), original);
    // A fresh call can set started, but cannot make a replacement the first result.
    ops::run_call(path, id, "p1", false).unwrap();
    let candidate = ops::run_result(path, id, "p1", &b).unwrap();
    assert_eq!(candidate["adopted"], false);
    assert_eq!(
        candidate["run"]["runs"][0]["pages"][0]["status"],
        "unadopted"
    );
    assert_eq!(ops::get(path, None).unwrap(), original);
    ops::run_adopt(path, id, "p1").unwrap();
    let chosen = ops::get(path, None).unwrap();
    assert_eq!(
        chosen["deck"]["pages"][0]["image"]["file"],
        candidate["file"]
    );
    let delayed = ops::run_result(path, id, "p1", &a).unwrap();
    assert_eq!(delayed["adopted"], false);
    assert_eq!(delayed["run"]["runs"][0]["pages"][0]["status"], "unadopted");
    assert_eq!(ops::get(path, None).unwrap(), chosen);
    ops::run_result(path, id, "p1", &a).unwrap();
    assert_eq!(ops::get(path, None).unwrap(), chosen);
    ops::run_call(path, id, "p1", false).unwrap();
    let returned = ops::run_result(path, id, "p1", &a).unwrap();
    assert_eq!(
        returned["run"]["runs"][0]["pages"][0]["status"],
        "unadopted"
    );
    assert_eq!(ops::get(path, None).unwrap(), chosen);
}

#[test]
fn changed_basis_manual_adoption_replaces_existing_image_and_keeps_stale_hint() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    setup(path);
    let image = path.join("result.png");
    png(&image);
    let first = start(path, 1);
    ops::run_call(path, first, "p1", false).unwrap();
    let first_result = ops::run_result(path, first, "p1", &image).unwrap();
    let id = start(path, 1);
    ops::run_call(path, id, "p1", false).unwrap();
    edit(path, json!({"pages":[{"id":"p1","layout":"新布局"}]}));
    let python = std::env::var_os("DECK_TOOLS_PYTHON").expect(
        "DECK_TOOLS_PYTHON must be set to this worktree's .venv/bin/python (see AGENTS.md §3)",
    );
    assert!(
        Command::new(python)
            .args([
                "-c",
                "from PIL import Image; import sys; Image.new('RGB',(8,8),'navy').save(sys.argv[1])"
            ])
            .arg(&image)
            .status()
            .unwrap()
            .success()
    );
    let result = ops::run_result(path, id, "p1", &image).unwrap();
    assert_eq!(result["adopted"], false);
    assert_ne!(result["file"], first_result["file"]);
    let before = Store::open(path).unwrap().current().unwrap();
    assert_eq!(
        before.deck.pages[0].image.as_ref().unwrap().file,
        first_result["file"]
    );
    let candidate = &ops::workspace(path).unwrap()["runs"][0]["pages"][0];
    assert_ne!(candidate["result_url"], candidate["current_image_url"]);
    let store = Store::open(path).unwrap();
    assert_ne!(
        std::fs::read(store.file(result["file"].as_str().unwrap()).unwrap()).unwrap(),
        std::fs::read(store.file(first_result["file"].as_str().unwrap()).unwrap()).unwrap()
    );
    ops::run_adopt(path, id, "p1").unwrap();
    let after = Store::open(path).unwrap().current().unwrap();
    let mut expected = before.deck;
    expected.pages[0].image.as_mut().unwrap().file = result["file"].as_str().unwrap().into();
    assert_eq!(after.deck, expected);
    assert_eq!(after.version, before.version + 1);
    assert_eq!(
        ops::artifact_status(&after.deck).unwrap()["stale_images"],
        json!(["p1"])
    );
}

#[test]
fn unknown_call_requires_explicit_retry_and_cannot_exceed_limit() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    setup(path);
    let id = start(path, 2);
    assert!(guarded_run(path, "image", &["p2".into()], None).is_err());
    ops::run_call(path, id, "p1", false).unwrap();
    assert!(ops::run_call(path, id, "p1", false).is_err());
    assert_eq!(
        ops::run_show(path, Some(id)).unwrap()["runs"][0]["calls_used"],
        1
    );
    ops::run_call(path, id, "p1", true).unwrap();
    assert!(ops::run_call(path, id, "p1", true).is_err());
    assert_eq!(
        ops::run_show(path, Some(id)).unwrap()["runs"][0]["calls_used"],
        2
    );
}
#[test]
fn image_run_inlines_readable_page_inputs_and_keeps_svg_inputs_separate() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    setup(path);
    edit(
        path,
        json!({
            "style":{"palette":["#164267"],"fonts":["Noto Sans CJK SC"]},
            "pages":[{
                "id":"p1",
                "purpose":"看清处理边界",
                "layout":"预检→执行→完成或退回",
                "notes":"讲稿不入图",
                "todo":["内部待核项"],
                "refs":["材料定位"],
                "content":{
                    "title":"请求处理",
                    "subtitle":"处理容量与状态",
                    "body_blocks":[
                        {"type":"paragraph","text":"完成与退回是互斥结果"},
                        {"type":"bullets","heading":"处理条件","items":[
                            {"text":"满足校验要求","children":[{"text":"校验失败单独记录"}]}
                        ]},
                        {"type":"table","title":"容量上限",
                         "columns":[{"id":"kind","label":"项目"},{"id":"cap","label":"限额"}],
                         "rows":[{"cells":[
                            {"column_id":"cap","display_text":"1,200","unit":"次/日","value":1200},
                            {"column_id":"kind","display_text":"提交"}
                         ]}]}
                    ],
                    "labels":[{"text":"退回"}],
                    "callouts":[{"text":"容量限制按日计算"}],
                    "footnotes":[{"text":"仅适用于正常工作时段"}]
                }
            }]
        }),
    );
    let id = start(path, 1);
    let task = ops::run_show(path, Some(id)).unwrap();
    let work = Path::new(task["runs"][0]["pages"][0]["work"].as_str().unwrap());
    let image = std::fs::read_to_string(work.join("task.md")).unwrap();
    for text in [
        "1280×720",
        "看清处理边界",
        "预检→执行→完成或退回",
        "#164267",
        "Noto Sans CJK SC",
        "请求处理",
        "处理容量与状态",
        "完成与退回是互斥结果",
        "处理条件",
        "- 满足校验要求\n  - 校验失败单独记录",
        "容量上限",
        "| 项目 | 限额 |",
        "| 提交 | 1,200 |",
        "次/日",
        "退回",
        "容量限制按日计算",
        "仅适用于正常工作时段",
    ] {
        assert!(image.contains(text), "image task omits {text}");
    }
    for text in [
        "讲稿不入图",
        "内部待核项",
        "材料定位",
        "content.json",
        "style.json",
    ] {
        assert!(!image.contains(text), "image task contains {text}");
    }
    let attachments: Value =
        serde_json::from_slice(&std::fs::read(work.join("attachments.json")).unwrap()).unwrap();
    assert_eq!(attachments, json!([]));

    let svg = guarded_run(path, "svg", &["p1".into()], None).unwrap();
    let work = Path::new(svg["runs"][0]["pages"][0]["work"].as_str().unwrap());
    let svg = std::fs::read_to_string(work.join("task.md")).unwrap();
    for requirement in [
        "正文取 content.json",
        "绑定 atoms.json 的 data-atom-id",
        "对应 content.labels（含 children）中标签的节点必须写 data-node-ref，值为该标签 id",
        "有向连线必须写 data-edge-ref",
        "先读 svg-subset.md",
        "reconstruction.md",
        "主要文字、节点、连线、分区、表格和标签必须成为可编辑对象",
        "插画、质感、人物、复杂曲线可保留为有边界的图",
        "图片不能承载唯一正文",
        "禁止把整页原图或蓝图当背景",
        "禁止为了方便转 SVG 先压成扁平色块",
        "禁止为了零张图（pictures=0）把流线或空间关系改成普通矩形或默认流程图",
        "pictures=0 不是目标，也不是失败",
        "对象计数、图片数不能代表质量",
        "流程图、架构图、路径图只用于还原阶段的空间锚点和标签避让",
        "不是规划菜单，也不替代构图句",
        "错漏文字、局部排版和依据明确的连线可沿用原图",
        "业务关系有歧义先问内容",
        "主结构需要重排时先更新蓝图再重建",
    ] {
        assert!(svg.contains(requirement), "SVG task omits {requirement}");
    }
    for text in [
        "完成与退回是互斥结果",
        "校验失败单独记录",
        "1,200",
        "容量限制按日计算",
        "仅适用于正常工作时段",
        "讲稿不入图",
        "内部待核项",
        "材料定位",
    ] {
        assert!(!svg.contains(text), "SVG task inlines {text}");
    }
    assert!(work.join("atoms.json").is_file());
    assert!(work.join("reconstruction.md").is_file());
}

fn svg_reconstruction_task() -> String {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    ops::new(path, "合成重建任务".into()).unwrap();
    edit(
        path,
        json!({"order":["p1"],"pages":[{
            "id":"p1",
            "purpose":"看清服务入口与处理步骤",
            "layout":"左侧界面原型，右侧沿原图方向展开处理步骤",
            "content":{"title":"服务示意","body_blocks":[
                {"type":"paragraph","text":"顶区：示例用户｜基础会员｜会员规则"}
            ]}
        }]}),
    );
    let run = guarded_run(path, "svg", &["p1".into()], None).unwrap();
    let work = Path::new(run["runs"][0]["pages"][0]["work"].as_str().unwrap());
    std::fs::read_to_string(work.join("task.md")).unwrap()
}

#[test]
fn svg_task_requires_original_objects_instead_of_body_block_templates() {
    let task = svg_reconstruction_task();
    let policy = task
        .lines()
        .find(|line| line.starts_with("- 按原图"))
        .unwrap();
    for requirement in [
        "原图对象",
        "布局",
        "层级",
        "关系重建",
        "不按 content.json",
        "默认卡片",
        "默认表",
        "默认清单",
        "不能代替控件或节点",
    ] {
        assert!(policy.contains(requirement), "SVG task omits {requirement}");
    }
}

#[test]
fn svg_task_keeps_ui_controls_separate_from_annotation_atoms_and_crops() {
    let task = svg_reconstruction_task();
    let ui = task
        .lines()
        .find(|line| line.starts_with("- 界面："))
        .unwrap();
    for requirement in [
        "按原图分区",
        "不留空白线框",
        "关键字不足",
        "外侧标注",
        "绑定原 atom",
        "内部控件与文字分别可编辑",
        "不要求拆改 atom",
        "句子保持完整",
        "分别可见",
    ] {
        assert!(ui.contains(requirement), "UI task omits {requirement}");
    }
    let crops = task
        .lines()
        .find(|line| line.starts_with("- 局部素材："))
        .unwrap();
    for requirement in [
        "头像",
        "SVG 子集",
        "有边界的局部 PNG/JPEG",
        "先 deck asset add",
        "image 引用素材 ID",
        "重新准备 SVG",
        "新附件",
        "关键文字须可编辑",
        "示意属性",
        "不能冒充真实产品截图",
    ] {
        assert!(crops.contains(requirement), "crop task omits {requirement}");
    }
    assert!(task.contains("禁止把整页原图或蓝图当背景"));
}

#[test]
fn svg_task_keeps_journey_scenes_and_directional_steps_with_lookup_exception() {
    let task = svg_reconstruction_task();
    let journey = task
        .lines()
        .find(|line| line.starts_with("- 顾客旅程："))
        .unwrap();
    let (scenes, path) = journey.split_once("有方向的步骤").unwrap();
    for requirement in [
        "步骤空间顺序",
        "人物、动作、场景层",
        "不能只剩",
        "模块卡片",
        "除非原图",
    ] {
        assert!(
            scenes.contains(requirement),
            "journey task omits {requirement}"
        );
    }
    for requirement in [
        "节点边界",
        "连线端点",
        "方向",
        "分支",
        "回流",
        "不收成箭头句",
        "两列清单",
        "原图本就是",
        "逐行核对",
        "查阅清单时例外",
    ] {
        assert!(path.contains(requirement), "path task omits {requirement}");
    }
}

#[test]
fn svg_task_requires_opened_original_comparison_beyond_text_and_findings() {
    let task = svg_reconstruction_task();
    let acceptance = task.split("验收要点：").nth(1).unwrap();
    for object in [
        "实际打开",
        "预览 PNG",
        "原图",
        "对照功能时使用",
        "身份／资产",
        "分入口",
        "内容区可视物",
        "服务或操作入口",
        "旅程步骤空间顺序",
        "动作／场景层",
        "路径节点",
        "端点",
        "方向",
        "分支",
        "回流",
        "层级",
        "侧栏",
        "阅读顺序",
        "对象缺失",
        "说明文字",
        "默认卡片",
        "清单",
    ] {
        assert!(acceptance.contains(object), "comparison omits {object}");
    }
    for check in [
        "文字回读",
        "字符串齐全",
        "对象计数",
        "图片数",
        "机械 findings",
        "不能代替对照原图",
        "未比对对象与关系",
        "重建未完成",
        "视觉复核",
        "桌面编辑",
        "未执行",
        "不改成自动通过",
    ] {
        assert!(acceptance.contains(check), "comparison omits {check}");
    }
    assert!(
        !acceptance.contains("not_evaluated"),
        "SVG task prompt should not leak legacy internal enum name"
    );
}

#[test]
fn asset_bytes_are_attached_to_host_task_without_using_ids_as_paths() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    setup(path);
    let image = path.join("logo.png");
    png(&image);
    let asset = ops::asset_add(path, "../logo", &image, &[], "", "").unwrap();
    let id = start(path, 2);
    let task = ops::run_show(path, Some(id)).unwrap();
    let directory = Path::new(task["runs"][0]["pages"][0]["work"].as_str().unwrap());
    let attachments: Value =
        serde_json::from_slice(&std::fs::read(directory.join("attachments.json")).unwrap())
            .unwrap();
    assert_eq!(attachments[0]["id"], "../logo");
    assert_eq!(
        std::fs::read(directory.join(attachments[0]["file"].as_str().unwrap())).unwrap(),
        std::fs::read(&image).unwrap()
    );
    assert_eq!(
        asset["asset"]["file"],
        Store::open(path)
            .unwrap()
            .current()
            .unwrap()
            .deck
            .style
            .assets[0]
            .file
    );
}
#[test]
fn failed_svg_and_corrupt_bitmap_publish_no_artifact() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    setup(path);
    let broken = path.join("broken.svg");
    std::fs::write(&broken, "<svg viewBox='0 0 100 100'><script/></svg>").unwrap();
    let run = guarded_run(path, "svg", &["p1".into()], None).unwrap();
    let id = run["runs"][0]["id"].as_i64().unwrap();
    let err = ops::run_result(path, id, "p1", &broken).unwrap_err();
    assert_eq!(err.exit_code(), 2);
    assert_eq!(err.code(), "svg_subset");
    assert!(
        Store::open(path).unwrap().current().unwrap().deck.pages[0]
            .svg
            .is_none()
    );
    let bad = path.join("broken.png");
    std::fs::write(&bad, b"not a bitmap").unwrap();
    let id = start(path, 1);
    ops::run_call(path, id, "p1", false).unwrap();
    assert!(ops::run_result(path, id, "p1", &bad).is_err());
    assert!(
        Store::open(path).unwrap().current().unwrap().deck.pages[0]
            .image
            .is_none()
    );
}
#[test]
fn slow_old_build_finishing_after_fast_current_build_keeps_matching_export() {
    use std::{
        io::{BufRead, BufReader, Write},
        net::TcpListener,
        os::unix::fs::PermissionsExt,
        process::{Output, Stdio},
        sync::mpsc,
        thread,
        time::Duration,
    };

    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("project");
    setup(&path);
    put_available_build_font(&path);
    let family = available_font();
    let publish = |title: &str, notes: &str| {
        let mut store = Store::open(&path).unwrap();
        let mut snapshot = store.current().unwrap();
        snapshot.deck.pages[0].content.title = title.into();
        snapshot.deck.pages[0].notes = notes.into();
        let svg = format!(
            "<svg viewBox='0 0 1280 720'><text x='64' y='80' font-size='36' font-family=\"{family}\" data-atom-id='atom:p1:title'>{title}</text></svg>"
        );
        let file = store.add_file(svg.as_bytes(), "svg").unwrap();
        let basis = ops::basis("svg", &snapshot.deck, &snapshot.deck.pages[0]).unwrap();
        snapshot.deck.pages[0].svg = Some(deck::model::Artifact { file, basis });
        let tx = store.transaction().unwrap();
        let version =
            store::append(&tx, &mut snapshot.deck, "synthetic concurrent build input").unwrap();
        tx.commit().unwrap();
        version
    };
    let version_a = publish("Slow A", "Slow A notes");
    let python = std::env::var_os("DECK_TOOLS_PYTHON").expect("install deck-tools");
    let wrapper = temp.path().join("python-wrapper");
    let script = temp.path().join("delayed-build.py");
    std::fs::write(
        &wrapper,
        "#!/bin/sh\nexec \"$DECK_TEST_PYTHON\" \"$DECK_TEST_WRAPPER\" \"$@\"\n",
    )
    .unwrap();
    std::fs::set_permissions(&wrapper, std::fs::Permissions::from_mode(0o755)).unwrap();
    std::fs::write(
        &script,
        r#"import json, os, socket, sys
from pathlib import Path
assert sys.argv[1:5] == ['-P', '-m', 'deck_tools', 'build']
job = json.loads(Path(sys.argv[-1]).read_text())
host, port = os.environ['DECK_TEST_BARRIER'].split(':')
with socket.create_connection((host, int(port)), timeout=30) as channel:
    captured = {'title': job['pages'][0]['content']['title'], 'notes': job['pages'][0]['notes']}
    channel.sendall(json.dumps(captured).encode() + b'\n')
    assert channel.recv(1) == b'1'
# Delay the real tool invocation; do not replace its compilation or output.
os.execv(os.environ['DECK_TEST_PYTHON'], [os.environ['DECK_TEST_PYTHON'], *sys.argv[1:]])
"#,
    )
    .unwrap();
    let cli = || {
        let mut command = Command::new(env!("CARGO_BIN_EXE_deck"));
        command.arg("--project").arg(&path);
        command
    };
    let parsed = |output: Output| -> Value {
        assert!(
            output.status.success(),
            "{}",
            String::from_utf8_lossy(&output.stderr)
        );
        serde_json::from_slice(&output.stdout).unwrap()
    };
    let content = |build: &Value| -> Value {
        parsed(
            Command::new(&python)
                .args([
                    "-c",
                    "import json,sys,zipfile; from xml.etree import ElementTree as E; z=zipfile.ZipFile(sys.argv[1]); text=lambda name: ' '.join(n.text or '' for n in E.fromstring(z.read(name)).iter('{http://schemas.openxmlformats.org/drawingml/2006/main}t')); print(json.dumps({'slide':text('ppt/slides/slide1.xml'),'notes':text('ppt/notesSlides/notesSlide1.xml')}))",
                ])
                .arg(build["path"].as_str().unwrap())
                .output()
                .unwrap(),
        )
    };
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let address = listener.local_addr().unwrap().to_string();
    let (sender, receiver) = mpsc::channel();
    thread::spawn(move || sender.send(listener.accept().unwrap().0).unwrap());
    let mut slow = cli()
        .arg("build")
        .env("DECK_TOOLS_PYTHON", &wrapper)
        .env("DECK_TEST_PYTHON", &python)
        .env("DECK_TEST_WRAPPER", &script)
        .env("DECK_TEST_BARRIER", address)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    let mut barrier = receiver.recv_timeout(Duration::from_secs(30)).unwrap();
    barrier
        .set_read_timeout(Some(Duration::from_secs(30)))
        .unwrap();
    let mut captured = String::new();
    BufReader::new(&mut barrier)
        .read_line(&mut captured)
        .unwrap();
    assert_eq!(
        serde_json::from_str::<Value>(&captured).unwrap(),
        json!({"title":"Slow A", "notes":"Slow A notes"})
    );
    let version_b = publish("Fast B", "Fast B notes");
    let fast = parsed(cli().arg("build").output().unwrap());
    assert!(slow.try_wait().unwrap().is_none());
    assert_eq!(
        ops::build_detail(&path, fast["id"].as_i64().unwrap()).unwrap()["version_id"],
        version_b
    );
    let fast_content = content(&fast);
    assert_eq!(fast_content["slide"], "Fast B");
    assert!(
        fast_content["notes"]
            .as_str()
            .unwrap()
            .contains("Fast B notes")
    );

    barrier.write_all(b"1").unwrap();
    let late = parsed(slow.wait_with_output().unwrap());
    assert!(late["id"].as_i64().unwrap() > fast["id"].as_i64().unwrap());
    assert_eq!(
        ops::build_detail(&path, late["id"].as_i64().unwrap()).unwrap()["version_id"],
        version_a
    );
    let slow_content = content(&late);
    assert_eq!(slow_content["slide"], "Slow A");
    assert!(
        slow_content["notes"]
            .as_str()
            .unwrap()
            .contains("Slow A notes")
    );
    let exported = parsed(cli().args(["export", "pptx"]).output().unwrap());
    assert_eq!(exported["id"], fast["id"]);
    assert_eq!(exported["input_changed"], false);
    assert_eq!(content(&exported), fast_content);
    assert_eq!(
        std::fs::read(exported["path"].as_str().unwrap()).unwrap(),
        std::fs::read(fast["path"].as_str().unwrap()).unwrap()
    );
    assert_eq!(
        ops::workspace(&path).unwrap()["default_build"]["id"],
        fast["id"]
    );
    ops::restore(&path, version_a).unwrap();
    let restored = parsed(cli().args(["export", "pptx"]).output().unwrap());
    assert_eq!(restored["id"], late["id"]);
    assert_eq!(restored["input_changed"], false);
    assert_eq!(content(&restored), slow_content);
}

#[test]
fn build_and_export_warn_when_the_original_is_stale_but_the_page_was_readopted() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    setup(path);
    put_available_build_font(path);
    let mut store = Store::open(path).unwrap();
    let mut snapshot = store.current().unwrap();
    let image_path = path.join("original.png");
    png(&image_path);
    let image_file = store
        .add_file(&std::fs::read(&image_path).unwrap(), "png")
        .unwrap();
    let image_basis = ops::basis("image", &snapshot.deck, &snapshot.deck.pages[0]).unwrap();
    snapshot.deck.pages[0].image = Some(Artifact {
        file: image_file,
        basis: image_basis,
    });
    let family = available_font();
    let svg_text = format!(
        "<svg viewBox='0 0 1280 720'><text x='64' y='80' font-size='36' font-family=\"{family}\" data-atom-id='atom:p1:title'>Decision</text></svg>"
    );
    let svg = store.add_file(svg_text.as_bytes(), "svg").unwrap();
    let svg_basis = ops::basis("svg", &snapshot.deck, &snapshot.deck.pages[0]).unwrap();
    snapshot.deck.pages[0].svg = Some(Artifact {
        file: svg,
        basis: svg_basis,
    });
    let tx = store.transaction().unwrap();
    store::append(&tx, &mut snapshot.deck, "synthetic current artifacts").unwrap();
    tx.commit().unwrap();
    drop(store);
    edit(
        path,
        json!({"pages":[{"id":"p1","purpose":"目的已变，原图未重做"}]}),
    );
    let mut store = Store::open(path).unwrap();
    let mut deck = store.current().unwrap().deck;
    assert_ne!(
        deck.pages[0].image.as_ref().unwrap().basis,
        ops::basis("image", &deck, &deck.pages[0]).unwrap()
    );
    deck.pages[0].svg.as_mut().unwrap().basis = ops::basis("svg", &deck, &deck.pages[0]).unwrap();
    let tx = store.transaction().unwrap();
    store::append(&tx, &mut deck, "synthetic readopted page").unwrap();
    tx.commit().unwrap();
    drop(store);
    let built = ops::build(path).unwrap();
    let warning = json!([{
        "level": "warning",
        "code": "stale_image",
        "page_id": "p1",
        "message": "页面 p1 原图制作依据已变，请核对或重绘原图",
    }]);
    assert_eq!(built["stale_pages"], json!([]));
    assert_eq!(built["stale_images"], json!(["p1"]));
    assert_eq!(built["warnings"], warning);
    assert_eq!(built["findings"]["status"], "pass");
    let exported = ops::export_pptx(path).unwrap();
    assert_eq!(exported["stale_pages"], json!([]));
    assert_eq!(exported["stale_images"], json!(["p1"]));
    assert_eq!(exported["warnings"], warning);
    assert_eq!(exported["input_changed"], false);
}

#[test]
fn svg_build_uses_each_pages_assets_and_does_not_reuse_a_rebound_logo() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    setup(path);
    put_available_build_font(path);
    let image = path.join("logo.png");
    png(&image);
    ops::asset_add(path, "first", &image, &["p1".into()], "", "").unwrap();
    ops::asset_add(path, "second", &image, &["p2".into()], "", "").unwrap();
    let mut store = Store::open(path).unwrap();
    let mut deck = store.current().unwrap().deck;
    let family = available_font();
    for (i, logo) in ["first", "second"].iter().enumerate() {
        let page = &deck.pages[i];
        let svg = format!(
            r#"<svg viewBox="0 0 1280 720"><image href="{logo}" x="40" y="20" width="60" height="60"/><text x="140" y="80" font-size="36" font-family="{family}" data-atom-id="atom:{}:title">{}</text></svg>"#,
            page.id, page.content.title
        );
        deck.pages[i].svg = Some(Artifact {
            file: store.add_file(svg.as_bytes(), "svg").unwrap(),
            basis: ops::basis("svg", &deck, page).unwrap(),
        });
    }
    let tx = store.transaction().unwrap();
    let baseline = store::append(&tx, &mut deck, "Scoped SVGs").unwrap();
    tx.commit().unwrap();
    let built = ops::build(path).unwrap();
    assert_eq!(built["findings"]["status"], "pass");
    ops::asset_add(path, "first", &image, &["p2".into()], "", "").unwrap();
    let old = ops::export_pptx(path).unwrap();
    assert_eq!(old["path"], built["path"]);
    assert_eq!(old["input_changed"], true);
    assert!(ops::build(path).unwrap_err().to_string().contains("p1"));
    assert_eq!(ops::export_pptx(path).unwrap()["id"], old["id"]);
    ops::restore(path, baseline).unwrap();
    assert_eq!(ops::export_pptx(path).unwrap()["input_changed"], false);
}

#[test]
fn build_retains_notes_reports_missing_and_export_compares_inputs_after_restore() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    setup(path);
    put_available_build_font(path);
    let mut store = Store::open(path).unwrap();
    let mut snapshot = store.current().unwrap();
    let family = available_font();
    let svg_text = format!(
        "<svg viewBox='0 0 1280 720'><text x='64' y='80' font-size='36' font-family=\"{family}\" data-atom-id='atom:p1:title'>Decision</text></svg>"
    );
    let svg = store.add_file(svg_text.as_bytes(), "svg").unwrap();
    let basis = ops::basis("svg", &snapshot.deck, &snapshot.deck.pages[0]).unwrap();
    snapshot.deck.pages[0].svg = Some(deck::model::Artifact { file: svg, basis });
    snapshot.deck.pages[0].notes = "Speaker notes\n\nLast line\n".into();
    let tx = store.transaction().unwrap();
    let baseline = store::append(&tx, &mut snapshot.deck, "synthetic compiler fixture").unwrap();
    tx.commit().unwrap();
    let build = ops::build(path).unwrap();
    assert_eq!(build["missing_pages"], json!(["p2"]));
    assert!(Path::new(build["path"].as_str().unwrap()).is_file());
    assert_eq!(ops::export_pptx(path).unwrap()["input_changed"], false);
    edit(
        path,
        json!({"pages":[{"id":"p1","content":{"title":"Changed"}}]}),
    );
    let exported = ops::export_pptx(path).unwrap();
    assert_eq!(exported["input_changed"], false);
    assert_eq!(exported["stale_pages"], json!(["p1"]));
    edit(path, json!({"pages":[{"id":"p1","notes":"Changed notes"}]}));
    assert_eq!(ops::export_pptx(path).unwrap()["input_changed"], true);
    ops::restore(path, baseline).unwrap();
    assert_eq!(ops::export_pptx(path).unwrap()["input_changed"], false);
    for patch in [
        json!({"style":{"canvas":{"width_px":1440,"height_px":900,"slide_width_in":12.0,"slide_height_in":7.5}}}),
        json!({"style":{"fonts":["Changed Font"]}}),
    ] {
        edit(path, patch);
        assert_eq!(ops::export_pptx(path).unwrap()["input_changed"], true);
        ops::restore(path, baseline).unwrap();
        assert_eq!(ops::export_pptx(path).unwrap()["input_changed"], false);
    }
    let asset = path.join("logo.png");
    png(&asset);
    ops::asset_add(path, "logo", &asset, &[], "", "").unwrap();
    assert_eq!(ops::export_pptx(path).unwrap()["input_changed"], true);
    ops::restore(path, baseline).unwrap();
    assert_eq!(ops::export_pptx(path).unwrap()["input_changed"], false);
}
#[test]
fn version_one_database_keeps_versions_files_and_gains_delivery_tables() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    setup(path);
    let store = Store::open(path).unwrap();
    let file = store.add_file(b"retained", "txt").unwrap();
    let before = store.current().unwrap();
    store
        .connection
        .execute_batch(
            "DROP TABLE reviews; DROP TABLE run_pages; DROP TABLE runs; DROP TABLE builds; PRAGMA user_version=1;",
        )
        .unwrap();
    drop(store);
    let store = Store::open(path).unwrap();
    assert_eq!(store.current().unwrap().version, before.version);
    assert_eq!(store.current().unwrap().deck, before.deck);
    assert_eq!(
        std::fs::read(store.file(&file).unwrap()).unwrap(),
        b"retained"
    );
    assert_eq!(
        store
            .connection
            .pragma_query_value(None, "user_version", |r| r.get::<_, i64>(0))
            .unwrap(),
        6
    );
    start(path, 1);
}

#[test]
fn concurrent_open_migrates_the_old_database_only_once() {
    let temp = tempfile::tempdir().unwrap();
    setup(temp.path());
    let store = Store::open(temp.path()).unwrap();
    store
        .connection
        .execute_batch(
            "DROP TABLE reviews; DROP TABLE run_pages; DROP TABLE runs; DROP TABLE builds; PRAGMA user_version=1;",
        )
        .unwrap();
    drop(store);
    let barrier = std::sync::Arc::new(std::sync::Barrier::new(2));
    let threads: Vec<_> = (0..2)
        .map(|_| {
            let path = temp.path().to_path_buf();
            let barrier = barrier.clone();
            std::thread::spawn(move || {
                barrier.wait();
                Store::open(&path)
                    .unwrap()
                    .current()
                    .unwrap()
                    .deck
                    .pages
                    .len()
            })
        })
        .collect();
    for thread in threads {
        assert_eq!(thread.join().unwrap(), 2);
    }
}

#[test]
fn page_three_redo_and_notes_only_edits_preserve_other_pages_and_existing_build() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    ops::new(path, "合成三页方案".into()).unwrap();
    ops::put(
        path,
        1,
        serde_json::from_value(json!({
            "order":["p1","p2","p3"], "pages":[
                {"id":"p1","content":{"title":"Decision"}},
                {"id":"p2","content":{"title":"Decision"}},
                {"id":"p3","content":{"title":"Decision"}}
            ]
        }))
        .unwrap(),
    )
    .unwrap();
    put_available_build_font(path);
    allow_runs(path);
    let image = path.join("new.png");
    png(&image);
    let mut store = Store::open(path).unwrap();
    let mut snapshot = store.current().unwrap();
    let old_image = store
        .add_file(&std::fs::read(&image).unwrap(), "png")
        .unwrap();
    let preview = store
        .add_file(&std::fs::read(&image).unwrap(), "png")
        .unwrap();
    let family = available_font();
    for index in 0..3 {
        let basis = ops::basis("image", &snapshot.deck, &snapshot.deck.pages[index]).unwrap();
        snapshot.deck.pages[index].image = Some(deck::model::Artifact {
            file: old_image.clone(),
            basis,
        });
        let page = &snapshot.deck.pages[index];
        let svg = format!(
            "<svg viewBox='0 0 1280 720'><text x='64' y='80' font-size='36' font-family=\"{family}\" data-atom-id='atom:{}:title'>Decision</text></svg>",
            page.id
        );
        let file = store.add_file(svg.as_bytes(), "svg").unwrap();
        let basis = ops::basis("svg", &snapshot.deck, page).unwrap();
        snapshot.deck.pages[index].svg = Some(deck::model::Artifact { file, basis });
        snapshot.deck.pages[index].preview = Some(preview.clone());
    }
    let tx = store.transaction().unwrap();
    let baseline = store::append(&tx, &mut snapshot.deck, "synthetic three-page fixture").unwrap();
    tx.commit().unwrap();
    let build = ops::build(path).unwrap();
    let build_bytes = std::fs::read(build["path"].as_str().unwrap()).unwrap();
    let build_rows = || {
        let store = Store::open(path).unwrap();
        let mut query = store.connection.prepare("SELECT id,version_id,input_digest,pptx_file,findings_json,missing_pages,created_at FROM builds ORDER BY id").unwrap();
        query
            .query_map([], |row| {
                Ok((
                    row.get::<_, i64>(0)?,
                    row.get::<_, i64>(1)?,
                    (2..7)
                        .map(|i| row.get::<_, String>(i).unwrap())
                        .collect::<Vec<_>>(),
                ))
            })
            .unwrap()
            .collect::<std::result::Result<Vec<_>, _>>()
            .unwrap()
    };
    let original_builds = build_rows();
    let original_files: Vec<_> = std::fs::read_dir(path.join(".deck/files"))
        .unwrap()
        .map(|entry| {
            let file = entry.unwrap().path();
            let bytes = std::fs::read(&file).unwrap();
            (file, bytes)
        })
        .collect();
    let python = std::env::var_os("DECK_TOOLS_PYTHON").expect(
        "DECK_TOOLS_PYTHON must be set to this worktree's .venv/bin/python (see AGENTS.md §3)",
    );
    assert!(Command::new(python).args(["-c", "from PIL import Image; import sys; Image.new('RGB',(16,16),'navy').save(sys.argv[1])"]).arg(&image).status().unwrap().success());
    let run = guarded_run(path, "image", &["p3".into()], None).unwrap();
    let id = run["runs"][0]["id"].as_i64().unwrap();
    assert_eq!(run["runs"][0]["pages"].as_array().unwrap().len(), 1);
    assert_eq!(
        Store::open(path).unwrap().current().unwrap().version,
        baseline
    );
    ops::run_call(path, id, "p3", false).unwrap();
    let result = ops::run_result(path, id, "p3", &image).unwrap();
    assert_eq!(result["adopted"], true);
    let after = Store::open(path).unwrap().current().unwrap();
    let mut expected = snapshot.deck.clone();
    expected.pages[2].image.as_mut().unwrap().file = result["file"].as_str().unwrap().into();
    assert_eq!(after.deck, expected);
    assert_eq!(after.version, baseline + 1);
    let exported = ops::export_pptx(path).unwrap();
    assert_eq!(exported["input_changed"], false);
    assert_eq!(exported["missing_pages"], json!([]));
    assert_eq!(exported["stale_pages"], json!(["p3"]));
    assert_eq!(build_rows(), original_builds);
    assert_eq!(
        std::fs::read(exported["path"].as_str().unwrap()).unwrap(),
        build_bytes
    );

    // Isolate a notes-only edit from the intentional stale SVG after image redo.
    let restored = ops::restore(path, baseline).unwrap();
    assert_eq!(ops::export_pptx(path).unwrap()["input_changed"], false);
    let edited = ops::put(
        path,
        restored.version,
        serde_json::from_value(json!({"pages":[{"id":"p3","notes":"只改第三页讲稿"}]})).unwrap(),
    )
    .unwrap();
    let mut expected = snapshot.deck;
    expected.pages[2].notes = "只改第三页讲稿".into();
    assert_eq!(edited.deck, expected);
    let status = ops::export_pptx(path).unwrap();
    assert_eq!(status["input_changed"], true);
    assert_eq!(status["missing_pages"], json!([]));
    assert_eq!(status["stale_pages"], json!([]));
    assert_eq!(
        ops::artifact_status(&edited.deck).unwrap()["stale_images"],
        json!([])
    );
    assert_eq!(build_rows(), original_builds);
    assert_eq!(
        std::fs::read(status["path"].as_str().unwrap()).unwrap(),
        build_bytes
    );
    for (file, bytes) in original_files {
        assert_eq!(std::fs::read(file).unwrap(), bytes);
    }
}

#[test]
fn legacy_artifacts_keep_coverage_while_new_runs_include_purpose_and_layout() {
    use sha2::{Digest, Sha256};
    use std::os::unix::fs::PermissionsExt;
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    setup(path);
    edit(
        path,
        json!({"pages":[{"id":"p1","content":{"title":"增长","body_blocks":[{"type":"paragraph","id":"a1","text":"预期增长 10%"}]}}]}),
    );
    let image = path.join("original.png");
    png(&image);
    let image_run = start(path, 1);
    ops::run_call(path, image_run, "p1", false).unwrap();
    assert_eq!(
        ops::run_result(path, image_run, "p1", &image).unwrap()["adopted"],
        true
    );
    let mut store = Store::open(path).unwrap();
    let mut snapshot = store.current().unwrap();
    let svg_file = store
        .add_file(b"<svg viewBox='0 0 1280 720'/>", "svg")
        .unwrap();
    // Seed the pre-cut persisted formula to detect accidental hash migrations.
    for index in 0..snapshot.deck.pages.len() {
        let page = &snapshot.deck.pages[index];
        let legacy_inputs = json!([
            page.content,
            page.image.as_ref().map(|image| &image.file),
            snapshot.deck.style
        ]);
        snapshot.deck.pages[index].svg = Some(deck::model::Artifact {
            file: svg_file.clone(),
            basis: lower_hex(Sha256::digest(serde_json::to_vec(&legacy_inputs).unwrap())),
        });
    }
    let tx = store.transaction().unwrap();
    store::append(&tx, &mut snapshot.deck, "synthetic legacy SVG bases").unwrap();
    tx.commit().unwrap();
    let wrapper = temp.path().join("python-wrapper");
    let script = temp.path().join("tool.py");
    std::fs::write(
        &wrapper,
        "#!/bin/sh\nexec /usr/bin/python3 \"$DECK_TEST_WRAPPER\" \"$@\"\n",
    )
    .unwrap();
    std::fs::set_permissions(&wrapper, std::fs::Permissions::from_mode(0o755)).unwrap();
    std::fs::write(
        &script,
        r#"import sys
if sys.argv[-2] == "atoms":
    print("[]")
else:
    print("unexpected", sys.argv[-2], file=sys.stderr)
    raise SystemExit(1)
"#,
    )
    .unwrap();
    allow_runs(path);
    let started = Command::new(env!("CARGO_BIN_EXE_deck"))
        .arg("--project")
        .arg(path)
        .args(["run", "start", "svg", "--pages", "p1,p2"])
        .env("DECK_TOOLS_PYTHON", &wrapper)
        .env("DECK_TEST_WRAPPER", &script)
        .output()
        .unwrap();
    assert!(
        started.status.success(),
        "{}",
        String::from_utf8_lossy(&started.stderr)
    );
    let page = |kind: &str, id: &str| {
        let workspace = ops::workspace(path).unwrap();
        let run = workspace["runs"]
            .as_array()
            .unwrap()
            .iter()
            .find(|run| run["kind"] == kind)
            .unwrap()
            .clone();
        let page = run["pages"]
            .as_array()
            .unwrap()
            .iter()
            .find(|page| page["page_id"] == id)
            .unwrap()
            .clone();
        (workspace["version"].clone(), page)
    };
    let (version, svg) = page("svg", "p1");
    let svg_basis = svg["current_basis"]
        .as_str()
        .expect("current_basis")
        .to_string();
    assert_eq!(svg["basis_changed"], false);
    guarded_run(path, "image", &["p1".into(), "p2".into()], None).unwrap();
    let (_, image) = page("image", "p1");
    let image_basis = image["current_basis"]
        .as_str()
        .expect("current_basis")
        .to_string();
    let assert_artifacts = |svg_stale: Value, image_stale: Value| {
        let status = ops::workspace(path).unwrap()["artifact_status"].clone();
        assert_eq!(status["stale_pages"], svg_stale);
        assert_eq!(status["stale_images"], image_stale);
    };
    assert_artifacts(json!([]), json!([]));
    edit(path, json!({"pages":[{"id":"p2","notes":"另一页讲稿"}]}));
    let (after_other, svg) = page("svg", "p1");
    assert_ne!(after_other, version);
    assert_eq!(svg["current_basis"], svg_basis);
    assert_eq!(svg["basis_changed"], false);
    assert_eq!(page("image", "p1").1["basis_changed"], false);
    assert_artifacts(json!([]), json!([]));
    edit(path, json!({"pages":[{"id":"p1","notes":"只改本页讲稿"}]}));
    let (_, svg) = page("svg", "p1");
    assert_eq!(svg["current_basis"], svg_basis);
    assert_eq!(svg["basis_changed"], false);
    let (_, image) = page("image", "p1");
    assert_eq!(image["current_basis"], image_basis);
    assert_eq!(image["basis_changed"], false);
    assert_artifacts(json!([]), json!([]));

    // New tasks include purpose and layout even without an original image.
    let (_, svg) = page("svg", "p2");
    let no_image_basis = svg["current_basis"].clone();
    edit(
        path,
        json!({"pages":[{"id":"p2","layout":"左侧说明，右侧结论","purpose":"查阅下一步"}]}),
    );
    let (_, svg) = page("svg", "p2");
    assert_ne!(svg["current_basis"], no_image_basis);
    assert_eq!(svg["basis_changed"], true);
    assert_artifacts(json!([]), json!([]));

    edit(path, json!({"pages":[{"id":"p1","layout":"改为两栏"}]}));
    let (_, image) = page("image", "p1");
    let (_, svg) = page("svg", "p1");
    assert_ne!(image["current_basis"], image_basis);
    assert_eq!(image["basis_changed"], true);
    assert_ne!(svg["current_basis"], svg_basis);
    assert_eq!(svg["basis_changed"], true);
    assert_artifacts(json!([]), json!(["p1"]));

    edit(path, json!({"pages":[{"id":"p1","layout":"左右分栏"}]}));
    assert_eq!(page("svg", "p1").1["basis_changed"], false);
    assert_artifacts(json!([]), json!([]));
    edit(
        path,
        json!({"pages":[{"id":"p1","purpose":"评估增长预期"}]}),
    );
    let (_, image) = page("image", "p1");
    let (_, svg) = page("svg", "p1");
    assert_ne!(image["current_basis"], image_basis);
    assert_eq!(image["basis_changed"], true);
    assert_ne!(svg["current_basis"], svg_basis);
    assert_eq!(svg["basis_changed"], true);
    assert_artifacts(json!([]), json!(["p1"]));

    edit(path, json!({"pages":[{"id":"p1","purpose":"说明 p1"}]}));
    assert_artifacts(json!([]), json!([]));
    edit(
        path,
        json!({"pages":[{"id":"p1","content":{"title":"增长","body_blocks":[{"type":"paragraph","id":"a1","text":"预期增长 5%"}]}}]}),
    );
    let (_, svg) = page("svg", "p1");
    assert_ne!(svg["current_basis"], svg_basis);
    assert_eq!(svg["basis_changed"], true);
    assert_artifacts(json!(["p1"]), json!(["p1"]));
}

#[test]
fn image_tasks_inline_shared_rules_without_competing_defaults_or_rewriting_author_text() {
    for (width, height, physical_width, palette) in [
        (1280, 720, 13.333, vec![]),
        (2560, 1440, 13.333, vec!["#123456"]),
        (1000, 1000, 7.5, vec!["#123456", "#ffffff"]),
    ] {
        let temp = tempfile::tempdir().unwrap();
        let path = temp.path();
        setup(path);
        let mut style = ops::get(path, None).unwrap()["deck"]["style"].clone();
        style["canvas"] = json!({"width_px":width,"height_px":height,"slide_width_in":physical_width,"slide_height_in":7.5});
        style["palette"] = json!(palette);
        style["fonts"] = json!(["BrandFont"]);
        let text = "作者正文保留 #164267、1280×720 和 Noto Sans CJK SC";
        edit(
            path,
            json!({"style":style,"pages":[{"id":"p1","content":{"title":text}}]}),
        );
        let run = guarded_run(path, "image", &["p1".into()], None).unwrap();
        let directory = Path::new(run["runs"][0]["pages"][0]["work"].as_str().unwrap());
        let original_task = std::fs::read(directory.join("task.md")).unwrap();
        let prompt = String::from_utf8(original_task.clone()).unwrap();
        let rules = include_str!("../../deck-skill/references/design-system.md");
        assert!(prompt.contains(rules));
        let saved = ops::get(path, None).unwrap();
        assert!(
            prompt.contains(
                saved["deck"]["pages"][0]["content"]["title"]
                    .as_str()
                    .unwrap()
            )
        );
        assert!(prompt.contains("BrandFont"));
        let guidance = prompt.split("## 可见文字").next().unwrap();
        for default in ["#164267", "Noto Sans CJK SC", "deck doctor", "deck put"] {
            assert!(
                !guidance.contains(default),
                "unrelated default in guidance: {default}"
            );
        }
        assert_eq!(ops::get(path, None).unwrap()["deck"]["style"], style);
        ops::run_cancel(path, run["runs"][0]["id"].as_i64().unwrap()).unwrap();
        guarded_run(path, "image", &["p1".into()], None).unwrap();
        assert_eq!(
            std::fs::read(directory.join("task.md")).unwrap(),
            original_task
        );
    }
}

#[test]
fn image_keeps_author_headings_without_adding_markdown_group_titles() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    setup(path);
    edit(
        path,
        json!({"pages":[{"id":"p1","content":{
            "title":"分派规则",
            "body_blocks":[{"type":"bullets","heading":"标签","items":[{"text":"工单状态"}]}],
            "labels":[{"text":"待办","children":[{"text":"待调度"}]}],
            "callouts":[{"text":"当天复核"}],
            "footnotes":[{"text":"以值班记录为准"}]
        }}]}),
    );
    let task = guarded_run(path, "image", &["p1".into()], None).unwrap();
    let work = Path::new(task["runs"][0]["pages"][0]["work"].as_str().unwrap());
    let prompt = std::fs::read_to_string(work.join("task.md")).unwrap();
    let visible = prompt.split_once("## 可见文字").unwrap().1;
    let (markdown, _) = ops::export_markdown(path).unwrap();
    for text in ["工单状态", "待办", "待调度", "当天复核", "以值班记录为准"] {
        assert_eq!(visible.matches(text).count(), 1, "{text}");
        assert!(markdown.contains(text));
    }
    for (title, authored) in [("标签", 1), ("补充", 0), ("脚注", 0)] {
        let heading = format!("**{title}**");
        assert_eq!(visible.matches(&heading).count(), authored, "{title}");
        assert_eq!(markdown.matches(&heading).count(), authored + 1, "{title}");
    }
}

#[test]
fn draft_gap_marks_stay_on_the_page_and_the_todo_field_stays_off_the_prompt() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    setup(path);
    edit(
        path,
        json!({
            "pages":[{
                "id":"p1",
                "content":{
                    "title":"先核对口径",
                    "body_blocks":[{"type":"paragraph","text":"待补：需披露口径与年份"}]
                },
                "todo":["只记在待办里的维护安排"],
                "notes":"讲稿里的缺口说明"
            }]
        }),
    );
    let image_run = guarded_run(path, "image", &["p1".into()], None).unwrap();
    let image_work = Path::new(image_run["runs"][0]["pages"][0]["work"].as_str().unwrap());
    let image = std::fs::read_to_string(image_work.join("task.md")).unwrap();
    let visible = image.split("## 可见文字").nth(1).unwrap();
    assert!(visible.contains("待补：需披露口径与年份"));
    assert!(visible.contains("先核对口径"));
    assert!(!image.contains("只记在待办里的维护安排"));
    assert!(!image.contains("讲稿里的缺口说明"));

    let svg_run = guarded_run(path, "svg", &["p1".into()], None).unwrap();
    let svg_work = Path::new(svg_run["runs"][0]["pages"][0]["work"].as_str().unwrap());
    let svg = std::fs::read_to_string(svg_work.join("task.md")).unwrap();
    let content: Value =
        serde_json::from_str(&std::fs::read_to_string(svg_work.join("content.json")).unwrap())
            .unwrap();
    assert_eq!(content["body_blocks"][0]["text"], "待补：需披露口径与年份");
    assert!(!svg.contains("只记在待办里的维护安排"));
    assert!(!svg.contains("讲稿里的缺口说明"));
}

#[test]
fn workspace_reads_legacy_svg_v2_imported_and_unreadable_basis_without_failing() {
    use sha2::{Digest, Sha256};

    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    setup(path);
    edit(
        path,
        json!({
            "order": ["p1", "p2"],
            "pages": [
                {"id": "p1", "purpose": "第一页目的", "layout": "左图右文", "content": {"title": "第一页"}},
                {"id": "p2", "purpose": "第二页目的", "layout": "上下分栏", "content": {"title": "第二页"}}
            ]
        }),
    );

    let mut store = store::Store::open(path).unwrap();
    let mut snapshot = store.current().unwrap();
    let legacy_bare_image = lower_hex(Sha256::digest(
        serde_json::to_vec(&json!([
            snapshot.deck.pages[0].content,
            snapshot.deck.pages[0].layout,
            snapshot.deck.pages[0].purpose,
            snapshot.deck.style
        ]))
        .unwrap(),
    ));
    snapshot.deck.pages[0].image = Some(deck::model::Artifact {
        file: "legacy-img.png".into(),
        basis: legacy_bare_image.clone(),
    });
    let legacy_svg_v2 = format!(
        "svg-v2:{}",
        lower_hex(Sha256::digest(
            serde_json::to_vec(&json!([
                snapshot.deck.pages[0].content,
                snapshot.deck.pages[0].purpose,
                snapshot.deck.pages[0].layout,
                snapshot.deck.pages[0].image.as_ref().map(|i| &i.file),
                snapshot.deck.style
            ]))
            .unwrap()
        ))
    );
    let svg_v3 = ops::basis("svg", &snapshot.deck, &snapshot.deck.pages[1]).unwrap();
    assert!(svg_v3.starts_with("svg-v3:"));

    snapshot.deck.pages[0].svg = Some(deck::model::Artifact {
        file: "legacy-v2.svg".into(),
        basis: legacy_svg_v2.clone(),
    });
    snapshot.deck.pages[1].svg = Some(deck::model::Artifact {
        file: "corrupt-basis.svg".into(),
        basis: "svg-v99:not-a-known-prefix".into(),
    });
    let tx = store.transaction().unwrap();
    store::append(&tx, &mut snapshot.deck, "mixed basis fixture").unwrap();
    tx.execute(
        "INSERT INTO runs(id, kind, status, max_calls, calls_used) VALUES (91, 'svg', 'open', NULL, 0)",
        [],
    )
    .unwrap();
    tx.execute(
        "INSERT INTO run_pages(run_id, page_id, basis, status) VALUES (91, 'p1', ?, 'pending')",
        [&legacy_svg_v2],
    )
    .unwrap();
    tx.execute(
        "INSERT INTO run_pages(run_id, page_id, basis, status) VALUES (91, 'p2', 'svg-v99:corrupt', 'unadopted')",
        [],
    )
    .unwrap();
    tx.commit().unwrap();

    let workspace = ops::workspace(path).unwrap();
    // Legacy bare image + svg-v2 on p1 stay fresh; unreadable basis on p2 marks stale without crashing.
    assert_eq!(workspace["artifact_status"]["stale_images"], json!([]));
    assert_eq!(workspace["artifact_status"]["stale_pages"], json!(["p2"]));
    assert_eq!(
        workspace["artifact_status"]["incomplete_basis_pages"],
        json!(["p2"])
    );
    let run = workspace["runs"]
        .as_array()
        .unwrap()
        .iter()
        .find(|row| row["id"] == 91)
        .unwrap();
    let p1 = &run["pages"][0];
    let p2 = &run["pages"][1];
    assert_eq!(p1["basis_changed"], false);
    assert_eq!(p1["basis_unreadable"], false);
    assert_eq!(p1["basis_incomplete"], false);
    assert_eq!(p2["basis_changed"], true);
    assert_eq!(p2["basis_unreadable"], true);
    assert!(p2["current_basis"].is_null());
}

#[test]
fn run_call_rejects_changed_basis_without_incrementing_calls_used() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    setup(path);
    let id = start(path, 2);
    edit(
        path,
        json!({"pages":[{"id":"p1","content":{"title":"启动后已修改标题"}}]}),
    );

    let err = ops::run_call(path, id, "p1", false).unwrap_err();
    assert_eq!(err.exit_code(), 2);
    assert!(err.to_string().contains("依据"), "{err}");

    let shown = ops::run_show(path, Some(id)).unwrap();
    assert_eq!(shown["runs"][0]["calls_used"], 0);
    assert_eq!(shown["runs"][0]["pages"][0]["status"], "pending");
}

#[test]
fn concurrent_run_call_respects_max_calls_barrier() {
    use std::sync::{Arc, Barrier};

    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().to_path_buf();
    setup(&path);
    edit(
        &path,
        json!({
            "order": ["p1", "p2", "p3"],
            "pages": [
                {"id": "p1", "purpose": "页一", "layout": "单栏", "kind": "explanation", "content": {"title": "页一"}},
                {"id": "p2", "purpose": "页二", "layout": "单栏", "kind": "explanation", "content": {"title": "页二"}},
                {"id": "p3", "purpose": "页三", "layout": "单栏", "kind": "explanation", "content": {"title": "页三"}}
            ]
        }),
    );
    let id = guarded_run(
        &path,
        "image",
        &["p1".into(), "p2".into(), "p3".into()],
        Some(2),
    )
    .unwrap()["runs"][0]["id"]
        .as_i64()
        .unwrap();

    let pages = ["p1", "p2", "p3", "p1", "p2", "p3"];
    let barrier = Arc::new(Barrier::new(pages.len()));
    let handles: Vec<_> = pages
        .into_iter()
        .map(|page| {
            let path = path.clone();
            let barrier = Arc::clone(&barrier);
            std::thread::spawn(move || {
                barrier.wait();
                ops::run_call(&path, id, page, true)
            })
        })
        .collect();
    let successes = handles
        .into_iter()
        .map(|h| h.join().unwrap())
        .filter(Result::is_ok)
        .count();
    assert_eq!(successes, 2);
    let shown = ops::run_show(&path, Some(id)).unwrap();
    assert_eq!(shown["runs"][0]["calls_used"], 2);
}

#[test]
fn historical_build_warnings_only_use_native_pages_selected_in_that_build() {
    let temp = tempfile::tempdir().unwrap();
    ops::new(temp.path(), "历史构建".into()).unwrap();
    edit(
        temp.path(),
        json!({"order":["p1","p2","p3"],"pages":[{"id":"p1"},{"id":"p2"},{"id":"p3"}]}),
    );
    let mut store = Store::open(temp.path()).unwrap();
    let mut deck = store.current().unwrap().deck;
    let png = store.add_file(b"preview", "png").unwrap();
    let pptx = store
        .add_file(b"synthetic build selection", "pptx")
        .unwrap();
    let svg = store.add_file(b"<svg/>", "svg").unwrap();
    for index in 0..3 {
        let id = &deck.pages[index].id;
        let file = store.add_file(&serde_json::to_vec(&json!({
            "plan":{"ops":[{"op":"text","atom_id":format!("atom:{id}:title"),"bbox":[40,30,500,48]}]},
            "assets":[],"render_png":png,"note":"对照"
        })).unwrap(), "native.json").unwrap();
        let basis = ops::basis("native", &deck, &deck.pages[index]).unwrap();
        deck.pages[index].native = Some(Artifact { file, basis });
    }
    let tx = store.transaction().unwrap();
    let version = store::append(&tx, &mut deck, "原生构建来源").unwrap();
    tx.execute("INSERT INTO builds(version_id,input_digest,pptx_file,findings_json,missing_pages) VALUES (?,'synthetic',?,'{\"status\":\"pass\",\"findings\":[]}','[]')", rusqlite::params![version, pptx]).unwrap();
    tx.commit().unwrap();
    let mut empty = deck.clone();
    empty.pages.clear();
    let tx = store.transaction().unwrap();
    store::append(&tx, &mut empty, "移除当前页").unwrap();
    tx.commit().unwrap();
    for report in [
        ops::build_detail(temp.path(), 1).unwrap(),
        ops::export_pptx(temp.path()).unwrap(),
    ] {
        assert_eq!(report["build_mode"], "native");
        assert_eq!(report["warnings"].as_array().unwrap().len(), 3);
    }
    let basis = ops::basis("svg", &deck, &deck.pages[2]).unwrap();
    deck.pages[2].native.as_mut().unwrap().basis = format!("svg-v3:{}", "0".repeat(64));
    deck.pages[2].svg = Some(Artifact { file: svg, basis });
    let tx = store.transaction().unwrap();
    let version = store::append(&tx, &mut deck, "混合构建来源").unwrap();
    tx.execute("INSERT INTO builds(version_id,input_digest,pptx_file,findings_json,missing_pages) VALUES (?,'synthetic',?,'{\"status\":\"pass\",\"findings\":[]}','[]')", rusqlite::params![version, pptx]).unwrap();
    tx.commit().unwrap();
    deck.pages[2].svg = None;
    let tx = store.transaction().unwrap();
    store::append(&tx, &mut deck, "当前改用原生").unwrap();
    tx.commit().unwrap();
    for report in [
        ops::build_detail(temp.path(), 2).unwrap(),
        ops::export_pptx(temp.path()).unwrap(),
    ] {
        assert_eq!(report["build_mode"], "mixed");
        assert_eq!(report["warnings"], json!([]));
    }
}
