use crate::error::{Error, Result};
use crate::ops::build::{artifact_status, build_snapshot, default_build};
use crate::ops::review::content_review_status;
use crate::store::{self, Store};
use serde_json::{Value, json};
use std::path::Path;

pub fn export_md(project: &Path) -> Result<String> {
    Ok(export_markdown(project)?.0)
}

pub fn export_markdown(project: &Path) -> Result<(String, Value)> {
    let mut store = Store::open(project)?;
    let tx = store.read_transaction()?;
    let snapshot = store::current(&tx)?;
    let deck = snapshot.deck;
    let rendered = crate::export::public_markdown(&deck)?;
    let mut status = artifact_status(&deck)?;
    status["version_id"] = json!(snapshot.version);
    status["content_review"] = content_review_status(&tx, snapshot.version, &deck)?;
    Ok((rendered, status))
}

pub fn export_pptx(project: &Path) -> Result<Value> {
    let mut store = Store::open(project)?;
    let root = store.root.clone();
    let tx = store.read_transaction()?;
    let current = store::current(&tx)?;
    let selected = default_build(&tx, &current.deck)?
        .ok_or_else(|| Error::Input("尚无构建；请先运行 deck build".into()))?;
    let id = selected["id"]
        .as_i64()
        .ok_or_else(|| Error::Tool("构建缺少编号".into()))?;
    let file = selected["file"]
        .as_str()
        .ok_or_else(|| Error::Tool("构建缺少文件引用".into()))?;
    let mut export = build_snapshot(&tx, &root, &current, id, true)?;
    export.as_object_mut().map(|value| value.remove("pptx_url"));
    export["path"] = json!(store::file_path(&root, file)?);
    export["warning"] = selected["warning"].clone();
    let status = artifact_status(&current.deck)?;
    for key in [
        "missing_pages",
        "stale_pages",
        "stale_images",
        "incomplete_basis_pages",
    ] {
        export[key] = status[key].clone();
    }
    Ok(export)
}

pub fn doctor(fonts: &[String]) -> Result<Value> {
    crate::tools::invoke("doctor", &json!({"fonts":fonts}))
}
