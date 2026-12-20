use deck::{
    model::{Artifact, Patch},
    ops,
    store::{self, Store},
};
use serde_json::{Value, json};
use std::{
    collections::HashMap,
    io::{BufRead, BufReader, Read, Write},
    net::{SocketAddr, TcpStream},
    path::Path,
    process::{Child, Command, Stdio},
    time::Duration,
};

struct Service {
    child: Child,
    address: SocketAddr,
    workspace_id: String,
}

impl Drop for Service {
    fn drop(&mut self) {
        let _ = self.child.kill();
        self.child.wait().unwrap();
    }
}

struct Reply {
    status: u16,
    headers: HashMap<String, String>,
    body: Vec<u8>,
}

impl Reply {
    fn json(&self) -> Value {
        serde_json::from_slice(&self.body).unwrap()
    }

    fn artifact_status(&self) -> Value {
        serde_json::from_str(&self.headers["x-deck-status"]).unwrap()
    }
}

impl Service {
    fn start(project: &Path) -> Self {
        Self::with_env(project, &[])
    }

    fn with_env(project: &Path, environment: &[(&str, &std::ffi::OsStr)]) -> Self {
        let mut command = Command::new(env!("CARGO_BIN_EXE_deck"));
        for (name, value) in environment {
            command.env(name, value);
        }
        let mut child = command
            .arg("serve")
            .arg(project)
            .current_dir(project)
            .stdout(Stdio::piped())
            .spawn()
            .unwrap();
        let mut address = String::new();
        BufReader::new(child.stdout.take().unwrap())
            .read_line(&mut address)
            .unwrap();
        let address = address
            .trim()
            .strip_prefix("http://")
            .unwrap()
            .parse()
            .unwrap();
        Self {
            child,
            address,
            workspace_id: ops::project_workspace_id(project).unwrap(),
        }
    }

    fn request(&self, method: &str, path: &str, headers: &[(&str, &str)], body: &str) -> Reply {
        self.request_bytes(method, path, headers, body.as_bytes())
    }

    fn request_bytes(
        &self,
        method: &str,
        path: &str,
        headers: &[(&str, &str)],
        body: &[u8],
    ) -> Reply {
        let mut stream = TcpStream::connect(self.address).unwrap();
        stream
            .set_read_timeout(Some(Duration::from_secs(30)))
            .unwrap();
        write!(
            stream,
            "{method} {path} HTTP/1.1\r\nConnection: close\r\nContent-Length: {}\r\n",
            body.len()
        )
        .unwrap();
        if !headers
            .iter()
            .any(|(name, _)| name.eq_ignore_ascii_case("host"))
        {
            write!(stream, "Host: {}\r\n", self.address).unwrap();
        }
        if matches!(method, "PUT" | "POST")
            && !headers
                .iter()
                .any(|(name, _)| name.eq_ignore_ascii_case("x-deck-workspace"))
        {
            write!(stream, "X-Deck-Workspace: {}\r\n", self.workspace_id).unwrap();
        }
        if !body.is_empty()
            && !headers
                .iter()
                .any(|(name, _)| name.eq_ignore_ascii_case("content-type"))
        {
            write!(stream, "Content-Type: application/json\r\n").unwrap();
        }
        for (name, value) in headers {
            write!(stream, "{name}: {value}\r\n").unwrap();
        }
        stream.write_all(b"\r\n").unwrap();
        let _ = stream.write_all(body);
        let mut bytes = Vec::new();
        stream.read_to_end(&mut bytes).unwrap();
        let end = bytes.windows(4).position(|s| s == b"\r\n\r\n").unwrap();
        let head = std::str::from_utf8(&bytes[..end]).unwrap();
        let status = head
            .lines()
            .next()
            .unwrap()
            .split_whitespace()
            .nth(1)
            .unwrap()
            .parse()
            .unwrap();
        let headers: HashMap<String, String> = head
            .lines()
            .skip(1)
            .map(|line| {
                let (key, value) = line.split_once(':').unwrap();
                (key.to_ascii_lowercase(), value.trim().to_owned())
            })
            .collect();
        let mut body = bytes[end + 4..].to_vec();
        // tiny_http streams large JSON bodies using chunked transfer encoding.
        if headers
            .get("transfer-encoding")
            .is_some_and(|value| value == "chunked")
        {
            let mut encoded = body.as_slice();
            let mut decoded = Vec::new();
            loop {
                let line_end = encoded.windows(2).position(|pair| pair == b"\r\n").unwrap();
                let size =
                    usize::from_str_radix(std::str::from_utf8(&encoded[..line_end]).unwrap(), 16)
                        .unwrap();
                if size == 0 {
                    break;
                }
                encoded = &encoded[line_end + 2..];
                decoded.extend_from_slice(&encoded[..size]);
                encoded = &encoded[size + 2..];
            }
            body = decoded;
        }
        Reply {
            status,
            headers,
            body,
        }
    }
}

#[test]
fn adopt_rechecks_candidate_after_tool_work_for_cli_and_http() {
    use std::{net::TcpListener, os::unix::fs::PermissionsExt, sync::mpsc, thread};
    for http in [false, true] {
        for replaced in [false, true] {
            let temp = tempfile::tempdir().unwrap();
            let project = temp.path().join("project");
            ops::new(&project, "Synthetic adoption race".into()).unwrap();
            edit(
                &project,
                1,
                json!({"order":["p1"],"pages":[{"id":"p1","content":{"title":"Main"}}]}),
            );
            let id = run_start(&project, "svg", &["p1".into()], None).unwrap()["runs"][0]["id"]
                .as_i64()
                .unwrap();
            ops::run_cancel(&project, id).unwrap();
            let store = Store::open(&project).unwrap();
            let a = store.add_file(b"<svg>A</svg>", "svg").unwrap();
            let b = if replaced {
                store.add_file(b"<svg>B</svg>", "svg").unwrap()
            } else {
                a.clone()
            };
            // Seed saved candidates; the wrapper isolates adoption from rendering.
            store
                .connection
                .execute(
                    "UPDATE run_pages SET result_file=?,status='unadopted' WHERE run_id=?",
                    rusqlite::params![a, id],
                )
                .unwrap();
            let before = ops::get(&project, None).unwrap();
            let wrapper = temp.path().join("python-wrapper");
            let script = temp.path().join("tool.py");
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
from PIL import Image
job = json.loads(Path(sys.argv[-1]).read_text())
preview = Path(job['output']) / 'preview.png'
preview.parent.mkdir(parents=True)
Image.new('RGB', (8, 8), 'navy').save(preview)
host, port = os.environ['DECK_TEST_BARRIER'].split(':')
with socket.create_connection((host, int(port)), timeout=30) as channel:
    assert channel.recv(1) == b'1'
print(json.dumps({'preview':str(preview),'findings':[]}))
"#,
            )
            .unwrap();
            let listener = TcpListener::bind("127.0.0.1:0").unwrap();
            let address = listener.local_addr().unwrap().to_string();
            let (sender, receiver) = mpsc::channel();
            thread::spawn(move || sender.send(listener.accept().unwrap().0).unwrap());
            let python = std::env::var_os("DECK_TOOLS_PYTHON").expect("DECK_TOOLS_PYTHON must be set to this worktree's .venv/bin/python (see AGENTS.md §3)");
            let environment = [
                ("DECK_TOOLS_PYTHON", wrapper.as_os_str()),
                ("DECK_TEST_PYTHON", python.as_os_str()),
                ("DECK_TEST_WRAPPER", script.as_os_str()),
                ("DECK_TEST_BARRIER", std::ffi::OsStr::new(&address)),
            ];
            let operation = if http {
                let service = Service::with_env(&project, &environment);
                thread::spawn(move || {
                    let reply =
                        service.request("POST", &format!("/api/runs/{id}/adopt/p1"), &[], "{}");
                    (
                        i32::from(reply.status),
                        String::from_utf8(reply.body).unwrap(),
                    )
                })
            } else {
                let mut command = Command::new(env!("CARGO_BIN_EXE_deck"));
                for (name, value) in environment {
                    command.env(name, value);
                }
                let child = command
                    .arg("--project")
                    .arg(&project)
                    .args(["run", "adopt", &id.to_string(), "p1"])
                    .stdout(Stdio::piped())
                    .stderr(Stdio::piped())
                    .spawn()
                    .unwrap();
                thread::spawn(move || {
                    let output = child.wait_with_output().unwrap();
                    (
                        output.status.code().unwrap(),
                        String::from_utf8(output.stderr).unwrap(),
                    )
                })
            };
            let mut barrier = receiver.recv_timeout(Duration::from_secs(30)).unwrap();
            store
                .connection
                .execute(
                    "UPDATE run_pages SET result_file=?,status='unadopted' WHERE run_id=?",
                    rusqlite::params![b, id],
                )
                .unwrap();
            barrier.write_all(b"1").unwrap();
            let (status, message) = operation.join().unwrap();
            let expected = match (http, replaced) {
                (true, true) => 409,
                (true, false) => 200,
                (false, true) => 5,
                (false, false) => 0,
            };
            assert_eq!(status, expected, "{message}");
            let current = ops::get(&project, None).unwrap();
            let run = ops::run_show(&project, Some(id)).unwrap();
            let page = &run["runs"][0]["pages"][0];
            assert_eq!(page["result_file"], b);
            if replaced {
                assert_eq!(current, before);
                assert_eq!(page["status"], "unadopted");
                assert!(message.contains("候选"), "{message}");
                if http {
                    assert_eq!(
                        serde_json::from_str::<Value>(&message).unwrap()["exit_code"],
                        5
                    );
                }
            } else {
                assert_eq!(current["deck"]["pages"][0]["svg"]["file"], a);
                assert_eq!(page["status"], "done");
            }
        }
    }
}

#[test]
fn result_rechecks_candidate_after_tool_work_and_preserves_identical_status() {
    use std::{ffi::OsStr, net::TcpListener, os::unix::fs::PermissionsExt, sync::mpsc, thread};
    fn deck(project: &Path, wrapper: &Path, script: &Path, python: &OsStr) -> Command {
        let mut command = Command::new(env!("CARGO_BIN_EXE_deck"));
        command
            .arg("--project")
            .arg(project)
            .env("DECK_TOOLS_PYTHON", wrapper)
            .env("DECK_TEST_PYTHON", python)
            .env("DECK_TEST_WRAPPER", script);
        command
    }
    for (cancelled, replaced) in [(false, false), (false, true), (true, false), (true, true)] {
        let temp = tempfile::tempdir().unwrap();
        let project = temp.path().join("project");
        ops::new(&project, "Synthetic result race".into()).unwrap();
        edit(
            &project,
            1,
            json!({"order":["p1","p2"],"pages":[{"id":"p1","content":{"title":"Main"}},{"id":"p2"}]}),
        );
        let id = run_start(&project, "svg", &["p1".into(), "p2".into()], None).unwrap()["runs"][0]
            ["id"]
            .as_i64()
            .unwrap();
        if cancelled {
            ops::run_cancel(&project, id).unwrap();
        }
        // Seed a stored candidate and adopt it through the real CLI, so the
        // run page reads (A, done) before the race. The wrapper isolates every
        // call from rendering, like the adoption race test, so this also runs
        // where rsvg-convert and soffice are unavailable.
        let store = Store::open(&project).unwrap();
        let a = store.add_file(b"<svg>A</svg>", "svg").unwrap();
        let b = if replaced {
            store.add_file(b"<svg>B</svg>", "svg").unwrap()
        } else {
            a.clone()
        };
        store
            .connection
            .execute(
                "UPDATE run_pages SET result_file=?,status='unadopted' WHERE run_id=?",
                rusqlite::params![a, id],
            )
            .unwrap();
        drop(store);
        let source_a = temp.path().join("a.svg");
        let source_b = temp.path().join("b.svg");
        std::fs::write(&source_a, b"<svg>A</svg>").unwrap();
        std::fs::write(&source_b, b"<svg>B</svg>").unwrap();
        let wrapper = temp.path().join("python-wrapper");
        let script = temp.path().join("tool.py");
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
from PIL import Image
job = json.loads(Path(sys.argv[-1]).read_text())
preview = Path(job['output']) / 'preview.png'
preview.parent.mkdir(parents=True)
Image.new('RGB', (8, 8), 'navy').save(preview)
barrier = os.environ.get('DECK_TEST_BARRIER')
if barrier:
    host, port = barrier.split(':')
    with socket.create_connection((host, int(port)), timeout=30) as channel:
        assert channel.recv(1) == b'1'
print(json.dumps({'preview': str(preview), 'findings': []}))
"#,
        )
        .unwrap();
        let python = std::env::var_os("DECK_TOOLS_PYTHON").expect(
            "DECK_TOOLS_PYTHON must be set to this worktree's .venv/bin/python (see AGENTS.md §3)",
        );
        let adopted_a = deck(&project, &wrapper, &script, &python)
            .args(["run", "adopt", &id.to_string(), "p1"])
            .output()
            .unwrap();
        assert!(
            adopted_a.status.success(),
            "{}",
            String::from_utf8_lossy(&adopted_a.stderr)
        );
        // This call must still perform a real check. A done identical submission
        // now returns immediately; race an unadopted submission with adoption.
        Store::open(&project)
            .unwrap()
            .connection
            .execute(
                "UPDATE run_pages SET status='unadopted' WHERE run_id=? AND page_id='p1'",
                [id],
            )
            .unwrap();
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let address = listener.local_addr().unwrap().to_string();
        let (sender, receiver) = mpsc::channel();
        thread::spawn(move || sender.send(listener.accept().unwrap().0).unwrap());
        let child = deck(&project, &wrapper, &script, &python)
            .env("DECK_TEST_BARRIER", address)
            .args(["run", "result", &id.to_string(), "p1"])
            .arg(&source_a)
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .unwrap();
        let mut barrier = receiver.recv_timeout(Duration::from_secs(30)).unwrap();
        let adopted_file = if replaced {
            let submitted = deck(&project, &wrapper, &script, &python)
                .args(["run", "result", &id.to_string(), "p1"])
                .arg(&source_b)
                .output()
                .unwrap();
            assert!(
                submitted.status.success(),
                "{}",
                String::from_utf8_lossy(&submitted.stderr)
            );
            let adopted_b = deck(&project, &wrapper, &script, &python)
                .args(["run", "adopt", &id.to_string(), "p1"])
                .output()
                .unwrap();
            assert!(
                adopted_b.status.success(),
                "{}",
                String::from_utf8_lossy(&adopted_b.stderr)
            );
            b.clone()
        } else {
            let adopted = deck(&project, &wrapper, &script, &python)
                .args(["run", "adopt", &id.to_string(), "p1"])
                .output()
                .unwrap();
            assert!(adopted.status.success());
            a.clone()
        };
        let before = ops::get(&project, None).unwrap();
        let before_run = ops::run_show(&project, Some(id)).unwrap();
        assert_eq!(before_run["runs"][0]["pages"][0]["status"], "done");
        assert_eq!(
            before_run["runs"][0]["pages"][0]["result_file"],
            adopted_file
        );
        assert_eq!(before["deck"]["pages"][0]["svg"]["file"], adopted_file);
        barrier.write_all(b"1").unwrap();
        let output = child.wait_with_output().unwrap();
        assert_eq!(
            output.status.code(),
            Some(0),
            "{}",
            String::from_utf8_lossy(&output.stderr)
        );
        let returned: Value = serde_json::from_slice(&output.stdout).unwrap();
        assert_eq!(returned["adopted"], false);
        assert_eq!(returned["file"], a);
        let current = ops::get(&project, None).unwrap();
        let run = ops::run_show(&project, Some(id)).unwrap();
        let page = &run["runs"][0]["pages"][0];
        assert_eq!(page["result_file"], a);
        assert_eq!(page["status"], if replaced { "unadopted" } else { "done" });
        assert_eq!(current["deck"]["pages"][0]["svg"]["file"], adopted_file);
        assert_eq!(current, before);
    }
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
    // Fill generation-required page fields for non-gate server fixtures.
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

fn run_start(
    path: &Path,
    kind: &str,
    ids: &[String],
    max_calls: Option<i64>,
) -> deck::error::Result<Value> {
    allow_runs(path);
    ops::run_start(path, kind, ids, max_calls)
}

fn edit(project: &Path, base: i64, value: Value) -> i64 {
    let patch: Patch = serde_json::from_value(value).unwrap();
    ops::put(project, base, patch).unwrap().version
}

#[test]
fn historical_version_get_returns_saved_snapshot_without_business_writes() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    ops::new(path, "合成历史方案".into()).unwrap();
    let historical = ops::put(
        path,
        1,
        serde_json::from_value(json!({
            "framing":{"thesis":"历史主张"},
            "order":["p1"],
            "pages":[{"id":"p1","content":{
                "title":"历史标题",
                "body_blocks":[{"type":"paragraph","id":"a1","text":"历史正文"}]
            },"notes":"历史讲稿"}]
        }))
        .unwrap(),
    )
    .unwrap();
    let current = edit(
        path,
        historical.version,
        json!({
            "brief":{"title":"当前方案"},
            "framing":{"thesis":"当前主张"},
            "pages":[{"id":"p1","content":{"title":"当前标题"},"notes":"当前讲稿"}]
        }),
    );
    ops::review_add(path, Some("p1"), "当前意见", "author", "human").unwrap();
    run_start(path, "image", &["p1".into()], Some(1)).unwrap();
    let store = Store::open(path).unwrap();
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
    let before = ops::workspace(path).unwrap();
    let service = Service::start(path);
    let response = service.request(
        "GET",
        &format!("/api/versions/{}", historical.version),
        &[],
        "",
    );
    assert_eq!(response.status, 200);
    assert!(response.headers["content-type"].starts_with("application/json"));
    let mut view = response.json();
    assert_eq!(view["artifact_status"]["build_mode"], "empty");
    view.as_object_mut().unwrap().remove("artifact_status");
    for page in view["deck"]["pages"].as_array_mut().unwrap() {
        page.as_object_mut().unwrap().remove("svg_preview");
    }
    assert_eq!(view, serde_json::to_value(&historical).unwrap());
    let initial = service.request("GET", "/api/versions/1", &[], "");
    assert_eq!(initial.status, 200);
    assert_eq!(initial.json()["version"], 1);
    assert_eq!(initial.json()["deck"]["pages"], json!([]));
    assert_eq!(store.current().unwrap().version, current);
    assert_eq!(counts(), before_counts);
    assert_eq!(ops::workspace(path).unwrap(), before);
}

#[test]
fn historical_version_get_errors_do_not_fall_back_to_current_or_change_write_errors() {
    let temp = tempfile::tempdir().unwrap();
    ops::new(temp.path(), "合成方案".into()).unwrap();
    let service = Service::start(temp.path());
    let missing = service.request("GET", "/api/versions/99", &[], "");
    assert_eq!(missing.status, 404);
    assert!(missing.json()["error"].is_string());
    assert!(missing.json().get("deck").is_none());
    assert!(missing.json().get("version").is_none());
    for version in ["0", "-1", "invalid", "9223372036854775808"] {
        let response = service.request("GET", &format!("/api/versions/{version}"), &[], "");
        assert_eq!(response.status, 400, "{version}");
        assert!(response.json().get("deck").is_none());
    }
    assert_eq!(
        service
            .request("PUT", "/api/deck?base=99", &[], "{}")
            .status,
        400
    );
    assert_eq!(
        service.request("POST", "/api/restore/99", &[], "").status,
        400
    );
}

#[test]
fn http_edits_conflicts_polling_history_restore_and_incomplete_markdown() {
    let temp = tempfile::tempdir().unwrap();
    ops::new(temp.path(), "合成方案".into()).unwrap();
    let service = Service::start(temp.path());
    assert_eq!(service.address.ip().to_string(), "127.0.0.1");
    let first = service.request("GET", "/api/deck", &[], "");
    assert_eq!(first.status, 200);
    assert_eq!(first.json()["history"][0]["id"], 1);
    assert_eq!(first.json()["runs"], json!([]));
    assert_eq!(
        service
            .request("PUT", "/api/deck?base=1", &[], r#"{"deck":{}}"#)
            .status,
        400
    );
    let submitted =
        json!({"brief":{"title":"已保存"},"order":["p1"],"pages":[{"id":"p1","notes":"作者讲稿"}]});
    let saved = service.request("PUT", "/api/deck?base=1", &[], &submitted.to_string());
    assert_eq!(saved.status, 200);
    let base = saved.json()["version"].as_i64().unwrap();
    let cli_version = edit(
        temp.path(),
        base,
        json!({"pages":[{"id":"p1","notes":"CLI 更新"}]}),
    );
    let conflict_input =
        json!({"pages":[{"id":"p1","notes":"浏览器尚未保存"}],"brief":{"title":"不能部分写入"}});
    let conflict = service.request(
        "PUT",
        &format!("/api/deck?base={base}"),
        &[],
        &conflict_input.to_string(),
    );
    assert_eq!(conflict.status, 409);
    assert_eq!(conflict.json()["exit_code"], 5);
    assert_eq!(conflict.json()["submitted"], conflict_input);
    assert_eq!(
        conflict.json()["conflicts"][0]["current"]["notes"],
        "CLI 更新"
    );
    let polled = service.request("GET", "/api/deck", &[], "").json();
    assert_eq!(polled["version"], cli_version);
    assert_eq!(polled["deck"]["brief"]["title"], "已保存");
    let markdown = service.request("GET", "/api/export/md", &[], "");
    let markdown_status = service
        .request(
            "GET",
            "/api/export/md",
            &[("Accept", "application/json")],
            "",
        )
        .json()["status"]
        .clone();
    assert_eq!(markdown.status, 200);
    assert!(
        String::from_utf8(markdown.body.clone())
            .unwrap()
            .contains("CLI 更新")
    );
    assert_eq!(markdown_status["missing_pages"], json!(["p1"]));
    let restored = service.request("POST", "/api/restore/1", &[], "");
    assert_eq!(restored.status, 200);
    assert!(restored.json()["version"].as_i64().unwrap() > cli_version);
    assert_eq!(restored.json()["deck"]["pages"], json!([]));
    assert_eq!(
        service.request("GET", "/api/deck", &[], "").json()["history"]
            .as_array()
            .unwrap()
            .len(),
        4
    );
}

#[test]
fn http_export_markdown_rejects_sensitive_content_with_400_without_echoing() {
    let temp = tempfile::tempdir().unwrap();
    ops::new(temp.path(), "合成方案".into()).unwrap();
    let service = Service::start(temp.path());
    let mut base = 1;
    for text in [
        "/Users/demo/private/quote.md",
        "https://example.com/doc?%74oken=synthetic-placeholder",
        "[资料](custom:demo)",
    ] {
        base = edit(
            temp.path(),
            base,
            json!({"order":["p1"],"pages":[{"id":"p1","content":{
                "title":"公开摘要",
                "body_blocks":[{"type":"paragraph","text":text}]
            }}]}),
        );
        for headers in [vec![], vec![("Accept", "application/json")]] {
            let response = service.request("GET", "/api/export/md", &headers, "");
            assert_eq!(response.status, 400);
            let body = std::str::from_utf8(&response.body).unwrap();
            let error = response.json();
            assert_eq!(error["code"], "input");
            assert_eq!(error["exit_code"], 2);
            assert_eq!(error["step"], "http");
            for field in ["error", "message"] {
                assert!(
                    error[field]
                        .as_str()
                        .is_some_and(|value| !value.trim().is_empty()),
                    "{body}"
                );
            }
            for hidden in [
                "/Users/demo/private/quote.md",
                "synthetic-placeholder",
                "%74oken",
                "custom:demo",
            ] {
                assert!(!body.contains(hidden), "{body}");
            }
        }
    }
    let public_text = "本方案依据公开报告提出试点建议。";
    edit(
        temp.path(),
        base,
        json!({"pages":[{"id":"p1","content":{
            "title":"公开摘要",
            "body_blocks":[{"type":"paragraph","text":public_text}]
        }}]}),
    );
    let response = service.request("GET", "/api/export/md", &[], "");
    assert_eq!(response.status, 200);
    assert!(
        std::str::from_utf8(&response.body)
            .unwrap()
            .contains(public_text)
    );
}

#[test]
fn rejects_rebinding_origins_duplicate_headers_and_path_traversal() {
    let temp = tempfile::tempdir().unwrap();
    ops::new(temp.path(), String::new()).unwrap();
    let service = Service::start(temp.path());
    for host in [
        "evil.example",
        "127.0.0.1.evil.example",
        "localhost.evil.example",
        "127.0.0.1:1",
        "user@127.0.0.1",
    ] {
        assert_eq!(
            service
                .request(
                    "PUT",
                    "/api/deck?base=1",
                    &[("Host", host)],
                    r#"{"brief":{"title":"attack"}}"#
                )
                .status,
            403
        );
    }
    for origin in [
        "https://evil.example",
        "null",
        "http://localhost.evil.example",
        "http://127.0.0.1:1",
        "http://user@127.0.0.1",
    ] {
        assert_eq!(
            service
                .request("POST", "/api/restore/1", &[("Origin", origin)], "")
                .status,
            403
        );
    }
    let host = service.address.to_string();
    assert_eq!(
        service
            .request(
                "GET",
                "/api/deck",
                &[("Host", &host), ("Host", "evil.example")],
                ""
            )
            .status,
        403
    );
    let origin = format!("http://localhost:{}", service.address.port());
    assert_eq!(
        service
            .request(
                "GET",
                "/api/deck",
                &[("Origin", &origin), ("Origin", &origin)],
                ""
            )
            .status,
        403
    );
    assert_eq!(
        service
            .request("GET", "/api/deck", &[("Origin", &origin)], "")
            .status,
        200
    );
    let local_host = format!("localhost:{}", service.address.port());
    assert_eq!(
        service
            .request("GET", "/api/deck", &[("Host", &local_host)], "")
            .status,
        200
    );
    for sha in [
        "../deck.db",
        "%2e%2e%2fdeck.db",
        "bad",
        &"a".repeat(63),
        &"g".repeat(64),
        &format!("{}/other", "a".repeat(64)),
    ] {
        assert_eq!(
            service
                .request("GET", &format!("/api/files/{sha}"), &[], "")
                .status,
            400
        );
    }
    for path in [
        "/api/runs/cancel",
        "/api/runs//cancel",
        "/api/restore/invalid",
    ] {
        assert_eq!(service.request("POST", path, &[], "").status, 400);
    }
    assert_eq!(ops::get(temp.path(), None).unwrap()["version"], 1);
    assert_eq!(service.request("POST", "/api/reviews", &[], "").status, 400);
}

#[test]
fn files_are_project_scoped_and_symlinks_cannot_escape() {
    let first = tempfile::tempdir().unwrap();
    let second = tempfile::tempdir().unwrap();
    ops::new(first.path(), String::new()).unwrap();
    ops::new(second.path(), String::new()).unwrap();
    let local = Store::open(first.path())
        .unwrap()
        .add_file(b"local", "png")
        .unwrap();
    let foreign = Store::open(second.path())
        .unwrap()
        .add_file(b"foreign", "png")
        .unwrap();
    let service = Service::start(first.path());
    let downloaded = service.request("GET", &format!("/api/files/{}", &local[..64]), &[], "");
    assert_eq!(downloaded.status, 200);
    assert_eq!(downloaded.body, b"local");
    assert!(downloaded.headers["content-security-policy"].contains("sandbox"));
    std::fs::remove_file(first.path().join(".deck/files").join(&local)).unwrap();
    let missing = service.request("GET", &format!("/api/files/{}", &local[..64]), &[], "");
    assert_eq!(missing.status, 404);
    assert_eq!(missing.json()["code"], "missing");
    assert_eq!(missing.json()["exit_code"], 2);
    assert_eq!(
        service
            .request("GET", &format!("/api/files/{}", &foreign[..64]), &[], "")
            .status,
        404
    );
    #[cfg(unix)]
    {
        let outside = second.path().join(".deck/files").join(&foreign);
        std::os::unix::fs::symlink(outside, first.path().join(".deck/files").join(&foreign))
            .unwrap();
        assert_eq!(
            service
                .request("GET", &format!("/api/files/{}", &foreign[..64]), &[], "")
                .status,
            400
        );
        std::fs::remove_file(second.path().join(".deck/files").join(&foreign)).unwrap();
        assert_eq!(
            service
                .request("GET", &format!("/api/files/{}", &foreign[..64]), &[], "")
                .status,
            404
        );
    }
}

#[test]
fn jpeg_result_named_png_downloads_as_jpeg() {
    let temp = tempfile::tempdir().unwrap();
    ops::new(temp.path(), String::new()).unwrap();
    edit(
        temp.path(),
        1,
        json!({"order":["p1"],"pages":[{"id":"p1"}]}),
    );
    let bitmap = temp.path().join("result.png");
    let python = std::env::var_os("DECK_TOOLS_PYTHON").expect("install this worktree's deck-tools");
    assert!(
        Command::new(python)
            .args([
                "-c",
                "from PIL import Image; import sys; Image.new('RGB',(8,8)).save(sys.argv[1],format='JPEG')"
            ])
            .arg(&bitmap)
            .status()
            .unwrap()
            .success()
    );
    let run = run_start(temp.path(), "image", &["p1".into()], None).unwrap();
    let id = run["runs"][0]["id"].as_i64().unwrap();
    ops::run_call(temp.path(), id, "p1", false).unwrap();
    let result = ops::run_result(temp.path(), id, "p1", &bitmap).unwrap();
    let file = result["file"].as_str().unwrap();
    assert!(file.ends_with(".jpg"));
    let service = Service::start(temp.path());
    let downloaded = service.request("GET", &format!("/api/files/{}", &file[..64]), &[], "");
    assert_eq!(downloaded.status, 200);
    assert_eq!(downloaded.headers["content-type"], "image/jpeg");
    assert_eq!(downloaded.body, std::fs::read(bitmap).unwrap());
}

#[test]
fn late_image_result_keeps_original_uploaded_during_the_run() {
    let temp = tempfile::tempdir().unwrap();
    ops::new(temp.path(), "晚到原图".into()).unwrap();
    edit(
        temp.path(),
        1,
        json!({"order":["p1"],"pages":[{"id":"p1"}]}),
    );
    let python = std::env::var_os("DECK_TOOLS_PYTHON").expect("install this worktree's deck-tools");
    let original = temp.path().join("original.png");
    let late = temp.path().join("late.jpg");
    assert!(
        Command::new(&python)
            .args([
                "-c",
                "from PIL import Image; import sys; Image.new('RGB',(12,8),'navy').save(sys.argv[1], format='PNG'); Image.new('RGB',(8,8),'teal').save(sys.argv[2], format='JPEG')"
            ])
            .arg(&original)
            .arg(&late)
            .status()
            .unwrap()
            .success()
    );
    let started = run_start(temp.path(), "image", &["p1".into()], None).unwrap();
    let id = started["runs"][0]["id"].as_i64().unwrap();
    ops::run_call(temp.path(), id, "p1", false).unwrap();
    let uploaded = ops::page_image_upload(
        temp.path(),
        "p1",
        &std::fs::read(&original).unwrap(),
        "image/png",
    )
    .unwrap();
    let uploaded_file = uploaded["image"]["file"].as_str().unwrap().to_string();
    assert!(uploaded_file.ends_with(".png"));
    std::fs::remove_dir_all(temp.path().join(".deck/work")).unwrap();
    let result = ops::run_result(temp.path(), id, "p1", &late).unwrap();
    assert_eq!(result["adopted"], false);
    let current = Store::open(temp.path()).unwrap().current().unwrap();
    assert_eq!(
        current.deck.pages[0].image.as_ref().unwrap().file,
        uploaded_file
    );
    let shown = ops::run_show(temp.path(), Some(id)).unwrap();
    assert_eq!(shown["runs"][0]["pages"][0]["status"], "unadopted");
    assert_eq!(shown["runs"][0]["pages"][0]["basis_changed"], false);
    let candidate = result["file"].as_str().unwrap();
    assert!(candidate.ends_with(".jpg"));
    ops::run_adopt(temp.path(), id, "p1").unwrap();
    let adopted = Store::open(temp.path()).unwrap().current().unwrap();
    assert_eq!(
        adopted.deck.pages[0].image.as_ref().unwrap().file,
        candidate
    );
}

#[test]
fn http_cancel_uses_ops_and_late_result_stays_unadopted() {
    let temp = tempfile::tempdir().unwrap();
    ops::new(temp.path(), String::new()).unwrap();
    edit(
        temp.path(),
        1,
        json!({"order":["p1"],"pages":[{"id":"p1"}]}),
    );
    let run = run_start(temp.path(), "image", &["p1".into()], None).unwrap();
    let id = run["runs"][0]["id"].as_i64().unwrap();
    ops::run_call(temp.path(), id, "p1", false).unwrap();
    let service = Service::start(temp.path());
    let stopped = service.request("POST", &format!("/api/runs/{id}/cancel"), &[], "");
    assert_eq!(stopped.status, 200);
    assert_eq!(stopped.json()["runs"][0]["status"], "cancelled");
    assert!(stopped.json()["runs"][0]["pages"][0].get("work").is_none());
    let bitmap = temp.path().join("late.png");
    let python = std::env::var_os("DECK_TOOLS_PYTHON").expect("install this worktree's deck-tools");
    assert!(
        Command::new(python)
            .args([
                "-c",
                "from PIL import Image; import sys; Image.new('RGB',(8,8)).save(sys.argv[1])"
            ])
            .arg(&bitmap)
            .status()
            .unwrap()
            .success()
    );
    assert_eq!(
        ops::run_result(temp.path(), id, "p1", &bitmap).unwrap()["adopted"],
        false
    );
    let polled = service.request("GET", "/api/deck", &[], "").json();
    assert_eq!(polled["runs"][0]["pages"][0]["status"], "unadopted");
    assert_eq!(polled["deck"]["pages"][0]["image"], Value::Null);
}

#[test]
fn polling_can_read_beside_a_cli_writer_and_releases_its_read_transaction() {
    let temp = tempfile::tempdir().unwrap();
    ops::new(temp.path(), String::new()).unwrap();
    let service = Service::start(temp.path());
    let mut writer = Store::open(temp.path()).unwrap();
    let tx = writer.transaction().unwrap();
    assert_eq!(service.request("GET", "/api/deck", &[], "").status, 200);
    tx.commit().unwrap();
    assert_eq!(
        edit(temp.path(), 1, json!({"brief":{"title":"CLI commit"}})),
        2
    );
    assert_eq!(
        service.request("GET", "/api/deck", &[], "").json()["version"],
        2
    );
    assert_eq!(service.request("GET", "/", &[], "").status, 200);
    assert_eq!(service.request("GET", "/missing.js", &[], "").status, 404);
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
fn build_downloads_report_missing_stale_and_changed_inputs_without_gating() {
    let temp = tempfile::tempdir().unwrap();
    ops::new(temp.path(), String::new()).unwrap();
    edit(
        temp.path(),
        1,
        json!({"order":["p1","待补😀"],"pages":[{"id":"p1","content":{"title":"Decision"}},{"id":"待补😀"}]}),
    );
    put_available_build_font(temp.path());
    let mut store = Store::open(temp.path()).unwrap();
    let mut snapshot = store.current().unwrap();
    let family = available_font();
    let svg = format!(
        r#"<svg viewBox="0 0 1280 720"><text x="64" y="80" font-size="36" font-family="{family}" data-atom-id="atom:p1:title">Decision</text></svg>"#
    );
    let file = store.add_file(svg.as_bytes(), "svg").unwrap();
    let basis = ops::basis("svg", &snapshot.deck, &snapshot.deck.pages[0]).unwrap();
    snapshot.deck.pages[0].svg = Some(Artifact { file, basis });
    let tx = store.transaction().unwrap();
    let base = store::append(&tx, &mut snapshot.deck, "synthetic compiler fixture").unwrap();
    tx.commit().unwrap();
    edit(
        temp.path(),
        base,
        json!({"pages":[{"id":"p1","content":{"title":"Changed", "body_blocks":
            (0..30).map(|index| json!({"type":"paragraph","text":format!("中文回读缺项 {index}")})).collect::<Vec<_>>()
        },"notes":"这是需要完整保留的中文讲稿。".repeat(2000)}]}),
    );
    let service = Service::start(temp.path());
    let build = service.request("POST", "/api/build", &[], "");
    assert_eq!(
        build.status,
        200,
        "{}",
        String::from_utf8_lossy(&build.body)
    );
    assert_eq!(build.json()["missing_pages"], json!(["待补😀"]));
    assert_eq!(build.json()["stale_pages"], json!(["p1"]));
    assert_eq!(build.json()["stale_images"], json!([]));
    assert_eq!(build.json()["warnings"], json!([]));
    assert!(build.json().get("path").is_none());
    let unreviewed =
        json!({"status":"unreviewed","methods":[],"version_id":null,"unreviewed_pages":[]});
    assert_eq!(build.json()["content_review"], unreviewed);
    assert!(build.artifact_status().get("content_review").is_none());
    assert!(build.body.len() > 20_000);
    assert!(build.headers["x-deck-status"].len() < 2_000);
    assert!(build.artifact_status().get("findings").is_none());
    assert!(
        build.json()["findings"]["findings"]
            .as_array()
            .unwrap()
            .len()
            >= 30
    );
    assert!(
        build.json()["findings"]
            .to_string()
            .contains(&"这是需要完整保留的中文讲稿。".repeat(2000))
    );
    let fetched = Command::new("node").args(["--input-type=module", "-e",
        "const r=await fetch(process.argv[1],{method:'POST',headers:{'X-Deck-Workspace':process.argv[2]}}); const body=await r.json(); console.log(JSON.stringify({status:r.status,header:r.headers.get('x-deck-status').length,notes:body.findings.notes}));",
        &format!("http://{}/api/build", service.address),
        &service.workspace_id,
    ]).output().unwrap();
    assert!(
        fetched.status.success(),
        "{}",
        String::from_utf8_lossy(&fetched.stderr)
    );
    let fetched: Value = serde_json::from_slice(&fetched.stdout).unwrap();
    assert_eq!(fetched["status"], 200);
    assert!(fetched["header"].as_u64().unwrap() < 2_000);
    assert!(
        fetched["notes"]
            .to_string()
            .contains(&"这是需要完整保留的中文讲稿。".repeat(2000))
    );
    let downloaded = service.request("GET", build.json()["url"].as_str().unwrap(), &[], "");
    assert_eq!(downloaded.status, 200);
    assert!(downloaded.body.starts_with(b"PK"));
    let base = ops::get(temp.path(), None).unwrap()["version"]
        .as_i64()
        .unwrap();
    edit(
        temp.path(),
        base,
        json!({"pages":[{"id":"p1","notes":"Changed notes"}]}),
    );
    let exported = service.request("GET", "/api/export/pptx", &[], "");
    let export_status = service
        .request(
            "GET",
            "/api/export/pptx",
            &[("Accept", "application/json")],
            "",
        )
        .json()["status"]
        .clone();
    assert_eq!(exported.status, 200);
    assert_eq!(exported.body, downloaded.body);
    assert_eq!(exported.artifact_status()["input_changed"], true);
    assert_eq!(export_status["missing_pages"], json!(["待补😀"]));
    assert_eq!(export_status["stale_pages"], json!(["p1"]));
    assert_eq!(export_status["stale_images"], json!([]));
    assert_eq!(export_status["warnings"], json!([]));
    assert_eq!(export_status["content_review"]["status"], "unreviewed");
    let markdown = service.request("GET", "/api/export/md", &[], "");
    let markdown_status = service
        .request(
            "GET",
            "/api/export/md",
            &[("Accept", "application/json")],
            "",
        )
        .json()["status"]
        .clone();
    assert_eq!(markdown.status, 200);
    assert_eq!(markdown_status["missing_pages"], json!(["待补😀"]));
    assert_eq!(
        markdown_status["content_review"]["unreviewed_pages"],
        json!([])
    );
    assert!(markdown_status.get("warnings").is_none());
}

#[test]
fn http_reviews_force_human_filter_resolve_and_poll_without_changing_version() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    ops::new(path, String::new()).unwrap();
    edit(
        path,
        1,
        json!({"order":["p3","页 4"],"pages":[{"id":"p3"},{"id":"页 4"}]}),
    );
    let checked = ops::review_add(path, Some("p3"), "自检原文", "Host", "self_check").unwrap();
    let service = Service::start(path);
    let posted = service.request(
        "POST",
        "/api/reviews",
        &[],
        r#"{"page_id":"p3","text":"收入 100 元 , 复核","reviewer":"editor","method":"self_check"}"#,
    );
    assert_eq!(posted.status, 200);
    assert_eq!(posted.headers["cache-control"], "no-store");
    assert_eq!(posted.headers["x-content-type-options"], "nosniff");
    assert_eq!(posted.json()["method"], "human");
    assert_eq!(posted.json()["reviewer"], "editor");
    assert_eq!(posted.json()["text"], "收入 100 元 , 复核");
    let global = service
        .request("POST", "/api/reviews", &[], r#"{"text":"全稿"}"#)
        .json();
    assert_eq!(global["method"], "human");
    assert_eq!(global["reviewer"], "author");
    assert_eq!(global["page_id"], Value::Null);
    let unicode = service
        .request(
            "POST",
            "/api/reviews",
            &[],
            r#"{"page_id":"页 4","text":"另页"}"#,
        )
        .json();
    assert_eq!(
        service
            .request("GET", "/api/reviews?page=%E9%A1%B5+4&status=open", &[], "")
            .json()["reviews"],
        json!([unicode])
    );
    let filtered = service.request("GET", "/api/reviews?status=open&page=p3", &[], "");
    assert_eq!(filtered.status, 200);
    assert_eq!(filtered.json()["reviews"], json!([checked, posted.json()]));
    let workspace = service.request("GET", "/api/deck", &[], "").json();
    assert_eq!(workspace["reviews"].as_array().unwrap().len(), 4);
    assert_eq!(workspace["reviews"][0]["method"], "self_check");
    assert_eq!(workspace["deck"]["pages"][0]["open_reviews"], 2);
    assert_eq!(workspace["deck"]["pages"][1]["open_reviews"], 1);
    assert_eq!(workspace["open_reviews_total"], 4);
    assert_eq!(workspace["version"], 2);
    let url = format!("/api/reviews/{}/resolve", checked.id);
    let resolved = service.request("POST", &url, &[], "");
    assert_eq!(resolved.status, 200);
    assert_eq!(resolved.json()["id"], checked.id);
    assert_eq!(resolved.json()["status"], "resolved");
    assert!(resolved.json()["resolved_at"].is_string());
    assert_eq!(
        service.request("POST", &url, &[], "").json(),
        resolved.json()
    );
    assert_eq!(
        service
            .request("GET", "/api/reviews?status=resolved&page=p3", &[], "")
            .json()["reviews"],
        json!([resolved.json()])
    );
    assert_eq!(
        service.request("GET", "/api/deck", &[], "").json()["deck"]["pages"][0]["open_reviews"],
        1
    );
    assert_eq!(
        service
            .request("GET", "/api/reviews?status=open&page=p3", &[], "")
            .json()["reviews"],
        json!([posted.json()])
    );
    for body in [
        r#"{"text":" "}"#,
        r#"{"text":"意见","page_id":"missing"}"#,
        r#"{}"#,
    ] {
        assert_eq!(
            service.request("POST", "/api/reviews", &[], body).status,
            400
        );
    }
    for url in [
        "/api/reviews?status=pass",
        "/api/reviews?page=%GG",
        "/api/reviews?page=%FF",
    ] {
        assert_eq!(service.request("GET", url, &[], "").status, 400);
    }
    for url in [
        "/api/reviews/resolve",
        "/api/reviews//resolve",
        "/api/reviews/no/resolve",
    ] {
        assert_eq!(service.request("POST", url, &[], "").status, 400);
    }
    assert_eq!(
        service
            .request("POST", "/api/reviews/999/resolve", &[], "")
            .status,
        404
    );
    for url in [
        "/api/reviews",
        "/api/reviews/2/resolve",
        "/api/runs/1/adopt/p3",
    ] {
        assert_eq!(
            service
                .request(
                    "POST",
                    url,
                    &[("Origin", "https://evil.example")],
                    r#"{"text":"attack"}"#
                )
                .status,
            403
        );
        assert_eq!(
            service
                .request("POST", url, &[("Host", "evil.example")], "")
                .status,
            403
        );
    }
    assert_eq!(ops::get(path, None).unwrap()["version"], 2);
}

#[test]
fn http_adopt_matches_cli_with_candidates_and_existing_rejection_semantics() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    ops::new(path, String::new()).unwrap();
    edit(path, 1, json!({"order":["p3"],"pages":[{"id":"p3"}]}));
    let bitmap = path.join("candidate.png");
    let python = std::env::var_os("DECK_TOOLS_PYTHON").expect(
        "DECK_TOOLS_PYTHON must be set to this worktree's .venv/bin/python (see AGENTS.md §3)",
    );
    assert!(
        Command::new(python)
            .args([
                "-c",
                "from PIL import Image; import sys; Image.new('RGB',(8,8)).save(sys.argv[1])"
            ])
            .arg(&bitmap)
            .status()
            .unwrap()
            .success()
    );
    let first = run_start(path, "image", &["p3".into()], None).unwrap()["runs"][0]["id"]
        .as_i64()
        .unwrap();
    ops::run_call(path, first, "p3", false).unwrap();
    let first_result = ops::run_result(path, first, "p3", &bitmap).unwrap();
    let first_bytes = std::fs::read(&bitmap).unwrap();
    let id = run_start(path, "image", &["p3".into()], None).unwrap()["runs"][0]["id"]
        .as_i64()
        .unwrap();
    let service = Service::start(path);
    let url = format!("/api/runs/{id}/adopt/p3");
    assert_eq!(service.request("POST", &url, &[], "").status, 400);
    ops::run_call(path, id, "p3", false).unwrap();
    let base = Store::open(path).unwrap().current().unwrap().version;
    edit(
        path,
        base,
        json!({"pages":[{"id":"p3","layout":"依据变化"}]}),
    );
    assert!(
        Command::new(std::env::var_os("DECK_TOOLS_PYTHON").expect(
            "DECK_TOOLS_PYTHON must be set to this worktree's .venv/bin/python (see AGENTS.md §3)"
        ))
        .args([
            "-c",
            "from PIL import Image; import sys; Image.new('RGB',(16,16),'navy').save(sys.argv[1])"
        ])
        .arg(&bitmap)
        .status()
        .unwrap()
        .success()
    );
    let result = ops::run_result(path, id, "p3", &bitmap).unwrap();
    assert_eq!(result["adopted"], false);
    let workspace = service.request("GET", "/api/deck", &[], "").json();
    assert_eq!(
        workspace["deck"]["pages"][0]["image"]["file"],
        first_result["file"]
    );
    assert_ne!(first_result["file"], result["file"]);
    let candidate = &workspace["runs"][0]["pages"][0];
    assert_eq!(candidate["status"], "unadopted");
    assert!(!candidate["reason"].as_str().unwrap().is_empty());
    assert_eq!(candidate["basis_changed"], true);
    let candidate_bytes = std::fs::read(&bitmap).unwrap();
    assert_ne!(candidate_bytes, first_bytes);
    for (key, expected) in [
        ("result_url", candidate_bytes),
        ("current_image_url", first_bytes),
    ] {
        let image = service.request("GET", candidate[key].as_str().unwrap(), &[], "");
        assert_eq!(image.status, 200);
        assert_eq!(image.body, expected);
        assert!(image.headers["content-security-policy"].contains("sandbox"));
    }
    let stale_selection = service.request(
        "POST",
        &url,
        &[],
        &json!({"expected_file":first_result["file"]}).to_string(),
    );
    assert_eq!(stale_selection.status, 409);
    assert_eq!(
        service.request("GET", "/api/deck", &[], "").json(),
        workspace
    );
    let adopted = service.request(
        "POST",
        &url,
        &[],
        &json!({"expected_file":result["file"]}).to_string(),
    );
    assert_eq!(adopted.status, 200);
    let after = service.request("GET", "/api/deck", &[], "").json();
    assert_eq!(after["deck"]["pages"][0]["image"]["file"], result["file"]);
    assert_eq!(
        after["version"].as_i64().unwrap(),
        workspace["version"].as_i64().unwrap() + 1
    );
    assert_eq!(after["artifact_status"]["stale_images"], json!(["p3"]));
    let cli = Command::new(env!("CARGO_BIN_EXE_deck"))
        .arg("--project")
        .arg(path.canonicalize().unwrap())
        .args(["run", "adopt", &id.to_string(), "p3"])
        .output()
        .unwrap();
    assert!(cli.status.success());
    let mut cli: Value = serde_json::from_slice(&cli.stdout).unwrap();
    for page in cli["runs"][0]["pages"].as_array_mut().unwrap() {
        let page = page.as_object_mut().unwrap();
        assert!(page.remove("findings_path").is_some());
        assert!(page.remove("work").is_some());
    }
    assert_eq!(adopted.json(), cli);
    assert_eq!(adopted.json()["runs"][0], after["runs"][0]);
    assert_eq!(
        ops::get(path, None).unwrap()["artifact_status"]["stale_images"],
        json!(["p3"])
    );
    assert_eq!(
        service
            .request("POST", "/api/runs/999/adopt/p3", &[], "")
            .status,
        400
    );
    for url in [
        "/api/runs/no/adopt/p3",
        "/api/runs/1/adopt/",
        "/api/runs/1/adopt/%GG",
    ] {
        assert_eq!(service.request("POST", url, &[], "").status, 400);
    }
}

#[test]
fn http_adopts_cancelled_runs_late_result() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    ops::new(path, String::new()).unwrap();
    edit(path, 1, json!({"order":["p3"],"pages":[{"id":"p3"}]}));
    let bitmap = path.join("late.png");
    assert!(
        Command::new(std::env::var_os("DECK_TOOLS_PYTHON").expect(
            "DECK_TOOLS_PYTHON must be set to this worktree's .venv/bin/python (see AGENTS.md §3)"
        ))
        .args([
            "-c",
            "from PIL import Image; import sys; Image.new('RGB',(8,8)).save(sys.argv[1])"
        ])
        .arg(&bitmap)
        .status()
        .unwrap()
        .success()
    );
    let id = run_start(path, "image", &["p3".into()], None).unwrap()["runs"][0]["id"]
        .as_i64()
        .unwrap();
    ops::run_call(path, id, "p3", false).unwrap();
    let service = Service::start(path);
    assert_eq!(
        service
            .request("POST", &format!("/api/runs/{id}/cancel"), &[], "")
            .status,
        200
    );
    let result = ops::run_result(path, id, "p3", &bitmap).unwrap();
    assert_eq!(result["adopted"], false);
    let before = ops::workspace(path).unwrap();
    assert_eq!(before["runs"][0]["pages"][0]["status"], "unadopted");
    assert_eq!(before["deck"]["pages"][0]["image"], Value::Null);
    let reply = service.request("POST", &format!("/api/runs/{id}/adopt/p3"), &[], "");
    assert_eq!(reply.status, 200);
    assert_eq!(reply.json()["runs"][0]["status"], "cancelled");
    assert_eq!(reply.json()["runs"][0]["pages"][0]["status"], "done");
    let after = ops::workspace(path).unwrap();
    assert_eq!(after["deck"]["pages"][0]["image"]["file"], result["file"]);
    assert_eq!(
        after["version"].as_i64().unwrap(),
        before["version"].as_i64().unwrap() + 1
    );
}

#[test]
fn http_adopts_only_selected_page_of_two_page_run() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    ops::new(path, String::new()).unwrap();
    edit(
        path,
        1,
        json!({"order":["p1","p2"],"pages":[{"id":"p1"},{"id":"p2"}]}),
    );
    let bitmap = path.join("current.png");
    assert!(
        Command::new(std::env::var_os("DECK_TOOLS_PYTHON").expect(
            "DECK_TOOLS_PYTHON must be set to this worktree's .venv/bin/python (see AGENTS.md §3)"
        ))
        .args([
            "-c",
            "from PIL import Image; import sys; Image.new('RGB',(8,8)).save(sys.argv[1])"
        ])
        .arg(&bitmap)
        .status()
        .unwrap()
        .success()
    );
    let pages = ["p1".into(), "p2".into()];
    let first = run_start(path, "image", &pages, None).unwrap()["runs"][0]["id"]
        .as_i64()
        .unwrap();
    for page in &pages {
        ops::run_call(path, first, page, false).unwrap();
        assert_eq!(
            ops::run_result(path, first, page, &bitmap).unwrap()["adopted"],
            true
        );
    }
    let id = run_start(path, "image", &pages, None).unwrap()["runs"][0]["id"]
        .as_i64()
        .unwrap();
    for page in &pages {
        ops::run_call(path, id, page, false).unwrap();
    }
    ops::run_cancel(path, id).unwrap();
    assert!(
        Command::new(std::env::var_os("DECK_TOOLS_PYTHON").expect(
            "DECK_TOOLS_PYTHON must be set to this worktree's .venv/bin/python (see AGENTS.md §3)"
        ))
        .args([
            "-c",
            "from PIL import Image; import sys; Image.new('RGB',(16,16),'navy').save(sys.argv[1])"
        ])
        .arg(&bitmap)
        .status()
        .unwrap()
        .success()
    );
    for page in &pages {
        assert_eq!(
            ops::run_result(path, id, page, &bitmap).unwrap()["adopted"],
            false
        );
    }
    let before = ops::workspace(path).unwrap();
    let other = &before["runs"][0]["pages"][1];
    assert_eq!(other["page_id"], "p2");
    assert_eq!(other["status"], "unadopted");
    let store = Store::open(path).unwrap();
    let other_file = before["deck"]["pages"][1]["image"]["file"]
        .as_str()
        .unwrap();
    let other_bytes = std::fs::read(store.file(other_file).unwrap()).unwrap();
    let other_result = store.file(other["result_file"].as_str().unwrap()).unwrap();
    let other_result_bytes = std::fs::read(&other_result).unwrap();
    let service = Service::start(path);
    let reply = service.request("POST", &format!("/api/runs/{id}/adopt/p1"), &[], "");
    assert_eq!(reply.status, 200);
    assert_eq!(reply.json()["runs"][0]["pages"][0]["status"], "done");
    assert_eq!(reply.json()["runs"][0]["pages"][1], *other);
    let after = ops::workspace(path).unwrap();
    assert_eq!(
        after["deck"]["pages"][0]["image"]["file"],
        before["runs"][0]["pages"][0]["result_file"]
    );
    assert_ne!(
        after["deck"]["pages"][0]["image"]["file"],
        before["deck"]["pages"][0]["image"]["file"]
    );
    assert_eq!(after["deck"]["pages"][1], before["deck"]["pages"][1]);
    assert_eq!(
        std::fs::read(store.file(other_file).unwrap()).unwrap(),
        other_bytes
    );
    assert_eq!(std::fs::read(other_result).unwrap(), other_result_bytes);
}

#[test]
fn http_rejects_adoption_after_page_deleted() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    ops::new(path, String::new()).unwrap();
    edit(path, 1, json!({"order":["p3"],"pages":[{"id":"p3"}]}));
    let bitmap = path.join("candidate.png");
    assert!(
        Command::new(std::env::var_os("DECK_TOOLS_PYTHON").expect(
            "DECK_TOOLS_PYTHON must be set to this worktree's .venv/bin/python (see AGENTS.md §3)"
        ))
        .args([
            "-c",
            "from PIL import Image; import sys; Image.new('RGB',(8,8)).save(sys.argv[1])"
        ])
        .arg(&bitmap)
        .status()
        .unwrap()
        .success()
    );
    let id = run_start(path, "image", &["p3".into()], None).unwrap()["runs"][0]["id"]
        .as_i64()
        .unwrap();
    ops::run_call(path, id, "p3", false).unwrap();
    ops::run_cancel(path, id).unwrap();
    assert_eq!(
        ops::run_result(path, id, "p3", &bitmap).unwrap()["adopted"],
        false
    );
    edit(path, 2, json!({"order":[],"pages":[{"id":"p3"}]}));
    let before = ops::workspace(path).unwrap();
    assert_eq!(before["deck"]["pages"], json!([]));
    let service = Service::start(path);
    assert_eq!(
        service
            .request("POST", &format!("/api/runs/{id}/adopt/p3"), &[], "")
            .status,
        400
    );
    assert_eq!(ops::workspace(path).unwrap(), before);
}

#[test]
fn unadopted_svg_candidate_preview_is_served_and_reads_do_not_render() {
    use std::os::unix::fs::PermissionsExt;
    let temp = tempfile::tempdir().unwrap();
    let project = temp.path().join("project");
    ops::new(&project, "合成比较".into()).unwrap();
    edit(
        &project,
        1,
        json!({"order":["p1"],"pages":[{"id":"p1","content":{"title":"增长","body_blocks":[{"type":"paragraph","text":"预期增长 10%"}]}}]}),
    );
    let wrapper = temp.path().join("python-wrapper");
    let script = temp.path().join("tool.py");
    let bomb = temp.path().join("bomb.sh");
    let marker = temp.path().join("rendered");
    std::fs::write(
        &wrapper,
        "#!/bin/sh\nexec /usr/bin/python3 \"$DECK_TEST_WRAPPER\" \"$@\"\n",
    )
    .unwrap();
    std::fs::set_permissions(&wrapper, std::fs::Permissions::from_mode(0o755)).unwrap();
    std::fs::write(
        &script,
        r#"import json, sys
from pathlib import Path
command, job_path = sys.argv[-2], sys.argv[-1]
if command == "atoms":
    print("[]")
    raise SystemExit(0)
if command != "check-page":
    print("unexpected", command, file=sys.stderr)
    raise SystemExit(1)
job = json.loads(Path(job_path).read_text())
svg = Path(job["pages"][0]["svg"]).read_bytes()
preview = Path(job["output"]) / "preview.png"
preview.parent.mkdir(parents=True, exist_ok=True)
content = b"PNG-CANDIDATE" if b"CANDIDATE" in svg else b"PNG-CURRENT"
if job["canvas"]["slide_width_in"] == 10:
    content += b"-RESIZED"
preview.write_bytes(content)
print(json.dumps({"preview": str(preview), "findings": []}))
"#,
    )
    .unwrap();
    std::fs::write(
        &bomb,
        "#!/bin/sh\necho rendered >> \"$DECK_TEST_MARKER\"\nexit 1\n",
    )
    .unwrap();
    std::fs::set_permissions(&bomb, std::fs::Permissions::from_mode(0o755)).unwrap();
    let run = |args: &[&str]| {
        let output = Command::new(env!("CARGO_BIN_EXE_deck"))
            .arg("--project")
            .arg(&project)
            .args(args)
            .env("DECK_TOOLS_PYTHON", &wrapper)
            .env("DECK_TEST_WRAPPER", &script)
            .output()
            .unwrap();
        assert!(
            output.status.success(),
            "{}",
            String::from_utf8_lossy(&output.stderr)
        );
        serde_json::from_slice::<Value>(&output.stdout).unwrap()
    };
    allow_runs(&project);
    let id = run(&["run", "start", "svg", "--pages", "p1"])["runs"][0]["id"]
        .as_i64()
        .unwrap();
    let current = temp.path().join("current.svg");
    let candidate = temp.path().join("candidate.svg");
    std::fs::write(&current, b"<svg>CURRENT</svg>").unwrap();
    std::fs::write(&candidate, b"<svg>CANDIDATE</svg>").unwrap();
    let id_text = id.to_string();
    let adopted = run(&["run", "result", &id_text, "p1", current.to_str().unwrap()]);
    assert_eq!(adopted["adopted"], true);
    let saved = run(&["run", "result", &id_text, "p1", candidate.to_str().unwrap()]);
    assert_eq!(saved["adopted"], false);
    let service = Service::with_env(
        &project,
        &[
            ("DECK_TOOLS_PYTHON", bomb.as_os_str()),
            ("DECK_TEST_MARKER", marker.as_os_str()),
        ],
    );
    let reply = service.request("GET", "/api/deck", &[], "");
    assert_eq!(
        reply.status,
        200,
        "{}",
        String::from_utf8_lossy(&reply.body)
    );
    let workspace = reply.json();
    let page = &workspace["deck"]["pages"][0];
    let run_page = &workspace["runs"][0]["pages"][0];
    let current_svg = adopted["file"].as_str().unwrap();
    let candidate_svg = saved["file"].as_str().unwrap();
    assert_eq!(page["svg"]["file"], current_svg);
    assert_ne!(page["preview"], candidate_svg);
    assert_eq!(run_page["status"], "unadopted");
    assert_eq!(run_page["result_file"], candidate_svg);
    let preview = run_page["result_preview"]
        .as_str()
        .expect("candidate check-page preview");
    assert_ne!(preview, candidate_svg);
    assert_ne!(preview, page["preview"].as_str().unwrap());
    assert!(preview.ends_with(".png"), "{preview}");
    let fetch = |name: &str| {
        let sha = name.split('.').next().unwrap();
        let response = service.request("GET", &format!("/api/files/{sha}"), &[], "");
        assert_eq!(response.status, 200, "{name}");
        response.body
    };
    assert_eq!(fetch(preview), b"PNG-CANDIDATE");
    assert_eq!(fetch(page["preview"].as_str().unwrap()), b"PNG-CURRENT");
    let shown = Command::new(env!("CARGO_BIN_EXE_deck"))
        .arg("--project")
        .arg(&project)
        .args(["run", "show", &id_text])
        .env("DECK_TOOLS_PYTHON", &bomb)
        .env("DECK_TEST_MARKER", &marker)
        .output()
        .unwrap();
    assert!(
        shown.status.success(),
        "{}",
        String::from_utf8_lossy(&shown.stderr)
    );
    let shown: Value = serde_json::from_slice(&shown.stdout).unwrap();
    assert_eq!(shown["runs"][0]["pages"][0]["result_preview"], preview);

    run(&["run", "adopt", &id_text, "p1"]);
    let adopted_version = Store::open(&project).unwrap().current().unwrap().version;
    let mut style = ops::get(&project, None).unwrap()["deck"]["style"].clone();
    style["canvas"] =
        json!({"width_px":800,"height_px":600,"slide_width_in":10.0,"slide_height_in":7.5});
    edit(&project, adopted_version, json!({"style":style}));
    run(&["run", "adopt", &id_text, "p1"]);
    let adopted = Store::open(&project).unwrap().current().unwrap();
    let adopted_preview = adopted.deck.pages[0].preview.as_deref().unwrap();
    assert_ne!(adopted_preview, preview);
    assert_eq!(fetch(adopted_preview), b"PNG-CANDIDATE-RESIZED");

    let workspace = service.request("GET", "/api/deck", &[], "").json();
    assert_eq!(workspace["deck"]["pages"][0]["preview"], adopted_preview);
    assert_eq!(
        workspace["deck"]["pages"][0]["svg_preview"],
        adopted_preview
    );
    assert_eq!(workspace["runs"][0]["pages"][0]["result_preview"], preview);
    assert_eq!(
        ops::get(&project, None).unwrap()["deck"]["pages"][0]["preview"],
        adopted_preview
    );
    for (version, expected) in [
        (adopted_version, preview),
        (adopted.version, adopted_preview),
    ] {
        let historical = service
            .request("GET", &format!("/api/versions/{version}"), &[], "")
            .json();
        assert_eq!(historical["deck"]["pages"][0]["preview"], expected);
    }
    assert!(!marker.exists(), "reading a run rendered a preview");
}

#[test]
fn candidate_only_native_build_fails_with_missing_pages_and_no_build_record() {
    let temp = tempfile::tempdir().unwrap();
    ops::new(temp.path(), String::new()).unwrap();
    edit(
        temp.path(),
        1,
        json!({"order":["p1"],"pages":[{"id":"p1"}]}),
    );
    let png = Command::new(std::env::var_os("DECK_TOOLS_PYTHON").unwrap())
        .args(["-c", "from PIL import Image; import sys; Image.new('RGB',(12,8),'navy').save(sys.stdout.buffer, format='PNG')"])
        .output().unwrap();
    assert!(png.status.success());
    ops::page_image_upload(temp.path(), "p1", &png.stdout, "image/png").unwrap();
    let run = run_start(temp.path(), "native", &["p1".into()], None).unwrap()["runs"][0]["id"]
        .as_i64()
        .unwrap();
    let store = Store::open(temp.path()).unwrap();
    store.connection.execute("UPDATE run_pages SET status='unadopted',result_file='candidate.native.json' WHERE run_id=?", [run]).unwrap();
    let service = Service::start(temp.path());
    let build = service.request("POST", "/api/build", &[], "");
    assert_eq!(build.status, 400);
    assert!(build.json()["error"].as_str().unwrap().contains("p1"));
    assert_eq!(
        store
            .connection
            .query_row("SELECT count(*) FROM builds", [], |row| row
                .get::<_, i64>(0))
            .unwrap(),
        0
    );
}

#[test]
fn http_deck_read_includes_gap_list() {
    let temp = tempfile::tempdir().unwrap();
    ops::new(temp.path(), "合成作品".into()).unwrap();
    edit(
        temp.path(),
        1,
        json!({
            "order": ["p2", "p1"],
            "pages": [
                {
                    "id": "p2",
                    "kind": "explanation",
                    "todo": ["页面待办原文", "  "],
                    "argument": {
                        "evidence": [
                            {"text": "有出处", "ref": "m1"},
                            {"text": "材料未给出的对比基数", "gap": " 待补：需披露口径与年份 "}
                        ]
                    }
                },
                {"id": "p1", "todo": [""]}
            ]
        }),
    );
    let service = Service::start(temp.path());
    let reply = service.request("GET", "/api/deck", &[], "");
    assert_eq!(reply.status, 200);
    let body = reply.json();
    assert_eq!(
        body["gap_list"],
        json!([
            {
                "page_id": "p2",
                "source": "evidence",
                "text": "材料未给出的对比基数",
                "gap": " 待补：需披露口径与年份 "
            },
            {"page_id": "p2", "source": "todo", "text": "页面待办原文"}
        ])
    );
    assert!(body["gap_list"][1].get("gap").is_none());
    assert!(body["deck"].get("gap_list").is_none());
}

#[test]
fn http_reads_content_review_details_without_mixing_opinions() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    ops::new(path, "合成读回".into()).unwrap();
    let checks = json!([
        {"id":"storyline_coherence","conclusion":"主线有待明确","pages":[]},
        {"id":"evidence_supports_claim","conclusion":"第二页待补证据","pages":["p2"]},
        {"id":"anticipated_objections","conclusion":"已检查","pages":[]},
        {"id":"overdefense","conclusion":"已检查","pages":[]},
        {"id":"no_internal_notes","conclusion":"已检查","pages":[]},
        {"id":"final_pages_viewed","conclusion":"已看正文","pages":[]}
    ]);
    let file = path.join("checks.json");
    std::fs::write(&file, checks.to_string()).unwrap();
    let saved =
        ops::review_add_content(path, 1, "复审看证据", "Host", "self_check", &file).unwrap();
    let service = Service::start(path);
    let listed = service.request("GET", "/api/reviews?record=content_review", &[], "");
    assert_eq!(listed.status, 200);
    assert_eq!(listed.json()["reviews"][0]["checks"], checks);
    assert_eq!(
        listed.json()["reviews"][0]["snapshot"]["version_id"],
        saved.version_id
    );
    let detail = service.request("GET", &format!("/api/reviews/{}", saved.id), &[], "");
    assert_eq!(detail.status, 200);
    assert_eq!(detail.json(), listed.json()["reviews"][0]);
    assert_eq!(
        service.request("GET", "/api/reviews", &[], "").json()["reviews"],
        json!([])
    );
    assert_eq!(
        service.request("GET", "/api/deck", &[], "").json()["open_reviews_total"],
        0
    );
    assert_eq!(
        service.request("GET", "/api/reviews/999", &[], "").status,
        404
    );
    assert_eq!(
        service
            .request("GET", "/api/reviews?record=invalid", &[], "")
            .status,
        400
    );
}

#[test]
fn security_headers_body_limit_and_json_content_type_are_enforced() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    ops::new(path, "安全加固测试".into()).unwrap();
    let service = Service::start(path);

    let root = service.request("GET", "/", &[], "");
    assert_eq!(root.status, 200);
    assert_eq!(
        root.headers.get("x-frame-options").map(String::as_str),
        Some("DENY")
    );
    let root_csp = root
        .headers
        .get("content-security-policy")
        .map(String::as_str)
        .unwrap_or("");
    assert!(root_csp.contains("frame-ancestors 'none'"), "{root_csp}");
    assert!(root_csp.contains("default-src 'self'"), "{root_csp}");

    let api = service.request("GET", "/api/deck", &[], "");
    assert_eq!(api.status, 200);
    assert_eq!(
        api.headers.get("x-frame-options").map(String::as_str),
        Some("DENY")
    );
    assert!(
        api.headers
            .get("content-security-policy")
            .is_some_and(|v| v.contains("frame-ancestors 'none'"))
    );

    let plain_review = service.request(
        "POST",
        "/api/reviews",
        &[("Content-Type", "text/plain")],
        r#"{"text":"跨站表单"}"#,
    );
    assert_eq!(plain_review.status, 415);

    let form_put = service.request(
        "PUT",
        "/api/deck?base=1",
        &[("Content-Type", "application/x-www-form-urlencoded")],
        r#"{"brief":{"title":"覆盖"}}"#,
    );
    assert_eq!(form_put.status, 415);

    let huge = "a".repeat(8 * 1024 * 1024 + 16);
    let oversized = service.request(
        "PUT",
        "/api/deck?base=1",
        &[("Content-Type", "application/json")],
        &huge,
    );
    assert_eq!(oversized.status, 413);
}

#[test]
fn http_errors_use_structured_schema_hide_cli_syntax_and_map_busy_and_corrupt() {
    let temp = tempfile::tempdir().unwrap();
    ops::new(temp.path(), "HTTP 错误测试".into()).unwrap();
    let service = Service::start(temp.path());

    // Missing build on export returns 400 structured JSON without CLI command syntax.
    let no_build = service.request("GET", "/api/export/pptx", &[], "");
    assert_eq!(no_build.status, 400);
    let body = no_build.json();
    assert_eq!(body["code"], "input");
    assert_eq!(body["exit_code"], 2);
    assert!(!body["message"].as_str().unwrap().contains("deck build"));
    assert!(!body["next"].as_str().unwrap().contains("deck "));

    // SQLite busy error maps to exit code 6 and HTTP 503.
    let busy = deck::error::Error::from(rusqlite::Error::SqliteFailure(
        rusqlite::ffi::Error::new(rusqlite::ffi::SQLITE_BUSY),
        Some("database is locked".into()),
    ));
    assert_eq!(busy.exit_code(), 6);
    assert_eq!(busy.http_status(), 503);
    assert_eq!(busy.code(), "busy");

    // Corrupt deck_json in DB maps to HTTP 500 + data_corrupt + exit_code 7.
    {
        let store = Store::open(temp.path()).unwrap();
        store
            .connection
            .execute(
                "UPDATE versions SET deck_json = '{corrupt' WHERE id = 1",
                [],
            )
            .unwrap();
    }
    let corrupt = service.request("GET", "/api/deck", &[], "");
    assert_eq!(corrupt.status, 500);
    let corrupt_json = corrupt.json();
    assert_eq!(corrupt_json["code"], "data_corrupt");
    assert_eq!(corrupt_json["exit_code"], 7);
}

#[test]
fn gallery_image_finishes_without_reserving_a_persistent_connection() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    ops::new(path, String::new()).unwrap();
    let image = br#"<svg xmlns="http://www.w3.org/2000/svg" width="80" height="60"/>"#;
    let name = Store::open(path).unwrap().add_file(image, "svg").unwrap();
    let service = Service::start(path);
    let mut socket = TcpStream::connect(service.address).unwrap();
    socket
        .set_read_timeout(Some(Duration::from_secs(5)))
        .unwrap();
    write!(
        socket,
        "GET /api/files/{} HTTP/1.1\r\nHost: {}\r\nConnection: keep-alive\r\n\r\n",
        &name[..64],
        service.address
    )
    .unwrap();

    let mut reader = BufReader::new(socket);
    let mut lines = reader.by_ref().lines().map(Result::unwrap);
    let status = lines.next().unwrap();
    assert_eq!(status.split_whitespace().nth(1), Some("200"));
    let headers: Vec<_> = lines.take_while(|line| !line.is_empty()).collect();
    let has = |value: &str| headers.iter().any(|line| line.eq_ignore_ascii_case(value));
    assert!(
        has("Connection: close")
            || (status.starts_with("HTTP/1.0 ") && !has("Connection: keep-alive"))
    );
    assert!(has(&format!("Content-Length: {}", image.len())));
    let mut received = vec![0; image.len()];
    reader.read_exact(&mut received).unwrap();
    assert_eq!(received, image);
}

#[test]
fn deck_polling_supports_etag_304_pagination_and_immutable_file_cache() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    ops::new(path, "轮询优化".into()).unwrap();
    for step in 1..=5 {
        let base = Store::open(path).unwrap().current().unwrap().version;
        ops::put(
            path,
            base,
            serde_json::from_value(json!({"brief": {"title": format!("标题 {step}")}})).unwrap(),
        )
        .unwrap();
    }
    let file = Store::open(path)
        .unwrap()
        .add_file(b"immutable-bytes", "png")
        .unwrap();
    let service = Service::start(path);

    // 1. Initial GET returns 200 with ETag and pagination metadata.
    let first = service.request("GET", "/api/deck?history_limit=2", &[], "");
    assert_eq!(first.status, 200);
    let etag = first.headers.get("etag").expect("ETag header").clone();
    assert!(etag.starts_with("\"w1-"), "{etag}");
    let body = first.json();
    assert_eq!(body["history"].as_array().unwrap().len(), 2);
    assert_eq!(body["history_total"], 6);
    assert_eq!(body["history_has_more"], true);

    // 2. Conditional GET with matching ETag returns 304 with empty body.
    let cached = service.request(
        "GET",
        "/api/deck?history_limit=2",
        &[("If-None-Match", etag.as_str())],
        "",
    );
    assert_eq!(cached.status, 304);
    assert!(cached.body.is_empty());
    assert_eq!(cached.headers.get("etag"), Some(&etag));

    // 3. A review write invalidates ETag immediately so polling receives 200.
    ops::review_add(path, None, "新增意见", "author", "human").unwrap();
    let invalidated = service.request(
        "GET",
        "/api/deck?history_limit=2",
        &[("If-None-Match", etag.as_str())],
        "",
    );
    assert_eq!(invalidated.status, 200);
    assert_ne!(invalidated.headers.get("etag"), Some(&etag));

    // 4. Content-addressed file endpoint serves immutable Cache-Control header.
    let asset = service.request("GET", &format!("/api/files/{}", &file[..64]), &[], "");
    assert_eq!(asset.status, 200);
    assert_eq!(
        asset.headers.get("cache-control").map(String::as_str),
        Some("private, max-age=31536000, immutable")
    );
}

#[test]
fn http_native_adopt_requires_note_reports_warnings_and_conflicts_on_candidate_change() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    ops::new(path, "合成原生方案".into()).unwrap();
    let base = edit(
        path,
        1,
        json!({
            "order": ["p1"],
            "pages": [{
                "id": "p1",
                "purpose": "说明原生还原",
                "layout": "单栏",
                "kind": "explanation",
                "content": {
                    "title": "原生标题",
                    "body_blocks": [{"type": "paragraph", "id": "a1", "text": "正文"}]
                }
            }]
        }),
    );
    assert!(base >= 2);
    allow_runs(path);

    let store = Store::open(path).unwrap();
    let img = store.add_file(b"fake-source-png", "png").unwrap();
    let render_png = store.add_file(b"fake-render-png", "png").unwrap();
    // Attach an original image so native run_start can proceed.
    let mut snapshot = store.current().unwrap();
    let img_basis = ops::basis("image", &snapshot.deck, &snapshot.deck.pages[0]).unwrap();
    snapshot.deck.pages[0].image = Some(deck::model::Artifact {
        file: img,
        basis: img_basis,
    });
    store
        .connection
        .execute(
            "UPDATE versions SET deck_json=?1 WHERE id=?2",
            rusqlite::params![
                serde_json::to_string(&snapshot.deck).unwrap(),
                snapshot.version
            ],
        )
        .unwrap();

    let started = run_start(path, "native", &["p1".into()], None).unwrap();
    let run_id = started["runs"][0]["id"].as_i64().unwrap();

    let pack_bytes = serde_json::to_vec(&json!({
        "plan": {
            "page_id": "p1",
            "background": {"color": "#FFFFFF"},
            "ops": []
        },
        "assets": [],
        "render_png": render_png,
        "note": ""
    }))
    .unwrap();
    let candidate_file = store.add_file(&pack_bytes, "native.json").unwrap();
    store
        .connection
        .execute(
            "UPDATE run_pages SET status='unadopted', result_file=?1, preview_file=?2 WHERE run_id=?3 AND page_id='p1'",
            rusqlite::params![candidate_file, render_png, run_id],
        )
        .unwrap();

    let service = Service::start(path);
    let url = format!("/api/runs/{run_id}/adopt/p1");

    // 1. Missing, empty, and whitespace-only note -> 400 without CLI flag syntax.
    for body_payload in [
        json!({ "expected_file": candidate_file }),
        json!({ "expected_file": candidate_file, "note": "" }),
        json!({ "expected_file": candidate_file, "note": "   \t\n " }),
    ] {
        let missing_note = service.request(
            "POST",
            &url,
            &[("Content-Type", "application/json")],
            &body_payload.to_string(),
        );
        assert_eq!(missing_note.status, 400);
        let err_msg = missing_note.json()["error"]
            .as_str()
            .unwrap_or("")
            .to_owned();
        assert!(err_msg.contains("对照结论"), "{err_msg}");
        assert!(!err_msg.contains("--note"), "{err_msg}");
    }

    // 2. Changed expected_file -> 409.
    let conflict = service.request(
        "POST",
        &url,
        &[("Content-Type", "application/json")],
        &json!({
            "expected_file": "0000000000000000000000000000000000000000000000000000000000000000.native.json",
            "note": "标题与正文位置对齐原图"
        })
        .to_string(),
    );
    assert_eq!(conflict.status, 409);

    // 3. Confirmation-only boilerplate note -> 200 with HTTP-sanitized note_unspecific warning.
    let adopted = service.request(
        "POST",
        &url,
        &[("Content-Type", "application/json")],
        &json!({ "expected_file": candidate_file, "note": "本页已核对" }).to_string(),
    );
    assert_eq!(
        adopted.status,
        200,
        "{}",
        String::from_utf8_lossy(&adopted.body)
    );
    let body = adopted.json();
    let warnings = body["warnings"].as_array().expect("warnings array");
    let unspecific = warnings
        .iter()
        .find(|w| w["code"] == "note_unspecific")
        .expect("note_unspecific warning");
    let warning_msg = unspecific["message"].as_str().unwrap_or("");
    assert!(
        warning_msg.contains("本页对照结论去掉空白和标点后只剩确认用语"),
        "{warning_msg}"
    );
    assert!(!warning_msg.contains("--note"), "{warning_msg}");
    let current = Store::open(path).unwrap().current().unwrap();
    assert!(current.deck.pages[0].native.is_some());
    assert_eq!(
        current.deck.pages[0].preview.as_deref(),
        Some(render_png.as_str())
    );
}

#[test]
fn http_page_image_upload_validates_transposes_exif_enforces_limit_and_preserves_text() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    ops::new(path, "手工上传原图方案".into()).unwrap();
    let v2 = edit(
        path,
        1,
        json!({
            "order": ["p1"],
            "pages": [{
                "id": "p1",
                "purpose": "展示核心架构",
                "layout": "居中图解",
                "kind": "explanation",
                "notes": "原始讲稿",
                "content": {
                    "title": "架构图",
                    "body_blocks": [{"type": "paragraph", "id": "a1", "text": "核心正文"}]
                }
            }]
        }),
    );
    assert_eq!(v2, 2);

    let python = std::env::var_os("DECK_TOOLS_PYTHON").expect("DECK_TOOLS_PYTHON set");
    let png_path = path.join("sample.png");
    let exif_jpg_path = path.join("rotated.jpg");
    let generated = Command::new(&python)
        .args([
            "-c",
            "from PIL import Image; import sys; Image.new('RGB',(16,12),'navy').save(sys.argv[1], format='PNG'); im=Image.new('RGB',(20,10),'teal'); ex=im.getexif(); ex[274]=6; im.save(sys.argv[2], format='JPEG', exif=ex.tobytes())",
        ])
        .arg(&png_path)
        .arg(&exif_jpg_path)
        .output()
        .unwrap();
    assert!(
        generated.status.success(),
        "{}",
        String::from_utf8_lossy(&generated.stderr)
    );
    let png_bytes = std::fs::read(&png_path).unwrap();
    let exif_jpg_bytes = std::fs::read(&exif_jpg_path).unwrap();

    let service = Service::start(path);

    // 1. Valid PNG upload -> 200 and serves uploaded image.
    let uploaded = service.request_bytes(
        "POST",
        "/api/pages/p1/image",
        &[("Content-Type", "image/png")],
        &png_bytes,
    );
    assert_eq!(
        uploaded.status,
        200,
        "{}",
        String::from_utf8_lossy(&uploaded.body)
    );
    let body = uploaded.json();
    assert_eq!(body["version"], 3);
    assert_eq!(body["width"], 16);
    assert_eq!(body["height"], 12);
    let image_url = body["image_url"].as_str().unwrap();
    let same = service.request_bytes(
        "POST",
        "/api/pages/p1/image",
        &[("Content-Type", "image/png")],
        &png_bytes,
    );
    assert_eq!(same.status, 200, "{}", String::from_utf8_lossy(&same.body));
    assert_eq!(same.json()["version"], body["version"]);
    assert_eq!(same.json()["image"]["file"], body["image"]["file"]);
    let fetched = service.request("GET", image_url, &[], "");
    assert_eq!(fetched.status, 200);
    assert_eq!(fetched.body, png_bytes);

    // 2. Concurrent text edit by another writer before next image upload is preserved untouched.
    let v4 = edit(
        path,
        3,
        json!({
            "pages": [{"id": "p1", "notes": "他人并发更新的讲稿"}]
        }),
    );
    assert_eq!(v4, 4);

    // 3. EXIF-rotated 20x10 JPEG upload -> transposed to 10x20, keeps v4 notes, keeps v4 restorable.
    let rotated_resp = service.request_bytes(
        "POST",
        "/api/pages/p1/image",
        &[("Content-Type", "image/jpeg")],
        &exif_jpg_bytes,
    );
    assert_eq!(
        rotated_resp.status,
        200,
        "{}",
        String::from_utf8_lossy(&rotated_resp.body)
    );
    let rot_body = rotated_resp.json();
    assert_eq!(rot_body["version"], 5);
    assert_eq!(rot_body["width"], 10);
    assert_eq!(rot_body["height"], 20);
    let current = Store::open(path).unwrap().current().unwrap();
    assert_eq!(current.deck.pages[0].notes, "他人并发更新的讲稿");
    assert_eq!(current.deck.pages[0].content.title, "架构图");
    let prev = ops::version_get(path, 3).unwrap();
    assert_eq!(
        prev.deck.pages[0].image.as_ref().unwrap().file,
        body["image"]["file"].as_str().unwrap()
    );

    // 4. Invalid file bytes -> 400.
    let invalid_bytes = service.request_bytes(
        "POST",
        "/api/pages/p1/image",
        &[("Content-Type", "image/png")],
        b"not a real png file",
    );
    assert_eq!(invalid_bytes.status, 400);
    let invalid_text = String::from_utf8_lossy(&invalid_bytes.body);
    assert!(invalid_text.contains("无法读取图片文件"), "{invalid_text}");

    // 5. Unsupported Content-Type -> 400.
    let wrong_ct = service.request_bytes(
        "POST",
        "/api/pages/p1/image",
        &[("Content-Type", "text/plain")],
        b"hello",
    );
    assert_eq!(wrong_ct.status, 400);
    let wrong_text = String::from_utf8_lossy(&wrong_ct.body);
    assert!(wrong_text.contains("原图上传只支持"), "{wrong_text}");

    // 6. Missing page -> 404.
    let missing = service.request_bytes(
        "POST",
        "/api/pages/no-such-page/image",
        &[("Content-Type", "image/png")],
        &png_bytes,
    );
    assert_eq!(missing.status, 404);
    let missing_text = String::from_utf8_lossy(&missing.body);
    assert!(missing_text.contains("不存在"), "{missing_text}");

    // 7. Oversized upload (> 8 MiB) -> 413.
    let oversized = vec![0u8; 8 * 1024 * 1024 + 16];
    let too_large = service.request_bytes(
        "POST",
        "/api/pages/p1/image",
        &[("Content-Type", "image/png")],
        &oversized,
    );
    assert_eq!(too_large.status, 413);
}

#[test]
fn workspace_identity_guards_all_writes_and_separates_identical_snapshots() {
    let a = tempfile::tempdir().unwrap();
    let b = tempfile::tempdir().unwrap();
    ops::new(a.path(), "作品 A".into()).unwrap();
    ops::new(b.path(), "作品 B".into()).unwrap();
    let service = Service::start(b.path());
    let a_id = ops::project_workspace_id(a.path()).unwrap();
    for (method, url) in [
        ("PUT", "/api/deck?base=1"),
        ("POST", "/api/restore/1"),
        ("POST", "/api/pages/p1/image"),
        ("POST", "/api/runs/1/adopt/p1"),
        ("POST", "/api/runs/1/cancel"),
        ("POST", "/api/reviews"),
        ("POST", "/api/reviews/1/resolve"),
        ("POST", "/api/build"),
    ] {
        let reply = service.request(method, url, &[("X-Deck-Workspace", &a_id)], "{}");
        assert_eq!(reply.status, 409, "{url}");
        assert_eq!(reply.json()["code"], "workspace_mismatch");
    }
    assert_eq!(Store::open(b.path()).unwrap().current().unwrap().version, 1);
    assert_eq!(
        service
            .request("POST", "/api/build", &[("X-Deck-Workspace", "")], "")
            .status,
        400
    );
    let (a_tag, _) =
        ops::workspace_with_etag(a.path(), ops::WorkspaceQuery::default(), None).unwrap();
    assert_eq!(
        service
            .request("GET", "/api/deck", &[("If-None-Match", &a_tag)], "")
            .status,
        200
    );
}

#[test]
fn etag_covers_large_open_runs_older_than_closed_history() {
    let temp = tempfile::tempdir().unwrap();
    ops::new(temp.path(), "轮询".into()).unwrap();
    let store = Store::open(temp.path()).unwrap();
    store
        .connection
        .execute("INSERT INTO runs(kind,status) VALUES ('image','open')", [])
        .unwrap();
    for n in 0..220 {
        store
            .connection
            .execute(
                "INSERT INTO run_pages(run_id,page_id,basis,status) VALUES (1,?,'basis','pending')",
                [format!("p{n}")],
            )
            .unwrap();
    }
    for _ in 0..120 {
        store
            .connection
            .execute("INSERT INTO runs(kind,status) VALUES ('svg','done')", [])
            .unwrap();
    }
    let (before, _) =
        ops::workspace_with_etag(temp.path(), ops::WorkspaceQuery::default(), None).unwrap();
    store
        .connection
        .execute(
            "UPDATE run_pages SET status='unadopted',result_file='late.png' WHERE page_id='p219'",
            [],
        )
        .unwrap();
    let (after, snapshot) =
        ops::workspace_with_etag(temp.path(), ops::WorkspaceQuery::default(), Some(&before))
            .unwrap();
    assert_ne!(before, after);
    assert!(snapshot.is_some());
}

#[test]
fn cursor_pages_reach_all_versions_and_closed_runs_without_losing_open_runs() {
    let temp = tempfile::tempdir().unwrap();
    ops::new(temp.path(), "分页作品".into()).unwrap();
    let mut store = Store::open(temp.path()).unwrap();
    let tx = store.transaction().unwrap();
    let mut deck = store::current(&tx).unwrap().deck;
    for i in 0..510 {
        store::append(&tx, &mut deck, &format!("版本 {i}")).unwrap();
        tx.execute("INSERT INTO runs(kind,status) VALUES ('svg','done')", [])
            .unwrap();
    }
    tx.execute("INSERT INTO runs(kind,status) VALUES ('image','open')", [])
        .unwrap();
    tx.commit().unwrap();
    let service = Service::start(temp.path());
    let ws = service.request("GET", "/api/deck", &[], "").json();
    assert_eq!(ws["runs"][0]["status"], "open");
    for (kind, total) in [("versions", 511), ("runs", 510)] {
        let mut before = None;
        let mut ids = Vec::new();
        loop {
            let url = format!(
                "/api/{kind}?limit=17{}",
                before.map(|id| format!("&before={id}")).unwrap_or_default()
            );
            let response = service.request("GET", &url, &[], "");
            assert_eq!(response.status, 200);
            let page = response.json();
            assert_eq!(page["workspace_id"], ws["workspace_id"]);
            ids.extend(
                page["items"]
                    .as_array()
                    .unwrap()
                    .iter()
                    .map(|item| item["id"].as_i64().unwrap()),
            );
            before = page["next_before"].as_i64();
            if before.is_none() {
                break;
            }
        }
        assert_eq!(ids.len(), total);
        assert!(ids.windows(2).all(|pair| pair[0] > pair[1]));
        assert_eq!(*ids.last().unwrap(), 1);
    }
}

#[test]
fn image_run_without_start_snapshot_keeps_result_as_candidate() {
    let temp = tempfile::tempdir().unwrap();
    ops::new(temp.path(), "兼容候选".into()).unwrap();
    edit(
        temp.path(),
        1,
        json!({"order":["p1"],"pages":[{"id":"p1"}]}),
    );
    let id = run_start(temp.path(), "image", &["p1".into()], None).unwrap()["runs"][0]["id"]
        .as_i64()
        .unwrap();
    let store = Store::open(temp.path()).unwrap();
    store
        .connection
        .execute("UPDATE runs SET start_version_id=NULL WHERE id=?", [id])
        .unwrap();
    let source = temp.path().join("image.png");
    let python = std::env::var_os("DECK_TOOLS_PYTHON").expect(
        "DECK_TOOLS_PYTHON must be set to this worktree's .venv/bin/python (see AGENTS.md §3)",
    );
    assert!(Command::new(python).args(["-c", "from PIL import Image; import sys; Image.new('RGB',(16,9),'white').save(sys.argv[1])"]).arg(&source).status().unwrap().success());
    let result = ops::run_result(temp.path(), id, "p1", &source).unwrap();
    assert_eq!(result["adopted"], false);
    assert!(
        Store::open(temp.path())
            .unwrap()
            .current()
            .unwrap()
            .deck
            .pages[0]
            .image
            .is_none()
    );
}

#[test]
fn workspace_previews_follow_the_selected_artifact_after_either_adoption_order() {
    let temp = tempfile::tempdir().unwrap();
    ops::new(temp.path(), "预览选择".into()).unwrap();
    edit(
        temp.path(),
        1,
        json!({"order":["p1"],"pages":[{"id":"p1","content":{"title":"Title"}}]}),
    );
    let mut store = Store::open(temp.path()).unwrap();
    let native_png = store.add_file(b"native preview", "png").unwrap();
    let svg_png = store.add_file(b"svg preview", "png").unwrap();
    let svg_file = store.add_file(b"<svg/>", "svg").unwrap();
    let native_file = store
        .add_file(
            &serde_json::to_vec(
                &json!({"plan":{},"assets":[],"render_png":native_png,"note":"对照"}),
            )
            .unwrap(),
            "native.json",
        )
        .unwrap();
    let mut snapshot = store.current().unwrap();
    let basis = ops::basis("native", &snapshot.deck, &snapshot.deck.pages[0]).unwrap();
    snapshot.deck.pages[0].native = Some(Artifact {
        file: native_file,
        basis: basis.clone(),
    });
    snapshot.deck.pages[0].svg = Some(Artifact {
        file: svg_file.clone(),
        basis: basis.clone(),
    });
    for saved_preview in [&native_png, &svg_png] {
        snapshot.deck.pages[0].preview = Some(saved_preview.clone());
        let tx = store.transaction().unwrap();
        store::append(&tx, &mut snapshot.deck, "采用产物").unwrap();
        tx.commit().unwrap();
        let view = ops::workspace(temp.path()).unwrap();
        assert_eq!(view["artifact_status"]["page_modes"]["p1"], "native");
        assert_eq!(view["deck"]["pages"][0]["preview"], native_png);
        let read = ops::get(temp.path(), None).unwrap();
        assert_eq!(read["deck"]["pages"][0]["preview"], native_png);
        assert!(read["deck"]["pages"][0].get("svg_preview").is_none());
    }
    // The native pack is stale, but the new SVG is current; a previously shared PNG cannot win.
    snapshot.deck.pages[0].content.title = "Updated".into();
    let new_basis = ops::basis("svg", &snapshot.deck, &snapshot.deck.pages[0]).unwrap();
    snapshot.deck.pages[0].svg.as_mut().unwrap().basis = new_basis.clone();
    snapshot.deck.pages[0].preview = Some(native_png);
    let tx = store.transaction().unwrap();
    tx.execute("INSERT INTO runs(kind,status) VALUES ('svg','done')", [])
        .unwrap();
    tx.execute("INSERT INTO run_pages(run_id,page_id,basis,status,result_file,preview_file) VALUES (?,'p1',?,'done',?,?)",
        rusqlite::params![tx.last_insert_rowid(), new_basis, svg_file, svg_png]).unwrap();
    store::append(&tx, &mut snapshot.deck, "采用新 SVG").unwrap();
    tx.commit().unwrap();
    let view = ops::workspace(temp.path()).unwrap();
    assert_eq!(view["artifact_status"]["page_modes"]["p1"], "svg");
    assert_eq!(view["deck"]["pages"][0]["preview"], svg_png);
    assert_eq!(view["deck"]["pages"][0]["svg_preview"], svg_png);
    assert_eq!(
        ops::get(temp.path(), Some(&["p1".into()])).unwrap()["deck"]["pages"][0]["preview"],
        svg_png
    );
}

#[test]
fn http_put_rejects_zero_canvas_width_and_allows_valid_ratio_and_notes_edit() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    ops::new(path, "HTTP画布".into()).unwrap();
    edit(
        path,
        1,
        json!({"order":["p1"],"pages":[{"id":"p1","content":{"title":"页1"},"notes":"初稿"}]}),
    );
    let service = Service::start(path);
    let bad = service.request(
        "PUT",
        "/api/deck?base=2",
        &[],
        &json!({"style":{"canvas":{"width_px":0,"height_px":720,"slide_width_in":13.333,"slide_height_in":7.5}}}).to_string(),
    );
    assert_eq!(bad.status, 400);
    assert_eq!(bad.json()["code"], "input");
    assert_eq!(Store::open(path).unwrap().current().unwrap().version, 2);

    let ok = service.request(
        "PUT",
        "/api/deck?base=2",
        &[],
        &json!({"style":{"canvas":{"width_px":1600,"height_px":900,"slide_width_in":16.0,"slide_height_in":9.0}}}).to_string(),
    );
    assert_eq!(ok.status, 200);
    assert_eq!(ok.json()["version"], 3);

    let notes_only = service.request(
        "PUT",
        "/api/deck?base=3",
        &[],
        &json!({"pages":[{"id":"p1","notes":"改讲稿"}]}).to_string(),
    );
    assert_eq!(notes_only.status, 200);
    assert_eq!(notes_only.json()["version"], 4);
}

#[test]
fn http_serves_uppercase_legacy_and_newly_imported_case_variant_pngs_as_image_png() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    ops::new(path, "大小写后缀".into()).unwrap();
    edit(
        path,
        1,
        json!({"order":["p1"],"pages":[{"id":"p1","content":{"title":"图"}}]}),
    );

    // Create valid PNG bytes.
    let png_path = path.join("sample.png");
    assert!(
        Command::new(std::env::var_os("DECK_TOOLS_PYTHON").expect(
            "DECK_TOOLS_PYTHON must be set to this worktree's .venv/bin/python (see AGENTS.md §3)"
        ))
        .args([
            "-c",
            "from PIL import Image; import sys; Image.new('RGB',(16,16),'teal').save(sys.argv[1], format='PNG')"
        ])
        .arg(&png_path)
        .status()
        .unwrap()
        .success()
    );
    let bytes = std::fs::read(&png_path).unwrap();
    let upper = path.join("SAMPLE.PNG");
    let mixed = path.join("Sample.Png");
    std::fs::write(&upper, &bytes).unwrap();
    std::fs::write(&mixed, &bytes).unwrap();

    let mut shas = Vec::new();
    for (id, file_path) in [("u", &upper), ("m", &mixed), ("l", &png_path)] {
        let added = ops::asset_add(path, id, file_path, &[], "", "").unwrap();
        let stored = added["asset"]["file"].as_str().unwrap();
        assert!(stored.ends_with(".png"), "{stored}");
        shas.push(stored.split('.').next().unwrap().to_string());
    }
    assert_eq!(shas[0], shas[1]);
    assert_eq!(shas[1], shas[2]);

    // Simulate a legacy project holding an uppercase-extension file directly in .deck/files/.
    let legacy_bytes = b"\x89PNG\r\n\x1a\nlegacy-upper-payload";
    let legacy_sha: String = <sha2::Sha256 as sha2::Digest>::digest(legacy_bytes)
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect();
    let legacy_name = format!("{legacy_sha}.PNG");
    std::fs::write(path.join(".deck/files").join(&legacy_name), legacy_bytes).unwrap();

    let service = Service::start(path);
    for sha in [&shas[0], &legacy_sha] {
        let reply = service.request("GET", &format!("/api/files/{sha}"), &[], "");
        assert_eq!(reply.status, 200);
        assert_eq!(
            reply.headers.get("content-type").map(String::as_str),
            Some("image/png")
        );
    }
    // Original legacy uppercase filename remains untouched on disk.
    assert!(path.join(".deck/files").join(&legacy_name).is_file());
}

#[test]
fn http_missing_review_and_run_hints_omit_cli_commands_and_keep_regression_recovery() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path();
    ops::new(path, "网页错误提示".into()).unwrap();
    edit(
        path,
        1,
        json!({"order":["p1"],"pages":[{"id":"p1","purpose":"说明","layout":"单栏","kind":"explanation","content":{"title":"首页"}}]}),
    );
    let service = Service::start(path);

    // 1. Two missing-review HTTP paths return 404 without CLI command text.
    for (method, url) in [
        ("GET", "/api/reviews/999"),
        ("POST", "/api/reviews/999/resolve"),
    ] {
        let reply = service.request(method, url, &[], "");
        assert_eq!(reply.status, 404, "{method} {url}");
        let body = reply.json();
        assert_eq!(body["code"], "missing");
        let msg = body["message"].as_str().unwrap();
        assert_eq!(msg, body["error"].as_str().unwrap());
        assert!(!msg.contains("deck "), "{method} {url}: {msg}");
        assert!(!body["next"].as_str().unwrap().contains("deck "));
    }

    // 2. Three missing-run HTTP paths return 400 without CLI command text.
    for (method, url) in [
        ("GET", "/api/runs/999"),
        ("POST", "/api/runs/999/cancel"),
        ("POST", "/api/runs/999/adopt/p1"),
    ] {
        let reply = service.request(method, url, &[], "");
        assert_eq!(reply.status, 400, "{method} {url}");
        let body = reply.json();
        assert_eq!(body["code"], "input");
        let msg = body["message"].as_str().unwrap();
        assert_eq!(msg, body["error"].as_str().unwrap());
        assert!(!msg.contains("deck "), "{method} {url}: {msg}");
        assert!(!body["next"].as_str().unwrap().contains("deck "));
    }

    // 3. Regression scenarios: unbuilt export, replaced candidate (409), missing native adopt note (400), save conflict (409).
    let unbuilt = service.request(
        "GET",
        "/api/export/pptx",
        &[("Accept", "application/json")],
        "",
    );
    assert_eq!(unbuilt.status, 400);
    assert!(
        !unbuilt.json()["message"]
            .as_str()
            .unwrap()
            .contains("deck ")
    );

    let mut store = Store::open(path).unwrap();
    let cand1 = store.add_file(b"cand1", "native.json").unwrap();
    let cand2 = store.add_file(b"cand2", "native.json").unwrap();
    let tx = store.transaction().unwrap();
    tx.execute("INSERT INTO runs(kind,status) VALUES ('native','open')", [])
        .unwrap();
    let run_id = tx.last_insert_rowid();
    tx.execute(
        "INSERT INTO run_pages(run_id,page_id,basis,status,result_file) VALUES (?,'p1','b','unadopted',?)",
        rusqlite::params![run_id, cand2],
    )
    .unwrap();
    tx.commit().unwrap();

    let replaced = service.request(
        "POST",
        &format!("/api/runs/{run_id}/adopt/p1"),
        &[],
        &json!({"expected_file": cand1, "note": "检查候选"}).to_string(),
    );
    assert_eq!(replaced.status, 409);
    assert!(
        !replaced.json()["message"]
            .as_str()
            .unwrap()
            .contains("deck ")
    );

    let no_note = service.request(
        "POST",
        &format!("/api/runs/{run_id}/adopt/p1"),
        &[],
        &json!({"expected_file": cand2}).to_string(),
    );
    assert_eq!(no_note.status, 400);
    assert!(
        !no_note.json()["message"]
            .as_str()
            .unwrap()
            .contains("--note")
    );

    // Save conflict preserves top-level {base, submitted, conflicts}.
    edit(path, 2, json!({"pages":[{"id":"p1","notes":"远端改稿"}]}));
    let conflict = service.request(
        "PUT",
        "/api/deck?base=2",
        &[],
        &json!({"pages":[{"id":"p1","notes":"本地草稿"}]}).to_string(),
    );
    assert_eq!(conflict.status, 409);
    let cjson = conflict.json();
    assert_eq!(cjson["base"], 2);
    assert_eq!(cjson["submitted"]["pages"][0]["notes"], "本地草稿");
    assert_eq!(cjson["conflicts"][0]["unit"], "pages/p1");
}
