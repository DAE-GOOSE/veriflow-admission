# vf/0.1 协议草案

## 数据与权限

一个文件数据库绑定一份不可变策略和一个初始状态。宿主负责授权、选择数据库和策略、分配 request_id、保存初始版本。模型仅能提供候选文本。独立隔离文件权限，禁止不可信代码直接访问数据库。使用持久文件路径，不支持 :memory:。

JSON 限制为 ASCII 键的对象、数组、Unicode 标量字符串、绝对值不超过 2^53−1 的整数。拒绝重复键、浮点数、布尔、null、孤立代理项和超过 32 层的值。候选最长 65536 个 Python 字符。按 ASCII 键排序，紧凑 UTF-8，无 Unicode 归一化。参考实现为 core.canonical，采用 JCS 的受限数据子集。H(x) 是规范化字节的 SHA-256 小写十六进制。派生 sha256 单独使用源文本 UTF-8 原始字节。

## 状态转移

1. 初值必须恰好提供所有 fields，类型为 text 或 int。派生图按规范化策略的键顺序重复扫描，源可用时立即求值。length 统计 Unicode 码点，sha256 输出文本。缺失依赖或环导致拒绝。
2. 初始快照为 {version:0, state:S, head:H([H(policy),S])}。初始状态也必须通过硬规则。
3. 候选精确包含 action 与非空 patch。事务用 BEGIN IMMEDIATE 串行化。相同编号与相同版本和规范化意图返回旧凭证。编号冲突、版本过期、动作不匹配、未知字段、派生字段写入、无变化均拒绝。
4. 对实际改变的输入及下游派生值增量重算。所有规则按数组顺序复查，min/max 包含边界，只应用于整数。error 首次失败即拒绝，warn 失败按序记录规则 id。
5. 凭证正文包含 protocol、policy 摘要、request_id、before 完整快照、intent、state、version、warnings、recomputed。head=H(正文)。版本加一。状态即最后一条已提交事件的快照，事务异常则回滚。拒绝不写入成功链。
6. 离线验证从可信初值开始，全量检查前态、逐步重算凭证、拒绝重复编号，最后比对外部预存的最新 head。验证器与执行器共享纯函数，不能发现两者共有的实现错误。

## 保证边界

信任宿主、策略、SQLite 文件和运行环境。在线写入不扫描全部历史。原始哈希链无签名，攻击者如能同时替换历史与可信锚点就可以重写记录。凭证含原始明文，应限制访问、控制留存。规则未描述的语义不受保证。数据库外的邮件、付款、文件写入不在事务内。无分布式共识、活性证明或外部副作用恰好一次保证。

## 可选签名

完整的网关凭证包可以在离线重放后签名。详见 [vf/signed-bundle/1](SIGNING.md)。

## 可选协调层

v0.5 的 [审阅协议](COORDINATION.md) 在提交前增加角色分离和全票审阅，复用 vf/0.1 状态转移与凭证格式。[有限状态模型](formal/README.md) 检查了并发审阅与提交的交错。

## vf/0.2 · Optional intent contracts

See [intent contract rules, gateway grants and replay](INTENT.md). Policies with intent set to required include the host contract in every receipt. Policies without that field retain vf/0.1 behavior.
