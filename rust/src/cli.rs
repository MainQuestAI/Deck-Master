use crate::error::{Error, ErrorFormat, Result};
use crate::ops;
use clap::{CommandFactory, FromArgMatches, Parser, Subcommand, parser::ValueSource};
use serde::Serialize;
use std::io::Write;
use std::path::PathBuf;

const PUT_HELP: &str = r#"提交 brief、framing、style 或 pages[].content 会替换对应的完整单元。只改标题时，先用 get --pages 读取该页，保留其余正文再提交。
brief.constraints 会出现在可读稿中，只写对整份作品持续有效的约束。“本轮只做一张样页”等临时限制按当次委托执行，不写入该字段。
新增页时同时提交完整 order 和新增页。kind 可选 judgment、explanation、reference、teaching。判断页的每条证据只用 ref 写出处或用 gap 写待补项，分别列出。
段落用 text 写正文。列表用 items 写各项，和 labels、callouts、footnotes 一样，每项都是带 text 的对象。

以下示例只适用于新建的空作品。将 JSON 以 UTF-8 写入 patch.json，写入成功后按 deck get 返回的版本执行 deck put --base <版本> patch.json。
{
  "brief": {
    "title": "排班试点", "audience": "运营负责人", "decision": "是否先试点",
    "constraints": ["试点期间不增加门店总工时"],
    "concerns": ["等待时间"], "narrator": {"role": "门店经理", "tone": "简明"}
  },
  "framing": {
    "thesis": "先试点再推广", "storyline": ["说明理由", "核对范围"],
    "facts": ["午间排队最长（观察记录第 1 段）"],
    "pillars": [{"title": "覆盖高峰", "points": ["优先安排午间班次"]}]
  },
  "order": ["p1", "p2"],
  "pages": [
    {
      "id": "p1", "kind": "judgment", "purpose": "请求试点", "layout": "先结论后依据",
      "content": {
        "title": "建议先在午间试行错峰排班",
        "body_blocks": [
          {"type": "paragraph", "text": "午间排队最久。"},
          {"type": "bullets", "items": [{"text": "先记录等待时间。"}]}
        ],
        "footnotes": [{"text": "待补：午间平均等待时间"}]
      },
      "argument": {
        "reasons": ["午间排队集中"],
        "evidence": [
          {"text": "午间队列最长", "ref": "观察记录第 1 段"},
          {"text": "现有记录缺少时长", "gap": "午间平均等待时间"}
        ],
        "reasoning": "在最拥挤时段比较调整前后的等待时间。", "rebuttal": "先试行一周，再评估是否推广。"
      },
      "notes": "先确认试点范围。", "refs": ["观察记录第 1 段"]
    },
    {
      "id": "p2", "kind": "reference", "purpose": "查阅安排", "layout": "按时段查表",
      "content": {
        "title": "试点安排",
        "body_blocks": [{
          "type": "table",
          "columns": [{"id": "time", "label": "时段"}, {"id": "owner", "label": "负责人"}],
          "rows": [{"cells": [
            {"column_id": "time", "display_text": "午间"},
            {"column_id": "owner", "display_text": "店长"}
          ]}]
        }]
      },
      "notes": "店长负责核对记录。"
    }
  ]
}"#;

#[derive(Parser)]
#[command(name = "deck", version, about = "创建、修改和导出方案作品")]
struct Cli {
    #[arg(long, global = true, default_value = ".", help = "作品目录")]
    project: PathBuf,
    #[arg(
        long,
        global = true,
        default_value = "text",
        value_parser = ["text", "json"],
        value_name = "text|json",
        help = "错误输出格式：text（默认）或 json（结构化 JSON 到 stderr）"
    )]
    error_format: String,
    #[command(subcommand)]
    command: Commands,
}

#[derive(Subcommand)]
enum Commands {
    #[command(about = "新建作品")]
    New {
        #[arg(value_name = "PROJECT", help = "新建作品目录（省略时使用 --project）")]
        project: Option<PathBuf>,
        #[arg(long, default_value = "", help = "作品标题")]
        title: String,
    },
    #[command(about = "添加或读取材料")]
    Material {
        #[command(subcommand)]
        command: MaterialCommand,
    },
    #[command(about = "查看作品摘要和版本历史（JSON）")]
    Show,
    #[command(about = "读取作品正文（JSON）")]
    Get {
        #[arg(long, value_delimiter = ',', help = "只取指定页；省略时取全稿")]
        pages: Option<Vec<String>>,
    },
    #[command(
        about = "按基线保存改动（JSON）",
        after_long_help = PUT_HELP,
        after_help = "提交 pages[].content 会替换整页正文。只改标题时，先用 get --pages 读取该页，保留其余正文再提交。新建页面和表格的 JSON 示例见 deck put --help。"
    )]
    Put {
        #[arg(long, help = "读取时的版本号")]
        base: i64,
        file: PathBuf,
    },
    #[command(about = "把历史版本恢复为新版本")]
    Restore { version: i64 },
    #[command(about = "管理作品视觉风格与母版主题")]
    Style {
        #[command(subcommand)]
        command: StyleCommand,
    },
    #[command(about = "选择图片素材")]
    Asset {
        #[command(subcommand)]
        command: AssetCommand,
    },
    #[command(about = "检索内置 Tabler 图标")]
    Icon {
        #[command(subcommand)]
        command: IconCommand,
    },
    #[command(about = "准备、停止和交回 Host 任务")]
    Run {
        #[command(subcommand)]
        command: RunCommand,
    },
    #[command(about = "将已采用的页面构建为可编辑 PPTX（过期与共用题头仅提示，不阻断）")]
    Build,
    #[command(about = "导出可读稿（Markdown）或已构建的 PPTX")]
    Export {
        #[command(subcommand)]
        command: ExportCommand,
    },
    #[command(about = "添加、读取和处理页上或整稿意见")]
    Review {
        #[command(subcommand)]
        command: ReviewCommand,
    },
    #[command(about = "在本机浏览、修改和下载作品")]
    Serve {
        #[arg(value_name = "PROJECT", help = "作品目录（省略时使用 --project）")]
        directory: Option<PathBuf>,
        #[arg(
            long,
            default_value_t = 0,
            help = "监听端口（默认 0，自动分配空闲端口）"
        )]
        port: u16,
        #[arg(long, help = "启动后用本机默认浏览器打开")]
        open: bool,
    },
    #[command(about = "检查本机工具与字体环境（未指定字体时仅警告）")]
    Doctor {
        #[arg(
            long,
            value_delimiter = ',',
            help = "要检查的字体名；省略时只警告未检查字体"
        )]
        fonts: Vec<String>,
    },
    #[command(about = "从旧项目导出档案创建新作品")]
    Import {
        #[arg(value_name = "OUT")]
        source: PathBuf,
        #[arg(value_name = "NEW")]
        destination: PathBuf,
    },
}

#[derive(Subcommand)]
enum ReviewCommand {
    #[command(about = "记录意见或出稿审稿；不修改作品版本")]
    Add {
        text: Option<String>,
        #[arg(long)]
        page: Option<String>,
        #[arg(
            long,
            value_parser = ["self_check", "other_model", "human"],
            value_name = "self_check|other_model|human",
            help = "审阅方式（必填）：self_check、other_model、human"
        )]
        method: String,
        #[arg(long, default_value = "author")]
        reviewer: String,
        #[arg(
            long,
            default_value = "comment",
            value_parser = ["comment", "content_review"],
            help = "comment 是意见；content_review 是整稿出稿审稿"
        )]
        record: String,
        #[arg(long, help = "出稿审稿的六项检查 JSON")]
        checks: Option<PathBuf>,
        #[arg(long, help = "仅出稿审稿必填，使用通读该稿时 deck get 返回的 version")]
        base: Option<i64>,
    },
    #[command(about = "按类型、状态或页面读取审阅记录")]
    List {
        #[arg(
            long,
            value_parser = ["open", "resolved"],
            value_name = "open|resolved",
            help = "按状态筛选：open 或 resolved"
        )]
        status: Option<String>,
        #[arg(long, help = "按页面 ID 筛选")]
        page: Option<String>,
        #[arg(
            long,
            default_value = "comment",
            value_parser = ["comment", "content_review", "all"],
            help = "记录类型：comment、content_review 或 all"
        )]
        record: String,
    },
    #[command(about = "按编号读取完整审阅记录")]
    Get { id: i64 },
    #[command(about = "标记意见已处理")]
    Resolve { id: i64 },
}

#[derive(Subcommand)]
enum MaterialCommand {
    #[command(about = "保存原件并抽取文字")]
    Add { file: PathBuf },
    #[command(about = "返回抽取文本及保存原件的路径（JSON）")]
    Text { id: String },
}

#[derive(Subcommand)]
enum AssetCommand {
    #[command(about = "添加素材；同 ID 替换当前选择，原文件保留")]
    Add {
        id: String,
        file: PathBuf,
        #[arg(
            long = "page",
            help = "只供指定页使用；可重复或逗号分隔，省略则为公共素材"
        )]
        pages: Vec<String>,
        #[arg(long, default_value = "", help = "所选素材的来源")]
        source: String,
        #[arg(long, default_value = "", help = "所选素材的许可")]
        license: String,
    },
}

#[derive(Subcommand)]
enum StyleCommand {
    #[command(about = "设置或清除企业 PPTX 母版主题")]
    Theme {
        #[command(subcommand)]
        command: ThemeCommand,
    },
}

#[derive(Subcommand)]
enum ThemeCommand {
    #[command(about = "清洗并导入企业 PPTX 模板作为输出母版（仅保留母版、版式和主题）")]
    Set { file: PathBuf },
    #[command(about = "清除已配置的母版主题，恢复默认 16:9 空白母版")]
    Clear,
}

#[derive(Subcommand)]
enum IconCommand {
    #[command(about = "按中文或英文关键词检索内置 Tabler 图标")]
    Search {
        query: String,
        #[arg(long, default_value_t = 12, help = "最多返回的图标数量（1-100）")]
        limit: usize,
    },
}

#[derive(Subcommand)]
enum RunCommand {
    #[command(about = "准备指定页的生图、SVG 或 native 任务")]
    Start {
        #[arg(
            value_parser = ["image", "svg", "native"],
            value_name = "image|svg|native",
            help = "任务类型：image、svg 或 native"
        )]
        kind: String,
        #[arg(
            long,
            value_delimiter = ',',
            required = true,
            help = "目标页面 ID（逗号分隔）"
        )]
        pages: Vec<String>,
        #[arg(long, help = "仅 image 可设：最大外部调用次数")]
        max_calls: Option<i64>,
    },
    #[command(about = "生图前登记一次外部调用")]
    Call {
        run: i64,
        page: String,
        #[arg(long)]
        retry: bool,
    },
    #[command(about = "交回生成文件；取消或依据变化时仅保存")]
    Result {
        run: i64,
        page: String,
        file: PathBuf,
    },
    #[command(about = "停止后续调用和自动采用")]
    Cancel { run: i64 },
    #[command(about = "读取任务状态与工作目录")]
    Show { run: Option<i64> },
    #[command(about = "手动采用已保存结果")]
    Adopt {
        run: i64,
        page: String,
        #[arg(
            long,
            help = "已看过的候选文件名（本次取 run result 的 file，续作取 run show 的 result_file）；冲突后请重看候选"
        )]
        expected_file: Option<String>,
        #[arg(
            long,
            help = "native 必填：本页对照结论。只剩确认用语时仍采用，并提示 note_unspecific"
        )]
        note: Option<String>,
    },
    #[command(about = "从 native 页面原图裁剪局部图并保存到当前页面工作目录")]
    Crop {
        run: i64,
        page: String,
        #[arg(long, value_name = "x,y,w,h", help = "原图像素坐标框：x,y,w,h")]
        bbox: String,
        #[arg(long, help = "输出素材名（保存为 assets/<name>.png）")]
        name: String,
    },
    #[command(about = "校验 native plan.json，不提交结果也不修改数据库")]
    Validate {
        run: i64,
        page: String,
        file: PathBuf,
    },
}

#[derive(Subcommand)]
enum ExportCommand {
    #[command(
        about = "导出当前输入匹配的 PPTX；无匹配时回退最近可用历史成品（过期与共用题头仅提示，不阻断）"
    )]
    Pptx,
    #[command(about = "导出对外可读 Markdown（执行本机路径与凭据检查）")]
    Md,
}

fn print_json(value: impl Serialize) -> Result<()> {
    let stdout = std::io::stdout();
    let mut out = stdout.lock();
    serde_json::to_writer_pretty(&mut out, &value)?;
    writeln!(&mut out)?;
    Ok(())
}

fn requested_json_errors() -> bool {
    let mut args = std::env::args().skip(1);
    while let Some(arg) = args.next() {
        if arg == "--error-format" && args.next().as_deref() == Some("json") {
            return true;
        }
        if arg == "--error-format=json" {
            return true;
        }
    }
    false
}

pub fn execute() -> i32 {
    let json_hint = requested_json_errors();
    let command = Cli::command();
    let matches = match command.try_get_matches() {
        Ok(matches) => matches,
        Err(error) => {
            if json_hint && error.exit_code() != 0 {
                let err = Error::Input(error.to_string().trim().to_string());
                eprintln!(
                    "{}",
                    serde_json::to_string_pretty(&err.to_json(Some("cli"), false))
                        .unwrap_or_else(|_| err.to_string())
                );
                return err.exit_code();
            }
            error.exit();
        }
    };
    let project_explicit = matches.value_source("project") == Some(ValueSource::CommandLine);
    let step = matches.subcommand_name().map(str::to_string);
    let cli = Cli::from_arg_matches(&matches).unwrap_or_else(|error| error.exit());
    let format = if cli.error_format == "json" {
        ErrorFormat::Json
    } else {
        ErrorFormat::Text
    };
    if let Err(error) = dispatch(cli, project_explicit) {
        match format {
            ErrorFormat::Text => eprintln!("{error}"),
            ErrorFormat::Json => {
                eprintln!(
                    "{}",
                    serde_json::to_string_pretty(&error.to_json(step.as_deref(), false))
                        .unwrap_or_else(|_| error.to_string())
                );
            }
        }
        return error.exit_code();
    }
    0
}

pub fn run() -> Result<()> {
    let matches = Cli::command().get_matches();
    let project_explicit = matches.value_source("project") == Some(ValueSource::CommandLine);
    let cli = Cli::from_arg_matches(&matches).unwrap_or_else(|error| error.exit());
    dispatch(cli, project_explicit)
}

fn dispatch(cli: Cli, project_explicit: bool) -> Result<()> {
    match cli.command {
        Commands::Review { command } => match command {
            ReviewCommand::Add {
                text,
                page,
                method,
                reviewer,
                record,
                checks,
                base,
            } => {
                if record == "content_review" {
                    if page.is_some() {
                        return Err(Error::Input(
                            "出稿审稿是整稿一条，不能用 --page 指定页面".into(),
                        ));
                    }
                    let Some(checks) = checks else {
                        return Err(Error::Input(
                            "出稿审稿需要 --checks 指向六项检查的 JSON 文件".into(),
                        ));
                    };
                    let base = base.ok_or_else(|| {
                        Error::Input(
                            "出稿审稿需要 --base，请使用通读该稿时 deck get 返回的 version".into(),
                        )
                    })?;
                    print_json(ops::review_add_content(
                        &cli.project,
                        base,
                        text.as_deref().unwrap_or(""),
                        &reviewer,
                        &method,
                        &checks,
                    )?)
                } else if checks.is_some() || base.is_some() {
                    Err(Error::Input(
                        "--checks 和 --base 只用于出稿审稿（--record content_review）".into(),
                    ))
                } else {
                    print_json(ops::review_add(
                        &cli.project,
                        page.as_deref(),
                        text.as_deref().unwrap_or(""),
                        &reviewer,
                        &method,
                    )?)
                }
            }
            ReviewCommand::List {
                status,
                page,
                record,
            } => print_json(ops::review_list_records(
                &cli.project,
                status.as_deref(),
                page.as_deref(),
                &record,
            )?),
            ReviewCommand::Get { id } => print_json(ops::review_get(&cli.project, id)?),
            ReviewCommand::Resolve { id } => print_json(ops::review_resolve(&cli.project, id)?),
        },
        Commands::Serve {
            directory,
            port,
            open,
        } => {
            if directory.is_some() && project_explicit {
                return Err(Error::Input(
                    "serve 不能同时指定位置参数目录与 --project；请只传其中之一".into(),
                ));
            }
            let target = directory.unwrap_or(cli.project);
            crate::server::serve_with_options(&target, port, open)
        }
        Commands::Build => print_json(ops::build(&cli.project)?),
        Commands::Doctor { fonts } => {
            let result = ops::doctor(&fonts)?;
            print_json(&result)?;
            if result["status"] == "needs_tool" {
                return Err(crate::error::Error::NeedsTool(
                    "生产环境缺少工具或字体；请按检查结果安装后重试".into(),
                ));
            }
            Ok(())
        }
        Commands::Asset {
            command:
                AssetCommand::Add {
                    id,
                    file,
                    pages,
                    source,
                    license,
                },
        } => print_json(ops::asset_add(
            &cli.project,
            &id,
            &file,
            &pages,
            &source,
            &license,
        )?),
        Commands::Run { command } => print_json(match command {
            RunCommand::Start {
                kind,
                pages,
                max_calls,
            } => ops::run_start(&cli.project, &kind, &pages, max_calls)?,
            RunCommand::Call { run, page, retry } => {
                ops::run_call(&cli.project, run, &page, retry)?
            }
            RunCommand::Result { run, page, file } => {
                ops::run_result(&cli.project, run, &page, &file)?
            }
            RunCommand::Cancel { run } => ops::run_cancel(&cli.project, run)?,
            RunCommand::Show { run } => ops::run_show(&cli.project, run)?,
            RunCommand::Adopt {
                run,
                page,
                expected_file,
                note,
            } => ops::run_adopt_with_options(
                &cli.project,
                run,
                &page,
                expected_file.as_deref(),
                note.as_deref(),
            )?,
            RunCommand::Crop {
                run,
                page,
                bbox,
                name,
            } => ops::run_crop(&cli.project, run, &page, &bbox, &name)?,
            RunCommand::Validate { run, page, file } => {
                ops::run_validate(&cli.project, run, &page, &file)?
            }
        }),
        Commands::Icon {
            command: IconCommand::Search { query, limit },
        } => print_json(ops::icon_search(&query, limit)?),
        Commands::Style {
            command: StyleCommand::Theme { command },
        } => print_json(match command {
            ThemeCommand::Set { file } => ops::style_theme_set(&cli.project, &file)?,
            ThemeCommand::Clear => ops::style_theme_clear(&cli.project)?,
        }),
        Commands::Export {
            command: ExportCommand::Pptx,
        } => print_json(ops::export_pptx(&cli.project)?),
        Commands::New { project, title } => {
            let target = project.unwrap_or(cli.project);
            print_json(ops::new(&target, title)?)
        }
        Commands::Import {
            source,
            destination,
        } => print_json(ops::import(&source, &destination)?),
        Commands::Show => print_json(ops::show(&cli.project)?),
        Commands::Get { pages } => print_json(ops::get(&cli.project, pages.as_deref())?),
        Commands::Put { base, file } => {
            let bytes = std::fs::read(&file).map_err(|error| {
                std::io::Error::new(
                    error.kind(),
                    format!(
                        "无法读取提交文件「{}」（{error}）。请确认文件已写入",
                        file.display()
                    ),
                )
            })?;
            let value: serde_json::Value = serde_json::from_slice(&bytes)?;
            let patch = ops::put_patch(value, true)?;
            print_json(ops::put(&cli.project, base, patch)?)
        }
        Commands::Restore { version } => print_json(ops::restore(&cli.project, version)?),
        Commands::Material {
            command: MaterialCommand::Add { file },
        } => print_json(ops::material_add(&cli.project, &file)?),
        Commands::Material {
            command: MaterialCommand::Text { id },
        } => print_json(ops::material_text(&cli.project, &id)?),
        Commands::Export {
            command: ExportCommand::Md,
        } => {
            std::io::stdout()
                .lock()
                .write_all(ops::export_md(&cli.project)?.as_bytes())?;
            Ok(())
        }
    }
}
