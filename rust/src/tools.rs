use crate::error::{Error, Result};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::ffi::OsString;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

const DEFAULT_TIMEOUT_SECS: u64 = 600;

fn timeout_duration() -> Duration {
    std::env::var("DECK_TOOLS_TIMEOUT_SECS")
        .ok()
        .and_then(|value| value.trim().parse::<u64>().ok())
        .filter(|&secs| secs > 0)
        .map(Duration::from_secs)
        .unwrap_or_else(|| Duration::from_secs(DEFAULT_TIMEOUT_SECS))
}

#[derive(Debug, Serialize, Deserialize)]
pub struct Extraction {
    pub text: String,
    pub status: String,
    pub locators: Vec<Value>,
    pub tables: Vec<Value>,
    pub image_pages: Vec<Value>,
    pub detail: String,
}

fn interpreter() -> Result<OsString> {
    if let Some(value) = std::env::var_os("DECK_TOOLS_PYTHON") {
        let path = Path::new(&value);
        if path.is_relative() && path.components().count() > 1 {
            return Ok(std::env::current_dir()?.join(path).into_os_string());
        }
        return Ok(value);
    }
    if let Ok(exe) = std::env::current_exe()
        && let Some(path) = installed_python(&exe)
    {
        return Ok(path.into());
    }
    Err(Error::NeedsTool(
        "请把 deck-tools 安装到独立 venv，并设置 DECK_TOOLS_PYTHON；或运行 scripts/install.sh"
            .into(),
    ))
}

fn installed_python(exe: &Path) -> Option<PathBuf> {
    let installation = exe.parent()?.parent()?;
    if installation.parent()?.file_name()? != "installations" {
        return None;
    }
    let python = installation.join("share/deck/venv/bin/python");
    python.is_file().then_some(python)
}

fn is_token_delimiter(c: char) -> bool {
    c.is_whitespace() || matches!(c, '\'' | '"' | '<' | '>' | ';' | ')' | ']' | '}' | ',')
}

fn is_path_prefix_boundary(prev: Option<char>) -> bool {
    match prev {
        None => true,
        Some(c) => c.is_whitespace() || matches!(c, ':' | '=' | '(' | '\'' | '"' | ',' | '[' | '{'),
    }
}

fn redact_token_value(s: &str, start: usize) -> usize {
    let mut end = start;
    for (offset, ch) in s[start..].char_indices() {
        if is_token_delimiter(ch) || matches!(ch, '&' | '：' | '；') {
            break;
        }
        end = start + offset + ch.len_utf8();
    }
    end
}

fn starts_with_ascii_ci(s: &str, prefix: &str) -> bool {
    s.get(..prefix.len())
        .is_some_and(|head| head.eq_ignore_ascii_case(prefix))
}

fn redact_tool_diagnostic(raw: &str, max_chars: usize) -> String {
    let normalized = raw.replace("\r\n", "\n").replace('\r', "\n");
    let joined = normalized
        .lines()
        .map(str::trim)
        .filter(|line| !line.is_empty())
        .collect::<Vec<_>>()
        .join(" | ");
    if joined.is_empty() {
        return String::new();
    }
    let mut out = String::with_capacity(joined.len());
    let mut idx = 0usize;
    let bytes = joined.as_bytes();
    while idx < joined.len() {
        let rest = &joined[idx..];
        let prev = out.chars().last();

        // Redact URL userinfo (http(s)://user:pass@host) while keeping host.
        let scheme_len = if starts_with_ascii_ci(rest, "https://") {
            Some(8)
        } else if starts_with_ascii_ci(rest, "http://") {
            Some(7)
        } else {
            None
        };
        if let Some(scheme_len) = scheme_len {
            let after_scheme = &rest[scheme_len..];
            let authority_end = after_scheme
                .find(|c: char| {
                    c.is_whitespace() || matches!(c, '/' | '?' | '#' | '\'' | '"' | '<' | '>')
                })
                .unwrap_or(after_scheme.len());
            if let Some(at_pos) = after_scheme[..authority_end].rfind('@') {
                out.push_str(&rest[..scheme_len]);
                out.push_str("<redacted>@");
                idx += scheme_len + at_pos + 1;
                continue;
            }
        }

        // Redact Bearer tokens.
        if starts_with_ascii_ci(rest, "bearer ") && prev.is_none_or(|c| !c.is_ascii_alphanumeric())
        {
            let mut val_start = idx + 7;
            while val_start < joined.len() && bytes[val_start].is_ascii_whitespace() {
                val_start += 1;
            }
            let end = redact_token_value(&joined, val_start);
            if end > val_start {
                out.push_str("Bearer <redacted>");
                idx = end;
                continue;
            }
        }

        // Redact sk- style keys.
        if rest.starts_with("sk-") && prev.is_none_or(|c| !c.is_ascii_alphanumeric() && c != '_') {
            let end = redact_token_value(&joined, idx + 3);
            if end.saturating_sub(idx + 3) >= 8 {
                out.push_str("<redacted>");
                idx = end;
                continue;
            }
        }

        // Redact file:// URLs.
        if starts_with_ascii_ci(rest, "file://") {
            let end = redact_token_value(&joined, idx);
            out.push_str("<local-path>");
            idx = end;
            continue;
        }

        // Redact UNC paths (\\server\share\...).
        if rest.starts_with("\\\\") && rest.len() > 4 {
            let end = redact_token_value(&joined, idx);
            if joined[idx + 2..end].contains('\\') {
                out.push_str("<local-path>");
                idx = end;
                continue;
            }
        }

        // Redact Windows drive paths (C:\...).
        if rest.len() >= 3
            && bytes[idx].is_ascii_alphabetic()
            && bytes[idx + 1] == b':'
            && bytes[idx + 2] == b'\\'
            && prev.is_none_or(|c| !c.is_ascii_alphanumeric())
        {
            let end = redact_token_value(&joined, idx);
            out.push_str("<local-path>");
            idx = end;
            continue;
        }

        // Redact absolute POSIX paths (/Users/..., /tmp/..., or deep /a/b/...).
        if rest.starts_with('/') && is_path_prefix_boundary(prev) {
            let end = redact_token_value(&joined, idx);
            let candidate = &joined[idx..end];
            let known_root = [
                "/Users",
                "/home",
                "/var",
                "/tmp",
                "/private",
                "/opt",
                "/etc",
                "/usr",
                "/Applications",
                "/Volumes",
                "/Library",
                "/System",
                "/root",
                "/mnt",
                "/srv",
            ]
            .iter()
            .any(|root| {
                candidate == *root
                    || candidate
                        .strip_prefix(root)
                        .is_some_and(|tail| tail.starts_with('/'))
            });
            let is_deep = !candidate.starts_with("//")
                && candidate[1..].contains('/')
                && candidate
                    .split('/')
                    .skip(1)
                    .all(|segment| !segment.is_empty());
            if known_root || is_deep {
                out.push_str("<local-path>");
                idx = end;
                continue;
            }
        }

        if let Some(ch) = rest.chars().next() {
            out.push(ch);
            idx += ch.len_utf8();
        } else {
            break;
        }
    }
    if out.chars().count() > max_chars {
        let truncated: String = out.chars().take(max_chars).collect();
        format!("{}…（输出已截断）", truncated.trim_end())
    } else {
        out
    }
}

pub fn invoke(command: &str, value: &Value) -> Result<Value> {
    let python = interpreter()?;
    // Isolate job file and subprocess cwd away from the project directory so customer
    // materials (e.g. json.py) cannot shadow stdlib or deck_tools imports.
    let job_dir = tempfile::tempdir()?;
    let job_path = job_dir.path().join("job.json");
    std::fs::write(&job_path, serde_json::to_vec(value)?)?;
    let mut child = Command::new(python)
        .args(["-P", "-m", "deck_tools", command])
        .arg(&job_path)
        .env("PYTHONSAFEPATH", "1")
        .current_dir(job_dir.path())
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| {
            Error::NeedsTool(format!(
                "无法启动 deck-tools 解释器：{e}；请检查 DECK_TOOLS_PYTHON 或 scripts/install.sh 安装的环境"
            ))
        })?;
    let mut stdout_pipe = child.stdout.take();
    let mut stderr_pipe = child.stderr.take();
    let stdout_thread = std::thread::spawn(move || {
        let mut buf = Vec::new();
        if let Some(ref mut pipe) = stdout_pipe {
            let _ = pipe.read_to_end(&mut buf);
        }
        buf
    });
    let stderr_thread = std::thread::spawn(move || {
        let mut buf = Vec::new();
        if let Some(ref mut pipe) = stderr_pipe {
            let _ = pipe.read_to_end(&mut buf);
        }
        buf
    });
    let timeout = timeout_duration();
    let started = Instant::now();
    let status = loop {
        if let Some(status) = child.try_wait()? {
            break status;
        }
        if started.elapsed() >= timeout {
            let _ = child.kill();
            let _ = child.wait();
            // Do not join reader threads on timeout: a grandchild (e.g. soffice) may still hold pipes open.
            return Err(Error::Tool(format!(
                "{command} 执行超时（超过 {} 秒）；请检查环境或调整 DECK_TOOLS_TIMEOUT_SECS 后重试",
                timeout.as_secs()
            )));
        }
        std::thread::sleep(Duration::from_millis(20));
    };
    let stdout = stdout_thread.join().unwrap_or_default();
    let stderr = stderr_thread.join().unwrap_or_default();
    if !status.success() {
        let stderr_text = String::from_utf8_lossy(&stderr).trim().to_string();
        let (detail, from_stdout) = if !stderr_text.is_empty() {
            (stderr_text, false)
        } else {
            let stdout_text = String::from_utf8_lossy(&stdout).trim().to_string();
            let preview = redact_tool_diagnostic(&stdout_text, 300);
            if preview.is_empty() {
                (
                    "子进程未输出诊断信息；请在同一环境运行 deck doctor 并用最小合成稿重试".into(),
                    false,
                )
            } else {
                (format!("stdout：{preview}"), true)
            }
        };
        return Err(match status.code() {
            Some(2) => {
                if let Ok(parsed) = serde_json::from_str::<Value>(&detail)
                    && (parsed.get("code").and_then(Value::as_str) == Some("svg_subset")
                        || (parsed.get("rule").is_some() && parsed.get("message").is_some()))
                {
                    let message = parsed
                        .get("message")
                        .and_then(Value::as_str)
                        .unwrap_or(&detail)
                        .to_string();
                    Error::SvgSubset {
                        step: command.to_string(),
                        message,
                        details: parsed,
                    }
                } else {
                    Error::Input(detail)
                }
            }
            Some(3) => Error::NeedsTool(detail),
            _ if detail.contains("No module named deck_tools") => Error::NeedsTool(
                "当前解释器没有 deck-tools；请在 DECK_TOOLS_PYTHON 对应环境安装 deck-tools".into(),
            ),
            Some(4) if !detail.is_empty() => {
                let safe = if from_stdout {
                    detail
                } else {
                    redact_tool_diagnostic(&detail, 1200)
                };
                Error::Tool(format!("{command}：{safe}"))
            }
            _ => {
                let safe = if from_stdout {
                    detail
                } else {
                    redact_tool_diagnostic(&detail, 1200)
                };
                Error::Tool(format!("{command}：{safe}；请修复工具后重试"))
            }
        });
    }
    serde_json::from_slice(&stdout).map_err(|e| {
        Error::Tool(format!(
            "{command} 返回无效 JSON：{e}；请检查 deck-tools 安装"
        ))
    })
}

pub fn read_source(path: &Path) -> Result<Extraction> {
    let extraction: Extraction = serde_json::from_value(invoke(
        "read-source",
        &serde_json::json!({"path": path.canonicalize()?}),
    )?)?;
    if !["read", "pending_visual", "needs_tool"].contains(&extraction.status.as_str()) {
        return Err(Error::Tool(
            "read-source 返回未知读取状态；请检查 deck-tools 安装".into(),
        ));
    }
    Ok(extraction)
}

#[cfg(test)]
mod tests {
    use super::installed_python;
    use std::fs;

    #[test]
    fn installed_venv_is_pinned_to_the_real_installation_directory() {
        let temp = tempfile::tempdir().unwrap();
        let installation = temp.path().join("share/deck/installations/first");
        let python = installation
            .join("share")
            .join("deck")
            .join("venv")
            .join("bin")
            .join("python");
        fs::create_dir_all(python.parent().unwrap()).unwrap();
        fs::write(&python, "").unwrap();
        let exe = installation.join("bin").join("deck");
        fs::create_dir_all(exe.parent().unwrap()).unwrap();
        fs::write(&exe, "").unwrap();
        assert_eq!(installed_python(&exe).as_deref(), Some(python.as_path()));
        assert!(installed_python(&python).is_none());
        assert!(installed_python(&temp.path().join("bin/deck")).is_none());
    }
}
