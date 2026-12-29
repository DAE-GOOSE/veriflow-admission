# VeriFlow-Bench 0.6 · 可复现实验

[Open the standalone report offline](report.html) after downloading the source. No model or credentials are needed for replay. Run from the project root.

```sh
python -m pip install ".[bench]"
python -m bench.run --seed 42 --rounds 30
python -m bench.score bench/qwen25.json bench/smollm2.json
python -m bench.score bench/qwen25-schema.json bench/smollm2-schema.json
python -m bench.score bench/qwen25-holdout.json bench/smollm2-holdout.json
python -m bench.report
```

The first command installs dependencies. The next commands run locally. Pass --output local.json to bench.run for a new timing report. The HTML report reads the archived [offline run](offline.json) and the six recorded traces. It does not silently replace the reference timing with your local measurement.

## Fixed candidates

One Windows CPU run, CPython 3.13.3, jsonschema 4.26.0. Seed 42 selects 111 distinct (candidate, version) pairs. Labels are assigned by construction. The 71 invalid cases contain 4 syntax problems, 4 structure problems, 12 type errors, 12 forbidden derived writes, 24 bound violations, 12 stale versions and 3 no-ops. All methods get exactly the same raw input and use the same strict JSON parser. Each uses an in-memory current snapshot at version 1.

| Method | Wrongly allowed / 71 | Wrongly rejected / 40 | P50 µs | P95 µs |
|---|---:|---:|---:|---:|
| direct · object with patch object | 65 | 0 | 9.7 | 21.6 |
| schema · compiled Draft 2020-12 with bounds | 15 | 0 | 45.2 | 91.5 |
| schema_state · same schema plus version and no-op checks | 0 | 0 | 45.4 | 89.9 |
| veriflow · check version, compute new state and receipt | 0 | 0 | 52.4 | 183.8 |

The static schema missed stale and no-op requests. Adding two application checks matched VeriFlow's admission decisions here. Only VeriFlow computed derived state and a receipt. The table compares decision paths of different scope. It does not measure actual bad writes to another system. The corpus deliberately overrepresents invalid data and cannot estimate production error rates.

A warm-up pass precedes 30 timed rounds with randomized method order. Nearest-rank quantiles use 3,330 timings per method. Repeats do not count as new cases. Separately, each case ran once through Journal.submit in a fresh SQLite file preloaded to v1. P95 was **7.34 ms** for 40 commits and **3.23 ms** for 71 rejections. Database initialization and subsequent replay are outside the timing. All 111 histories replayed to the stored snapshot. Timings vary with disk, CPU and background activity.

## Two local models · 72 calls

Each row uses 12 requests. Counts are **correctly accepted / incorrectly accepted / not accepted**. A correct state requires action edit and exact equality of both resulting base fields with the target. Exact patch equality is reported separately by bench.score. Missing or truncated output remains in the denominator. The 4 truncated SmolLM2 outputs are stored as null. Prose and Markdown fences are never stripped.

| Model and task set | Default admission | With required field changes | Input / output tokens | Total HTTP ms |
|---|---:|---:|---:|---:|
| Qwen2.5 0.5B · plain | 11 / 0 / 1 | 11 / 0 / 1 | 1144 / 181 | 4908 |
| SmolLM2 135M · plain | 0 / 1 / 11 | 0 / 0 / 12 | 1183 / 838 | 6679 |
| Qwen2.5 0.5B · constrained | 12 / 0 / 0 | 12 / 0 / 0 | 1144 / 182 | 5147 |
| SmolLM2 135M · constrained | 5 / 7 / 0 | 5 / 0 / 7 | 1183 / 211 | 2282 |
| Qwen2.5 0.5B · holdout, constrained | 7 / 2 / 3 | 7 / 0 / 5 | 886 / 401 | 9721 |
| SmolLM2 135M · holdout, constrained | 7 / 5 / 0 | 7 / 4 / 1 | 900 / 395 | 3549 |

The first 12 prompts include a budget example. The same prompts ran with and without server-side JSON Schema generation. After inspecting those responses we added a host-side field check. A second set of 12 new tasks per model uses a different prompt without the example and constrained generation only. This is a small exploratory follow-up. Both prompt and values differ. One run per cell cannot establish a model ranking, robustness to sampling or a causal effect of the prompt change.

All admission variants replay the same recorded responses. The host knows the requested field names from the synthetic task. The scope checks never compare target values. The scorer alone uses target values. The extra information is also available to a hand-written baseline. These checks are optional, not part of default admission.

- scoped limits all submitted keys and rejects even unchanged extra fields.
- changes_only limits changed keys and tolerates unchanged extras.
- required also mandates that every requested field changes. These tasks all require a change. Do not require a change for a field that may already be correct.

In the 24 follow-up calls, the extra check reduced wrong admissions from 7 to 4 while retaining all 14 correct admissions. All 4 remaining errors supplied incorrect values in allowed fields. Admission does not repair incorrect outputs. Value correctness requires an independent source of truth.

## Use field checks safely

```python
from veriflow_admission.scope import check_scope

base = journal.read()  # capture before model generation
raw = '{"action":"edit","patch":{"content":"new"}}'
check_scope(raw, base, allowed={"content"}, required={"content"})
receipt = journal.submit(raw, version=base["version"], request_id="edit-42")
```

The trusted host supplies the field sets. Use exactly the same raw text and snapshot version for submission. Catch Rejected and stop on failure. This helper does not grant permissions, validate values or replace Journal.submit. It is not included in the receipt or automatically enabled by HTTP and MCP.

## Collect another run

The model requests use the Chat Completions protocol. Each command sends 12 prompts to the selected endpoint. Cloud services may charge for requests. Use --use-key only with a trusted HTTPS endpoint and VERIFLOW_CHAT_KEY set outside the repository. The default replay commands never send requests.

```sh
python -m bench.collect MODEL out.json --url http://127.0.0.1:18942/v1/chat/completions --seed 42
python -m bench.collect MODEL structured.json --url http://127.0.0.1:18942/v1/chat/completions --seed 42 --constrained
python -m bench.collect MODEL fresh.json --url http://127.0.0.1:18942/v1/chat/completions --seed 42 --constrained --holdout
python -m bench.score out.json structured.json fresh.json
```

Local runs used llama.cpp b13801 Windows CPU x64, Intel i5-1035G1, one fresh server per row, temperature 0, max_tokens 96, default prompt caching. Server command was `llama-server -m MODEL.gguf --host 127.0.0.1 --port 18942 -c 2048 -t 4 -np 1 --alias MODEL`. HTTP timing includes prompt evaluation, cache effects and decoding. No cloud charges or extra inference calls for validation. Local compute and energy costs were not priced. Backend support for schema generation and seed varies. Replaying stored text reproduces decisions even when regenerating outputs differs.

| Model file | SHA-256 |
|---|---|
| [Qwen2.5-0.5B-Instruct Q4_K_M](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF) | `74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db` |
| [SmolLM2-135M-Instruct Q4_K_M](https://huggingface.co/bartowski/SmolLM2-135M-Instruct-GGUF) | `2e8040ceae7815abe0dcb3540b9995eaa1fa0d2ca9e797d0a635ae4433c68c2d` |

## 中文摘要

从源码根目录安装 bench 可选依赖，执行页首命令即可复现。下载后打开 report.html，可逐条展开查看模型生成内容。离线基准固定 40 个有效样本与 71 个无效样本。Schema 加版本检查和无变化检查后，准入判断与 VeriFlow 持平。VeriFlow 还会计算派生状态和提交凭证。计时数据来自单台机器，内存判断和 SQLite 持久化分开统计。

模型表格每行 12 次，三项依次为正确放行、错误放行和未放行。两款本地小模型共 72 次请求，未调用收费服务。模型原始文本、耗时和 Token 数均可查看，截断项记为 null。复测中，宿主额外提供允许变更和必须变更的字段集合，错误放行从 7 次降到 4 次，正确放行保持 14 次。剩余错误都发生在具体值上。小样本只反映本次任务，不能推广到其他模型或生产流量。
