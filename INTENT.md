# Intent contracts · 意图契约

**The host describes a permitted state change. The model proposes values.** VeriFlow checks the actual before/after values in the same SQLite write transaction as admission. Run `python intent_demo.py` for a network-free example.

## Quick start

```python
from veriflow_admission import Journal, canonical, Rejected
from veriflow_admission.intent import build_candidate

policy = {"action":"edit", "intent":"required", "fields":{"budget":"int"},
          "derived":{}, "rules":[]}
journal = Journal("budget-review.db", policy, {"budget":100})
base = journal.read()
contract = {"budget":{"op":"add","value":50}}  # from a trusted form or workflow
raw = canonical({"action":"edit","patch":{"budget":150}})  # model candidate
try:
    result = journal.submit(raw, version=base["version"], request_id="budget-01",
                            contract=contract)
    print(result["protocol"], result["state"])
except Rejected as error:
    print("Rejected", error)
```

Read the version and capture the contract before requesting a proposal. If the contract determines the outcome uniquely, use `raw = build_candidate(policy, base, contract)` in place of generation. It only produces candidate JSON. Submit the candidate with the same version and contract to enforce the policy and record a receipt. Multi-option lists require explicit selection. There is no implicit correction or resubmission.

## Semantics

Every listed field must change. Other writable fields may be echoed unchanged. Derived fields remain read-only. Values use the protocol's exact integer or Unicode string equality, without case folding, trimming, normalization or numeric conversion.

| Field rule | Example operand | Constraint on the new value |
|---|---|---|
| set | "approved" | Exactly the operand |
| add | -15 | Previous integer plus the signed operand |
| append | " done" | Previous text followed by the exact suffix |
| copy | "content" | Original value of a writable field of the same type |
| one_of | ["ready","hold"] | A member of a nonempty list of distinct typed values |

All rules read the same original snapshot. Changes outside the contract, missing changes, invalid operands and policy violations fail closed. Assigning the original value does not count as a change. Stale versions fail before evaluation. Identical retries require the original ID, version, candidate and contract.

### API boundaries

- **SDK**. Enable `"intent":"required"` on a new policy and database. Supply the contract through the trusted host argument. Never use the candidate itself as the source of authorization.
- **Coordinator**. Supply `contract=` to propose. The review token covers the contract. Finalization applies the same deterministic checks even after unanimous approval.
- **Loopback gateway**. Run `python -m veriflow_admission.gateway --config intent-policy.json --grants intent-grants.json --db intent-demo.db --port 8770`. The operator file is read at startup. The existing request body accepts only request_id, version and intent. A caller cannot supply the contract. Use the sample request below at version 0. At version 1, grant edit-02 requires a backup of the original content, an appended suffix and a new status. See [gateway setup](GATEWAY.md).
- **Evidence**. The policy digest binds required mode. Receipts use vf/0.2 and include the contract under the chain hash. Both Python and Node.js recompute it in signed-bundle/1 replay. Unchanged legacy policies still use vf/0.1. Older verifiers need an upgrade. Raw grants, rejected proposals and reviewer identity are not signed. Accepted contracts and state are plaintext.
- **Trust**. The operator must independently approve the policy and grant. Any local client that can reach the gateway can try a known grant ID. A grant ID is not an authentication credential. Run only on a trusted single-user machine. Do not expose the database to alternate writers. A signer attests to the recorded contract, not how it was obtained. This version does not translate free-form instructions, validate external facts, or extend MCP tool policies.

```json
{"request_id":"budget-01","version":0,"intent":{"action":"edit","patch":{"budget":150}}}
```

## Reproducible evaluation

Install `python -m pip install ".[bench]"` from the checkout, then run

```sh
python -m bench.intent bench/qwen25-holdout.json bench/smollm2-holdout.json bench/qwen25-transforms.json bench/smollm2-transforms.json
```

Numbers in each column are correct admissions / wrong admissions / blocked. Each row has 12 attempts. The field baseline requires changes to exactly the requested fields. Each method receives identical candidate text. The contract method also receives a trusted operation and operand.

| Input | Field checks | Intent contracts |
|---|---:|---:|
| Qwen2.5 0.5B · earlier holdout | 7 / 0 / 5 | 7 / 0 / 5 |
| SmolLM2 135M · earlier holdout | 7 / 4 / 1 | 7 / 0 / 5 |
| Qwen2.5 0.5B · new transformations | 2 / 4 / 6 | 2 / 0 / 10 |
| SmolLM2 135M · new transformations | 0 / 0 / 12 | 0 / 0 / 12 |

The earlier holdout is now a regression suite. Its set contracts receive the literal target values, so the result only tests exact matching. For new tasks we fixed six integer increments and six suffixes before inference. The prompt and checker use the operation and operand, while the scorer compares against separately listed expected values. All 12 unique transformations can also be calculated directly without inference. That baseline matched 12/12 expected results in memory. It assumes an already structured instruction.

The 24 new calls used the two [local Q4_K_M models and server settings](bench/README.md) from v0.6. Use `python -m bench.collect MODEL fresh.json --url http://127.0.0.1:18942/v1/chat/completions --seed 42 --constrained --transforms` to collect another trace. See [task definitions](bench/intent.py). One run per task is a small case study. A lower wrong-admission count does not imply a higher task completion rate.

## 中文说明

在新策略里设置 `"intent":"required"`，宿主从可信表单或经过确认的业务规则生成契约，模型只能提出候选值。请使用新数据库。运行 `python intent_demo.py` 可以查看错误金额、额外修改和合法提交的处理过程。

支持精确赋值、整数增减、追加文本、复制原字段和限定选项。契约列出的字段必须全部发生变化，未列出的字段只能原样保留。所有比较都基于同一份原始快照。重试时必须沿用相同的请求编号、版本、候选和契约。多智能体审阅时，契约也绑定到提案摘要。

结果唯一时可调用 build_candidate 直接计算，仍需通过 submit 才能写入。多选项存在歧义时拒绝自动选择。网关从启动参数 --grants 指定的本地文件读取授权，请求体不能自行添加契约。演示仅用于本机单用户环境，知道请求编号的本地程序也能尝试执行预设修改。

v0.6 的旧样本直接提供了目标值，适合做回归检查。新增 24 次真实推理只提供增量或文本后缀。字段检查放行的 4 个错误全部被契约拦截，正确放行仍只有 2 个。另一个独立对照使用结构化指令直接计算，12 道任务全部得到预期结果。这些数字不代表模型理解自然语言的能力。可信契约的来源、授权和用户原意仍需宿主保证。
