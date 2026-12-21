use crate::error::{Conflict, Error, Result};
use crate::model::{Page, Patch, Snapshot};
use crate::store::{self, Store};
use serde::Serialize;
use serde_json::{Value, json};
use std::collections::{HashMap, HashSet};
use std::path::Path;

fn merge<T: PartialEq + Clone + Serialize>(
    unit: &str,
    base: &T,
    submitted: &T,
    current: &mut T,
    conflicts: &mut Vec<Conflict>,
) -> Result<()> {
    if submitted == base || submitted == current {
        return Ok(());
    }
    if current == base {
        *current = submitted.clone();
    } else {
        conflicts.push(Conflict {
            unit: unit.into(),
            current: serde_json::to_value(current)?,
        });
    }
    Ok(())
}

fn derived_output(value: &Value) -> bool {
    value.get("writing_brief").is_some()
        || value.get("outline").is_some()
        || value.get("gap_list").is_some()
}

fn derived_rejected() -> Error {
    Error::Input(
        "writing_brief、outline 和 gap_list 由读取时生成，不能写入；请从提交中去掉这三项".into(),
    )
}

pub fn put_patch(mut value: Value, unwrap_deck: bool) -> Result<Patch> {
    if derived_output(&value) {
        return Err(derived_rejected());
    }
    if unwrap_deck && let Some(deck) = value.get("deck").cloned() {
        if derived_output(&deck) {
            return Err(derived_rejected());
        }
        value = deck;
    }
    serde_path_to_error::deserialize(value)
        .map_err(|error| Error::Input(format!("请检查稿件格式，{error}")))
}

pub fn put(project: &Path, version: i64, mut patch: Patch) -> Result<Snapshot> {
    let mut store = Store::open(project)?;
    let root = store.root.clone();
    if let Some(style) = &mut patch.style
        && let Some(theme) = style.theme.as_deref()
        && store.current()?.deck.style.theme.as_deref() != Some(theme)
    {
        let path = store::file_path(&root, theme)?;
        style.theme = Some(super::asset::sanitized_theme(&root, &path)?.0);
    }
    let tx = store.transaction()?;
    let base = store::load(&tx, version)?;
    let current = store::current(&tx)?;
    let mut deck = current.deck.clone();
    let mut conflicts = Vec::new();
    if let Some(value) = patch.brief {
        merge(
            "brief",
            &base.brief,
            &value,
            &mut deck.brief,
            &mut conflicts,
        )?;
    }
    if let Some(value) = patch.framing {
        merge(
            "framing",
            &base.framing,
            &value,
            &mut deck.framing,
            &mut conflicts,
        )?;
    }
    let style_submitted = patch.style.is_some();
    if let Some(value) = patch.style {
        if value.canvas != base.style.canvas {
            value.canvas.validate()?;
        }
        merge(
            "style",
            &base.style,
            &value,
            &mut deck.style,
            &mut conflicts,
        )?;
        for (index, asset) in deck.style.assets.iter().enumerate() {
            if !current.deck.style.assets.contains(asset) {
                crate::store::file_path(&root, &asset.file).map_err(|err| match err {
                    Error::Missing(msg) => {
                        Error::Missing(format!("style.assets[{index}]（{}）：{msg}", asset.id))
                    }
                    Error::Input(msg) => {
                        Error::Input(format!("style.assets[{index}]（{}）：{msg}", asset.id))
                    }
                    other => other,
                })?;
            }
        }
        if deck.style.theme != current.deck.style.theme
            && let Some(theme) = deck.style.theme.as_deref()
        {
            let resolved = crate::store::file_path(&root, theme)?;
            if resolved
                .extension()
                .and_then(|ext| ext.to_str())
                .is_none_or(|ext| !ext.eq_ignore_ascii_case("pptx"))
            {
                return Err(Error::Input(
                    "style.theme 必须指向已清洗的 .pptx 附件".into(),
                ));
            }
        }
    }

    let base_order: Vec<_> = base.pages.iter().map(|p| p.id.clone()).collect();
    let current_order: Vec<_> = current.deck.pages.iter().map(|p| p.id.clone()).collect();
    let mut order = current_order.clone();
    let submitted_order = patch.order.as_ref().unwrap_or(&base_order);
    if let Some(value) = &patch.order {
        let mut ids = HashSet::new();
        if value.iter().any(|id| id.is_empty() || !ids.insert(id)) {
            return Err(Error::Input(
                "order 包含空或重复页面 ID；请给每页一个不同的 ID".into(),
            ));
        }
        merge("order", &base_order, value, &mut order, &mut conflicts)?;
        for page in &base.pages {
            if !value.contains(&page.id)
                && current
                    .deck
                    .pages
                    .iter()
                    .find(|p| p.id == page.id)
                    .is_some_and(|p| p.author() != page.author())
            {
                conflicts.push(Conflict {
                    unit: "order".into(),
                    current: json!(current_order),
                });
                break;
            }
        }
    }
    let mut pages: HashMap<String, Page> = current
        .deck
        .pages
        .iter()
        .cloned()
        .map(|p| (p.id.clone(), p))
        .collect();
    let page_changes = patch.pages.unwrap_or_default();
    let mut submitted_ids = HashSet::new();
    for change in &page_changes {
        if change.id.is_empty() || !submitted_ids.insert(change.id.clone()) {
            return Err(Error::Input(
                "pages 包含空或重复页面 ID；请给每页一个不同的 ID".into(),
            ));
        }
        let before = base.pages.iter().find(|p| p.id == change.id);
        if before.is_none() && (patch.order.is_none() || !submitted_order.contains(&change.id)) {
            return Err(Error::Input(
                "新增页面时必须同时提交包含该页的 order".into(),
            ));
        }
        let mut submitted = before.cloned().unwrap_or_else(|| Page {
            id: change.id.clone(),
            ..Page::default()
        });
        change.apply(&mut submitted);
        if change.content.is_some() && submitted_order.contains(&change.id) {
            let previous = before.map(|page| &page.content);
            submitted
                .content
                .validate_table_edits(&change.id, previous)?;
            let base_ids = previous
                .map(|content| content.collect_ids())
                .transpose()?
                .unwrap_or_default();
            submitted.content.normalize_ids_with_reserved(&base_ids)?;
        }
        if let Some(now) = pages.get_mut(&change.id) {
            let b = before.map(Page::author);
            let mut c = Some(now.author());
            merge(
                &format!("pages/{}", change.id),
                &b,
                &Some(submitted.author()),
                &mut c,
                &mut conflicts,
            )?;
            if let Some(author) = c {
                author.apply(now);
            }
        } else if before.is_none() {
            pages.insert(change.id.clone(), submitted);
        } else if before.is_some_and(|p| p.author() != submitted.author()) {
            conflicts.push(Conflict {
                unit: format!("pages/{}", change.id),
                current: Value::Null,
            });
        }
    }
    for id in submitted_order {
        if !base_order.contains(id) && !submitted_ids.contains(id) {
            return Err(Error::Input(format!(
                "order 的新页面 {id} 缺少 pages 内容；请同时提交"
            )));
        }
    }
    if patch.order.is_some()
        && base_order
            .iter()
            .any(|id| !submitted_order.contains(id) && !submitted_ids.contains(id))
    {
        return Err(Error::Input(
            "删除页面时必须同时在 pages 中提交该页和删除后的 order".into(),
        ));
    }
    if !conflicts.is_empty() {
        return Err(Error::conflict_items(conflicts));
    }
    deck.pages = order
        .iter()
        .map(|id| {
            pages.remove(id).ok_or_else(|| {
                Error::Input(format!("order 中的页面 {id} 没有内容；请同时提交 pages"))
            })
        })
        .collect::<Result<_>>()?;
    if style_submitted && deck.style.assets != current.deck.style.assets {
        let post_page_ids: HashSet<&str> = deck.pages.iter().map(|p| p.id.as_str()).collect();
        let mut prior_counts: HashMap<&str, usize> = HashMap::new();
        for asset in &current.deck.style.assets {
            *prior_counts.entry(asset.id.as_str()).or_insert(0) += 1;
        }
        let mut submitted_counts: HashMap<&str, usize> = HashMap::new();
        let mut changed_ids: HashSet<&str> = HashSet::new();
        for asset in &deck.style.assets {
            *submitted_counts.entry(asset.id.as_str()).or_insert(0) += 1;
            if !current.deck.style.assets.contains(asset) {
                changed_ids.insert(asset.id.as_str());
            }
        }
        let mut seen_counts: HashMap<&str, usize> = HashMap::new();
        for (index, asset) in deck.style.assets.iter().enumerate() {
            let changed = !current.deck.style.assets.contains(asset);
            if changed && asset.id.trim().is_empty() {
                return Err(Error::Input(format!("style.assets[{index}].id 不能为空")));
            }
            let seen_so_far = seen_counts.entry(asset.id.as_str()).or_insert(0);
            *seen_so_far += 1;
            let prior_count = prior_counts.get(asset.id.as_str()).copied().unwrap_or(0);
            let total_count = submitted_counts
                .get(asset.id.as_str())
                .copied()
                .unwrap_or(0);
            if *seen_so_far > 1
                && (prior_count <= 1
                    || total_count > prior_count
                    || changed_ids.contains(asset.id.as_str()))
            {
                return Err(Error::Input(format!(
                    "style.assets[{index}].id 重复：{}",
                    asset.id
                )));
            }
            if changed {
                for page_id in &asset.pages {
                    if page_id.trim().is_empty() || !post_page_ids.contains(page_id.as_str()) {
                        return Err(Error::Input(format!(
                            "style.assets[{index}]（{}）引用了不存在的页面 {page_id}",
                            asset.id
                        )));
                    }
                }
            }
        }
    }
    for change in &page_changes {
        if let Some(page) = deck.pages.iter().find(|page| page.id == change.id) {
            if change.kind.is_some() {
                crate::model::validate_kind(&page.id, &page.kind)?;
            }
            if let Some(Some(argument)) = &change.argument {
                crate::model::validate_argument(&page.id, argument)?;
            }
        }
    }
    let result_version = if deck == current.deck {
        current.version
    } else {
        store::append(&tx, &mut deck, "保存作品")?
    };
    tx.commit()?;
    Ok(Snapshot {
        version: result_version,
        deck,
    })
}

pub fn restore(project: &Path, version: i64) -> Result<Snapshot> {
    let mut store = Store::open(project)?;
    let tx = store.transaction()?;
    let mut deck = store::load(&tx, version)?;
    let version = store::append(&tx, &mut deck, &format!("恢复自版本 {version}"))?;
    tx.commit()?;
    Ok(Snapshot { version, deck })
}
