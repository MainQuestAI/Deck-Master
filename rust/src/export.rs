use crate::error::{Error, Result};
use crate::model::{Argument, Block, Content, Deck, Page, TextItem};

fn bullets(output: &mut String, values: &[TextItem], depth: usize) {
    for item in values {
        output.push_str(&format!("{}- {}\n", "  ".repeat(depth), item.text));
        bullets(output, &item.children, depth + 1);
    }
}

fn list(output: &mut String, label: &str, values: &[String]) {
    let items: Vec<&String> = values
        .iter()
        .filter(|value| !value.trim().is_empty())
        .collect();
    if !items.is_empty() {
        output.push_str(&format!("\n**{label}**\n\n"));
        for value in items {
            output.push_str(&format!("- {value}\n"));
        }
    }
}

fn ordered_list(output: &mut String, label: &str, values: &[String]) {
    let items: Vec<&String> = values
        .iter()
        .filter(|value| !value.trim().is_empty())
        .collect();
    if !items.is_empty() {
        output.push_str(&format!("\n**{label}**\n\n"));
        for (index, value) in items.iter().enumerate() {
            output.push_str(&format!("{}. {value}\n", index + 1));
        }
    }
}

fn page_kind_label(kind: &str) -> &str {
    match kind {
        "judgment" => "判断页",
        "explanation" => "说明页",
        "reference" => "参考页",
        "teaching" => "教学页",
        other => other,
    }
}

fn write_argument(output: &mut String, argument: &Argument) {
    let mut lines = Vec::new();
    for reason in &argument.reasons {
        if !reason.trim().is_empty() {
            lines.push(format!("- 理由：{reason}"));
        }
    }
    for item in &argument.evidence {
        let text = item.text.trim();
        let ref_text = item.ref_text();
        let gap_text = item.gap_text();
        if text.is_empty() && ref_text.is_none() && gap_text.is_none() {
            continue;
        }
        let detail = if let Some(source) = ref_text {
            format!("（依据：{source}）")
        } else if let Some(gap) = gap_text {
            format!("（待补：{gap}）")
        } else {
            String::new()
        };
        lines.push(format!("- 证据：{}{detail}", item.text));
    }
    if !argument.reasoning.trim().is_empty() {
        lines.push(format!("- 推理：{}", argument.reasoning));
    }
    if !argument.rebuttal.trim().is_empty() {
        lines.push(format!("- 边界与反驳：{}", argument.rebuttal));
    }
    if !lines.is_empty() {
        output.push_str("\n**论证结构**\n\n");
        for line in lines {
            output.push_str(&line);
            output.push('\n');
        }
    }
}

// Mirror model::gap_list order: evidence gaps before todos, whitespace-only items skipped.
fn page_gaps(page: &Page) -> Vec<String> {
    let mut gaps = Vec::new();
    if let Some(argument) = &page.argument {
        for item in &argument.evidence {
            if let Some(gap) = item.gap_text() {
                gaps.push(gap.to_string());
            }
        }
    }
    for todo in &page.todo {
        if !todo.trim().is_empty() {
            gaps.push(todo.clone());
        }
    }
    gaps
}

fn cell(text: &str) -> String {
    text.replace('|', "\\|").replace('\n', "<br>")
}

pub(crate) fn page_content(output: &mut String, content: &Content) {
    if !content.subtitle.is_empty() {
        output.push_str(&format!("{}\n\n", content.subtitle));
    }
    for block in &content.body_blocks {
        match block {
            Block::Paragraph { text, .. } => output.push_str(&format!("{text}\n\n")),
            Block::Bullets { heading, items, .. } => {
                if !heading.is_empty() {
                    output.push_str(&format!("**{heading}**\n\n"));
                }
                bullets(output, items, 0);
                output.push('\n');
            }
            Block::Table {
                title,
                columns,
                rows,
                ..
            } => {
                if !title.is_empty() {
                    output.push_str(&format!("**{title}**\n\n"));
                }
                if !columns.is_empty() {
                    output.push_str(&format!(
                        "| {} |\n",
                        columns
                            .iter()
                            .map(|c| cell(&c.label))
                            .collect::<Vec<_>>()
                            .join(" | ")
                    ));
                    output.push_str(&format!("| {} |\n", vec!["---"; columns.len()].join(" | ")));
                    for row in rows {
                        let values: Vec<_> = columns
                            .iter()
                            .map(|column| {
                                row.cells
                                    .iter()
                                    .find(|c| c.column_id == column.id)
                                    .map(|c| cell(&c.display_text))
                                    .unwrap_or_default()
                            })
                            .collect();
                        output.push_str(&format!("| {} |\n", values.join(" | ")));
                    }
                    output.push('\n');
                }
            }
        }
    }
    for (label, items) in [
        ("标签", &content.labels),
        ("补充", &content.callouts),
        ("脚注", &content.footnotes),
    ] {
        if !items.is_empty() {
            output.push_str(&format!("**{label}**\n\n"));
            bullets(output, items, 0);
        }
    }
}

pub fn markdown(deck: &Deck) -> String {
    let mut output = format!("# {}\n\n", deck.brief.title);
    for (label, value) in [
        ("受众", &deck.brief.audience),
        ("任务", &deck.brief.task_type),
        ("目标", &deck.brief.goal),
        ("待决事项", &deck.brief.decision),
    ] {
        if !value.is_empty() {
            output.push_str(&format!("**{label}**：{value}\n\n"));
        }
    }
    let narrator_parts: Vec<&str> = [
        deck.brief.narrator.role.trim(),
        deck.brief.narrator.tone.trim(),
    ]
    .into_iter()
    .filter(|part| !part.is_empty())
    .collect();
    if !narrator_parts.is_empty() {
        output.push_str(&format!("**讲述人**：{}\n\n", narrator_parts.join(" · ")));
    }
    list(&mut output, "读者关注点", &deck.brief.concerns);
    list(&mut output, "约束", &deck.brief.constraints);
    if let Some(limit) = deck.brief.page_limit {
        output.push_str(&format!("\n**页数上限**：{limit}\n"));
    }
    if !deck.framing.thesis.is_empty() {
        output.push_str(&format!("\n## 主张\n\n{}\n", deck.framing.thesis));
    }
    ordered_list(&mut output, "整稿主线", &deck.framing.storyline);
    for pillar in &deck.framing.pillars {
        output.push_str(&format!("\n### {}\n", pillar.title));
        for point in &pillar.points {
            output.push_str(&format!("- {point}\n"));
        }
    }
    list(&mut output, "事实", &deck.framing.facts);
    list(&mut output, "假设", &deck.framing.assumptions);
    list(&mut output, "待回答", &deck.framing.questions);
    for (index, page) in deck.pages.iter().enumerate() {
        output.push_str(&format!("\n## {}. {}\n\n", index + 1, page.content.title));
        if !page.kind.trim().is_empty() {
            output.push_str(&format!(
                "**页面类型**：{}\n\n",
                page_kind_label(page.kind.trim())
            ));
        }
        if !page.purpose.is_empty() {
            output.push_str(&format!("**本页目的**：{}\n\n", page.purpose));
        }
        if !page.layout.is_empty() {
            output.push_str(&format!("**布局**：{}\n\n", page.layout));
        }
        page_content(&mut output, &page.content);
        if let Some(argument) = &page.argument {
            write_argument(&mut output, argument);
        }
        if !page.notes.is_empty() {
            output.push_str(&format!("\n**讲稿**\n\n{}\n", page.notes));
        }
        list(&mut output, "待补", &page_gaps(page));
        list(&mut output, "出处", &page.refs);
    }
    output
}

const SENSITIVE_QUERY_KEYS: &[&str] = &[
    "token",
    "access_token",
    "api_key",
    "signature",
    "authorization",
];

const UNIX_LOCAL_ROOTS: &[&str] = &[
    "/users/",
    "/home/",
    "/workspace/",
    "/codex/",
    "/root/",
    "/mnt/",
    "/opt/",
    "/etc/",
    "/var/",
    "/private/tmp/",
    "/tmp/",
];

fn is_word_byte(byte: u8) -> bool {
    byte.is_ascii_alphanumeric() || byte == b'_'
}

fn is_url_stop(byte: u8) -> bool {
    byte.is_ascii_whitespace() || matches!(byte, b'<' | b'>' | b'"' | b'\'' | b')' | b']')
}

fn http_url_spans(text: &str) -> Vec<(usize, usize)> {
    let bytes = text.as_bytes();
    let lower = text.to_ascii_lowercase();
    let lower_bytes = lower.as_bytes();
    let mut spans = Vec::new();
    let mut i = 0;
    while i < bytes.len() {
        let prefix = if lower_bytes[i..].starts_with(b"https://") {
            Some(8)
        } else if lower_bytes[i..].starts_with(b"http://") {
            Some(7)
        } else {
            None
        };
        if let Some(len) = prefix {
            let mut end = i + len;
            while end < bytes.len() && !is_url_stop(bytes[end]) {
                end += 1;
            }
            if end > i + len {
                spans.push((i, end));
            }
            i = end;
        } else {
            i += 1;
        }
    }
    spans
}

fn validate_http_url(url: &str, where_label: &str) -> Result<()> {
    let rest = url.split_once("://").map(|(_, tail)| tail).unwrap_or(url);
    let authority_end = rest.find(['/', '?', '#']).unwrap_or(rest.len());
    let authority = &rest[..authority_end];
    if authority.contains('@') {
        return Err(Error::Input(format!(
            "{where_label}：链接含认证信息；请移除认证信息后重试"
        )));
    }
    if let Some((_, after_q)) = rest.split_once('?') {
        let query = after_q.split('#').next().unwrap_or("");
        for pair in query.split('&') {
            if pair.is_empty() {
                continue;
            }
            let key = pair.split('=').next().unwrap_or("").to_ascii_lowercase();
            if SENSITIVE_QUERY_KEYS.contains(&key.as_str()) {
                return Err(Error::Input(format!(
                    "{where_label}：链接含认证信息；请移除认证信息后重试"
                )));
            }
        }
    }
    Ok(())
}

fn validate_markdown_links(text: &str, where_label: &str) -> Result<()> {
    let bytes = text.as_bytes();
    let mut i = 0;
    while i + 2 < bytes.len() {
        if bytes[i] == b']' && bytes[i + 1] == b'(' {
            let start = i + 2;
            let mut end = start;
            while end < bytes.len() && bytes[end] != b')' && !bytes[end].is_ascii_whitespace() {
                end += 1;
            }
            if end > start {
                let target = text[start..end].trim_matches(|c| c == '<' || c == '>');
                if let Some((scheme, _)) = target.split_once(':')
                    && !scheme.is_empty()
                    && scheme.as_bytes()[0].is_ascii_alphabetic()
                    && scheme
                        .bytes()
                        .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'+' | b'-' | b'.'))
                {
                    let lower = scheme.to_ascii_lowercase();
                    if !matches!(lower.as_str(), "http" | "https" | "mailto") {
                        return Err(Error::Input(format!(
                            "{where_label}：命中不允许的链接协议规则；请修改该字段后重试"
                        )));
                    }
                }
            }
            i = end;
        } else {
            i += 1;
        }
    }
    Ok(())
}

fn has_credential_pattern(text: &str) -> bool {
    let bytes = text.as_bytes();
    let lower = text.to_ascii_lowercase();
    let lb = lower.as_bytes();
    let mut i = 0;
    while i < lb.len() {
        let boundary = i == 0 || !is_word_byte(bytes[i - 1]);
        if boundary && lb[i..].starts_with(b"bearer") {
            let mut j = i + 6;
            let ws_start = j;
            while j < bytes.len() && bytes[j].is_ascii_whitespace() {
                j += 1;
            }
            if j > ws_start {
                let tok_start = j;
                while j < bytes.len()
                    && (bytes[j].is_ascii_alphanumeric() || matches!(bytes[j], b'_' | b'.' | b'-'))
                {
                    j += 1;
                }
                if j - tok_start >= 8 {
                    return true;
                }
            }
        }
        if boundary && lb[i..].starts_with(b"sk-") {
            let mut j = i + 3;
            while j < bytes.len()
                && (bytes[j].is_ascii_alphanumeric() || matches!(bytes[j], b'_' | b'-'))
            {
                j += 1;
            }
            if j - (i + 3) >= 16 {
                return true;
            }
        }
        i += 1;
    }
    false
}

fn has_local_path_pattern(text: &str, url_spans: &[(usize, usize)]) -> bool {
    let bytes = text.as_bytes();
    let lower = text.to_ascii_lowercase();
    let lb = lower.as_bytes();

    // Always-rejected local path patterns (even inside URLs).
    if lower.contains("file:/") {
        return true;
    }
    for i in 0..bytes.len() {
        // Windows drive: C:/ or C:\ (not preceded by an ASCII letter, avoiding http://).
        if i + 2 < bytes.len()
            && bytes[i].is_ascii_alphabetic()
            && bytes[i + 1] == b':'
            && matches!(bytes[i + 2], b'/' | b'\\')
            && (i == 0 || !bytes[i - 1].is_ascii_alphabetic())
        {
            return true;
        }
        // UNC path: \\server\share (not preceded by another backslash).
        if i + 4 < bytes.len()
            && bytes[i] == b'\\'
            && bytes[i + 1] == b'\\'
            && (i == 0 || bytes[i - 1] != b'\\')
        {
            let mut j = i + 2;
            let host_start = j;
            while j < bytes.len()
                && (bytes[j].is_ascii_alphanumeric() || matches!(bytes[j], b'_' | b'.' | b'-'))
            {
                j += 1;
            }
            if j > host_start
                && j + 1 < bytes.len()
                && bytes[j] == b'\\'
                && !bytes[j + 1].is_ascii_whitespace()
                && !matches!(bytes[j + 1], b'<' | b'>' | b'"' | b'\'' | b'/' | b'\\')
            {
                return true;
            }
        }
    }

    // Unix local roots: rejected unless completely inside an http(s) URL span.
    for root in UNIX_LOCAL_ROOTS {
        let needle = root.as_bytes();
        let mut start = 0;
        while start + needle.len() <= lb.len() {
            if let Some(pos) = lower[start..].find(root) {
                let abs_start = start + pos;
                let abs_end = abs_start + needle.len();
                let inside_http = url_spans
                    .iter()
                    .any(|&(u_start, u_end)| u_start <= abs_start && abs_end <= u_end);
                if !inside_http {
                    return true;
                }
                start = abs_end;
            } else {
                break;
            }
        }
    }
    false
}

/// Enforce the same external-deliverable sanitization rules as PPTX export without echoing secrets.
pub fn validate_public_text(text: &str, where_label: &str) -> Result<()> {
    if text.is_empty() {
        return Ok(());
    }
    if has_credential_pattern(text) {
        return Err(Error::Input(format!(
            "{where_label}：命中凭据样式规则；请修改该字段后重试"
        )));
    }
    let url_spans = http_url_spans(text);
    if has_local_path_pattern(text, &url_spans) {
        return Err(Error::Input(format!(
            "{where_label}：命中本机路径规则；请修改该字段后重试"
        )));
    }
    for &(start, end) in &url_spans {
        validate_http_url(&text[start..end], &format!("{where_label}/link"))?;
    }
    validate_markdown_links(text, &format!("{where_label}/link"))?;
    Ok(())
}

fn validate_items(items: &[TextItem], prefix: &str) -> Result<()> {
    for (index, item) in items.iter().enumerate() {
        let here = format!("{prefix}[{index}]");
        validate_public_text(&item.text, &here)?;
        validate_items(&item.children, &format!("{here}.children"))?;
    }
    Ok(())
}

fn validate_strings(values: &[String], prefix: &str) -> Result<()> {
    for (index, value) in values.iter().enumerate() {
        validate_public_text(value, &format!("{prefix}[{index}]"))?;
    }
    Ok(())
}

pub fn validate_public_deck(deck: &Deck) -> Result<()> {
    validate_public_text(&deck.brief.title, "brief.title")?;
    validate_public_text(&deck.brief.audience, "brief.audience")?;
    validate_public_text(&deck.brief.task_type, "brief.task_type")?;
    validate_public_text(&deck.brief.goal, "brief.goal")?;
    validate_public_text(&deck.brief.decision, "brief.decision")?;
    validate_public_text(&deck.brief.narrator.role, "brief.narrator.role")?;
    validate_public_text(&deck.brief.narrator.tone, "brief.narrator.tone")?;
    validate_strings(&deck.brief.concerns, "brief.concerns")?;
    validate_strings(&deck.brief.constraints, "brief.constraints")?;

    validate_public_text(&deck.framing.thesis, "framing.thesis")?;
    validate_strings(&deck.framing.storyline, "framing.storyline")?;
    for (index, pillar) in deck.framing.pillars.iter().enumerate() {
        validate_public_text(&pillar.title, &format!("framing.pillars[{index}].title"))?;
        validate_strings(&pillar.points, &format!("framing.pillars[{index}].points"))?;
    }
    validate_strings(&deck.framing.facts, "framing.facts")?;
    validate_strings(&deck.framing.assumptions, "framing.assumptions")?;
    validate_strings(&deck.framing.questions, "framing.questions")?;

    for page in &deck.pages {
        let prefix = format!("pages[{}]", page.id);
        validate_public_text(&page.kind, &format!("{prefix}.kind"))?;
        validate_public_text(&page.purpose, &format!("{prefix}.purpose"))?;
        validate_public_text(&page.layout, &format!("{prefix}.layout"))?;
        validate_public_text(&page.content.title, &format!("{prefix}.content.title"))?;
        validate_public_text(
            &page.content.subtitle,
            &format!("{prefix}.content.subtitle"),
        )?;
        for (block_idx, block) in page.content.body_blocks.iter().enumerate() {
            let block_prefix = format!("{prefix}.content.body_blocks[{block_idx}]");
            match block {
                Block::Paragraph { text, .. } => validate_public_text(text, &block_prefix)?,
                Block::Bullets { heading, items, .. } => {
                    validate_public_text(heading, &format!("{block_prefix}.heading"))?;
                    validate_items(items, &format!("{block_prefix}.items"))?;
                }
                Block::Table {
                    title,
                    columns,
                    rows,
                    ..
                } => {
                    validate_public_text(title, &format!("{block_prefix}.title"))?;
                    for (c_idx, col) in columns.iter().enumerate() {
                        validate_public_text(
                            &col.label,
                            &format!("{block_prefix}.columns[{c_idx}]"),
                        )?;
                    }
                    for (r_idx, row) in rows.iter().enumerate() {
                        for (c_idx, cell) in row.cells.iter().enumerate() {
                            validate_public_text(
                                &cell.display_text,
                                &format!("{block_prefix}.rows[{r_idx}].cells[{c_idx}]"),
                            )?;
                        }
                    }
                }
            }
        }
        validate_items(&page.content.labels, &format!("{prefix}.content.labels"))?;
        validate_items(
            &page.content.callouts,
            &format!("{prefix}.content.callouts"),
        )?;
        validate_items(
            &page.content.footnotes,
            &format!("{prefix}.content.footnotes"),
        )?;
        if let Some(argument) = &page.argument {
            validate_strings(&argument.reasons, &format!("{prefix}.argument.reasons"))?;
            for (e_idx, item) in argument.evidence.iter().enumerate() {
                let ev_prefix = format!("{prefix}.argument.evidence[{e_idx}]");
                validate_public_text(&item.text, &format!("{ev_prefix}.text"))?;
                if let Some(source) = item.ref_text() {
                    validate_public_text(source, &format!("{ev_prefix}.ref"))?;
                }
                if let Some(gap) = item.gap_text() {
                    validate_public_text(gap, &format!("{ev_prefix}.gap"))?;
                }
            }
            validate_public_text(&argument.reasoning, &format!("{prefix}.argument.reasoning"))?;
            validate_public_text(&argument.rebuttal, &format!("{prefix}.argument.rebuttal"))?;
        }
        validate_public_text(&page.notes, &format!("{prefix}.notes"))?;
        validate_strings(&page.todo, &format!("{prefix}.todo"))?;
        validate_strings(&page.refs, &format!("{prefix}.refs"))?;
    }
    Ok(())
}

pub fn public_markdown(deck: &Deck) -> Result<String> {
    validate_public_deck(deck)?;
    let rendered = markdown(deck);
    validate_public_text(&rendered, "markdown")?;
    Ok(rendered)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::{Brief, Evidence, Framing, Narrator};

    #[test]
    fn markdown_includes_v7_decision_framing_and_page_argument_fields() {
        let mut deck = Deck {
            brief: Brief {
                title: "方案汇报".into(),
                audience: "业务负责人".into(),
                task_type: "首提".into(),
                goal: "明确第一阶段投入边界".into(),
                decision: "批准试点预算 120 万".into(),
                concerns: vec!["是否影响现有结算".into()],
                narrator: Narrator {
                    role: "解决方案架构师".into(),
                    tone: "克制务实".into(),
                },
                ..Brief::default()
            },
            framing: Framing {
                thesis: "先做单域试点再扩展".into(),
                storyline: vec!["现状瓶颈".into(), "试点架构".into(), "验收里程碑".into()],
                ..Framing::default()
            },
            ..Deck::default()
        };
        deck.pages.push(Page {
            id: "p1".into(),
            kind: "judgment".into(),
            purpose: "说明试点可行性".into(),
            layout: "左因右果".into(),
            content: Content {
                title: "单域试点可在 6 周内完成闭环".into(),
                ..Content::default()
            },
            argument: Some(Argument {
                reasons: vec!["接口已就绪".into()],
                evidence: vec![
                    Evidence {
                        text: "压测峰值达到 1200 TPS".into(),
                        r#ref: Some("Q3 压测纪要 §2".into()),
                        gap: None,
                    },
                    Evidence {
                        text: "二期扩容成本".into(),
                        r#ref: None,
                        gap: Some("待财务补充云资源折扣".into()),
                    },
                ],
                reasoning: "现有吞吐余量覆盖试点流量 3 倍".into(),
                rebuttal: "不覆盖跨区双活场景".into(),
            }),
            ..Page::default()
        });

        let md = public_markdown(&deck).unwrap();
        assert!(md.contains("**待决事项**：批准试点预算 120 万"));
        assert!(md.contains("**讲述人**：解决方案架构师 · 克制务实"));
        assert!(md.contains("**读者关注点**"));
        assert!(md.contains("- 是否影响现有结算"));
        assert!(md.contains("**整稿主线**"));
        assert!(md.contains("1. 现状瓶颈"));
        assert!(md.contains("3. 验收里程碑"));
        assert!(md.contains("**页面类型**：判断页"));
        assert!(md.contains("**论证结构**"));
        assert!(md.contains("- 理由：接口已就绪"));
        assert!(md.contains("- 证据：压测峰值达到 1200 TPS（依据：Q3 压测纪要 §2）"));
        assert!(md.contains("- 证据：二期扩容成本（待补：待财务补充云资源折扣）"));
        assert!(md.contains("- 推理：现有吞吐余量覆盖试点流量 3 倍"));
        assert!(md.contains("- 边界与反驳：不覆盖跨区双活场景"));
    }

    #[test]
    fn public_text_rejects_local_paths_unc_credentials_and_auth_urls_without_echoing() {
        let cases = [
            ("/Users/alice/private/quote.md", "本机路径"),
            (r"C:\Users\alice\quote.xlsx", "本机路径"),
            ("D:/work/plan.docx", "本机路径"),
            (r"\\fileserver\finance\q4.pptx", "本机路径"),
            ("见 file:///tmp/a.txt", "本机路径"),
            ("Authorization: Bearer abcdef123456", "凭据样式"),
            ("key=sk-1234567890abcdef1234", "凭据样式"),
            ("参考 https://user:secret@example.com/doc", "认证信息"),
            ("参考 https://example.com/doc?api_key=xyz", "认证信息"),
            ("[本地](file:///etc/hosts)", "本机路径"),
            ("[脚本](javascript:alert(1))", "不允许的链接协议"),
        ];
        for (bad, expected_rule) in cases {
            let err = validate_public_text(bad, "pages[p1].notes").unwrap_err();
            let message = err.to_string();
            assert!(
                message.contains(expected_rule),
                "expected {expected_rule:?} for {bad:?}, got {message:?}"
            );
            assert!(
                !message.contains(bad),
                "error must not echo sensitive input: {message:?}"
            );
        }

        // Ordinary public URLs with /home/ or /users/ path segments remain allowed.
        for ok in [
            "官网 https://example.com/home/products 与 https://example.com/users/guide",
            "联系 [团队](mailto:team@example.com) 或 [文档](https://example.com/docs?page=2)",
            "来源：2026 Q3 公开财报 §2.1",
        ] {
            assert!(
                validate_public_text(ok, "pages[p1].refs[0]").is_ok(),
                "unexpected rejection for {ok:?}"
            );
        }
    }
}
