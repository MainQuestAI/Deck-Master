use deck::error::Error;
use deck::model::{Patch, Style};
use deck::store::Store;
use deck::{ops, store};
use serde_json::{Value, json};
use std::path::Path;
use std::sync::{Arc, Barrier};

fn allow_runs(path: &Path) {
    let store = store::Store::open(path).unwrap();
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
    // Fill generation-required page fields for non-gate core fixtures.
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

fn patch(value: Value) -> Patch {
    serde_json::from_value(value).unwrap()
}

fn two_pages(path: &Path) -> i64 {
    ops::new(path, "合成作品".into()).unwrap();
    ops::put(
        path,
        1,
        patch(json!({"order":["p1","p2"], "pages":[
            {"id":"p1","content":{"title":"起点"}}, {"id":"p2","notes":"原讲稿"}
        ]})),
    )
    .unwrap()
    .version
}

#[test]
fn explicit_style_put_preserves_caller_palette_and_fonts() {
    let temp = tempfile::tempdir().unwrap();
    let created = ops::new(temp.path(), "合成作品".into()).unwrap();
    let file = store::Store::open(temp.path())
        .unwrap()
        .add_file(b"synthetic mark", "bin")
        .unwrap();
    let prior = json!({
        "canvas":{"width_px":960,"height_px":720,"slide_width_in":10.0,"slide_height_in":7.5},
        "palette":["#164267","#F5F7FA","#D97706"],
        "fonts":["Noto Sans CJK SC"],
        "assets":[{"id":"mark","file":file,"source":"synthetic","license":"CC0"}]
    });
    let seeded = ops::put(temp.path(), created.version, patch(json!({"style":prior}))).unwrap();
    let style = json!({
        "canvas":prior["canvas"],
        "palette":["#FFFFFF","#14213D"],
        "fonts":["serif"],
        "assets":prior["assets"]
    });
    ops::put(temp.path(), seeded.version, patch(json!({"style":style}))).unwrap();
    let saved = ops::get(temp.path(), None).unwrap();
    assert_eq!(saved["deck"]["style"]["palette"], style["palette"]);
    assert_eq!(saved["deck"]["style"]["fonts"], style["fonts"]);
    assert_eq!(saved["deck"]["style"]["canvas"], prior["canvas"]);
    assert_eq!(saved["deck"]["style"]["assets"], prior["assets"]);
}

#[test]
fn legacy_style_without_palette_or_fonts_still_deserializes_to_empty() {
    let style: Style = serde_json::from_str("{}").unwrap();
    assert!(style.palette.is_empty());
    assert!(style.fonts.is_empty());
}

#[test]
fn missing_attachments_and_reviews_explain_how_to_find_or_add_them() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    ops::new(path, String::new()).unwrap();
    let sha = "0".repeat(64);
    let name = format!("{sha}.png");
    assert_eq!(
        store::Store::open(path)
            .unwrap()
            .file(&name)
            .unwrap_err()
            .to_string(),
        format!("附件 {name} 不存在;请先添加附件")
    );
    assert_eq!(
        ops::project_file(path, &sha).unwrap_err().to_string(),
        format!("附件 {sha} 不存在;请先添加附件")
    );
    let missing = ops::review_resolve(path, 99).unwrap_err().to_string();
    assert!(missing.contains("99"));
    assert!(missing.contains("review list"));
    assert!(missing.contains("--record all"));
}

#[test]
fn incomplete_deck_can_add_reorder_delete_and_export() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    let base = two_pages(path);
    let reordered = ops::put(path, base, patch(json!({"order":["p2","p1"]}))).unwrap();
    assert_eq!(reordered.deck.pages[0].id, "p2");
    let removed = ops::put(
        path,
        reordered.version,
        patch(json!({"order":["p2"],"pages":[{"id":"p1"}]})),
    )
    .unwrap();
    assert_eq!(removed.deck.pages.len(), 1);
    let saved = ops::put(
        path,
        removed.version,
        patch(json!({"pages":[{"id":"p2","todo":["补证据"],"notes":"等待补充"}]})),
    )
    .unwrap();
    let md = ops::export_md(path).unwrap();
    assert!(md.contains("补证据") && md.contains("等待补充"));
    assert_eq!(saved.deck.pages[0].todo, ["补证据"]);
}

#[test]
fn independent_connections_merge_different_pages_and_retry_without_new_version() {
    let temp = tempfile::tempdir().unwrap();
    let base = two_pages(temp.path());
    let barrier = Arc::new(Barrier::new(2));
    let threads: Vec<_> = ["p1", "p2"]
        .into_iter()
        .map(|id| {
            let path = temp.path().to_path_buf();
            let barrier = barrier.clone();
            std::thread::spawn(move || {
                barrier.wait();
                ops::put(
                    &path,
                    base,
                    patch(json!({"pages":[{"id":id,"notes":format!("新讲稿 {id}")}]})),
                )
                .unwrap()
            })
        })
        .collect();
    for thread in threads {
        thread.join().unwrap();
    }
    let current = store::Store::open(temp.path()).unwrap().current().unwrap();
    assert_eq!(current.deck.pages[0].notes, "新讲稿 p1");
    assert_eq!(current.deck.pages[1].notes, "新讲稿 p2");
    let retry = ops::put(
        temp.path(),
        base,
        patch(json!({"pages":[{"id":"p1","notes":"新讲稿 p1"}]})),
    )
    .unwrap();
    assert_eq!(retry.version, current.version);
}

#[test]
fn same_page_conflict_is_atomic_and_reports_current_author_content() {
    let temp = tempfile::tempdir().unwrap();
    let base = two_pages(temp.path());
    let first = ops::put(
        temp.path(),
        base,
        patch(json!({"pages":[{"id":"p1","notes":"先保存"}]})),
    )
    .unwrap();
    let error = ops::put(
        temp.path(),
        base,
        patch(json!({"brief":{"title":"不应写入"},"pages":[{"id":"p1","purpose":"另一处修改"}]})),
    )
    .unwrap_err();
    assert_eq!(error.exit_code(), 5);
    let Error::Conflict { items, .. } = error else {
        panic!("expected conflict")
    };
    assert_eq!(items[0].unit, "pages/p1");
    assert_eq!(items[0].current["notes"], "先保存");
    let current = store::Store::open(temp.path()).unwrap().current().unwrap();
    assert_eq!(current.version, first.version);
    assert_eq!(current.deck.brief.title, "合成作品");
}

#[test]
fn partial_read_roundtrip_keeps_unseen_and_concurrently_changed_pages() {
    let temp = tempfile::tempdir().unwrap();
    let base = two_pages(temp.path());
    let mut partial = ops::get(temp.path(), Some(&["p1".into()])).unwrap();
    assert!(partial["deck"].get("order").is_none());
    assert_eq!(partial["deck"]["pages"].as_array().unwrap().len(), 1);
    partial["deck"]["pages"][0]["notes"] = json!("局部编辑");
    ops::put(
        temp.path(),
        base,
        patch(json!({"pages":[{"id":"p2","notes":"另一作者"}]})),
    )
    .unwrap();
    let saved = ops::put(temp.path(), base, patch(partial["deck"].take())).unwrap();
    assert_eq!(saved.deck.pages.len(), 2);
    assert_eq!(saved.deck.pages[1].notes, "另一作者");
}

#[test]
fn deleting_changed_page_and_divergent_order_conflict() {
    let temp = tempfile::tempdir().unwrap();
    let base = two_pages(temp.path());
    ops::put(
        temp.path(),
        base,
        patch(json!({"pages":[{"id":"p2","notes":"已更新"}]})),
    )
    .unwrap();
    assert_eq!(
        ops::put(
            temp.path(),
            base,
            patch(json!({"order":["p1"],"pages":[{"id":"p2"}]}))
        )
        .unwrap_err()
        .exit_code(),
        5
    );
    let current = store::Store::open(temp.path()).unwrap().current().unwrap();
    ops::put(
        temp.path(),
        current.version,
        patch(json!({"order":["p2","p1"]})),
    )
    .unwrap();
    assert_eq!(
        ops::put(
            temp.path(),
            current.version,
            patch(json!({"order":["p1"],"pages":[{"id":"p2"}]}))
        )
        .unwrap_err()
        .exit_code(),
        5
    );
}

#[test]
fn edit_of_deleted_page_conflicts_but_unchanged_snapshot_can_be_replayed() {
    let temp = tempfile::tempdir().unwrap();
    let base = two_pages(temp.path());
    let snapshot = ops::get(temp.path(), None).unwrap();
    let deleted = ops::put(
        temp.path(),
        base,
        patch(json!({"order":["p1"],"pages":[{"id":"p2"}]})),
    )
    .unwrap();
    assert_eq!(
        ops::put(
            temp.path(),
            base,
            patch(json!({"pages":[{"id":"p2","notes":"晚到编辑"}]}))
        )
        .unwrap_err()
        .exit_code(),
        5
    );
    assert_eq!(
        ops::put(temp.path(), base, patch(snapshot["deck"].clone()))
            .unwrap()
            .version,
        deleted.version
    );
}

#[test]
fn version_get_distinguishes_missing_from_invalid_without_changing_put_or_restore() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    let base = two_pages(path);
    let store = store::Store::open(path).unwrap();
    let saved = store.current().unwrap();
    ops::put(
        path,
        base,
        patch(json!({"pages":[{"id":"p1","notes":"新讲稿"}]})),
    )
    .unwrap();
    ops::review_add(path, Some("p1"), "当前意见", "author", "human").unwrap();
    allow_runs(path);
    ops::run_start(path, "image", &["p1".into()], Some(1)).unwrap();
    let before = ops::workspace(path).unwrap();
    let counts = || -> Vec<i64> {
        ["versions", "runs", "run_pages", "reviews", "builds"]
            .iter()
            .map(|table| {
                store
                    .connection
                    .query_row(&format!("SELECT COUNT(*) FROM {table}"), [], |row| {
                        row.get(0)
                    })
                    .unwrap()
            })
            .collect()
    };
    let before_counts = counts();
    let historical = ops::version_get(path, base).unwrap();
    assert_eq!(historical.version, base);
    assert_eq!(historical.deck, saved.deck);
    assert!(matches!(ops::version_get(path, 99), Err(Error::Missing(_))));
    for version in [0, -1, i64::MIN] {
        assert!(matches!(
            ops::version_get(path, version),
            Err(Error::Input(_))
        ));
    }
    assert!(matches!(
        store::load(&store.connection, 99),
        Err(Error::Input(_))
    ));
    assert!(matches!(
        ops::put(path, 99, patch(json!({}))),
        Err(Error::Input(_))
    ));
    assert!(matches!(ops::restore(path, 99), Err(Error::Input(_))));
    assert_eq!(counts(), before_counts);
    assert_eq!(ops::workspace(path).unwrap(), before);
}

#[test]
fn restore_appends_and_keeps_history_and_files() {
    let temp = tempfile::tempdir().unwrap();
    let base = two_pages(temp.path());
    let store = store::Store::open(temp.path()).unwrap();
    let file = store.add_file(b"synthetic original", "txt").unwrap();
    let restored = ops::restore(temp.path(), 1).unwrap();
    assert!(restored.version > base);
    assert!(restored.deck.pages.is_empty());
    assert_eq!(store::load(&store.connection, base).unwrap().pages.len(), 2);
    assert_eq!(store.history().unwrap().len(), 3);
    assert!(store.file(&file).unwrap().is_file());
}

#[test]
fn table_edits_never_drop_cells_during_export() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    ops::new(path, String::new()).unwrap();
    let submit = |columns: &[&str], cells: &[&str]| {
        let columns = columns
            .iter()
            .map(|id| json!({"id":id,"label":id}))
            .collect::<Vec<_>>();
        let cells = cells
            .iter()
            .enumerate()
            .map(|(index, id)| json!({"column_id":id,"display_text":(index+1).to_string()}))
            .collect::<Vec<_>>();
        ops::put(
            path,
            1,
            patch(json!({"order":["p"],"pages":[{"id":"p","content":{
                "body_blocks":[{"type":"table","columns":columns,"rows":[{"cells":cells}]}]
            }}]})),
        )
    };
    for (columns, cells) in [
        (vec!["name", "cost"], vec!["name", "other"]),
        (vec!["name", "cost"], vec!["cost", "cost"]),
        (vec!["name", "cost"], vec!["cost", ""]),
        (vec!["name"], vec!["", ""]),
        (vec![""], vec!["a2"]),
        (vec!["name", "cost", "cost"], vec!["cost"]),
    ] {
        assert!(matches!(submit(&columns, &cells), Err(Error::Input(_))));
        assert_eq!(Store::open(path).unwrap().current().unwrap().version, 1);
    }
    submit(&["name", "cost", "notes"], &["cost", "name"]).unwrap();
    assert!(ops::export_md(path).unwrap().contains("| 2 | 1 |  |"));
}

#[test]
fn a_legacy_unmapped_cell_does_not_block_unrelated_changes_or_restore() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    let base = two_pages(path);
    let mut store = Store::open(path).unwrap();
    let mut deck = store::load(&store.connection, base).unwrap();
    let page = &mut deck.pages[0];
    let page_id = page.id.clone();
    page.content.body_blocks = serde_json::from_value(json!([{
        "type":"table","id":"t","columns":[{"id":"name"}],
        "rows":[{"id":"r","cells":[{"id":"v","column_id":"unknown","display_text":"15"}]}]
    }]))
    .unwrap();
    let tx = store.transaction().unwrap();
    let old = store::append(&tx, &mut deck, "Legacy table").unwrap();
    tx.commit().unwrap();
    let mut content = ops::get(path, None).unwrap()["deck"]["pages"][0]["content"].clone();
    content["title"] = json!("标题修订");
    let saved = ops::put(
        path,
        old,
        patch(json!({"pages":[{"id":page_id,"content":content}]})),
    )
    .unwrap();
    assert_eq!(
        saved.deck.pages[0].content.body_blocks,
        deck.pages[0].content.body_blocks
    );
    let table = content["body_blocks"][0].clone();
    let duplicate = json!({"body_blocks":[table, table]});
    assert!(matches!(
        ops::put(
            path,
            saved.version,
            patch(json!({"pages":[{"id":page_id,"content":duplicate}]}))
        ),
        Err(Error::Input(_))
    ));
    content["body_blocks"][0]["rows"][0]["cells"][0]["display_text"] = json!("30");
    assert!(matches!(
        ops::put(
            path,
            saved.version,
            patch(json!({"pages":[{"id":page_id,"content":content}]}))
        ),
        Err(Error::Input(_))
    ));
    assert_eq!(ops::restore(path, old).unwrap().deck, deck);
}

#[test]
fn ids_are_repaired_including_nested_bullets_and_table_references_and_retry_is_safe() {
    let temp = tempfile::tempdir().unwrap();
    ops::new(temp.path(), String::new()).unwrap();
    let value = json!({"order":["p1"],"pages":[{"id":"p1","content":{
        "body_blocks":[
            {"type":"paragraph","id":"a1","text":"正文"},
            {"type":"bullets","id":"a1","items":[{"text":"父","children":[{"text":"子"}]}]},
            {"type":"table","columns":[{"id":"duplicate","label":"甲"},{"id":"duplicate","label":"乙"}],"rows":[{"cells":[{"column_id":"duplicate","display_text":"1"},{"column_id":"duplicate","display_text":"2"}]}]}
        ],"labels":[{"text":"标签"}],"footnotes":[{"text":"注"}],"callouts":[{"text":"提示","tone":"emphasis"}]
    }}]});
    let saved = ops::put(temp.path(), 1, patch(value.clone())).unwrap();
    let content = serde_json::to_value(&saved.deck.pages[0].content).unwrap();
    let table = &content["body_blocks"][2];
    assert_ne!(table["columns"][0]["id"], table["columns"][1]["id"]);
    assert_eq!(
        table["columns"][1]["id"],
        table["rows"][0]["cells"][1]["column_id"]
    );
    assert!(ops::export_md(temp.path()).unwrap().contains("| 1 | 2 |"));
    assert_eq!(
        ops::put(temp.path(), 1, patch(value)).unwrap().version,
        saved.version
    );
    let roundtrip = ops::get(temp.path(), None).unwrap();
    assert_eq!(
        ops::put(temp.path(), saved.version, patch(roundtrip["deck"].clone()))
            .unwrap()
            .version,
        saved.version
    );
}

#[test]
fn author_save_never_replaces_material_or_artifact_fields() {
    let temp = tempfile::tempdir().unwrap();
    let base = two_pages(temp.path());
    let mut store = store::Store::open(temp.path()).unwrap();
    let mut current = store.current().unwrap().deck;
    current.pages[0].image = Some(deck::model::Artifact {
        file: "synthetic-image".into(),
        basis: "basis".into(),
    });
    let tx = store.transaction().unwrap();
    store::append(&tx, &mut current, "test artifact arrival").unwrap();
    tx.commit().unwrap();
    let saved = ops::put(temp.path(), base, patch(json!({"materials":[],"pages":[{"id":"p1","notes":"改讲稿","image":{"file":"overwrite","basis":"old"},"svg":null,"preview":null}]}))).unwrap();
    assert_eq!(
        saved.deck.pages[0].image.as_ref().unwrap().file,
        "synthetic-image"
    );
}

#[test]
fn older_database_migrates_without_losing_versions_and_newer_database_is_refused() {
    let temp = tempfile::tempdir().unwrap();
    two_pages(temp.path());
    let store = store::Store::open(temp.path()).unwrap();
    store
        .connection
        .execute_batch(
            "DROP TABLE reviews; DROP TABLE run_pages; DROP TABLE runs; DROP TABLE builds; PRAGMA user_version=0;",
        )
        .unwrap();
    drop(store);
    let store = store::Store::open(temp.path()).unwrap();
    assert_eq!(store.current().unwrap().deck.pages.len(), 2);
    assert_eq!(
        store
            .connection
            .pragma_query_value(None, "user_version", |r| r.get::<_, i64>(0))
            .unwrap(),
        6
    );
    store
        .connection
        .pragma_update(None, "user_version", 99)
        .unwrap();
    drop(store);
    assert!(matches!(
        store::Store::open(temp.path()),
        Err(Error::Input(_))
    ));
}

#[test]
fn invalid_patch_does_not_write_and_existing_project_is_never_reinitialized() {
    let temp = tempfile::tempdir().unwrap();
    let base = two_pages(temp.path());
    assert!(ops::new(temp.path(), String::new()).is_err());
    for invalid in [
        json!({"order":["p1","p1"]}),
        json!({"pages":[{"id":"p3"}]}),
        json!({"order":["p3"]}),
        json!({"order":[]}),
        json!({"pages":[{"id":"p1"},{"id":"p1"}]}),
    ] {
        assert_eq!(
            ops::put(temp.path(), base, patch(invalid))
                .unwrap_err()
                .exit_code(),
            2
        );
    }
    assert_eq!(
        store::Store::open(temp.path())
            .unwrap()
            .current()
            .unwrap()
            .version,
        base
    );
}

#[test]
fn attachment_deduplication_does_not_rewrite_original() {
    let temp = tempfile::tempdir().unwrap();
    ops::new(temp.path(), String::new()).unwrap();
    let store = store::Store::open(temp.path()).unwrap();
    let one = store.add_file(b"same bytes", "txt").unwrap();
    let two = store.add_file(b"same bytes", "txt").unwrap();
    assert_eq!(one, two);
    assert_eq!(
        std::fs::read_dir(store.root.join("files")).unwrap().count(),
        1
    );
    assert_eq!(
        std::fs::read(store.file(&one).unwrap()).unwrap(),
        b"same bytes"
    );
    assert!(store.file("../../outside").is_err());
}

#[test]
fn all_three_way_cases_apply_to_brief_framing_and_style() {
    let temp = tempfile::tempdir().unwrap();
    ops::new(temp.path(), String::new()).unwrap();
    let first = ops::put(temp.path(), 1, patch(json!({"brief":{"title":"甲"}}))).unwrap();
    let next = ops::put(
        temp.path(),
        1,
        patch(json!({"brief":{},"framing":{"thesis":"主张"},"style":{"fonts":["sans-serif"]}})),
    )
    .unwrap();
    assert_eq!(next.deck.brief.title, "甲");
    assert_eq!(next.deck.framing.thesis, "主张");
    assert!(next.version > first.version);
    assert_eq!(
        ops::put(temp.path(), 1, patch(json!({"brief":{"title":"甲"}})))
            .unwrap()
            .version,
        next.version
    );
    assert_eq!(
        ops::put(temp.path(), 1, patch(json!({"style":{"fonts":["serif"]}})))
            .unwrap_err()
            .exit_code(),
        5
    );
    assert_eq!(
        ops::put(
            temp.path(),
            1,
            patch(json!({"framing":{"thesis":"另一主张"}}))
        )
        .unwrap_err()
        .exit_code(),
        5
    );
}

#[test]
fn new_and_written_databases_use_wal_and_allow_concurrent_reads() {
    let temp = tempfile::tempdir().unwrap();
    ops::new(temp.path(), "WAL 作品".into()).unwrap();
    let mode = |path: &Path| -> String {
        store::Store::open(path)
            .unwrap()
            .connection
            .pragma_query_value(None, "journal_mode", |row| row.get(0))
            .unwrap()
    };
    assert_eq!(mode(temp.path()).to_ascii_lowercase(), "wal");

    // Simulate a legacy rollback-journal DB: read-only open stays untouched, first write enables WAL.
    {
        let store = store::Store::open(temp.path()).unwrap();
        let _: String = store
            .connection
            .query_row("PRAGMA journal_mode = DELETE", [], |row| row.get(0))
            .unwrap();
    }
    assert_eq!(mode(temp.path()).to_ascii_lowercase(), "delete");
    let _ = ops::get(temp.path(), None).unwrap();
    assert_eq!(mode(temp.path()).to_ascii_lowercase(), "delete");
    ops::put(temp.path(), 1, patch(json!({"brief":{"title":"触发 WAL"}}))).unwrap();
    assert_eq!(mode(temp.path()).to_ascii_lowercase(), "wal");

    // A writer holding an IMMEDIATE transaction must not block a concurrent reader snapshot.
    let mut writer = store::Store::open(temp.path()).unwrap();
    let tx = writer.transaction().unwrap();
    let mut deck = store::current(&tx).unwrap().deck;
    deck.brief.title = "未提交标题".into();
    store::append(&tx, &mut deck, "未提交").unwrap();
    let reader = store::Store::open(temp.path()).unwrap();
    assert_eq!(reader.current().unwrap().deck.brief.title, "触发 WAL");
    tx.commit().unwrap();
    assert_eq!(reader.current().unwrap().deck.brief.title, "未提交标题");
}

#[test]
fn max_material_number_tracks_history_across_restore() {
    let temp = tempfile::tempdir().unwrap();
    ops::new(temp.path(), "材料历史".into()).unwrap();
    {
        let mut store = store::Store::open(temp.path()).unwrap();
        let tx = store.transaction().unwrap();
        let mut deck = store::current(&tx).unwrap().deck;
        deck.materials.push(deck::model::Material {
            id: "m1".into(),
            name: "a.txt".into(),
            file: "f1".into(),
            text_file: "t1".into(),
            status: "read".into(),
        });
        deck.materials.push(deck::model::Material {
            id: "m2".into(),
            name: "b.txt".into(),
            file: "f2".into(),
            text_file: "t2".into(),
            status: "read".into(),
        });
        store::append(&tx, &mut deck, "添加历史材料").unwrap();
        tx.commit().unwrap();
    }
    let restored = ops::restore(temp.path(), 1).unwrap();
    assert!(restored.deck.materials.is_empty());
    let store = store::Store::open(temp.path()).unwrap();
    assert_eq!(store::max_material_number(&store.connection).unwrap(), 2);
}

#[test]
fn deleting_block_and_adding_new_block_does_not_reuse_deleted_id_and_replay_stays_idempotent() {
    let temp = tempfile::tempdir().unwrap();
    ops::new(temp.path(), "块 ID 不复用".into()).unwrap();
    let first = ops::put(
        temp.path(),
        1,
        patch(json!({
            "order": ["p1"],
            "pages": [{
                "id": "p1",
                "content": {
                    "title": "标题",
                    "body_blocks": [
                        {"type": "paragraph", "text": "旧段一"},
                        {"type": "paragraph", "text": "旧段二"}
                    ]
                }
            }]
        })),
    )
    .unwrap();
    let initial_ids: Vec<String> = first.deck.pages[0]
        .content
        .body_blocks
        .iter()
        .map(|block| match block {
            deck::model::Block::Paragraph { id, .. } => id.clone(),
            _ => unreachable!(),
        })
        .collect();
    assert_eq!(initial_ids, vec!["a1", "a2"]);

    let replace_patch = json!({
        "pages": [{
            "id": "p1",
            "content": {
                "title": "标题",
                "body_blocks": [
                    {"type": "paragraph", "id": "a2", "text": "旧段二"},
                    {"type": "paragraph", "text": "新增段"}
                ]
            }
        }]
    });
    let updated = ops::put(temp.path(), first.version, patch(replace_patch.clone())).unwrap();
    let updated_ids: Vec<String> = updated.deck.pages[0]
        .content
        .body_blocks
        .iter()
        .map(|block| match block {
            deck::model::Block::Paragraph { id, .. } => id.clone(),
            _ => unreachable!(),
        })
        .collect();
    assert_eq!(updated_ids, vec!["a2", "a3"]);

    let replayed = ops::put(temp.path(), first.version, patch(replace_patch)).unwrap();
    assert_eq!(replayed.version, updated.version);
}

#[test]
fn v8_read_is_unchanged_and_first_write_lazily_adds_nullable_run_start_version() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    ops::new(path, "旧格式作品".into()).unwrap();
    let store = Store::open(path).unwrap();
    store.connection.execute_batch("ALTER TABLE runs DROP COLUMN start_version_id; PRAGMA user_version=8; PRAGMA wal_checkpoint(TRUNCATE);").unwrap();
    drop(store);
    let database = path.join(".deck/deck.db");
    let before = std::fs::read(&database).unwrap();
    ops::workspace(path).unwrap();
    assert_eq!(std::fs::read(&database).unwrap(), before);
    let mut store = Store::open(path).unwrap();
    let tx = store.transaction().unwrap();
    tx.execute(
        "INSERT INTO runs(kind,status) VALUES ('image','cancelled')",
        [],
    )
    .unwrap();
    tx.commit().unwrap();
    let version: i64 = store
        .connection
        .pragma_query_value(None, "user_version", |row| row.get(0))
        .unwrap();
    assert_eq!(version, 9);
    let start: Option<i64> = store
        .connection
        .query_row("SELECT start_version_id FROM runs", [], |row| row.get(0))
        .unwrap();
    assert_eq!(start, None);
    assert_eq!(store.current().unwrap().version, 1);
}

#[test]
fn export_md_includes_v7_fields_and_blocks_private_paths_and_credentials() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    let initial = ops::new(path, "对外方案".into()).unwrap();
    let v2 = ops::put(
        path,
        initial.version,
        serde_json::from_value(json!({
            "brief": {
                "title": "对外方案",
                "decision": "确认一期上线范围",
                "concerns": ["实施周期可控"],
                "narrator": {"role": "方案顾问", "tone": "直接客观"}
            },
            "framing": {
                "thesis": "聚焦高价值流程先行",
                "storyline": ["核心痛点", "一期范围"]
            },
            "order": ["p1"],
            "pages": [{
                "id": "p1",
                "kind": "judgment",
                "purpose": "明确一期边界",
                "layout": "左因右果",
                "content": {"title": "一期聚焦核心订单流"},
                "argument": {
                    "reasons": ["改动面最小"],
                    "evidence": [{"text": "历史故障 80% 集中在订单域", "ref": "2026 运维年报 §3"}],
                    "reasoning": "优先收敛最高频故障源",
                    "rebuttal": "库存域留待二期"
                },
                "refs": ["https://example.com/home/report"]
            }]
        }))
        .unwrap(),
    )
    .unwrap();
    let md = ops::export_md(path).unwrap();
    assert!(md.contains("确认一期上线范围"));
    assert!(md.contains("方案顾问 · 直接客观"));
    assert!(md.contains("实施周期可控"));
    assert!(md.contains("1. 核心痛点"));
    assert!(md.contains("判断页"));
    assert!(md.contains("优先收敛最高频故障源"));

    let secret = "/Users/synthetic-author/private/quote.xlsx";
    let v3 = ops::put(
        path,
        v2.version,
        serde_json::from_value(json!({"pages": [{"id": "p1", "refs": [secret]}]})).unwrap(),
    )
    .unwrap();
    let err = ops::export_md(path).unwrap_err();
    assert!(matches!(err, deck::error::Error::Input(_)));
    let msg = err.to_string();
    assert!(msg.contains("pages[p1].refs[0]"));
    assert!(msg.contains("本机路径"));
    assert!(!msg.contains(secret));

    let token = "sk-synthetic1234567890abcd";
    ops::put(
        path,
        v3.version,
        serde_json::from_value(
            json!({"pages": [{"id": "p1", "refs": [], "notes": format!("调试 {token}")}]}),
        )
        .unwrap(),
    )
    .unwrap();
    let err = ops::export_md(path).unwrap_err();
    assert!(matches!(err, deck::error::Error::Input(_)));
    let msg = err.to_string();
    assert!(msg.contains("pages[p1].notes"));
    assert!(msg.contains("凭据样式"));
    assert!(!msg.contains(token));
}

#[test]
fn put_rejects_unusable_canvas_dimensions_without_blocking_notes_only_edits() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    let initial = ops::new(path, "画布校验".into()).unwrap();
    let v2 = ops::put(
        path,
        initial.version,
        serde_json::from_value(json!({
            "order": ["p1"],
            "pages": [{"id": "p1", "content": {"title": "首页"}, "notes": "原讲稿"}]
        }))
        .unwrap(),
    )
    .unwrap();

    // 1. Zero width_px, zero height_px, non-positive slide inches are rejected with Input error and keep version unchanged.
    for bad_canvas in [
        json!({"width_px": 0, "height_px": 720, "slide_width_in": 13.333, "slide_height_in": 7.5}),
        json!({"width_px": 1280, "height_px": 0, "slide_width_in": 13.333, "slide_height_in": 7.5}),
        json!({"width_px": 1280, "height_px": 720, "slide_width_in": 0.0, "slide_height_in": 7.5}),
        json!({"width_px": 1280, "height_px": 720, "slide_width_in": 13.333, "slide_height_in": -1.0}),
    ] {
        let err = ops::put(
            path,
            v2.version,
            serde_json::from_value(json!({"style": {"canvas": bad_canvas}})).unwrap(),
        )
        .unwrap_err();
        assert!(matches!(err, deck::error::Error::Input(_)), "{err:?}");
        assert_eq!(
            Store::open(path).unwrap().current().unwrap().version,
            v2.version
        );
    }

    // 2. Non-default valid aspect ratio (e.g. 4:3) saves cleanly and advances version.
    let v3 = ops::put(
        path,
        v2.version,
        serde_json::from_value(json!({
            "style": {
                "canvas": {"width_px": 1024, "height_px": 768, "slide_width_in": 10.0, "slide_height_in": 7.5}
            }
        }))
        .unwrap(),
    )
    .unwrap();
    assert_eq!(v3.version, v2.version + 1);
    assert_eq!(v3.deck.style.canvas.width_px, 1024);

    // 3. Even if a historical deck somehow holds an invalid canvas in DB, notes-only edits still succeed.
    let mut legacy = v3.deck.clone();
    legacy.style.canvas.width_px = 0;
    let v_legacy = {
        let mut store = Store::open(path).unwrap();
        let tx = store.transaction().unwrap();
        let id = deck::store::append(&tx, &mut legacy, "模拟历史异常画布").unwrap();
        tx.commit().unwrap();
        id
    };
    let v_notes = ops::put(
        path,
        v_legacy,
        serde_json::from_value(json!({"pages": [{"id": "p1", "notes": "仅改讲稿"}]})).unwrap(),
    )
    .unwrap();
    assert_eq!(v_notes.version, v_legacy + 1);
    assert_eq!(v_notes.deck.pages[0].notes, "仅改讲稿");
}
