# VeriFlow Admission

[![Tests](https://github.com/DAE-GOOSE/veriflow-admission/actions/workflows/test.yml/badge.svg)](https://github.com/DAE-GOOSE/veriflow-admission/actions/workflows/test.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776ab)
[![License](https://img.shields.io/badge/license-Apache--2.0-168568)](LICENSE)
[简体中文](README.zh-CN.md)

**Check model-proposed edits before they change state. Replay every accepted edit offline.**

An agent edits a report but sends the old checksum along with the new text. VeriFlow rejects the write to a derived field. If the agent sends just the text, VeriFlow recomputes the checksum and commits the new state and receipt together in SQLite.

Version 0.7 adds [host-defined intent contracts](INTENT.md). Check an exact value, increment, suffix, copy or allowed choice before committing. Run `python intent_demo.py` to compare a rejected edit with a deterministic candidate.

Version 0.6 includes [VeriFlow-Bench](bench/README.md). Replay 111 labeled candidates and 72 local model responses. The follow-up set shows where field checks help and where incorrect values still pass.

Version 0.5 adds [multi-agent review](COORDINATION.md) and a [TLA+ model](formal/README.md) with a reproducible stale-write counterexample. Try `python coordination_demo.py` to race two drafts against one version.

VeriFlow supports Ed25519 signatures for exported evidence and a [standalone Node.js verifier](verifier/verify.mjs). A reviewer can recompute the entire history without the original service, Python, or model access.

## Try the example

```sh
git clone https://github.com/DAE-GOOSE/veriflow-admission.git
cd veriflow-admission
python -m veriflow_admission demo
```

The demo rejects a stale checksum and an empty document, commits a valid edit, then verifies the receipt. The core uses the Python standard library. No model credentials are required.

## Integrate a model

```python
from veriflow_admission import Journal, Rejected

policy = {
    "action": "edit",
    "fields": {"content": "text"},
    "derived": {"checksum": {"op": "sha256", "from": "content"}},
    "rules": [],
}
journal = Journal("notes.db", policy, {"content": "hello"})
base = journal.read()
raw = '{"action":"edit","patch":{"content":"new text"}}'
try:
    receipt = journal.submit(raw, version=base["version"], request_id="job-001")
except Rejected as exc:
    print("Rejected", exc)
else:
    print(receipt["state"], receipt["head"])
```

Read the snapshot **before** asking the model. Replace `raw` with its original JSON text. The host chooses the request ID and version. Retries reuse all three values. After a version conflict, reconsider the change against a fresh snapshot.

[Adapters](veriflow_admission/adapters.py) extract a single text proposal from Chat Completions, Responses, Claude Messages, Gemini and Ollama envelopes. Compatibility tests use fixtures. Live provider behavior may vary.

## How verification works

```mermaid
flowchart LR
    A[Agent or application] --> B[Candidate JSON]
    B --> C{Check version, fields and rules}
    C -->|Reject| D[Keep current state]
    C -->|Accept| E[Commit state and receipt]
    E --> F[Export full history]
    F --> G[Replay and sign offline]
    G --> H[Independent Node.js verifier]
    I[Trusted public key] --> H
```

Hard rules block a commit. Warnings become part of its receipt. The runtime updates affected derived fields. The Node.js verifier independently recomputes **all** derived fields and checks every receipt, warning and chain link.

## Optional components

Install extras from this checkout in a virtual environment.

```sh
python -m pip install ".[web,mcp,sign,bench]"
veriflow-web
```

Open [the local console](http://127.0.0.1:8765/) to inspect requests, try a rejected edit, or export the demo history. The console uses Chinese labels.

![Local console showing accepted and rejected requests and the selected receipt](docs/console.png)

| Component | Entry point | Scope |
|---|---|---|
| [Benchmark](bench/README.md) | `python -m bench.run` | Paired offline comparison and recorded model responses |
| [Multi-agent review](COORDINATION.md) | `python coordination_demo.py` | Persistent proposals, unanimous approval, veto and cancellation |
| [HTTP gateway](GATEWAY.md) | `veriflow-web` | Local single-user console and JSON API |
| [MCP proxy](MCP.md) | `python mcp_demo.py` | Allowlisted read-only stdio tools |
| [Signing](SIGNING.md) | `veriflow-sign --help` | Offline signatures over a full gateway export |
| [Independent verifier](verifier/verify.mjs) | `node verifier/verify.mjs file.signed.json public.pem` | Node.js 22+, built-in modules only |

## Trust boundaries

VeriFlow enforces the rules you declare. A valid receipt cannot establish factual accuracy, real-world execution, or rollback of external side effects. Protect database access, keep private keys offline, and authenticate the public key separately. Check the expected head to detect an older signed export. All evidence contains plaintext. The local gateway has no multi-user authentication.

Read the [protocol](PROTOCOL.md) and [signature format](SIGNING.md). Run `python -m unittest -v` with all extras and Node.js installed for the full suite. Tests for unavailable optional components are skipped.

Licensed under [Apache-2.0](LICENSE).
