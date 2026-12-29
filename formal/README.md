# Review state machine · 形式化检查

[Review.tla](Review.tla) models the serialized effects of concurrent calls. The pinned [TLA+ tools v1.8.0](https://github.com/tlaplus/tlaplus/releases/tag/v1.8.0) run on Java 17. From the repository root, download tla2tools.jar from that release and run

```sh
python formal/check.py /path/to/tla2tools.jar
python -m unittest -v test_coordination
```

The runner checks the published SHA-256 before invoking TLC. It requires both a successful normal run and a **specific failing negative control**. The second run intentionally prints “Invariant Fresh is violated”. That message is expected only for Negative.cfg.

## Bounds and result

[Review.cfg](Review.cfg) uses two distinct proposals, two distinct reviewers and four assignments of pass/fail gate outcomes. A proposal captures the current log length as its base. Votes may arrive in any order. The host can cancel pending and ready proposals. Terminal retries mark an observation once and never append to the log.

On Java 17, TLC v1.8.0 explored 5,124 generated states, 1,936 distinct states and depth 11. The queue emptied. All six invariants and the conditional termination property passed. TLC checks nonterminal deadlocks. Completed states permit stuttering.

| Check | Meaning |
|---|---|
| Typed | Phases, vote sets, versions, gate outcomes and log entries stay within their domains |
| Reviewed | Ready and committed proposals have every required approval |
| Admitted | Each log entry corresponds to a passing gate result |
| Fresh | Each log entry was proposed on the immediately preceding version |
| Atomic | Committed IDs and the set of logged IDs agree |
| Unique | No proposal has two log entries |
| Terminates | Under weak fairness of Step, all requests eventually close |

The model treats a complete finish transaction as one action. The log abstracts the receipt and authoritative version. Gate outcomes abstract the policy engine for immutable proposals. A veto records only the terminal state in the model. Identical calls without effects and invalid messages correspond to stuttering. There is no modeled network transport, process failure, database internals, signature scheme, or reviewer authentication. Progress assumes the host eventually schedules enabled actions, including cancellation if needed. The result is bounded model checking, **not** an unbounded proof or a refinement proof of the Python code.

## Negative control

[Negative.cfg](Negative.cfg) changes only the freshness switch in the model and asks TLC to check Fresh. The switch does not exist in the runtime. A counterexample from TLC follows.

1. Propose A at v0 and collect both approvals.
2. Propose B at v0.
3. Finish A at v1 and approve B twice, once per reviewer.
4. Finishing B without a freshness check appends a second entry based on v0. Entry 2 required v1.

The Python regression test test_tlc_counterexample follows this schedule. B ends stale at v1. A separate test executes all 70 interleavings of two locally ordered paths (propose, first approval, second approval, finish). Other tests cover vetoes, role separation, repeated votes, cancellation, concurrent finish calls, restart, forced rollback and invalid candidates.

## 中文摘要

正常模型固定两份提案、两名审阅者，穷举四种准入结果组合以及投票、取消、提交和终态重试的交错。TLC 生成 5,124 个状态，去重后 1,936 个，最大搜索深度 11。六项不变量与弱公平假设下的终止性质通过。

对照组仅在模型中关闭提交时的版本检查，TLC 找到两次提交都引用 v0 的反例。实际实现按同样顺序执行，第二份提案进入 stale，版本保持 v1。检查脚本只有在正常组通过且对照组出现预期的 Fresh 反例时才返回成功。

协议把数据库事务视作原子动作，硬规则结果抽象为布尔值。有限模型没有验证任意规模、网络故障、参与者身份或具体 Python 实现的全部行为。若无人处理失联的审阅者，真实请求仍可能等待，因此宿主应设置截止时间并主动取消。
