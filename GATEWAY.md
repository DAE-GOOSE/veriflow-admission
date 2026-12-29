# 本地 HTTP 网关与控制台

Python 3.11+。在项目根目录运行以下命令。MCP 是独立可选组件。

```sh
python -m pip install ".[web]"
python -m veriflow_admission.gateway
```

打开 http://127.0.0.1:8765/ 。默认在当前目录创建 veriflow-demo.db，首次启动执行 12 个演示请求。重启沿用旧库。按 Ctrl+C 停止前台服务。使用 --port 可更换端口。

## 自定义项目

```sh
veriflow-web --config gateway-example.json --db my-project.db
```

配置包含 policy 与 initial 两个对象，遵循 [vf/0.1](PROTOCOL.md)。必须指定专用的新 SQLite 文件，避免复用其他 Journal 或 MCP 数据库。自定义项目没有演示请求。请仅通过网关写入。工具执行和模型调用留在宿主程序，网关只处理收到的状态候选。控制台在监控页每 8 秒读取最近数据，展开凭证或查看变更时暂停刷新。搜索与筛选针对当前页，按每页 50 条翻页。

## HTTP 接口

所有 API 需要 X-VeriFlow: 1 请求头。POST 需要 application/json 和 UTF-8，最多 262144 字节。键值遵循 vf/0.1 JSON 子集。每次生成候选前先读取 snapshot.version，由宿主分配唯一请求 ID。

| 方法 | 路径 | 输入与结果 |
|---|---|---|
| GET | /api/overview | 返回策略、初始值、当前快照、全局计数和最近请求。可加 ?before=序号 |
| POST | /api/submit | request_id、version 和 intent。返回 seq、status、reason、receipt |
| GET | /api/receipts/1 | 读取版本 1 的凭证 |
| POST | /api/verify | 提交 {"head":"预期链头"}，验证当前完整提交历史 |
| POST | /api/export | 同上，重放通过后返回 JSON 证据包 |

以下示例使用 Python 标准库，对 gateway-example.json 对应的自定义库提交修改。

```python
import json
import uuid
from urllib.request import Request, urlopen

def api(path, data=None):
    raw = None if data is None else json.dumps(data).encode()
    req = Request("http://127.0.0.1:8765/api/" + path, data=raw,
                  headers={"X-VeriFlow":"1", "Content-Type":"application/json"})
    with urlopen(req, timeout=10) as resp:
        return json.load(resp)

base = api("overview")["snapshot"]
payload = {"version":base["version"], "request_id":uuid.uuid4().hex,
           "intent":{"action":"edit","patch":{"content":"新版本"}}}
print(api("submit", payload))
```

200 表示已提交或幂等重试。409 表示版本或 ID 冲突，422 表示候选未通过准入。重试时复用原始请求，冲突时重新读取状态并评估候选。400、403、413、415 等传输或解析错误不会写入请求历史。503 表示存储异常。控制台的耗时为事务内的准入处理时间，不含排队、事务落盘或模型推理。

## 离线重放

在控制台导出 JSON。使用独立保存的可信链头替换 TRUSTED_HEAD。只需安装核心包。

```sh
python -m veriflow_admission verify-bundle veriflow-v9.json TRUSTED_HEAD
```

导出只包含策略、初值、成功提交历史和链头。请求日志包含重试与拒绝原因，单独保存在本机，不属于哈希链。日志与证据可能含明文。默认的同库链头可用于一致性检查，不能证明记录来源。若需检测整库替换，必须在外部保管可信链头。

## 适用范围

单机单用户开发用途。仅绑定 127.0.0.1，检查 Host、Origin 和请求头，不开启跨域。X-VeriFlow 是固定标记，不提供身份认证。同机程序可读写数据。不要映射公网、部署到多人共享服务器或写入机密。该版本没有自动清理、签名或多租户隔离。

## vf/0.2 · Optional intent contracts

See [intent contract rules, gateway grants and replay](INTENT.md). Policies with intent set to required include the host contract in every receipt. Policies without that field retain vf/0.1 behavior.
