use deck::{
    model::Artifact,
    ops,
    store::{self, Store},
};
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
    // Fill generation-required page fields for non-gate native fixtures.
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

fn cli(path: &Path, args: &[&str]) -> Value {
    if args.first() == Some(&"run") && args.get(1) == Some(&"start") {
        allow_runs(path);
    }
    let output = command(path, args);
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    serde_json::from_slice(&output.stdout).unwrap()
}

fn edit(path: &Path, patch: Value) {
    let version = Store::open(path).unwrap().current().unwrap().version;
    ops::put(path, version, serde_json::from_value(patch).unwrap()).unwrap();
}

fn python(args: &[&str]) -> Value {
    let output = Command::new(
        std::env::var_os("DECK_TOOLS_PYTHON").expect("install this worktree's deck-tools"),
    )
    .args(args)
    .output()
    .unwrap();
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    serde_json::from_slice(&output.stdout).unwrap()
}

fn plan(path: &Path, page: &str, title: &str) -> std::path::PathBuf {
    let plan = json!({"schema":"deck.native_plan.v1", "page":page,
    "canvas_px":{"w":800,"h":450},"background":"FFFFFF","ops":[
        {"op":"text","text":title,"atom_id":format!("atom:{page}:title"),
         "bbox":[20,20,700,70],"size":32},
        {"op":"text","text":"","atom_id":format!("atom:{page}:subtitle"),"bbox":[20,95,700,10],"size":12},
            {"op":"image","file":"asset.png","bbox":[20,120,100,100]},
        {"op":"icon","icon_id":"tabler-outline/anchor","bbox":[200,120,50,50]}
    ]});
    let filename = path.join(format!("{page}-plan.json"));
    std::fs::write(&filename, plan.to_string()).unwrap();
    filename
}

fn digest(path: &Path, id: i64) -> String {
    Store::open(path)
        .unwrap()
        .connection
        .query_row("SELECT input_digest FROM builds WHERE id=?", [id], |r| {
            r.get(0)
        })
        .unwrap()
}

#[test]
fn v5_pages_without_native_upgrade_only_user_version_and_future_formats_prompt_upgrade() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    ops::new(path, "合成作品".into()).unwrap();
    edit(
        path,
        json!({"order":["p1"],"pages":[{"id":"p1","content":{"title":"Alpha"}}]}),
    );
    let store = Store::open(path).unwrap();
    let old_json: String = store
        .connection
        .query_row(
            "SELECT deck_json FROM versions ORDER BY id DESC LIMIT 1",
            [],
            |row| row.get(0),
        )
        .unwrap();
    let mut old: Value = serde_json::from_str(&old_json).unwrap();
    old["pages"][0].as_object_mut().unwrap().remove("native");
    let old_json = old.to_string();
    store
        .connection
        .execute("UPDATE versions SET deck_json=? WHERE id=2", [&old_json])
        .unwrap();
    store
        .connection
        .pragma_update(None, "user_version", 5)
        .unwrap();
    drop(store);
    let loaded = cli(path, &["get"]);
    assert!(loaded["deck"]["pages"][0]["native"].is_null());
    let store = Store::open(path).unwrap();
    assert_eq!(
        store
            .connection
            .pragma_query_value(None, "user_version", |r| r.get::<_, i64>(0))
            .unwrap(),
        6
    );
    let unchanged: String = store
        .connection
        .query_row("SELECT deck_json FROM versions WHERE id=2", [], |r| {
            r.get(0)
        })
        .unwrap();
    assert_eq!(unchanged, old_json);
    assert_eq!(store.history().unwrap().len(), 2);
    store
        .connection
        .pragma_update(None, "user_version", store::FORMAT_VERSION + 1)
        .unwrap();
    // A future document must be refused before attempting to deserialize it.
    store
        .connection
        .execute(
            "UPDATE versions SET deck_json='{\"unknown_future_field\":true}'",
            [],
        )
        .unwrap();
    drop(store);
    let output = command(path, &["get"]);
    assert_eq!(output.status.code(), Some(2));
    assert!(String::from_utf8_lossy(&output.stderr).contains("请升级 deck"));
}

#[test]
#[ignore = "needs soffice; runs in the render job"]
fn native_candidates_require_a_conclusion_then_build_export_use_adopted_packs_and_current_notes() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    cli(path, &["new", path.to_str().unwrap()]);
    edit(
        path,
        json!({"order":["p1","p2"],"pages":[
            {"id":"p1","content":{"title":"Alpha"},"notes":"原讲稿"},
            {"id":"p2","content":{"title":"Beta"},"notes":"第二页讲稿"}
        ]}),
    );
    python(&[
        "-c",
        "from PIL import Image; import sys,json; from pathlib import Path; p=Path(sys.argv[1]); Image.new('RGB',(800,450),'white').save(p/'source.png'); Image.new('RGB',(40,40),'teal').save(p/'asset.png'); print('{}')",
        path.to_str().unwrap(),
    ]);
    let image =
        cli(path, &["run", "start", "image", "--pages", "p1,p2"])["runs"][0]["id"].to_string();
    for id in ["p1", "p2"] {
        cli(
            path,
            &[
                "run",
                "result",
                &image,
                id,
                path.join("source.png").to_str().unwrap(),
            ],
        );
    }
    let run = cli(path, &["run", "start", "native", "--pages", "p1,p2"]);
    assert_eq!(run["runs"][0]["kind"], "native");
    let run_id = run["runs"][0]["id"].to_string();
    let work = Path::new(run["runs"][0]["pages"][0]["work"].as_str().unwrap());
    assert!(work.join("atoms.json").is_file());
    assert!(work.join("native-reconstruction.md").is_file());
    let p1 = plan(path, "p1", "Alpha");
    let result = cli(
        path,
        &["run", "result", &run_id, "p1", p1.to_str().unwrap()],
    );
    assert_eq!(result["adopted"], false);
    assert_eq!(result["run"]["runs"][0]["pages"][0]["status"], "unadopted");
    assert_eq!(result["findings"], json!({"page":"p1", "atoms":2}));
    let comparison = Path::new(result["side_by_side"].as_str().unwrap());
    assert!(comparison.is_file());
    assert!(!comparison.with_file_name("page.pptx").exists());
    assert!(!comparison.with_file_name("render.png").exists());
    let store = Store::open(path).unwrap();
    let candidate = result["file"].as_str().unwrap();
    assert!(candidate.ends_with(".native.json"));
    let candidate_bytes = std::fs::read(store.file(candidate).unwrap()).unwrap();
    let pack: Value = serde_json::from_slice(&candidate_bytes).unwrap();
    assert_eq!(pack["note"], "");
    assert!(
        store
            .file(pack["render_png"].as_str().unwrap())
            .unwrap()
            .is_file()
    );
    assert_eq!(pack["assets"].as_array().unwrap().len(), 1);
    for field in ["file", "sha256"] {
        assert!(pack["assets"][0][field].is_string());
    }
    assert!(
        store
            .file(pack["assets"][0]["file"].as_str().unwrap())
            .unwrap()
            .is_file()
    );
    assert!(store.current().unwrap().deck.pages[0].native.is_none());
    drop(store);
    let unadopted = command(path, &["build"]);
    assert_eq!(unadopted.status.code(), Some(2));
    let error = String::from_utf8_lossy(&unadopted.stderr);
    assert!(error.contains("p1") && error.contains("p2"));
    assert_eq!(
        Store::open(path)
            .unwrap()
            .connection
            .query_row("SELECT count(*) FROM builds", [], |row| row
                .get::<_, i64>(0))
            .unwrap(),
        0
    );
    for args in [
        vec!["run", "adopt", &run_id, "p1"],
        vec!["run", "adopt", &run_id, "p1", "--note", ""],
        vec!["run", "adopt", &run_id, "p1", "--note", " \n "],
    ] {
        let failed = command(path, &args);
        assert_eq!(failed.status.code(), Some(2));
        assert!(String::from_utf8_lossy(&failed.stderr).contains("--note"));
    }
    cli(
        path,
        &[
            "run",
            "adopt",
            &run_id,
            "p1",
            "--note",
            " 已对照文字与对象 ",
        ],
    );
    let store = Store::open(path).unwrap();
    let current = store.current().unwrap();
    let adopted = current.deck.pages[0].native.as_ref().unwrap();
    assert_ne!(adopted.file, candidate);
    assert!(adopted.basis.starts_with("svg-v3:"));
    assert_eq!(
        adopted.basis,
        ops::basis("svg", &current.deck, &current.deck.pages[0]).unwrap()
    );
    let final_pack: Value =
        serde_json::from_slice(&std::fs::read(store.file(&adopted.file).unwrap()).unwrap())
            .unwrap();
    assert_eq!(final_pack["note"], "已对照文字与对象");
    assert_eq!(
        current.deck.pages[0].preview.as_deref(),
        final_pack["render_png"].as_str()
    );
    assert_eq!(
        std::fs::read(store.file(candidate).unwrap()).unwrap(),
        candidate_bytes
    );
    // Before p2 adopts either native or svg, partial build reports p2 as missing.
    drop(store);
    let partial = cli(path, &["build"]);
    assert_eq!(partial["missing_pages"], json!(["p2"]));
    assert_eq!(partial["stale_pages"], json!([]));
    assert_eq!(
        ops::artifact_status(&Store::open(path).unwrap().current().unwrap().deck).unwrap()["missing_pages"],
        json!(["p2"])
    );
    let p2 = plan(path, "p2", "Beta");
    cli(
        path,
        &["run", "result", &run_id, "p2", p2.to_str().unwrap()],
    );
    cli(
        path,
        &["run", "adopt", &run_id, "p2", "--note", "已对照第二页"],
    );
    let shown = cli(path, &["run", "show", &run_id]);
    assert_eq!(shown["runs"][0]["status"], "done");
    assert_eq!(shown["runs"][0]["pages"][0]["basis_changed"], false);
    // Adopted packs retain their inputs after source files are removed.
    std::fs::remove_file(path.join("asset.png")).unwrap();
    std::fs::remove_file(&p1).unwrap();
    std::fs::remove_file(&p2).unwrap();
    edit(
        path,
        json!({"pages":[{"id":"p1","notes":"当前讲稿第一行\n当前讲稿第二行"}]}),
    );
    let built = cli(path, &["build"]);
    assert_eq!(built["missing_pages"], json!([]));
    assert_eq!(built["stale_pages"], json!([]));
    let exported = cli(path, &["export", "pptx"]);
    assert_eq!(exported["input_changed"], false);
    assert_eq!(exported["stale_pages"], json!([]));
    assert_eq!(
        std::fs::read(exported["path"].as_str().unwrap()).unwrap(),
        std::fs::read(built["path"].as_str().unwrap()).unwrap()
    );
    let notes = python(&[
        "-c",
        "from deck_tools.compiler.native import notes_records; from pathlib import Path; import sys,json; print(json.dumps(notes_records(Path(sys.argv[1]).read_bytes()),ensure_ascii=False))",
        exported["path"].as_str().unwrap(),
    ]);
    assert_eq!(notes[0]["notes"], "当前讲稿第一行\n当前讲稿第二行");
    assert_eq!(notes[1]["notes"], "第二页讲稿");
    assert_eq!(notes.as_array().unwrap().len(), 2);
    let before = digest(path, built["id"].as_i64().unwrap());
    let detail = ops::build_detail(path, built["id"].as_i64().unwrap()).unwrap();
    assert_eq!(detail["pages"].as_array().unwrap().len(), 2);
    assert_eq!(detail["readback_matches_current"], true);
    edit(
        path,
        json!({"pages":[{"id":"p1","content":{"title":"Changed Alpha"}}]}),
    );
    assert_eq!(
        cli(path, &["get"])["artifact_status"]["stale_pages"],
        json!(["p1"])
    );
    assert_eq!(cli(path, &["export", "pptx"])["input_changed"], true);
    let stale_build = cli(path, &["build"]);
    assert_eq!(stale_build["stale_pages"], json!(["p1"]));
    assert_ne!(digest(path, stale_build["id"].as_i64().unwrap()), before);
    edit(
        path,
        json!({"pages":[{"id":"p1","content":{"title":"Alpha"}}]}),
    );
    assert_eq!(
        cli(path, &["get"])["artifact_status"]["stale_pages"],
        json!([])
    );
    python(&[
        "-c",
        "from PIL import Image; import sys; Image.new('RGB',(800,450),'navy').save(sys.argv[1]); print('{}')",
        path.join("changed.png").to_str().unwrap(),
    ]);
    let image = cli(path, &["run", "start", "image", "--pages", "p1"])["runs"][0]["id"].to_string();
    cli(
        path,
        &[
            "run",
            "result",
            &image,
            "p1",
            path.join("changed.png").to_str().unwrap(),
        ],
    );
    assert_eq!(
        cli(path, &["get"])["artifact_status"]["stale_pages"],
        json!(["p1"])
    );
}

fn seed_native_candidate(path: &Path, run_id: i64, page: &str, title: [i64; 4], shape: [i64; 4]) {
    let store = Store::open(path).unwrap();
    let png = store.add_file(b"synthetic-preview", "png").unwrap();
    let plan = json!({
        "schema":"deck.native_plan.v1",
        "page": page,
        "canvas_px": {"w": 800, "h": 450},
        "ops": [
            {"op":"text","atom_id":format!("atom:{page}:title"),"text":"t","bbox":title},
            {"op":"shape","type":"rect","bbox":shape},
            {"op":"text","atom_id":format!("atom:{page}:body"),"text":page,"bbox":[12, 120, 80, 24]}
        ]
    });
    let pack = json!({"plan":plan,"assets":[],"render_png":png,"note":""});
    let file = store
        .add_file(pack.to_string().as_bytes(), "native.json")
        .unwrap();
    store
        .connection
        .execute(
            "UPDATE run_pages SET result_file=?1, status='unadopted' WHERE run_id=?2 AND page_id=?3",
            (&file, run_id, page),
        )
        .unwrap();
}

fn warning_codes(value: &Value) -> Vec<&str> {
    value
        .as_array()
        .unwrap()
        .iter()
        .map(|item| item["code"].as_str().unwrap())
        .collect()
}

fn attach_originals(path: &Path, pages: &[&str]) {
    let file = path.join("source.png");
    python(&[
        "-c",
        "from PIL import Image; import sys; Image.new('RGB',(800,450),'white').save(sys.argv[1]); print('{}')",
        file.to_str().unwrap(),
    ]);
    let png = std::fs::read(file).unwrap();
    for id in pages {
        ops::page_image_upload(path, id, &png, "image/png").unwrap();
    }
}

#[test]
#[ignore = "needs soffice; runs in the render job"]
fn failed_native_retry_keeps_only_the_previous_candidate_and_its_comparison() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    ops::new(path, String::new()).unwrap();
    edit(
        path,
        json!({"order":["step"],"pages":[{"id":"step","content":{"title":"Step"}}]}),
    );
    attach_originals(path, &["step"]);
    let run = cli(path, &["run", "start", "native", "--pages", "step"]);
    let id = run["runs"][0]["id"].to_string();
    let work = Path::new(run["runs"][0]["pages"][0]["work"].as_str().unwrap());
    let plan = work.join("plan.json");
    let content = json!({"schema":"deck.native_plan.v1", "page":"step",
    "canvas_px":{"w":800,"h":450},"background":"FFFFFF","ops":[
        {"op":"text","text":"Step","atom_id":"atom:step:title","bbox":[20,20,700,70],"size":32}
    ]});
    std::fs::write(&plan, content.to_string()).unwrap();
    let args = ["run", "result", &id, "step", plan.to_str().unwrap()];
    let previous = cli(path, &args);
    let comparison = Path::new(previous["side_by_side"].as_str().unwrap());
    let files = || {
        std::fs::read_dir(work.parent().unwrap())
            .unwrap()
            .map(|entry| entry.unwrap().file_name())
            .collect::<std::collections::BTreeSet<_>>()
    };
    let before = files();
    let failed = Command::new(env!("CARGO_BIN_EXE_deck"))
        .arg("--project")
        .arg(path)
        .args(args)
        .env("DECK_MASTER_SOFFICE", "false")
        .output()
        .unwrap();
    assert_eq!(failed.status.code(), Some(4));
    assert_eq!(files(), before);
    assert!(comparison.is_file());
    assert_eq!(std::fs::read_to_string(&plan).unwrap(), content.to_string());
    let current = cli(path, &["run", "show", &id]);
    let page = &current["runs"][0]["pages"][0];
    assert_eq!(page["status"], "unadopted");
    assert_eq!(page["result_file"], previous["file"]);
}

#[test]
fn native_start_reports_only_missing_targets_without_reserving_a_run() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    ops::new(path, String::new()).unwrap();
    edit(
        path,
        json!({"order":["ready","missing_a","missing_b","unrelated"],"pages":[
            {"id":"ready"},{"id":"missing_a"},{"id":"missing_b"},{"id":"unrelated"}
        ]}),
    );
    allow_runs(path);
    attach_originals(path, &["ready"]);
    let error = command(
        path,
        &[
            "run",
            "start",
            "native",
            "--pages",
            "ready,missing_a,missing_b",
        ],
    );
    assert_eq!(error.status.code(), Some(2));
    let message = String::from_utf8(error.stderr).unwrap();
    assert!(message.contains("missing_a") && message.contains("missing_b"));
    assert!(!message.contains("unrelated") && !message.contains("ready"));
    assert!(
        cli(path, &["run", "show"])["runs"]
            .as_array()
            .unwrap()
            .is_empty()
    );
    let started = cli(path, &["run", "start", "native", "--pages", "ready"]);
    assert_eq!(started["runs"][0]["pages"].as_array().unwrap().len(), 1);
    assert_eq!(started["runs"][0]["pages"][0]["page_id"], "ready");
}

#[test]
fn native_task_states_original_pixel_size_and_omits_it_when_unreadable() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    cli(path, &["new", path.to_str().unwrap()]);
    edit(
        path,
        json!({"order":["p1"],"pages":[{"id":"p1","content":{"title":"Alpha"}}]}),
    );
    python(&[
        "-c",
        "from PIL import Image; import sys; Image.new('RGB',(1672,941),'white').save(sys.argv[1]); print('{}')",
        path.join("source.png").to_str().unwrap(),
    ]);
    let image = cli(path, &["run", "start", "image", "--pages", "p1"])["runs"][0]["id"].to_string();
    cli(
        path,
        &[
            "run",
            "result",
            &image,
            "p1",
            path.join("source.png").to_str().unwrap(),
        ],
    );
    let run = cli(path, &["run", "start", "native", "--pages", "p1"]);
    assert_eq!(run["runs"][0]["status"], "open");
    let work = Path::new(run["runs"][0]["pages"][0]["work"].as_str().unwrap());
    let task = std::fs::read_to_string(work.join("task.md")).unwrap();
    let attachments: Value =
        serde_json::from_slice(&std::fs::read(work.join("attachments.json")).unwrap()).unwrap();
    let file = attachments
        .as_array()
        .unwrap()
        .iter()
        .find(|item| item["role"] == "original")
        .unwrap()["file"]
        .as_str()
        .unwrap();
    assert!(task.contains(&format!(
        "本页原图 {file} 为 1672×941 px，plan.canvas_px 用这个尺寸。"
    )));
    let store = Store::open(path).unwrap();
    let image_file = store.current().unwrap().deck.pages[0]
        .image
        .as_ref()
        .unwrap()
        .file
        .clone();
    std::fs::write(store.file(&image_file).unwrap(), b"not an image").unwrap();
    drop(store);
    let id = run["runs"][0]["id"].to_string();
    cli(path, &["run", "cancel", &id]);
    let again = cli(path, &["run", "start", "native", "--pages", "p1"]);
    assert_eq!(again["runs"][0]["status"], "open");
    let work = Path::new(again["runs"][0]["pages"][0]["work"].as_str().unwrap());
    let task = std::fs::read_to_string(work.join("task.md")).unwrap();
    assert!(!task.contains("plan.canvas_px 用这个尺寸"));
}

#[test]
fn cli_adopt_can_bind_the_comparison_note_to_the_previewed_candidate() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    ops::new(path, "合成作品".into()).unwrap();
    edit(
        path,
        json!({"order":["p1"],"pages":[{"id":"p1","content":{"title":"Alpha"}}]}),
    );
    attach_originals(path, &["p1"]);
    let run = cli(path, &["run", "start", "native", "--pages", "p1"]);
    let id = run["runs"][0]["id"].as_i64().unwrap();
    let run_id = id.to_string();
    let candidate = || {
        cli(path, &["run", "show", &run_id])["runs"][0]["pages"][0]["result_file"]
            .as_str()
            .unwrap()
            .to_owned()
    };
    seed_native_candidate(path, id, "p1", [40, 30, 500, 48], [24, 24, 10, 36]);
    let first = candidate();
    let before = cli(path, &["get"]);
    seed_native_candidate(path, id, "p1", [80, 30, 500, 48], [24, 24, 10, 36]);
    let second = candidate();
    let adopt = |file: &str, note: &str| {
        command(
            path,
            &[
                "run",
                "adopt",
                &run_id,
                "p1",
                "--expected-file",
                file,
                "--note",
                note,
            ],
        )
    };
    assert_eq!(adopt(&first, "标题靠近左侧色条").status.code(), Some(5));
    assert_eq!(cli(path, &["get"])["version"], before["version"]);
    assert_eq!(candidate(), second);
    assert!(adopt(&second, "标题向右留出间距").status.success());
    assert!(cli(path, &["get"])["deck"]["pages"][0]["native"].is_object());
}

#[test]
fn native_task_adopt_example_binds_run_page_expected_file_and_works_with_custom_prefix() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("proj");
    ops::new(&path, "合成作品".into()).unwrap();
    edit(
        &path,
        json!({"order":["p1"],"pages":[{"id":"p1","content":{"title":"Alpha"}}]}),
    );
    attach_originals(&path, &["p1"]);
    allow_runs(&path);

    // Mirror an isolated non-default prefix binary path.
    let prefix_bin = temp.path().join("custom-prefix/bin");
    std::fs::create_dir_all(&prefix_bin).unwrap();
    let custom_deck = prefix_bin.join("deck");
    #[cfg(unix)]
    std::os::unix::fs::symlink(env!("CARGO_BIN_EXE_deck"), &custom_deck).unwrap();

    let run_custom = |args: &[&str]| {
        let mut cmd = std::process::Command::new(&custom_deck);
        cmd.arg("--project").arg(&path).args(args);
        if let Ok(py) = std::env::var("DECK_TOOLS_PYTHON") {
            cmd.env("DECK_TOOLS_PYTHON", py);
        }
        cmd.output().unwrap()
    };

    let started: Value =
        serde_json::from_slice(&run_custom(&["run", "start", "native", "--pages", "p1"]).stdout)
            .unwrap();
    let run_id = started["runs"][0]["id"].as_i64().unwrap();
    let run_text = run_id.to_string();
    let work = Path::new(started["runs"][0]["pages"][0]["work"].as_str().unwrap());
    let task = std::fs::read_to_string(work.join("task.md")).unwrap();

    assert!(task.contains(&format!(
        "deck run adopt {run_text} p1 --expected-file <file> --note"
    )));
    assert!(task.contains("run result 返回的 file"));
    assert!(task.contains(&format!("deck run show {run_text}")));
    assert!(task.contains("result_file"));
    assert!(task.contains("<prefix>/bin/deck"));
    assert!(task.contains("退出码 5"));

    // 1. Normal candidate A adopts cleanly via custom prefix.
    seed_native_candidate(&path, run_id, "p1", [40, 30, 500, 48], [24, 24, 10, 36]);
    let shown_a: Value =
        serde_json::from_slice(&run_custom(&["run", "show", &run_text]).stdout).unwrap();
    let file_a = shown_a["runs"][0]["pages"][0]["result_file"]
        .as_str()
        .unwrap()
        .to_owned();
    let adopt_a = run_custom(&[
        "run",
        "adopt",
        &run_text,
        "p1",
        "--expected-file",
        &file_a,
        "--note",
        "标题位置与左侧竖条对齐原图",
    ]);
    assert!(adopt_a.status.success());
    let after_a: Value = serde_json::from_slice(&run_custom(&["get"]).stdout).unwrap();
    let adopted_a_file = after_a["deck"]["pages"][0]["native"]["file"]
        .as_str()
        .unwrap()
        .to_owned();
    let adopted_a_pack: Value = serde_json::from_slice(
        &std::fs::read(Store::open(&path).unwrap().file(&adopted_a_file).unwrap()).unwrap(),
    )
    .unwrap();
    assert_eq!(adopted_a_pack["plan"]["ops"][0]["bbox"][0], 40);

    // 2. New run: submit candidate A, replace with B; stale expected_file=A exits 5 without changing page.
    let run2: Value =
        serde_json::from_slice(&run_custom(&["run", "start", "native", "--pages", "p1"]).stdout)
            .unwrap();
    let run2_id = run2["runs"][0]["id"].as_i64().unwrap();
    let run2_text = run2_id.to_string();
    seed_native_candidate(&path, run2_id, "p1", [60, 30, 500, 48], [24, 24, 10, 36]);
    let shown_2a: Value =
        serde_json::from_slice(&run_custom(&["run", "show", &run2_text]).stdout).unwrap();
    let file_2a = shown_2a["runs"][0]["pages"][0]["result_file"]
        .as_str()
        .unwrap()
        .to_owned();
    seed_native_candidate(&path, run2_id, "p1", [80, 30, 500, 48], [24, 24, 10, 36]);
    let stale_adopt = run_custom(&[
        "run",
        "adopt",
        &run2_text,
        "p1",
        "--expected-file",
        &file_2a,
        "--note",
        "仍引用旧候选 A",
    ]);
    assert_eq!(stale_adopt.status.code(), Some(5));
    let unchanged: Value = serde_json::from_slice(&run_custom(&["get"]).stdout).unwrap();
    assert_eq!(unchanged["version"], after_a["version"]);
    assert_eq!(
        unchanged["deck"]["pages"][0]["native"]["file"],
        adopted_a_file
    );

    // 3. Re-read result_file from run show and adopt B with updated comparison note.
    let shown_b: Value =
        serde_json::from_slice(&run_custom(&["run", "show", &run2_text]).stdout).unwrap();
    let file_b = shown_b["runs"][0]["pages"][0]["result_file"]
        .as_str()
        .unwrap()
        .to_owned();
    assert_ne!(file_2a, file_b);
    let adopt_b = run_custom(&[
        "run",
        "adopt",
        &run2_text,
        "p1",
        "--expected-file",
        &file_b,
        "--note",
        "标题右移避开左侧色条，与最新并排图一致",
    ]);
    assert!(adopt_b.status.success());
    let after_b: Value = serde_json::from_slice(&run_custom(&["get"]).stdout).unwrap();
    let adopted_b_file = after_b["deck"]["pages"][0]["native"]["file"]
        .as_str()
        .unwrap()
        .to_owned();
    assert_ne!(adopted_b_file, adopted_a_file);
    let adopted_b_pack: Value = serde_json::from_slice(
        &std::fs::read(Store::open(&path).unwrap().file(&adopted_b_file).unwrap()).unwrap(),
    )
    .unwrap();
    assert_eq!(adopted_b_pack["plan"]["ops"][0]["bbox"][0], 80);
}

#[test]
fn boilerplate_note_warns_without_blocking_adopt_and_blank_note_still_exits_2() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    cli(path, &["new", path.to_str().unwrap()]);
    edit(
        path,
        json!({"order":["p1"],"pages":[{"id":"p1","content":{"title":"Alpha"}}]}),
    );
    attach_originals(path, &["p1"]);
    let run = cli(path, &["run", "start", "native", "--pages", "p1"]);
    let run_id = run["runs"][0]["id"].as_i64().unwrap();
    let run_text = run_id.to_string();
    seed_native_candidate(path, run_id, "p1", [40, 30, 500, 48], [24, 24, 10, 36]);
    for note in ["", " \n "] {
        let failed = command(path, &["run", "adopt", &run_text, "p1", "--note", note]);
        assert_eq!(failed.status.code(), Some(2));
        assert!(String::from_utf8_lossy(&failed.stderr).contains("--note"));
    }
    let adopted = cli(path, &["run", "adopt", &run_text, "p1", "--note", "已核对"]);
    assert_eq!(warning_codes(&adopted["warnings"]), ["note_unspecific"]);
    assert_eq!(adopted["warnings"][0]["level"], "warning");
    let store = Store::open(path).unwrap();
    let file = store.current().unwrap().deck.pages[0]
        .native
        .as_ref()
        .unwrap()
        .file
        .clone();
    let pack: Value =
        serde_json::from_slice(&std::fs::read(store.file(&file).unwrap()).unwrap()).unwrap();
    assert_eq!(pack["note"], "已核对");
    assert!(pack.get("warnings").is_none());
    drop(store);
    let specific = "已查看并排图，四来源汇入数据的方向明确，四行来源及获取方式和用途完整，底部保留数据责任、更新与适用条件。";
    let adopted = cli(path, &["run", "adopt", &run_text, "p1", "--note", specific]);
    assert!(adopted.get("warnings").is_none());
    let adopted = cli(
        path,
        &["run", "adopt", &run_text, "p1", "--note", "已查看并排图。"],
    );
    assert_eq!(warning_codes(&adopted["warnings"]), ["note_unspecific"]);
}

#[test]
fn adopt_reports_shared_layout_for_three_result_pages_in_this_run() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    cli(path, &["new", path.to_str().unwrap()]);
    edit(
        path,
        json!({"order":["p1","p2","p3"],"pages":[
            {"id":"p1","content":{"title":"Alpha"}},
            {"id":"p2","content":{"title":"Beta"}},
            {"id":"p3","content":{"title":"Gamma"}}
        ]}),
    );
    attach_originals(path, &["p1", "p2", "p3"]);
    let run = cli(path, &["run", "start", "native", "--pages", "p1,p2,p3"]);
    let run_id = run["runs"][0]["id"].as_i64().unwrap();
    for page in ["p1", "p2", "p3"] {
        seed_native_candidate(path, run_id, page, [40, 30, 500, 48], [24, 24, 10, 36]);
    }
    let adopted = cli(
        path,
        &[
            "run",
            "adopt",
            &run_id.to_string(),
            "p2",
            "--note",
            "标题框在原图标题带内，三列顺序与原图一致",
        ],
    );
    let ids: Vec<_> = adopted["warnings"]
        .as_array()
        .unwrap()
        .iter()
        .map(|warning| warning["page_id"].as_str().unwrap())
        .collect();
    assert_eq!(ids, ["p1", "p2", "p3"]);
    assert_eq!(
        warning_codes(&adopted["warnings"]),
        ["shared_layout", "shared_layout", "shared_layout"]
    );
}

#[test]
#[ignore = "needs soffice; runs in the render job"]
fn corrupt_sibling_pack_still_lets_the_other_page_result_and_adopt() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    cli(path, &["new", path.to_str().unwrap()]);
    edit(
        path,
        json!({"order":["p1","p2"],"pages":[
            {"id":"p1","content":{"title":"Alpha"}},
            {"id":"p2","content":{"title":"Beta"}}
        ]}),
    );
    python(&[
        "-c",
        "from PIL import Image; import sys; from pathlib import Path; p=Path(sys.argv[1]); Image.new('RGB',(800,450),'white').save(p/'source.png'); Image.new('RGB',(40,40),'teal').save(p/'asset.png'); print('{}')",
        path.to_str().unwrap(),
    ]);
    let image =
        cli(path, &["run", "start", "image", "--pages", "p1,p2"])["runs"][0]["id"].to_string();
    for id in ["p1", "p2"] {
        cli(
            path,
            &[
                "run",
                "result",
                &image,
                id,
                path.join("source.png").to_str().unwrap(),
            ],
        );
    }
    let run_id = cli(path, &["run", "start", "native", "--pages", "p1,p2"])["runs"][0]["id"]
        .as_i64()
        .unwrap();
    seed_native_candidate(path, run_id, "p1", [40, 30, 500, 48], [24, 24, 10, 36]);
    let store = Store::open(path).unwrap();
    let corrupt: String = store
        .connection
        .query_row(
            "SELECT result_file FROM run_pages WHERE run_id=?1 AND page_id=?2",
            (run_id, "p1"),
            |row| row.get(0),
        )
        .unwrap();
    std::fs::write(store.file(&corrupt).unwrap(), b"not a pack").unwrap();
    drop(store);
    let plan = shared_plan(path, "p2", "Beta", 180);
    let run_text = run_id.to_string();
    let result = cli(
        path,
        &["run", "result", &run_text, "p2", plan.to_str().unwrap()],
    );
    assert_eq!(result["adopted"], false);
    let adopted = cli(
        path,
        &[
            "run",
            "adopt",
            &run_text,
            "p2",
            "--note",
            "标题框在原图标题带内，中部椭圆比前一页更低",
        ],
    );
    assert_eq!(adopted["runs"][0]["pages"][1]["status"], "done");
    let failed = command(
        path,
        &[
            "run",
            "adopt",
            &run_text,
            "p1",
            "--note",
            "标题框在原图标题带内，这一页的包已损坏",
        ],
    );
    assert_ne!(failed.status.code(), Some(0));
}

fn shared_plan(path: &Path, page: &str, title: &str, body_y: i64) -> std::path::PathBuf {
    let plan = json!({"schema":"deck.native_plan.v1", "page":page,
    "canvas_px":{"w":800,"h":450},"background":"FFFFFF","ops":[
        {"op":"text","text":title,"atom_id":format!("atom:{page}:title"),
         "bbox":[40,30,500,48],"size":32},
        {"op":"shape","type":"rect","bbox":[24,24,10,36],"fill":"CCDDEE"},
        {"op":"text","text":"","atom_id":format!("atom:{page}:subtitle"),"bbox":[40,90,500,12],"size":12},
        {"op":"shape","type":"ellipse","bbox":[80,body_y,60,24],"fill":"225588"},
        {"op":"image","file":"asset.png","bbox":[20,200,80,80]},
        {"op":"icon","icon_id":"tabler-outline/anchor","bbox":[200,200,40,40]}
    ]});
    let filename = path.join(format!("{page}-plan.json"));
    std::fs::write(&filename, plan.to_string()).unwrap();
    filename
}

#[test]
#[ignore = "needs soffice; runs in the render job"]
fn shared_layout_on_build_keeps_readback_pass() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    cli(path, &["new", path.to_str().unwrap()]);
    edit(
        path,
        json!({"order":["p1","p2","p3"],"pages":[
            {"id":"p1","content":{"title":"Alpha"},"notes":"第一页讲稿"},
            {"id":"p2","content":{"title":"Beta"},"notes":"第二页讲稿"},
            {"id":"p3","content":{"title":"Gamma"},"notes":"第三页讲稿"}
        ]}),
    );
    python(&[
        "-c",
        "from PIL import Image; import sys; from pathlib import Path; p=Path(sys.argv[1]); Image.new('RGB',(800,450),'white').save(p/'source.png'); Image.new('RGB',(40,40),'teal').save(p/'asset.png'); print('{}')",
        path.to_str().unwrap(),
    ]);
    let image =
        cli(path, &["run", "start", "image", "--pages", "p1,p2,p3"])["runs"][0]["id"].to_string();
    for id in ["p1", "p2", "p3"] {
        cli(
            path,
            &[
                "run",
                "result",
                &image,
                id,
                path.join("source.png").to_str().unwrap(),
            ],
        );
    }
    let run_id =
        cli(path, &["run", "start", "native", "--pages", "p1,p2,p3"])["runs"][0]["id"].to_string();
    let plans = [
        shared_plan(path, "p1", "Alpha", 140),
        shared_plan(path, "p2", "Beta", 180),
        shared_plan(path, "p3", "Gamma", 220),
    ];
    for (index, plan_path) in plans.iter().enumerate() {
        let page = format!("p{}", index + 1);
        let result = cli(
            path,
            &["run", "result", &run_id, &page, plan_path.to_str().unwrap()],
        );
        assert_eq!(result["adopted"], false);
        let codes = result["findings"]
            .get("warnings")
            .map(warning_codes)
            .unwrap_or_default();
        if index < 2 {
            assert!(!codes.contains(&"shared_layout"), "{codes:?}");
        } else {
            assert_eq!(codes, ["shared_layout"]);
        }
        assert!(!codes.contains(&"canvas_not_original"));
    }
    for (page, note) in [
        ("p1", "标题框在原图标题带内，左侧色条与原图同宽"),
        ("p2", "标题框在原图标题带内，中部椭圆比前一页更低"),
        ("p3", "标题框在原图标题带内，底部图标仍在右侧"),
    ] {
        let adopted = cli(path, &["run", "adopt", &run_id, page, "--note", note]);
        assert_eq!(
            warning_codes(&adopted["warnings"]),
            ["shared_layout", "shared_layout", "shared_layout"]
        );
    }
    let built = cli(path, &["build"]);
    assert_eq!(built["findings"]["status"], "pass");
    assert_eq!(
        warning_codes(&built["warnings"]),
        ["shared_layout", "shared_layout", "shared_layout"]
    );
    let exported = cli(path, &["export", "pptx"]);
    assert_eq!(
        warning_codes(&exported["warnings"]),
        ["shared_layout", "shared_layout", "shared_layout"]
    );
}

#[test]
fn native_result_rejects_escaped_and_non_png_jpeg_image_assets_without_storing_files() {
    let temp = tempfile::tempdir().unwrap();
    let project = temp.path().join("project");
    let outside = temp.path().join("secret.png");
    // Minimal valid 1x1 PNG so image run result accepts it cleanly.
    let png: &[u8] = &[
        0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0x00, 0x00, 0x00, 0x0d, 0x49, 0x48, 0x44,
        0x52, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01, 0x08, 0x02, 0x00, 0x00, 0x00, 0x90,
        0x77, 0x53, 0xde, 0x00, 0x00, 0x00, 0x0c, 0x49, 0x44, 0x41, 0x54, 0x08, 0xd7, 0x63, 0xf8,
        0xcf, 0xc0, 0x00, 0x00, 0x03, 0x01, 0x01, 0x00, 0x18, 0xdd, 0x8d, 0xb0, 0x00, 0x00, 0x00,
        0x00, 0x49, 0x45, 0x4e, 0x44, 0xae, 0x42, 0x60, 0x82,
    ];
    std::fs::write(&outside, png).unwrap();

    cli(
        &project,
        &["new", project.to_str().unwrap(), "--title", "原生路径测试"],
    );
    edit(
        &project,
        json!({"order":["p1"],"pages":[{"id":"p1","purpose":"说明","layout":"左图右文","content":{"title":"合成标题"}}]}),
    );
    let image_run =
        cli(&project, &["run", "start", "image", "--pages", "p1"])["runs"][0]["id"].to_string();
    cli(
        &project,
        &["run", "result", &image_run, "p1", outside.to_str().unwrap()],
    );
    let run_id =
        cli(&project, &["run", "start", "native", "--pages", "p1"])["runs"][0]["id"].to_string();

    let work_dir = temp.path().join("plan-work");
    std::fs::create_dir_all(&work_dir).unwrap();
    let gif_path = work_dir.join("anim.gif");
    std::fs::write(&gif_path, b"GIF89a\x01\x00\x01\x00").unwrap();
    #[cfg(unix)]
    std::os::unix::fs::symlink(&outside, work_dir.join("link.png")).unwrap();

    let files_dir = project.join(".deck/files");
    let before_count = std::fs::read_dir(&files_dir).unwrap().count();

    let mut bad_files = vec![
        outside.to_str().unwrap().to_string(),
        "../secret.png".to_string(),
        "anim.gif".to_string(),
        "missing.png".to_string(),
    ];
    #[cfg(unix)]
    bad_files.push("link.png".to_string());

    for bad in bad_files {
        let plan_path = work_dir.join("plan.json");
        let plan = json!({
            "schema": "deck.native_plan.v1",
            "page": "p1",
            "canvas_px": {"w": 800, "h": 450},
            "background": "FFFFFF",
            "ops": [
                {"op": "text", "atom_id": "p1:title", "text": "合成标题", "bbox": [20, 20, 300, 40]},
                {"op": "image", "file": bad, "bbox": [500, 100, 100, 100]}
            ]
        });
        std::fs::write(&plan_path, serde_json::to_vec(&plan).unwrap()).unwrap();
        let output = command(
            &project,
            &["run", "result", &run_id, "p1", plan_path.to_str().unwrap()],
        );
        assert_eq!(
            output.status.code(),
            Some(2),
            "expected exit 2 for {bad}, stderr={}",
            String::from_utf8_lossy(&output.stderr)
        );
        assert_eq!(
            std::fs::read_dir(&files_dir).unwrap().count(),
            before_count,
            "rejected asset {bad} must not write into .deck/files"
        );
    }
}

#[test]
fn native_cli_icon_search_crop_and_validate_end_to_end() {
    let temp = tempfile::tempdir().unwrap();
    let project = temp.path().join("project");

    // 1. deck icon search works for both Chinese commercial terms and English tags without needing a project.
    let zh = cli(&project, &["icon", "search", "供应链", "--limit", "5"]);
    assert_eq!(zh["query"], "供应链");
    let zh_ids: Vec<&str> = zh["icons"]
        .as_array()
        .unwrap()
        .iter()
        .map(|item| item["icon_id"].as_str().unwrap())
        .collect();
    assert!(!zh_ids.is_empty());
    assert!(
        zh_ids.iter().all(|id| id.starts_with("tabler-outline/")),
        "unexpected icon ids: {zh_ids:?}"
    );
    assert!(
        zh_ids
            .iter()
            .any(|id| id.contains("truck") || id.contains("package")),
        "expected supply-chain icon in {zh_ids:?}"
    );

    let en = cli(&project, &["icon", "search", "shield", "--limit", "5"]);
    let en_ids: Vec<&str> = en["icons"]
        .as_array()
        .unwrap()
        .iter()
        .map(|item| item["icon_id"].as_str().unwrap())
        .collect();
    assert_eq!(en_ids.first().copied(), Some("tabler-outline/shield"));

    // 2. Prepare project with a 400x200 source PNG and start a native run.
    cli(
        &project,
        &["new", project.to_str().unwrap(), "--title", "C16 原生命令"],
    );
    edit(
        &project,
        json!({
            "order": ["p1"],
            "pages": [{
                "id": "p1",
                "purpose": "演示原生工具链",
                "layout": "左图右文",
                "content": {"title": "供应链安全方案", "subtitle": "核心举措"}
            }]
        }),
    );
    let source_img = temp.path().join("source.png");
    let py = std::env::var_os("DECK_TOOLS_PYTHON").expect("install this worktree's deck-tools");
    let made = Command::new(py)
        .args([
            "-c",
            "from PIL import Image; import sys; Image.new('RGB', (400, 200), (240, 245, 250)).save(sys.argv[1])",
            source_img.to_str().unwrap(),
        ])
        .output()
        .unwrap();
    assert!(made.status.success());

    let image_run =
        cli(&project, &["run", "start", "image", "--pages", "p1"])["runs"][0]["id"].to_string();
    cli(
        &project,
        &[
            "run",
            "result",
            &image_run,
            "p1",
            source_img.to_str().unwrap(),
        ],
    );
    let started = cli(&project, &["run", "start", "native", "--pages", "p1"]);
    let run_id = started["runs"][0]["id"].to_string();
    let work_dir =
        Path::new(started["runs"][0]["pages"][0]["work"].as_str().unwrap()).to_path_buf();
    let task_md = std::fs::read_to_string(work_dir.join("task.md")).unwrap();
    assert!(task_md.contains("deck icon search"));
    assert!(task_md.contains("deck run crop"));
    assert!(task_md.contains("deck run validate"));

    // 3. deck run crop writes only into work/<run>/<ordinal>/assets/<name>.png and rejects path traversal.
    let cropped = cli(
        &project,
        &[
            "run",
            "crop",
            &run_id,
            "p1",
            "--bbox",
            "20,10,120,80",
            "--name",
            "hero_card",
        ],
    );
    assert_eq!(cropped["relative_path"], "assets/hero_card.png");
    assert_eq!(cropped["width"], 120);
    assert_eq!(cropped["height"], 80);
    assert_eq!(cropped["format"], "PNG");
    let expected_crop = work_dir.join("assets").join("hero_card.png");
    assert!(expected_crop.is_file());
    assert_eq!(
        Path::new(cropped["path"].as_str().unwrap())
            .canonicalize()
            .unwrap(),
        expected_crop.canonicalize().unwrap()
    );

    let bad_crop = command(
        &project,
        &[
            "run",
            "crop",
            &run_id,
            "p1",
            "--bbox",
            "0,0,50,50",
            "--name",
            "../escape",
        ],
    );
    assert_eq!(bad_crop.status.code(), Some(2));

    // 4. deck run validate checks valid plans and catches bad colors / escaped paths without changing DB.
    let before_version = Store::open(&project).unwrap().current().unwrap().version;
    let plan_path = work_dir.join("plan.json");
    let valid_plan = json!({
        "schema": "deck.native_plan.v1",
        "page": "p1",
        "canvas_px": {"w": 400, "h": 200},
        "background": "#FFFFFF",
        "ops": [
            {"op": "text", "atom_id": "atom:p1:title", "text": "供应链安全方案", "bbox": [20, 20, 200, 36]},
            {"op": "text", "atom_id": "atom:p1:subtitle", "text": "核心举措", "bbox": [20, 56, 200, 20]},
            {"op": "icon", "icon_id": en_ids[0], "bbox": [240, 20, 32, 32], "color": "#225588"},
            {"op": "image", "file": "assets/hero_card.png", "bbox": [20, 80, 120, 80]}
        ]
    });
    std::fs::write(&plan_path, serde_json::to_vec_pretty(&valid_plan).unwrap()).unwrap();
    let validated = cli(
        &project,
        &[
            "run",
            "validate",
            &run_id,
            "p1",
            plan_path.to_str().unwrap(),
        ],
    );
    assert_eq!(validated["valid"], true);
    assert_eq!(validated["atoms"], 2);

    // Ensure run validate did not submit result or modify version.
    assert_eq!(
        Store::open(&project).unwrap().current().unwrap().version,
        before_version
    );
    let shown = cli(&project, &["run", "show", &run_id]);
    assert_eq!(shown["runs"][0]["pages"][0]["status"], "pending");

    // Invalid hex color -> exit 2
    let bad_color_path = work_dir.join("bad-color.json");
    let bad_color = json!({
        "schema": "deck.native_plan.v1",
        "page": "p1",
        "canvas_px": {"w": 400, "h": 200},
        "background": "not-a-color",
        "ops": [
            {"op": "text", "atom_id": "atom:p1:title", "text": "供应链安全方案", "bbox": [20, 20, 200, 36]}
        ]
    });
    std::fs::write(&bad_color_path, serde_json::to_vec(&bad_color).unwrap()).unwrap();
    let color_out = command(
        &project,
        &[
            "run",
            "validate",
            &run_id,
            "p1",
            bad_color_path.to_str().unwrap(),
        ],
    );
    assert_eq!(color_out.status.code(), Some(2));

    // Escaped image path -> exit 2
    let bad_path_plan = work_dir.join("bad-path.json");
    let bad_path = json!({
        "schema": "deck.native_plan.v1",
        "page": "p1",
        "canvas_px": {"w": 400, "h": 200},
        "background": "#FFFFFF",
        "ops": [
            {"op": "text", "atom_id": "atom:p1:title", "text": "供应链安全方案", "bbox": [20, 20, 200, 36]},
            {"op": "image", "file": "../outside.png", "bbox": [20, 80, 120, 80]}
        ]
    });
    std::fs::write(&bad_path_plan, serde_json::to_vec(&bad_path).unwrap()).unwrap();
    let path_out = command(
        &project,
        &[
            "run",
            "validate",
            &run_id,
            "p1",
            bad_path_plan.to_str().unwrap(),
        ],
    );
    assert_eq!(path_out.status.code(), Some(2));
}

#[test]
fn mixed_svg_and_native_deck_builds_all_three_slides_and_passes_readback() {
    let temp = tempfile::tempdir().unwrap();
    let project = temp.path().join("mixed-project");

    // Pick a system font guaranteed to be installed in both macOS and Ubuntu CI.
    let font_out = Command::new("fc-match")
        .args(["-f", "%{family}", "sans-serif"])
        .output()
        .unwrap();
    let family = String::from_utf8_lossy(&font_out.stdout)
        .split(',')
        .next()
        .unwrap_or("DejaVu Sans")
        .trim()
        .to_string();

    cli(
        &project,
        &["new", project.to_str().unwrap(), "--title", "混合构建测试"],
    );
    edit(
        &project,
        json!({
            "style": {"fonts": [&family]},
            "order": ["p1", "p2", "p3"],
            "pages": [
                {"id": "p1", "purpose": "概述", "layout": "单栏", "notes": "第一页讲稿", "content": {"title": "SVG 第一页"}},
                {"id": "p2", "purpose": "细节", "layout": "双栏", "notes": "第二页讲稿", "content": {"title": "SVG 第二页"}},
                {"id": "p3", "purpose": "结论", "layout": "卡片", "notes": "第三页讲稿", "content": {"title": "Native 第三页"}}
            ]
        }),
    );

    let store = Store::open(&project).unwrap();
    let mut deck = store.current().unwrap().deck;

    let svg1 = format!(
        r##"<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720"><rect x="0" y="0" width="1280" height="720" fill="#FFFFFF"/><text x="60" y="90" font-family="{family}" font-size="32" fill="#111111" data-atom-id="atom:p1:title">SVG 第一页</text></svg>"##
    );
    let svg2 = format!(
        r##"<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720"><rect x="0" y="0" width="1280" height="720" fill="#F8FAFC"/><text x="60" y="90" font-family="{family}" font-size="32" fill="#111111" data-atom-id="atom:p2:title">SVG 第二页</text></svg>"##
    );
    let f1 = store.add_file(svg1.as_bytes(), "svg").unwrap();
    let f2 = store.add_file(svg2.as_bytes(), "svg").unwrap();
    let pack3 = json!({
        "plan": {
            "schema": "deck.native_plan.v1",
            "page": "p3",
            "canvas_px": {"w": 1280, "h": 720},
            "background": "#FFFFFF",
            "ops": [
                {"op": "text", "atom_id": "atom:p3:title", "text": "Native 第三页", "bbox": [60, 50, 600, 60], "font": &family, "size": 32, "color": "#1D4ED8"}
            ]
        },
        "assets": [],
        "render_png": "",
        "note": "标题框与文字一致"
    });
    let f3 = store
        .add_file(&serde_json::to_vec(&pack3).unwrap(), "native.json")
        .unwrap();

    deck.pages[0].svg = Some(Artifact {
        file: f1,
        basis: ops::basis("svg", &deck, &deck.pages[0]).unwrap(),
    });
    deck.pages[1].svg = Some(Artifact {
        file: f2,
        basis: ops::basis("svg", &deck, &deck.pages[1]).unwrap(),
    });
    deck.pages[2].native = Some(Artifact {
        file: f3,
        basis: ops::basis("native", &deck, &deck.pages[2]).unwrap(),
    });

    let mut store = Store::open(&project).unwrap();
    let tx = store.transaction().unwrap();
    store::append(&tx, &mut deck, "Adopt mixed SVG and native pages").unwrap();
    tx.commit().unwrap();

    let status = ops::artifact_status(&deck).unwrap();
    assert_eq!(status["build_mode"], "mixed");
    assert_eq!(status["missing_pages"], json!([]));

    let built = cli(&project, &["build"]);
    assert_eq!(built["build_mode"], "mixed");
    assert_eq!(built["missing_pages"], json!([]));
    assert_eq!(built["findings"]["status"], "pass");
    assert_eq!(built["findings"]["findings"], json!([]));

    let detail = ops::build_detail(&project, built["id"].as_i64().unwrap()).unwrap();
    assert_eq!(detail["pages"].as_array().unwrap().len(), 3);
    assert_eq!(detail["readback_matches_current"], true);
}

#[test]
fn corporate_theme_set_build_clear_and_v7_db_compatibility() {
    let temp = tempfile::tempdir().unwrap();
    let project = temp.path().join("theme-project");
    let template_path = temp.path().join("corp-template.pptx");

    let py = std::env::var_os("DECK_TOOLS_PYTHON").expect("install this worktree's deck-tools");
    let make_script = r#"
import sys, zipfile
from pptx import Presentation
from pptx.util import Inches

out = sys.argv[1]
prs = Presentation()
prs.core_properties.author = 'Template Author'
prs.slide_masters[0].placeholders[0].text_frame.text = '企业母版页眉标记'
s = prs.slides.add_slide(prs.slide_layouts[6])
s.shapes.add_textbox(Inches(1), Inches(1), Inches(4), Inches(1)).text_frame.text = '旧模板遗留内容'
s.notes_slide.notes_text_frame.text = '旧模板私密讲稿'
prs.save(out)
with zipfile.ZipFile(out) as zin:
    files = {i.filename: zin.read(i.filename) for i in zin.infolist() if not i.is_dir()}
files['ppt/theme/theme1.xml'] = files['ppt/theme/theme1.xml'].replace(b'4472C4', b'13579B').replace(b'4F81BD', b'13579B')
files['ppt/comments/comment1.xml'] = b'<?xml version="1.0" encoding="UTF-8"?><p:cmLst xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"><p:cm><p:text>private_comment</p:text></p:cm></p:cmLst>'
with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as zout:
    for k, v in files.items():
        zout.writestr(k, v)
"#;
    let made = Command::new(&py)
        .args(["-c", make_script, template_path.to_str().unwrap()])
        .output()
        .unwrap();
    assert!(
        made.status.success(),
        "{}",
        String::from_utf8_lossy(&made.stderr)
    );

    let font_out = Command::new("fc-match")
        .args(["-f", "%{family}", "sans-serif"])
        .output()
        .unwrap();
    let family = String::from_utf8_lossy(&font_out.stdout)
        .split(',')
        .next()
        .unwrap_or("DejaVu Sans")
        .trim()
        .to_string();

    cli(
        &project,
        &["new", project.to_str().unwrap(), "--title", "母版主题测试"],
    );
    edit(
        &project,
        json!({
            "style": {"fonts": [&family]},
            "order": ["p1"],
            "pages": [{"id": "p1", "purpose": "说明", "layout": "单栏", "notes": "新讲稿", "content": {"title": "正式内容标题"}}]
        }),
    );

    // Simulate a legacy v7 database: read-only open/show must NOT mutate user_version.
    {
        let store = Store::open(&project).unwrap();
        store
            .connection
            .pragma_update(None, "user_version", 7)
            .unwrap();
    }
    let _ = ops::show(&project).unwrap();
    assert_eq!(
        Store::open(&project)
            .unwrap()
            .connection
            .pragma_query_value(None, "user_version", |r| r.get::<_, i64>(0))
            .unwrap(),
        7
    );

    // deck style theme set sanitizes the corporate template, upgrades v7 -> v8, and records style.theme.
    let set_res = cli(
        &project,
        &["style", "theme", "set", template_path.to_str().unwrap()],
    );
    let theme_file = set_res["theme"].as_str().unwrap().to_string();
    assert!(theme_file.ends_with(".pptx"));
    assert!(set_res["layouts"].as_u64().unwrap() >= 1);
    assert_eq!(
        Store::open(&project)
            .unwrap()
            .connection
            .pragma_query_value(None, "user_version", |r| r.get::<_, i64>(0))
            .unwrap(),
        store::FORMAT_VERSION
    );

    // Adopt a native slide and build with the corporate theme.
    let mut store = Store::open(&project).unwrap();
    let mut deck = store.current().unwrap().deck;
    let pack = json!({
        "plan": {
            "schema": "deck.native_plan.v1",
            "page": "p1",
            "canvas_px": {"w": 1280, "h": 720},
            "background": "#FFFFFF",
            "ops": [
                {"op": "text", "atom_id": "atom:p1:title", "text": "正式内容标题", "bbox": [60, 90, 500, 60], "font": &family, "size": 28, "color": "#13579B"}
            ]
        },
        "assets": [],
        "render_png": "",
        "note": "标题与位置一致"
    });
    let native_file = store
        .add_file(&serde_json::to_vec(&pack).unwrap(), "native.json")
        .unwrap();
    deck.pages[0].native = Some(Artifact {
        file: native_file,
        basis: ops::basis("native", &deck, &deck.pages[0]).unwrap(),
    });
    let tx = store.transaction().unwrap();
    store::append(&tx, &mut deck, "Adopt p1 native").unwrap();
    tx.commit().unwrap();
    drop(store);

    let built = cli(&project, &["build"]);
    assert_eq!(built["findings"]["status"], "pass");
    let built_pptx = built["path"].as_str().unwrap();

    // Verify output PPTX inherits theme color + master header and leaks ZERO old slides/comments/author.
    let verify_script = r#"
import sys, zipfile
from pptx import Presentation

path = sys.argv[1]
prs = Presentation(path)
assert len(prs.slides) == 1, len(prs.slides)
with zipfile.ZipFile(path) as z:
    theme = z.read('ppt/theme/theme1.xml')
    master = z.read('ppt/slideMasters/slideMaster1.xml')
    joined = b''.join(z.read(n) for n in z.namelist() if n.endswith('.xml'))
    assert b'13579B' in theme
    assert '企业母版页眉标记'.encode('utf-8') in master
    assert '旧模板遗留内容'.encode('utf-8') not in joined
    assert '旧模板私密讲稿'.encode('utf-8') not in joined
    assert b'private_comment' not in joined
    assert b'Template Author' not in joined
"#;
    let verified = Command::new(&py)
        .args(["-c", verify_script, built_pptx])
        .output()
        .unwrap();
    assert!(
        verified.status.success(),
        "{}",
        String::from_utf8_lossy(&verified.stderr)
    );

    // Clearing theme resets style.theme to null and invalidates build_digest.
    let cleared = cli(&project, &["style", "theme", "clear"]);
    assert!(cleared["theme"].is_null());
    let exported = cli(&project, &["export", "pptx"]);
    assert_eq!(exported["input_changed"], true);
}

#[test]
#[ignore = "needs soffice; runs in the render job"]
fn native_late_result_uses_durable_start_and_basename_assets_and_keeps_findings_after_adopt() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    ops::new(path, "启动快照".into()).unwrap();
    edit(
        path,
        json!({"order":["p1"],"pages":[{"id":"p1","content":{"title":"Alpha"}}]}),
    );
    python(&[
        "-c",
        "from PIL import Image; import sys; from pathlib import Path; p=Path(sys.argv[1]); Image.new('RGB',(800,450),'white').save(p/'source.png'); Image.new('RGB',(40,40),'teal').save(p/'asset.png'); print('{}')",
        path.to_str().unwrap(),
    ]);
    ops::page_image_upload(
        path,
        "p1",
        &std::fs::read(path.join("source.png")).unwrap(),
        "image/png",
    )
    .unwrap();
    let run = cli(path, &["run", "start", "native", "--pages", "p1"])["runs"][0]["id"]
        .as_i64()
        .unwrap();
    let start = Store::open(path).unwrap().current().unwrap().version;
    let file = plan(path, "p1", "Alpha");
    edit(
        path,
        json!({"pages":[{"id":"p1","content":{"title":"New title"}}]}),
    );
    std::fs::remove_dir_all(path.join(".deck/work")).unwrap();
    let validated = ops::run_validate(path, run, "p1", &file).unwrap();
    assert_eq!(validated["valid"], true);
    let result = Command::new(env!("CARGO_BIN_EXE_deck"))
        .current_dir(path)
        .args(["run", "result", &run.to_string(), "p1", "p1-plan.json"])
        .output()
        .unwrap();
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    let result: Value = serde_json::from_slice(&result.stdout).unwrap();
    assert_eq!(result["checked_version"], start);
    assert_eq!(result["adopted"], false);
    assert_eq!(result["run"]["runs"][0]["pages"][0]["status"], "unadopted");
    let original = ops::run_show(path, Some(run)).unwrap();
    let report = std::fs::read(
        original["runs"][0]["pages"][0]["findings_path"]
            .as_str()
            .unwrap(),
    )
    .unwrap();
    let adopted = ops::run_adopt_with_note(
        path,
        run,
        "p1",
        Some("原图标题与正文保持位置，旧正文按启动版本还原"),
    )
    .unwrap();
    let after = adopted["runs"][0]["pages"][0]["findings_path"]
        .as_str()
        .unwrap();
    assert_eq!(std::fs::read(after).unwrap(), report);
    assert_eq!(
        Store::open(path).unwrap().current().unwrap().deck.pages[0]
            .content
            .title,
        "New title"
    );
}

#[test]
fn put_sanitizes_zero_and_one_slide_themes_without_rewriting_originals() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    ops::new(path, "模板入口".into()).unwrap();
    for count in [0, 1] {
        let input = path.join(format!("raw-{count}.pptx"));
        python(&[
            "-c",
            "from pptx import Presentation; import zipfile,sys,json; p=Presentation(); [p.slides.add_slide(p.slide_layouts[6]) for _ in range(int(sys.argv[2]))]; p.save(sys.argv[1]); z=zipfile.ZipFile(sys.argv[1],'a'); z.writestr('ppt/tags/tag1.xml', '<tag>synthetic-private-tag</tag>'); z.writestr('ppt/media/unused.bin',b'unused-media'); z.close(); print('{}')",
            input.to_str().unwrap(),
            &count.to_string(),
        ]);
        let raw = std::fs::read(&input).unwrap();
        let store = Store::open(path).unwrap();
        let original = store.add_file(&raw, "pptx").unwrap();
        let mut style = store.current().unwrap().deck.style;
        style.theme = Some(original.clone());
        edit(path, json!({"style":style}));
        let snapshot = Store::open(path).unwrap().current().unwrap();
        let cleaned = snapshot.deck.style.theme.unwrap();
        assert_ne!(cleaned, original);
        assert_eq!(std::fs::read(store.file(&original).unwrap()).unwrap(), raw);
        let check = python(&[
            "-c",
            "from pptx import Presentation; import zipfile,sys,json; z=zipfile.ZipFile(sys.argv[1]); print(json.dumps({'slides':len(Presentation(sys.argv[1]).slides),'tag':'ppt/tags/tag1.xml' in z.namelist(),'media':'ppt/media/unused.bin' in z.namelist()}))",
            store.file(&cleaned).unwrap().to_str().unwrap(),
        ]);
        assert_eq!(check, json!({"slides":0,"tag":false,"media":false}));
    }
}

#[test]
fn legacy_native_without_start_version_validates_against_current_content() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    ops::new(path, "旧任务回退".into()).unwrap();
    edit(
        path,
        json!({"order":["p1"],"pages":[{"id":"p1","content":{"title":"Before"}}]}),
    );
    python(&[
        "-c",
        "from PIL import Image; import sys; from pathlib import Path; p=Path(sys.argv[1]); Image.new('RGB',(800,450),'white').save(p/'source.png'); Image.new('RGB',(40,40),'teal').save(p/'asset.png'); print('{}')",
        path.to_str().unwrap(),
    ]);
    ops::page_image_upload(
        path,
        "p1",
        &std::fs::read(path.join("source.png")).unwrap(),
        "image/png",
    )
    .unwrap();
    let run = cli(path, &["run", "start", "native", "--pages", "p1"])["runs"][0]["id"]
        .as_i64()
        .unwrap();
    Store::open(path)
        .unwrap()
        .connection
        .execute("UPDATE runs SET start_version_id=NULL WHERE id=?", [run])
        .unwrap();
    edit(
        path,
        json!({"pages":[{"id":"p1","content":{"title":"After"}}]}),
    );
    let old_plan = plan(path, "p1", "Before");
    assert!(ops::run_validate(path, run, "p1", &old_plan).is_err());
    let current_plan = plan(path, "p1", "After");
    assert_eq!(
        ops::run_validate(path, run, "p1", &current_plan).unwrap()["valid"],
        true
    );
}

#[test]
fn invalid_native_optional_field_exits_2_locates_op_and_keeps_adopted_result() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    ops::new(path, "可选字段定位".into()).unwrap();
    edit(
        path,
        json!({"order":["p1"],"pages":[{"id":"p1","purpose":"说明","layout":"单栏","kind":"explanation","content":{"title":"标题"}}]}),
    );
    python(&[
        "-c",
        "from PIL import Image; import sys; Image.new('RGB',(800,450),'white').save(sys.argv[1]); print('{}')",
        path.join("source.png").to_str().unwrap(),
    ]);
    ops::page_image_upload(
        path,
        "p1",
        &std::fs::read(path.join("source.png")).unwrap(),
        "image/png",
    )
    .unwrap();
    // Seed an already adopted native artifact to prove failed candidate never overwrites it.
    let existing_native = {
        let mut store = Store::open(path).unwrap();
        let file = store
            .add_file(
                &serde_json::to_vec(&json!({"plan":{},"assets":[],"render_png":"","note":"已有"}))
                    .unwrap(),
                "native.json",
            )
            .unwrap();
        let mut deck = store.current().unwrap().deck;
        deck.pages[0].native = Some(Artifact {
            file: file.clone(),
            basis: ops::basis("native", &deck, &deck.pages[0]).unwrap(),
        });
        let tx = store.transaction().unwrap();
        store::append(&tx, &mut deck, "已有原生").unwrap();
        tx.commit().unwrap();
        file
    };
    let run = cli(path, &["run", "start", "native", "--pages", "p1"])["runs"][0]["id"]
        .as_i64()
        .unwrap();
    let bad_plan = path.join("bad-opt.json");
    std::fs::write(
        &bad_plan,
        json!({
            "schema": "deck.native_plan.v1",
            "page": "p1",
            "canvas_px": {"w": 800, "h": 450},
            "background": "FFFFFF",
            "ops": [
                {"op": "shape", "type": "rect", "bbox": [10, 10, 100, 40], "radius": true},
                {"op": "text", "atom_id": "atom:p1:title", "text": "标题", "bbox": [20, 20, 300, 40], "size": 24}
            ]
        })
        .to_string(),
    )
    .unwrap();
    let out = Command::new(env!("CARGO_BIN_EXE_deck"))
        .arg("--project")
        .arg(path)
        .args([
            "run",
            "validate",
            &run.to_string(),
            "p1",
            bad_plan.to_str().unwrap(),
        ])
        .output()
        .unwrap();
    assert_eq!(out.status.code(), Some(2));
    let stderr = String::from_utf8_lossy(&out.stderr);
    assert!(stderr.contains("ops[0].radius"), "{stderr}");
    assert_eq!(
        Store::open(path).unwrap().current().unwrap().deck.pages[0]
            .native
            .as_ref()
            .unwrap()
            .file,
        existing_native
    );
}
