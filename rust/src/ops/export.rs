use crate::error::{Error, Result};
use crate::ops::build::{
    artifact_status, deck_build_mode, default_build, page_build_mode, stale_image_warnings,
};
use crate::ops::native::{plan_refs, readable_native_plan, with_shared_layout};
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
    let deck = current.deck;
    let mut selected = default_build(&tx, &deck)?
        .ok_or_else(|| Error::Input("尚无构建；请先运行 deck build".into()))?;
    let file = selected["file"]
        .as_str()
        .ok_or_else(|| Error::Tool("构建缺少文件引用".into()))?;
    selected["path"] = json!(store::file_path(&root, file)?);
    selected.as_object_mut().map(|value| value.remove("file"));
    let status = artifact_status(&deck)?;
    selected["missing_pages"] = status["missing_pages"].clone();
    selected["stale_pages"] = status["stale_pages"].clone();
    selected["stale_images"] = status["stale_images"].clone();
    selected["incomplete_basis_pages"] = status["incomplete_basis_pages"].clone();
    let source_version = selected["version_id"]
        .as_i64()
        .ok_or_else(|| Error::Tool("构建缺少来源版本".into()))?;
    let source = store::load(&tx, source_version)?;
    let mut plans = Vec::new();
    for page in &source.pages {
        if page_build_mode(&source, page) != Some("native") {
            continue;
        }
        let Some(artifact) = &page.native else {
            continue;
        };
        if let Some(plan) = readable_native_plan(&root, &artifact.file) {
            plans.push((page.id.clone(), plan));
        }
    }
    selected["build_mode"] = json!(deck_build_mode(&source));
    selected["current_version"] = json!(current.version);
    selected["warnings"] = with_shared_layout(
        stale_image_warnings(&artifact_status(&source)?["stale_images"]),
        &plan_refs(&plans),
    );
    selected["content_review"] = content_review_status(&tx, source_version, &source)?;
    selected["current_content_review"] = content_review_status(&tx, current.version, &deck)?;
    Ok(selected)
}

pub fn doctor(fonts: &[String]) -> Result<Value> {
    crate::tools::invoke("doctor", &json!({"fonts":fonts}))
}
