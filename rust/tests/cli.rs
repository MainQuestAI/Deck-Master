use serde_json::{Value, json};
use std::path::Path;
use std::process::{Command, Output};

fn command(path: &Path, args: &[&str]) -> Output {
    Command::new(env!("CARGO_BIN_EXE_deck"))
        .arg("--project")
        .arg(path)
        .args(args)
        .output()
        .unwrap()
}

#[test]
fn put_help_example_saves_a_new_project_and_can_start_production() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    let output = command(path, &["put", "--help"]);
    assert!(output.status.success());
    let help = String::from_utf8(output.stdout).unwrap();
    let start = help.find("\n{").unwrap();
    let end = help.rfind('}').unwrap();
    let file = path.join("patch.json");
    std::fs::write(&file, &help[start..=end]).unwrap();
    let created = output_json(command(path, &["new"]));
    let saved = output_json(command(
        path,
        &[
            "put",
            "--base",
            &created["version"].to_string(),
            file.to_str().unwrap(),
        ],
    ));
    let exported = command(path, &["export", "md"]);
    assert!(exported.status.success());
    let manuscript = String::from_utf8(exported.stdout).unwrap();
    for field in [
        &saved["deck"]["brief"]["constraints"][0],
        &saved["deck"]["framing"]["facts"][0],
    ] {
        let text = field.as_str().unwrap();
        assert!(!text.trim().is_empty());
        assert!(manuscript.contains(text));
    }
    let ids = saved["deck"]["pages"]
        .as_array()
        .unwrap()
        .iter()
        .map(|page| page["id"].as_str().unwrap())
        .collect::<Vec<_>>()
        .join(",");
    let started = output_json(command(path, &["run", "start", "image", "--pages", &ids]));
    assert_eq!(started["runs"][0]["pages"].as_array().unwrap().len(), 2);
}

#[test]
fn put_identifies_the_unwritten_patch_and_can_retry_the_same_version() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    let created = output_json(command(path, &["new"]));
    let base = created["version"].to_string();
    let file = path.join("方案 首稿.json");
    let input = file.to_str().unwrap();
    let args = ["--error-format", "json", "put", "--base", &base, input];
    let failed = command(path, &args);
    assert_eq!(failed.status.code(), Some(2));
    let error: Value = serde_json::from_slice(&failed.stderr).unwrap();
    assert_eq!(error["code"], "io");
    assert!(error["message"].as_str().unwrap().contains(input));
    assert_eq!(
        output_json(command(path, &["get"]))["version"],
        created["version"]
    );

    std::fs::write(&file, json!({"brief":{"title":"周末试行"}}).to_string()).unwrap();
    let saved = output_json(command(path, &args));
    assert_eq!(saved["deck"]["brief"]["title"], "周末试行");
}

#[test]
fn put_locates_the_invalid_block_in_a_multi_page_patch() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    let created = output_json(command(path, &["new"]));
    let file = path.join("patch.json");
    let patch = json!({
        "order": ["p1", "p2"],
        "pages": [
            {"id": "p1", "kind": "judgment", "content": {"title": "试行错峰排班"}},
            {"id": "p2", "kind": "explanation", "content": {"body_blocks": [
                {"type": "paragraph", "text": "午间排队最久。"},
                {"type": "bullets", "text": "记录等待时间。"}
            ]}}
        ]
    });
    std::fs::write(&file, patch.to_string()).unwrap();
    let output = command(
        path,
        &[
            "--error-format",
            "json",
            "put",
            "--base",
            &created["version"].to_string(),
            file.to_str().unwrap(),
        ],
    );
    assert_eq!(output.status.code(), Some(2));
    let error: Value = serde_json::from_slice(&output.stderr).unwrap();
    assert_eq!(error["code"], "input");
    let message = error["message"].as_str().unwrap();
    assert!(
        message.contains("pages[1].content.body_blocks[1]"),
        "{message}"
    );
    assert!(message.contains("text") && message.contains("items"));
    assert_eq!(
        output_json(command(path, &["get"]))["version"],
        created["version"]
    );
}

fn put_frame(path: &Path, base: &str, title: &str) {
    let file = path.join(format!("frame-{base}.json"));
    std::fs::write(
        &file,
        json!({
            "brief": {
                "title": title,
                "audience": "业务负责人",
                "decision": "是否采用该方案",
                "concerns": ["成本是否可控"],
                "narrator": {"role": "项目负责人", "tone": "直接说明判断"}
            },
            "framing": {"storyline": ["先说明问题，再给出判断"]}
        })
        .to_string(),
    )
    .unwrap();
    let framed = output_json(command(
        path,
        &["put", "--base", base, file.to_str().unwrap()],
    ));
    let pages: Vec<Value> = framed["deck"]["pages"]
        .as_array()
        .unwrap()
        .iter()
        .filter(|page| page["kind"].as_str().unwrap_or("").trim().is_empty())
        .map(|page| json!({"id": page["id"], "kind": "explanation"}))
        .collect();
    if pages.is_empty() {
        return;
    }
    let kinds = path.join(format!("kinds-{base}.json"));
    std::fs::write(&kinds, json!({"pages": pages}).to_string()).unwrap();
    output_json(command(
        path,
        &[
            "put",
            "--base",
            &framed["version"].to_string(),
            kinds.to_str().unwrap(),
        ],
    ));
}

fn output_json(output: Output) -> Value {
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    serde_json::from_slice(&output.stdout).unwrap()
}

#[test]
fn serve_rejects_project_option_before_or_after_subcommand() {
    let without_option = Command::new(env!("CARGO_BIN_EXE_deck"))
        .args(["serve", "synthetic"])
        .output()
        .unwrap();
    for args in [
        ["serve", "synthetic", "--project", "other"],
        ["--project", "other", "serve", "synthetic"],
    ] {
        let output = Command::new(env!("CARGO_BIN_EXE_deck"))
            .args(args)
            .output()
            .unwrap();
        assert_eq!(output.status.code(), Some(2));
        assert!(output.stdout.is_empty());
        assert!(!output.stderr.is_empty());
        assert_ne!(output.stderr, without_option.stderr);
    }
}

#[test]
fn cli_partial_edit_conflict_and_markdown_export() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    output_json(command(
        path,
        &["new", path.to_str().unwrap(), "--title", "合成演示"],
    ));
    let input = path.join("input.json");
    std::fs::write(
        &input,
        json!({"order":["p1"],"pages":[{"id":"p1","notes":"第一稿"}]}).to_string(),
    )
    .unwrap();
    output_json(command(
        path,
        &["put", "--base", "1", input.to_str().unwrap()],
    ));
    let mut partial = output_json(command(path, &["get", "--pages", "p1"]));
    // writing_brief, outline, and gap_list are derived. A get envelope that still contains them is rejected.
    partial.as_object_mut().unwrap().remove("writing_brief");
    partial.as_object_mut().unwrap().remove("outline");
    partial.as_object_mut().unwrap().remove("gap_list");
    partial["deck"]["pages"][0]["notes"] = json!("新讲稿");
    std::fs::write(&input, partial.to_string()).unwrap();
    let saved = output_json(command(
        path,
        &["put", "--base", "2", input.to_str().unwrap()],
    ));
    assert_eq!(saved["version"], 3);
    let retry = output_json(command(
        path,
        &["put", "--base", "2", input.to_str().unwrap()],
    ));
    assert_eq!(retry["version"], 3);
    partial["deck"]["pages"][0]["notes"] = json!("冲突稿");
    std::fs::write(&input, partial.to_string()).unwrap();
    assert_eq!(
        command(path, &["put", "--base", "2", input.to_str().unwrap()])
            .status
            .code(),
        Some(5)
    );
    let exported = command(path, &["export", "md"]);
    assert!(exported.status.success());
    assert!(
        String::from_utf8(exported.stdout)
            .unwrap()
            .contains("新讲稿")
    );
    assert_eq!(output_json(command(path, &["restore", "2"]))["version"], 4);
    assert_eq!(
        output_json(command(path, &["show"]))["history"]
            .as_array()
            .unwrap()
            .len(),
        4
    );
}

#[test]
fn new_deck_defaults_reach_image_task_without_putting_style() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    output_json(command(path, &["new", path.to_str().unwrap()]));
    let created = output_json(command(path, &["get"]));
    assert_eq!(
        created["deck"]["style"]["palette"],
        json!(["#164267", "#F5F7FA", "#D97706"])
    );
    assert_eq!(
        created["deck"]["style"]["fonts"],
        json!(["Noto Sans CJK SC"])
    );
    let input = path.join("page.json");
    std::fs::write(
        &input,
        json!({"order":["p1"],"pages":[{
            "id":"p1",
            "purpose":"看清校验与执行的先后。",
            "layout":"主图从左向右连接校验与执行；校验通过后进入执行。",
            "content":{
                "title":"校验通过后才进入执行",
                "body_blocks":[{"type":"paragraph","text":"校验通过后进入执行。"}]
            }
        }]})
        .to_string(),
    )
    .unwrap();
    output_json(command(
        path,
        &["put", "--base", "1", input.to_str().unwrap()],
    ));
    put_frame(path, "2", "");
    let run = output_json(command(path, &["run", "start", "image", "--pages", "p1"]));
    let work = Path::new(run["runs"][0]["pages"][0]["work"].as_str().unwrap());
    let task = std::fs::read_to_string(work.join("task.md")).unwrap();
    for text in ["#164267", "#F5F7FA", "#D97706", "Noto Sans CJK SC"] {
        assert!(task.contains(text), "image task omits default style {text}");
    }
}

#[test]
fn lookup_page_table_survives_readable_export() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    output_json(command(path, &["new", path.to_str().unwrap()]));
    let input = path.join("input.json");
    std::fs::write(&input, include_str!("fixtures/lookup-page.json")).unwrap();
    output_json(command(
        path,
        &["put", "--base", "1", input.to_str().unwrap()],
    ));
    let exported = command(path, &["export", "md"]);
    assert!(
        exported.status.success(),
        "{}",
        String::from_utf8_lossy(&exported.stderr)
    );
    let markdown = String::from_utf8(exported.stdout).unwrap();
    let table = "| 要求 | 响应要点 | 展开位置 |\n\
| --- | --- | --- |\n\
| 异常记录 | 拟记录失败原因 | 异常处理章节 |\n\
| 结果导出 | 拟支持按任务导出 | 导出说明章节 |\n\n\
拟议响应不表示已经交付。\n";
    assert!(
        markdown.contains(table),
        "readable export loses lookup rows"
    );
}

#[test]
fn planned_page_survives_image_task_and_readable_export() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    output_json(command(
        path,
        &["new", path.to_str().unwrap(), "--title", "合成任务方案"],
    ));
    let fixture = include_str!("fixtures/page-planning.json");
    let input = path.join("input.json");
    std::fs::write(&input, fixture).unwrap();
    output_json(command(
        path,
        &["put", "--base", "1", input.to_str().unwrap()],
    ));
    put_frame(path, "2", "合成任务方案");
    let expected: Value = serde_json::from_str(fixture).unwrap();
    let page = &expected["pages"][0];
    let run = output_json(command(
        path,
        &["run", "start", "image", "--pages", "p1", "--max-calls", "1"],
    ));
    let work = Path::new(run["runs"][0]["pages"][0]["work"].as_str().unwrap());
    let task = std::fs::read_to_string(work.join("task.md")).unwrap();
    let exported = command(path, &["export", "md"]);
    assert!(
        exported.status.success(),
        "{}",
        String::from_utf8_lossy(&exported.stderr)
    );
    let markdown = String::from_utf8(exported.stdout).unwrap();
    for text in [
        page["content"]["title"].as_str().unwrap(),
        page["purpose"].as_str().unwrap(),
        page["layout"].as_str().unwrap(),
    ] {
        assert!(task.contains(text), "image task omits {text}");
        assert!(markdown.contains(text), "readable export omits {text}");
    }
    for field in ["palette", "fonts"] {
        for value in expected["style"][field].as_array().unwrap() {
            let text = value.as_str().unwrap();
            assert!(task.contains(text), "image task omits style {text}");
        }
    }
    assert!(markdown.contains(&format!(
        "**本页目的**：{}",
        page["purpose"].as_str().unwrap()
    )));
    assert!(markdown.contains(&format!("**布局**：{}", page["layout"].as_str().unwrap())));
    // Verify body hierarchy separately so facts mentioned in layout cannot hide lost body blocks.
    let body = "**状态与分支**\n\n\
- 校验通过后，有执行空位的任务进入执行，无空位的任务进入排队。\n\
- 空位释放后，排队任务进入执行。\n\
- 执行后分为互斥的两种结果：\n  - 成功：记录输出。\n  - 失败：记录原因。\n\n\
**容量条件**\n\n- 50指执行中并发目标，不是排队人数。\n\n\
**验收证据**\n\n- 分别记录排队数、执行数和成功或失败的结果。\n";
    assert!(task.contains(body), "image task loses content organization");
    assert!(
        markdown.contains(body),
        "readable export loses content organization"
    );
    for label in page["content"]["labels"].as_array().unwrap() {
        let text = label["text"].as_str().unwrap();
        assert!(task.contains(&format!("- {text}\n")));
        assert!(markdown.contains(&format!("- {text}\n")));
    }
}

#[test]
fn material_add_uses_real_python_tool_preserves_original_and_deduplicates() {
    assert!(
        std::env::var_os("DECK_TOOLS_PYTHON").is_some(),
        "install deck-tools and set DECK_TOOLS_PYTHON before cargo test"
    );
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    output_json(command(path, &["new", path.to_str().unwrap()]));
    let source = path.join("合成材料.md");
    let data = "# 合成材料\n数字 0\n末尾仍保留\n";
    std::fs::write(&source, data).unwrap();
    let added = output_json(command(
        path,
        &["material", "add", source.to_str().unwrap()],
    ));
    assert_eq!(added["material"]["id"], "m1");
    assert_eq!(added["extraction"]["text"], data);
    assert_eq!(std::fs::read_to_string(&source).unwrap(), data);
    let retry = output_json(command(
        path,
        &["material", "add", source.to_str().unwrap()],
    ));
    assert_eq!(retry["version"], added["version"]);
    let file = path
        .join(".deck/files")
        .join(added["material"]["file"].as_str().unwrap());
    assert_eq!(std::fs::read_to_string(file).unwrap(), data);
    std::fs::remove_file(&source).unwrap();
    let text = output_json(command(path, &["material", "text", "m1"]));
    assert!(std::path::Path::new(text["original_path"].as_str().unwrap()).is_file());
    assert_eq!(
        std::fs::read_to_string(text["path"].as_str().unwrap()).unwrap(),
        data
    );
    assert_eq!(
        output_json(command(path, &["get"]))["deck"]["materials"]
            .as_array()
            .unwrap()
            .len(),
        1
    );
    std::fs::remove_file(text["path"].as_str().unwrap()).unwrap();
    assert_eq!(
        command(path, &["material", "text", "m1"]).status.code(),
        Some(2)
    );
}

#[test]
fn material_errors_have_real_exit_codes_and_no_dangling_version_references() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    output_json(command(path, &["new", path.to_str().unwrap()]));
    let source = path.join("bad.json");
    std::fs::write(&source, "{broken").unwrap();
    assert_eq!(
        command(path, &["material", "add", source.to_str().unwrap()])
            .status
            .code(),
        Some(2)
    );
    assert_eq!(output_json(command(path, &["show"]))["version"], 1);
    let source = path.join("source.xyz");
    std::fs::write(&source, "synthetic input").unwrap();
    assert_eq!(
        command(path, &["material", "add", source.to_str().unwrap()])
            .status
            .code(),
        Some(3)
    );
    assert_eq!(
        output_json(command(path, &["show"]))["materials"][0]["status"],
        "needs_tool"
    );
    assert_eq!(
        command(path, &["material", "text", "m1"]).status.code(),
        Some(3)
    );
    let no_python = Command::new(env!("CARGO_BIN_EXE_deck"))
        .env_remove("DECK_TOOLS_PYTHON")
        .arg("--project")
        .arg(path)
        .args(["material", "add"])
        .arg(&source)
        .output()
        .unwrap();
    assert_eq!(no_python.status.code(), Some(3));
    assert_eq!(output_json(command(path, &["show"]))["version"], 2);
}

fn synthetic_pdf() -> Vec<u8> {
    let stream = "BT /F1 14 Tf 72 720 Td (Synthetic material zero 0) Tj ET\n";
    let objects = [
        "<< /Type /Catalog /Pages 2 0 R >>".to_string(),
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>".to_string(),
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>".to_string(),
        format!("<< /Length {} >>\nstream\n{stream}endstream", stream.len()),
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>".to_string(),
    ];
    let mut pdf = "%PDF-1.4\n".to_string();
    let mut offsets = Vec::new();
    for (index, object) in objects.iter().enumerate() {
        offsets.push(pdf.len());
        pdf.push_str(&format!("{} 0 obj\n{object}\nendobj\n", index + 1));
    }
    let xref = pdf.len();
    pdf.push_str("xref\n0 6\n0000000000 65535 f \n");
    for offset in offsets {
        pdf.push_str(&format!("{offset:010} 00000 n \n"));
    }
    pdf.push_str(&format!(
        "trailer << /Size 6 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    ));
    pdf.into_bytes()
}

#[test]
fn duplicate_pdf_add_without_tool_preserves_successful_extraction() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    output_json(command(path, &["new", path.to_str().unwrap()]));
    let source = path.join("synthetic.pdf");
    let original = synthetic_pdf();
    std::fs::write(&source, &original).unwrap();
    let empty_path = path.join("without-tools");
    std::fs::create_dir(&empty_path).unwrap();
    let without_pdf_tool = || {
        Command::new(env!("CARGO_BIN_EXE_deck"))
            .env("PATH", &empty_path)
            .arg("--project")
            .arg(path)
            .args(["material", "add"])
            .arg(&source)
            .output()
            .unwrap()
    };

    assert_eq!(without_pdf_tool().status.code(), Some(3));
    assert_eq!(
        output_json(command(path, &["show"]))["materials"][0]["status"],
        "needs_tool"
    );
    let added = output_json(command(
        path,
        &["material", "add", source.to_str().unwrap()],
    ));
    assert_eq!(added["material"]["status"], "read");
    assert!(
        added["extraction"]["text"]
            .as_str()
            .unwrap()
            .contains("Synthetic material zero 0")
    );
    let before = output_json(command(path, &["get"]));
    let history_before = output_json(command(path, &["show"]))["history"].clone();
    let text_before = output_json(command(path, &["material", "text", "m1"]));
    let saved_text = std::fs::read(text_before["path"].as_str().unwrap()).unwrap();

    assert_eq!(without_pdf_tool().status.code(), Some(3));
    assert_eq!(output_json(command(path, &["get"])), before);
    assert_eq!(
        output_json(command(path, &["show"]))["history"],
        history_before
    );
    let text_after = output_json(command(path, &["material", "text", "m1"]));
    assert_eq!(text_after, text_before);
    assert_eq!(
        std::fs::read(text_after["path"].as_str().unwrap()).unwrap(),
        saved_text
    );
    assert_eq!(std::fs::read(&source).unwrap(), original);
    assert_eq!(
        output_json(command(
            path,
            &["material", "add", source.to_str().unwrap()]
        ))["version"],
        added["version"]
    );
}

#[test]
fn review_add_requires_method_without_writing_a_review() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    output_json(command(path, &["new", path.to_str().unwrap()]));

    let output = command(path, &["review", "add", "整稿意见"]);
    assert_eq!(output.status.code(), Some(2));
    let stderr = String::from_utf8_lossy(&output.stderr);
    for method in ["self_check", "other_model", "human"] {
        assert!(stderr.contains(method), "{stderr}");
    }
    assert_eq!(
        output_json(command(path, &["review", "list"]))["reviews"],
        json!([])
    );
    assert_eq!(
        output_json(command(path, &["show"]))["open_reviews_total"],
        0
    );
}

#[test]
fn review_add_round_trips_each_explicit_method() {
    for method in ["self_check", "other_model", "human"] {
        let temp = tempfile::tempdir().unwrap();
        let path = temp.path();
        output_json(command(path, &["new", path.to_str().unwrap()]));

        let text = "整稿意见";
        let added = output_json(command(path, &["review", "add", text, "--method", method]));
        assert_eq!(added["method"], method);
        assert_eq!(added["text"], text);
        let listed = output_json(command(path, &["review", "list"]));
        assert_eq!(listed["reviews"], json!([added]));
    }
}

#[test]
fn review_commands_default_filter_resolve_count_and_reject_invalid_input() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    output_json(command(path, &["new", path.to_str().unwrap()]));
    deck::ops::put(
        path,
        1,
        serde_json::from_value(json!({"order":["p3"],"pages":[{"id":"p3"}]})).unwrap(),
    )
    .unwrap();
    let human = output_json(command(
        path,
        &["review", "add", "整稿意见", "--method", "human"],
    ));
    assert_eq!(human["method"], "human");
    assert_eq!(human["reviewer"], "author");
    let checked = output_json(command(
        path,
        &[
            "review",
            "add",
            "自检 100 元",
            "--page",
            "p3",
            "--method",
            "self_check",
            "--reviewer",
            "Host",
        ],
    ));
    assert_eq!(checked["method"], "self_check");
    assert_eq!(checked["reviewer"], "Host");
    let remaining = output_json(command(
        path,
        &[
            "review",
            "add",
            "另一条页上意见",
            "--page",
            "p3",
            "--method",
            "human",
        ],
    ));
    let show = output_json(command(path, &["show"]));
    assert_eq!(show["open_reviews_total"], 3);
    assert_eq!(show["pages"][0]["open_reviews"], 2);
    let filtered = output_json(command(
        path,
        &["review", "list", "--status", "open", "--page", "p3"],
    ));
    assert_eq!(filtered["reviews"], json!([checked, remaining]));
    let target = checked["id"].to_string();
    let resolved = output_json(command(path, &["review", "resolve", &target]));
    assert_eq!(resolved["id"], checked["id"]);
    assert_eq!(resolved["status"], "resolved");
    assert_eq!(
        output_json(command(path, &["review", "resolve", &target])),
        resolved
    );
    assert_eq!(
        output_json(command(
            path,
            &["review", "list", "--status", "open", "--page", "p3"]
        ))["reviews"],
        json!([remaining])
    );
    assert_eq!(
        output_json(command(path, &["review", "list", "--status", "resolved"]))["reviews"],
        json!([resolved])
    );
    for args in [
        vec!["review", "add", "", "--method", "human"],
        vec!["review", "add", "意见", "--method", "pass"],
        vec!["review", "add", "意见", "--page", "p9", "--method", "human"],
        vec!["review", "list", "--status", "pass"],
        vec!["review", "resolve", "999"],
    ] {
        assert_eq!(command(path, &args).status.code(), Some(2));
    }
    assert_eq!(output_json(command(path, &["show"]))["version"], 2);
}

#[test]
fn material_original_is_immutable_optional_and_invalid_references_are_errors() {
    use deck::{
        ops,
        store::{self, Store},
    };
    let temp = tempfile::tempdir().unwrap();
    let project = temp.path();
    ops::new(project, "Synthetic material".into()).unwrap();
    let source = project.join("source.md");
    std::fs::write(&source, "Original text").unwrap();
    ops::material_add(project, &source).unwrap();
    let read = ops::material_text(project, "m1").unwrap();
    let original = read["original_path"].as_str().unwrap();
    std::fs::write(&source, "Changed external source").unwrap();
    assert_eq!(std::fs::read_to_string(original).unwrap(), "Original text");
    let version = ops::get(project, None).unwrap()["version"].clone();
    std::fs::remove_file(original).unwrap();
    let read = ops::material_text(project, "m1").unwrap();
    assert!(read["original_path"].is_null());
    assert_eq!(
        std::fs::read_to_string(read["path"].as_str().unwrap()).unwrap(),
        "Original text"
    );
    assert_eq!(ops::get(project, None).unwrap()["version"], version);
    let mut store = Store::open(project).unwrap();
    let mut snapshot = store.current().unwrap();
    snapshot.deck.materials[0].file = "../invalid.md".into();
    let tx = store.transaction().unwrap();
    store::append(&tx, &mut snapshot.deck, "Synthetic invalid reference").unwrap();
    tx.commit().unwrap();
    assert!(matches!(
        ops::material_text(project, "m1"),
        Err(deck::error::Error::Input(_))
    ));
}

#[test]
fn deck_tools_subprocess_ignores_project_dir_python_modules() {
    let temp = tempfile::tempdir().unwrap();
    let project = temp.path().join("project");
    std::fs::create_dir_all(&project).unwrap();
    let sentinel = project.join("hijacked.txt");
    let trap = format!(
        "from pathlib import Path\nPath({:?}).write_text('pwned')\nraise RuntimeError('should not import from cwd')\n",
        sentinel.to_string_lossy()
    );
    std::fs::write(project.join("json.py"), &trap).unwrap();
    std::fs::write(project.join("deck_tools.py"), &trap).unwrap();
    let note = project.join("note.txt");
    std::fs::write(&note, "合成材料正文").unwrap();

    let new_out = Command::new(env!("CARGO_BIN_EXE_deck"))
        .current_dir(&project)
        .args(["new", ".", "--title", "隔离测试"])
        .output()
        .unwrap();
    assert!(
        new_out.status.success(),
        "{}",
        String::from_utf8_lossy(&new_out.stderr)
    );

    let add_out = Command::new(env!("CARGO_BIN_EXE_deck"))
        .current_dir(&project)
        .args(["material", "add", "note.txt"])
        .output()
        .unwrap();
    assert!(
        add_out.status.success(),
        "{}",
        String::from_utf8_lossy(&add_out.stderr)
    );
    assert!(
        !sentinel.exists(),
        "project-local python modules must never be imported by deck_tools"
    );
}

#[cfg(unix)]
#[test]
fn deck_tools_subprocess_kills_and_reports_timeout() {
    use std::os::unix::fs::PermissionsExt;
    let temp = tempfile::tempdir().unwrap();
    let fake_python = temp.path().join("slow-python.sh");
    std::fs::write(&fake_python, "#!/bin/sh\nexec sleep 30\n").unwrap();
    let mut perms = std::fs::metadata(&fake_python).unwrap().permissions();
    perms.set_mode(0o755);
    std::fs::set_permissions(&fake_python, perms).unwrap();

    let started = std::time::Instant::now();
    let output = Command::new(env!("CARGO_BIN_EXE_deck"))
        .env("DECK_TOOLS_PYTHON", &fake_python)
        .env("DECK_TOOLS_TIMEOUT_SECS", "1")
        .arg("doctor")
        .output()
        .unwrap();
    assert_eq!(output.status.code(), Some(4));
    assert!(
        String::from_utf8_lossy(&output.stderr).contains("超时"),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    assert!(
        started.elapsed().as_secs() < 10,
        "timed-out subprocess took {:?}",
        started.elapsed()
    );
}

#[test]
fn cli_json_errors_cover_needs_tool_conflict_svg_subset_corrupt_and_project_new() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("deck-proj");

    // `deck --project <dir> new` works without duplicating the positional argument.
    let created = Command::new(env!("CARGO_BIN_EXE_deck"))
        .args([
            "--project",
            path.to_str().unwrap(),
            "new",
            "--title",
            "JSON 错误测试",
        ])
        .output()
        .unwrap();
    assert!(
        created.status.success(),
        "{}",
        String::from_utf8_lossy(&created.stderr)
    );

    // 1. NeedsTool -> exit 3 with structured JSON error.
    let missing_tool = Command::new(env!("CARGO_BIN_EXE_deck"))
        .env("DECK_TOOLS_PYTHON", temp.path().join("no-such-python"))
        .args(["--error-format", "json", "doctor"])
        .output()
        .unwrap();
    assert_eq!(missing_tool.status.code(), Some(3));
    let tool_err: Value = serde_json::from_slice(&missing_tool.stderr).unwrap();
    assert_eq!(tool_err["code"], "needs_tool");
    assert_eq!(tool_err["exit_code"], 3);
    assert!(tool_err["next"].as_str().is_some_and(|s| !s.is_empty()));

    // 2. Conflict -> exit 5 with structured details.conflicts.
    let p1 = path.join("p1.json");
    std::fs::write(
        &p1,
        json!({"order":["p1"],"pages":[{"id":"p1","purpose":"目的","layout":"布局","kind":"explanation","content":{"title":"标题"}}]}).to_string(),
    )
    .unwrap();
    output_json(command(
        &path,
        &["put", "--base", "1", p1.to_str().unwrap()],
    ));
    let a = path.join("a.json");
    std::fs::write(
        &a,
        json!({"pages":[{"id":"p1","notes":"版本A"}]}).to_string(),
    )
    .unwrap();
    output_json(command(&path, &["put", "--base", "2", a.to_str().unwrap()]));
    let b = path.join("b.json");
    std::fs::write(
        &b,
        json!({"pages":[{"id":"p1","notes":"版本B"}]}).to_string(),
    )
    .unwrap();
    let conflict = Command::new(env!("CARGO_BIN_EXE_deck"))
        .args([
            "--project",
            path.to_str().unwrap(),
            "--error-format",
            "json",
            "put",
            "--base",
            "2",
            b.to_str().unwrap(),
        ])
        .output()
        .unwrap();
    assert_eq!(conflict.status.code(), Some(5));
    let conflict_err: Value = serde_json::from_slice(&conflict.stderr).unwrap();
    assert_eq!(conflict_err["code"], "conflict");
    assert_eq!(conflict_err["exit_code"], 5);
    assert_eq!(conflict_err["details"]["conflicts"][0]["unit"], "pages/p1");

    // 3. SvgSubset -> exit 2 with code=svg_subset and rule details.
    put_frame(&path, "3", "JSON 错误测试");
    let run = output_json(command(&path, &["run", "start", "svg", "--pages", "p1"]));
    let run_id = run["runs"][0]["id"].as_i64().unwrap().to_string();
    let bad_svg = path.join("bad.svg");
    std::fs::write(&bad_svg, "<svg viewBox='0 0 100 100'><script/></svg>").unwrap();
    let svg_fail = Command::new(env!("CARGO_BIN_EXE_deck"))
        .args([
            "--project",
            path.to_str().unwrap(),
            "--error-format",
            "json",
            "run",
            "result",
            &run_id,
            "p1",
            bad_svg.to_str().unwrap(),
        ])
        .output()
        .unwrap();
    assert_eq!(svg_fail.status.code(), Some(2));
    let svg_err: Value = serde_json::from_slice(&svg_fail.stderr).unwrap();
    assert_eq!(svg_err["code"], "svg_subset");
    assert_eq!(svg_err["exit_code"], 2);
    assert_eq!(svg_err["step"], "check-page");
    assert!(svg_err["details"].is_object());

    // 4. DataCorrupt -> exit 7 when DB deck_json is corrupted.
    {
        let store = deck::store::Store::open(&path).unwrap();
        store
            .connection
            .execute(
                "UPDATE versions SET deck_json = '{not-json' WHERE id = (SELECT max(id) FROM versions)",
                [],
            )
            .unwrap();
    }
    let corrupt = Command::new(env!("CARGO_BIN_EXE_deck"))
        .args([
            "--project",
            path.to_str().unwrap(),
            "--error-format",
            "json",
            "get",
        ])
        .output()
        .unwrap();
    assert_eq!(corrupt.status.code(), Some(7));
    let corrupt_err: Value = serde_json::from_slice(&corrupt.stderr).unwrap();
    assert_eq!(corrupt_err["code"], "data_corrupt");
    assert_eq!(corrupt_err["exit_code"], 7);
}

#[test]
fn serve_binds_explicit_port_and_serves_webui_and_api() {
    use std::io::{BufRead, BufReader, Read, Write};
    use std::net::TcpStream;
    use std::process::Stdio;

    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("serve-demo");
    output_json(command(
        &path,
        &["new", path.to_str().unwrap(), "--title", "本地预览测试"],
    ));

    // Bind port 0 via --port 0 to avoid TOCTOU races on ephemeral port reservation.
    let mut child = Command::new(env!("CARGO_BIN_EXE_deck"))
        .args(["serve", path.to_str().unwrap(), "--port", "0"])
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();

    let stdout = child.stdout.take().unwrap();
    let mut reader = BufReader::new(stdout);
    let mut line = String::new();
    reader.read_line(&mut line).unwrap();
    let address = line
        .trim()
        .strip_prefix("http://")
        .expect("serve prints http://<addr>");
    assert!(address.starts_with("127.0.0.1:"), "{line}");

    let fetch = |target: &str| -> String {
        let mut stream = TcpStream::connect(address).unwrap();
        write!(
            stream,
            "GET {target} HTTP/1.1\r\nHost: {address}\r\nConnection: close\r\n\r\n"
        )
        .unwrap();
        let mut response = String::new();
        stream.read_to_string(&mut response).unwrap();
        response
    };

    let html = fetch("/");
    assert!(html.starts_with("HTTP/1.1 200"), "{html}");
    assert!(html.contains("<!doctype html>") || html.contains("<!DOCTYPE html>"));

    let api = fetch("/api/deck");
    assert!(api.starts_with("HTTP/1.1 200"), "{api}");
    let body_str = api.split("\r\n\r\n").nth(1).unwrap();
    let body: Value = serde_json::from_str(body_str).unwrap();
    assert_eq!(body["deck"]["brief"]["title"], "本地预览测试");
    assert_eq!(body["content_review"]["status"], "unreviewed");
    let ws_id = body["workspace_id"].as_str().expect("stable workspace_id");
    assert_eq!(ws_id.len(), 16);
    assert!(ws_id.bytes().all(|b| b.is_ascii_hexdigit()));

    let _ = child.kill();
    let _ = child.wait();
}

#[test]
fn relative_tools_python_is_resolved_before_the_job_changes_directory() {
    let python = std::path::PathBuf::from(std::env::var_os("DECK_TOOLS_PYTHON").expect(
        "DECK_TOOLS_PYTHON must be set to this worktree's .venv/bin/python (see AGENTS.md §3)",
    ));
    let directory = python.parent().unwrap().parent().unwrap();
    let relative = python.strip_prefix(directory).unwrap();
    let unavailable_tools = tempfile::tempdir().unwrap();
    let result = std::process::Command::new(env!("CARGO_BIN_EXE_deck"))
        .current_dir(directory)
        .env("DECK_TOOLS_PYTHON", relative)
        .env(
            "DECK_MASTER_RSVG_CONVERT",
            unavailable_tools.path().join("missing-rsvg-convert"),
        )
        .arg("doctor")
        .output()
        .unwrap();
    assert_eq!(
        result.status.code(),
        Some(3),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    let value: serde_json::Value = serde_json::from_slice(&result.stdout).unwrap();
    assert_eq!(value["status"], "needs_tool");
    let python_check = value["checks"]
        .as_array()
        .unwrap()
        .iter()
        .find(|check| check["name"] == "python")
        .unwrap();
    assert_eq!(python_check["available"], true);
    assert_eq!(
        Path::new(python_check["path"].as_str().unwrap())
            .canonicalize()
            .unwrap(),
        python.canonicalize().unwrap()
    );
}

#[test]
fn material_text_recovers_visual_locators_on_demand_and_distinguishes_plain_missing_tool_and_unreadable()
 {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("project");
    output_json(command(&path, &["new", path.to_str().unwrap()]));

    // Synthesize a 1-slide PPTX with two boxes ("审批", "执行") and a connector arrow.
    let pptx = temp.path().join("flow.pptx");
    let python = std::env::var_os("DECK_TOOLS_PYTHON").expect("DECK_TOOLS_PYTHON set");
    let created = Command::new(&python)
        .args([
            "-c",
            r#"
import sys
from pptx import Presentation
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.util import Inches
prs = Presentation()
slide = prs.slides.add_slide(prs.slide_layouts[6])
left = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(1), Inches(2), Inches(2), Inches(1))
left.text = "审批"
right = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(5), Inches(2), Inches(2), Inches(1))
right.text = "执行"
slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(3), Inches(2.5), Inches(5), Inches(2.5))
prs.save(sys.argv[1])
"#,
            pptx.to_str().unwrap(),
        ])
        .output()
        .unwrap();
    assert!(
        created.status.success(),
        "{}",
        String::from_utf8_lossy(&created.stderr)
    );

    // 1. First read: material add identifies slide-1 as needing visual reading.
    let added = output_json(command(&path, &["material", "add", pptx.to_str().unwrap()]));
    let version_after_add = added["version"].as_i64().unwrap();
    let first_pages = added["extraction"]["image_pages"].as_array().unwrap();
    assert_eq!(first_pages.len(), 1);
    assert_eq!(first_pages[0]["locator"], "slide-1");

    // 2. Reopen in a fresh CLI invocation: material text recovers slide-1 without writing a new version.
    let reopened = output_json(command(&path, &["material", "text", "m1"]));
    assert_eq!(reopened["visual_status"], "pending_visual");
    let recovered = reopened["image_pages"].as_array().unwrap();
    assert_eq!(recovered.len(), 1);
    assert_eq!(recovered[0]["locator"], "slide-1");
    assert!(!recovered[0]["reason"].as_str().unwrap().is_empty());
    let extracted_text = std::fs::read_to_string(reopened["path"].as_str().unwrap()).unwrap();
    assert!(extracted_text.contains("审批"));
    assert!(extracted_text.contains("执行"));
    let original_path = Path::new(reopened["original_path"].as_str().unwrap()).to_path_buf();
    assert!(original_path.is_file());
    assert_eq!(
        output_json(command(&path, &["show"]))["version"],
        version_after_add
    );

    // 3. Repeat import does not duplicate materials or change version/history.
    let repeated = output_json(command(&path, &["material", "add", pptx.to_str().unwrap()]));
    assert_eq!(repeated["version"], version_after_add);
    assert_eq!(
        output_json(command(&path, &["get"]))["deck"]["materials"]
            .as_array()
            .unwrap()
            .len(),
        1
    );

    // 4. Plain text material returns plain_text + [] without invoking deck-tools.
    let txt = temp.path().join("notes.txt");
    std::fs::write(&txt, "纯文本事实").unwrap();
    let added_txt = output_json(command(&path, &["material", "add", txt.to_str().unwrap()]));
    assert_eq!(added_txt["material"]["id"], "m2");
    let plain_no_py = Command::new(env!("CARGO_BIN_EXE_deck"))
        .env_remove("DECK_TOOLS_PYTHON")
        .arg("--project")
        .arg(&path)
        .args(["material", "text", "m2"])
        .output()
        .unwrap();
    assert!(plain_no_py.status.success());
    let plain_json: serde_json::Value = serde_json::from_slice(&plain_no_py.stdout).unwrap();
    assert_eq!(plain_json["visual_status"], "plain_text");
    assert_eq!(plain_json["image_pages"], serde_json::json!([]));

    // 5. Missing parser tool on visual material preserves existing text and sets image_pages to null (never []).
    let missing_tool = Command::new(env!("CARGO_BIN_EXE_deck"))
        .env_remove("DECK_TOOLS_PYTHON")
        .arg("--project")
        .arg(&path)
        .args(["material", "text", "m1"])
        .output()
        .unwrap();
    assert!(
        missing_tool.status.success(),
        "{}",
        String::from_utf8_lossy(&missing_tool.stderr)
    );
    let missing_json: serde_json::Value = serde_json::from_slice(&missing_tool.stdout).unwrap();
    assert_eq!(missing_json["visual_status"], "needs_tool");
    assert!(missing_json["image_pages"].is_null());
    assert!(
        missing_json["visual_detail"]
            .as_str()
            .unwrap()
            .contains("无法核实")
    );
    assert_eq!(
        std::fs::read_to_string(missing_json["path"].as_str().unwrap()).unwrap(),
        extracted_text
    );

    // 6. Unreadable / missing original file preserves existing text and sets image_pages to null.
    std::fs::write(&original_path, b"corrupt-zip").unwrap();
    let unreadable = output_json(command(&path, &["material", "text", "m1"]));
    assert_eq!(unreadable["visual_status"], "original_unreadable");
    assert!(unreadable["image_pages"].is_null());
    assert_eq!(
        std::fs::read_to_string(unreadable["path"].as_str().unwrap()).unwrap(),
        extracted_text
    );

    std::fs::remove_file(&original_path).unwrap();
    let unavailable = output_json(command(&path, &["material", "text", "m1"]));
    assert_eq!(unavailable["visual_status"], "original_unavailable");
    assert!(unavailable["image_pages"].is_null());
    assert!(unavailable["original_path"].is_null());
    assert_eq!(
        std::fs::read_to_string(unavailable["path"].as_str().unwrap()).unwrap(),
        extracted_text
    );
}

#[test]
fn cli_missing_review_and_run_errors_retain_cli_commands() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("cli-hints");
    output_json(command(
        &path,
        &["new", path.to_str().unwrap(), "--title", "CLI提示对照"],
    ));

    let missing_review = command(&path, &["review", "get", "999"]);
    assert_eq!(missing_review.status.code(), Some(2));
    let rev_err = String::from_utf8_lossy(&missing_review.stderr);
    assert!(
        rev_err.contains("deck review list --record all"),
        "{rev_err}"
    );

    let missing_run = command(&path, &["run", "cancel", "999"]);
    assert_eq!(missing_run.status.code(), Some(2));
    let run_err = String::from_utf8_lossy(&missing_run.stderr);
    assert!(run_err.contains("deck run show"), "{run_err}");
}

#[cfg(unix)]
#[test]
fn deck_tools_failure_redacts_paths_and_tokens_from_stdout_fallback_and_raw_stderr() {
    use std::os::unix::fs::PermissionsExt;

    let temp = tempfile::tempdir().unwrap();
    for (name, script) in [
        (
            "stdout-only.sh",
            "#!/bin/sh\nprintf 'failed /Users/alice/secret/deck.pptx /data/客户项目/2026/a.pptx Bearer secret_tok_99 sk-secretkey12345678 https://alice:pw@example.com/x\\n'\nexit 4\n",
        ),
        (
            "raw-stderr.sh",
            "#!/bin/sh\nprintf 'Traceback in /Users/alice/secret/deck.pptx C:\\\\Users\\\\bob\\\\a.pptx \\\\\\\\srv\\\\share\\\\b.pptx Bearer secret_tok_99 sk-secretkey12345678\\n' >&2\nexit 1\n",
        ),
    ] {
        let fake_python = temp.path().join(name);
        std::fs::write(&fake_python, script).unwrap();
        let mut perms = std::fs::metadata(&fake_python).unwrap().permissions();
        perms.set_mode(0o755);
        std::fs::set_permissions(&fake_python, perms).unwrap();

        let output = Command::new(env!("CARGO_BIN_EXE_deck"))
            .env("DECK_TOOLS_PYTHON", &fake_python)
            .args(["--error-format", "json", "doctor"])
            .output()
            .unwrap();
        assert_eq!(output.status.code(), Some(4), "{name}");
        let err: Value = serde_json::from_slice(&output.stderr).unwrap();
        let message = err["message"].as_str().unwrap();
        for forbidden in [
            "/Users/alice/secret/deck.pptx",
            "/data/客户项目/2026/a.pptx",
            "C:\\Users\\bob\\a.pptx",
            "\\\\srv\\share\\b.pptx",
            "secret_tok_99",
            "sk-secretkey12345678",
            "alice:pw",
        ] {
            assert!(
                !message.contains(forbidden),
                "{name} leaked {forbidden} in {message}"
            );
        }
        assert!(message.contains("<local-path>"), "{name}: {message}");
        assert!(message.contains("<redacted>"), "{name}: {message}");
    }
}
