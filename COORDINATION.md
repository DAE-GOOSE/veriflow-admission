# Multi-agent review · 多智能体审阅

Two agents may propose edits against the same snapshot. A unanimous review allows a proposal to reach the gate. Only a fresh proposal that satisfies the deterministic policy can commit.

```sh
python coordination_demo.py
```

Expected output

```text
alice committed version 1
bob stale version 1
alice committed version 1
VERIFIED 1 receipt
```

## Message order

```mermaid
sequenceDiagram
    participant A as Proposer
    participant H as Trusted host
    participant R as Reviewers
    participant J as SQLite journal
    A->>H: Candidate JSON on snapshot v
    H->>J: Persist immutable proposal
    H->>R: ID, version, intent and proposal token
    R-->>H: approve or reject, ID and token
    alt Veto or host cancellation
        H->>J: Close without a commit
    else All reviewers approve
        H->>J: Finish under BEGIN IMMEDIATE
        alt Stale or failed policy
            J-->>H: stale or rejected
        else Valid
            J-->>H: Committed status and receipt together
        end
    end
```

## Python API

Use a **dedicated SQLite file**. Bind actor names to authenticated identities in the host. Keep the coordinator and database outside agent control. The example uses a fixed decision for demonstration.

```python
from veriflow_admission.coordination import Coordinator

c = Coordinator("reviews.db",
    policy={"action": "edit", "fields": {"content": "text"}, "rules": [], "derived": {}},
    initial={"content": "old"},
    proposers=["writer"], reviewers=["editor", "auditor"])
base = c.read()
raw = '{"action":"edit","patch":{"content":"new"}}'
p = c.propose("writer", raw, request_id="draft-001", version=base["version"])
for reviewer in ["editor", "auditor"]:
    c.vote(reviewer, p["request_id"], p["token"], "approve")
result = c.finish(p["request_id"])
print(result["status"])
```

The host chooses request IDs, versions and roles. Read the snapshot before generation. Each unique request ID binds the actor, candidate and base version. The token additionally binds the checkpoint head and role configuration. It identifies a proposal, not the reviewer. Reject unknown actors and authenticate each response in the host. Do not expose arbitrary actor names as model-controlled inputs.

| Method | Effect |
|---|---|
| read() | Return the current authoritative snapshot |
| propose(actor, raw, request_id=..., version=...) | Persist a structurally valid candidate on the current version |
| pending(actor) | Return pending items still needing that reviewer's vote |
| vote(actor, request_id, token, decision) | Record approve or reject. A veto closes the request |
| inspect(request_id) | Read status, votes, reason and any receipt |
| finish(request_id) | Check unanimity, freshness and policy inside a serialized transaction |
| cancel(request_id) | Close a pending or ready proposal, e.g. after a host deadline |
| evidence() | Replay and export committed transitions in the v0.4 signing format |

Identical retries return the existing proposal state. Conflicting IDs or decisions raise Rejected. A premature finish also raises Rejected. Terminal outcomes are committed, stale, rejected or cancelled. A stale change needs a fresh proposal and new reviews. The coordinator schedules no timers. The host must call cancel for abandoned proposals or an unavailable reviewer.

Votes survive a restart. The standard Journal.submit and Gateway APIs reject direct writes to a coordinator database. This applies to the current library only. Hold exclusive control of the file and avoid mixing old clients, direct SQL, or other writers. The ordinary [signed evidence](SIGNING.md) covers the resulting transitions. It does **not** authenticate reviewers or attest to their votes. Review records remain local.

## 中文说明

此版本采用单机协调器，多个智能体可以并发提交候选。宿主负责认证参与者、分配请求编号和绑定读取版本。提案者和审阅者不能重叠。模型只能返回候选或审阅意见。提案摘要用于关联消息，不能当作身份证明。

- 任一审阅者否决，提案立即终止。全票同意后进入 ready，仍要由宿主调用 finish 检查当前版本和硬规则。
- 两份提案基于相同版本时，第一份成功提交后，另一份进入 stale。宿主应重新读取、生成并发起新一轮审阅。
- 相同投票和终态提交支持幂等重试。冲突投票被拒绝。审阅者失联时需宿主主动调用 cancel，系统没有内置定时器。
- 请使用独立数据库。当前版普通写入 API 会拒绝向协调库直接提交。文件权限和身份认证依赖宿主。旧版本客户端和直接 SQL 不受此约束。
- 可用 evidence() 导出已提交的状态变更，沿用 v0.4 的证据包签名。投票记录保存在本地，签名不证明审阅人身份或投票真实性。

查看 [TLA+ 模型、检查结果与反例](formal/README.md)。

## vf/0.2 · Optional intent contracts

See [intent contract rules, gateway grants and replay](INTENT.md). Policies with intent set to required include the host contract in every receipt. Policies without that field retain vf/0.1 behavior.
