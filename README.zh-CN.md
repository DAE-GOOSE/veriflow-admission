# VeriFlow Admission

[English](README.md) · 大模型候选状态的确定性准入与离线重放。

**0.7.0 · 实验版 · Python 3.11+ · Apache-2.0 · 核心无第三方运行时依赖**

模型提交 JSON 候选。应用指定请求编号和读取到的版本。内核校验字段、重算受影响的派生值、执行规则，把新状态和凭证作为同一条 SQLite 记录提交。无需模型 API Key 即可运行。

## 意图契约

运行 `python intent_demo.py`。v0.7 允许宿主限定修改后的具体值，支持增减、追加、复制与限定选项，契约随凭证重放。参见 [示例和实测结果](INTENT.md)。

## 可复现基准测试

在源码根目录安装 `python -m pip install ".[bench]"`，运行 `python -m bench.run`。参见 [VeriFlow-Bench 实验结果](bench/README.md)。已记录两个开源小模型的 72 次本机推理，下载源码后可直接打开 bench/report.html 逐条查看。v0.6 增加可选的宿主字段检查，具体值是否符合用户意图仍需额外验证。

## 多智能体协调与形式化检查

运行 `python coordination_demo.py` 体验两份提案竞争同一版本。支持全票审阅、否决、取消、断点恢复与幂等重试。TLC 检查了两份提案、两名审阅者的有限模型，正常组通过，对照组复现过期提交。参见 [协调协议](COORDINATION.md) 与 [模型边界](formal/README.md)。

## 签名和独立验证

v0.4.0 支持用 Ed25519 签署完整的网关导出包。审阅者可用 Node.js 独立重算每次提交，无需运行 Python 或模型。详见 [签名说明](SIGNING.md) 和 [独立验证器](verifier/verify.mjs)。

## HTTP 网关和可视化控制台

安装 `python -m pip install ".[web]"` 后运行 `python -m veriflow_admission.gateway`，访问 http://127.0.0.1:8765/ 。默认使用演示数据库。支持申请修改、查看拒绝原因、检查快照与离线重放。仅限单用户本地环境。见 [网关使用说明](GATEWAY.md)。

![VeriFlow 本地演示控制台](docs/console.png)

## 接入 MCP 工具

可选安装 `python -m pip install ".[mcp]"`，执行 `python mcp_demo.py`。代理按本地白名单暴露只读工具，校验输入和返回值，再记录可离线验证的凭证。详见 [MCP 接入文档](MCP.md)。

## 运行

在项目根目录执行

```sh
python -m veriflow_admission demo
python -m unittest -v
python example.py
```

demo 先拒绝伪造校验和与空正文，再提交合法正文并重放。example.py 在临时数据库执行两步操作，导出证据到新目录，打印独立验证命令。可选安装 `python -m pip install .` 后使用 `veriflow demo`。

## 接入已有应用

```python
from veriflow_admission import Journal, Rejected

policy = {
    "action": "edit",
    "fields": {"content": "text"},
    "derived": {"checksum": {"op": "sha256", "from": "content"}},
    "rules": []
}
journal = Journal("notes.db", policy, {"content": "hello"})
before = journal.read()  # 在模型调用前读取
raw = '{"action":"edit","patch":{"content":"新正文"}}'
try:
    receipt = journal.submit(raw, version=before["version"], request_id="job-001")
except Rejected as exc:
    print("拒绝", exc)
else:
    print(receipt["head"], receipt["state"])
```

用模型返回的原始 JSON 文本替换 raw。提示模型只输出 action 和 patch，不带 Markdown。请求编号由应用分配，同一次重试必须沿用原始版本、编号与候选。版本冲突后重新读取并评估意图。不要自动给旧候选换新版本。重试返回原凭证，当前状态请用 read()。

### 模型响应

```python
from veriflow_admission.adapters import candidate
raw = candidate("chat", response.json())
```

| api | 适用格式 |
|---|---|
| chat | OpenAI Chat Completions 及兼容服务，如 DeepSeek、Qwen、vLLM |
| responses | OpenAI Responses |
| anthropic | Claude Messages |
| gemini | Gemini generateContent |
| ollama | Ollama /api/chat |

只处理已完成的单条文本响应，使用 HTTP JSON 字典。多段思考、流式响应、原生工具调用等需在宿主中单独处理。测试使用模拟数据，未实测线上模型。直接返回字符串的模型无需适配器。不要预先解析候选 JSON，以免丢失重复键。

## 规则与验证

详见 [协议和信任边界](PROTOCOL.md) 与 [完整示例](example.py)。验证方式为

```sh
python -m veriflow_admission verify policy.json initial.json history.json TRUSTED_HEAD
```

成功打印最终快照，失败返回非零退出码。预期 head 必须从可信渠道取得。生产使用前要独立保护数据库、策略、检查点及明文凭证。项目不对外部工具提供原子回滚，也无法证明模型输出符合客观事实。

## 开发

提交规则变更时请附允许、拒绝和重放用例。协议语义变化需同步更新版本和测试向量。当前优先事项是跨语言一致性测试、受限工具接口、形式化状态机与真实模型兼容矩阵。
