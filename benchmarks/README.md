# Deck Master Benchmarks（历史归档）

This directory preserves historical benchmark cases and reports. The old Python
commands below have been removed; they are not current usage instructions.
Current commands and validation boundaries are in [AGENTS.md](../AGENTS.md).

Deck Master benchmark runs are designed for local workflow validation. They do
not call external LLMs, do not upload customer data, and do not claim v1.0.0
10x readiness by themselves.

## 历史命令（已删除，不可执行）

```bash
python3 scripts/deck_master.py validate-benchmark-case \
  --case benchmarks/cases/retail_fixture/benchmark_case.json

python3 scripts/deck_master.py benchmark-run \
  --case benchmarks/cases/retail_fixture/benchmark_case.json \
  --benchmark-dir benchmarks \
  --mode semi-auto

python3 scripts/deck_master.py benchmark-report \
  --case benchmarks/cases/retail_fixture/benchmark_case.json \
  --run-dir benchmark_runs/<run_id>

python3 scripts/deck_master.py benchmark-rc-report \
  --case benchmarks/cases/retail_fixture/benchmark_case.json \
  --run-dir benchmark_runs/<run_id> \
  --force

python3 scripts/deck_master.py benchmark-checkpoint \
  --run-dir benchmark_runs/<run_id> \
  --checkpoint human_review_started

python3 scripts/deck_master.py benchmark-list \
  --benchmark-dir benchmarks

python3 scripts/deck_master.py benchmark-aggregate-report \
  --benchmark-dir benchmarks \
  --force
```

## P4 Report Readiness

`benchmark-aggregate-report` treats P4 as report-ready only when at least three
non-template `real_metadata` cases each have both completed reports in the same
`results/<case_id>/<run_id>/` directory:

- `benchmark_report.json`
- `benchmark_rc_report.json`

Each report payload must have `status=completed`, and its `case_id` / `run_id`
must match the result directory path. Reports with `pending_external_agent`,
`warning`, or mismatched payload metadata remain visible in the aggregate but do
not count toward P4 completion.

One generated benchmark report is still useful evidence, but it keeps the
aggregate status at `metadata_ready` until the real-case report pairs are
complete.

## Data Policy

- Keep raw sensitive customer material outside this directory unless it has been
  explicitly approved for local benchmark use.
- Benchmark reports store artifact paths and summaries, not copied source text.
- Generated reports are local files under `benchmarks/results/`.
- Real benchmark cases committed here must use `case_type=real_metadata`.
- Real benchmark cases must set `source_material.raw_source_policy` to
  `local_path_only` and only reference local private source paths.
- Do not commit raw source documents, customer excerpts, caches, generated
  benchmark runs, or generated benchmark reports.

## Retained Synthetic Fixture

Historical `real_*` metadata stubs referencing local home-directory paths have
been removed from the repository. Only the synthetic `retail_fixture` metadata
remains here until the repeatable v2 synthetic quality benchmark suite is added.
