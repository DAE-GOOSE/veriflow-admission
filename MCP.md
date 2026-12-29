# VeriFlow MCP 0.2

宿主通过 stdio 连接 VeriFlow，再由 VeriFlow 启动一个本地 stdio MCP 服务。代理仅支持 tools/list 和 tools/call。每个实例使用一份操作者提供的可信策略和一份专用 SQLite 日志。

## 本地体验

Python 3.11+，建议使用独立虚拟环境。在解压后的源码目录运行

```sh
python -m pip install ".[mcp]"
python mcp_demo.py --db demo.db
python -m unittest -v
```

示例使用官方 Python SDK。上游提供 measure、reverse 两个工具。只有 measure 可见。代理拦截 reverse 和空文本，允许测量 VeriFlow 的长度，返回 8，在断开连接后验证日志。省略 --db 时自动使用临时库。示例只发送固定测试数据。

如已运行兼容 OpenAI Chat Completions 的模型，使用 `python mcp_demo.py --model 模型名`。默认端点为本机 http://127.0.0.1:11434/v1/chat/completions。可在宿主环境中配置 VERIFLOW_CHAT_URL 和 VERIFLOW_CHAT_KEY。使用密钥时必须使用 HTTPS。仅向你信任的端点发送测试提示词。模型只能选择工具与参数，示例另行检查输入是否仍是 VeriFlow。模型调用可能收费。默认演示不发起模型请求。

## 连接支持 stdio 的客户端

将以下字段合并到宿主的 MCP 配置，按实际路径替换三个文件位置。Python 指向已安装本项目和 mcp 扩展的解释器。无需将上游单独注册给客户端。

```json
{
  "mcpServers": {
    "veriflow": {
      "command": "C:/path/to/python.exe",
      "args": ["-m", "veriflow_admission.proxy", "serve",
               "C:/path/to/mcp-policy.json", "C:/path/to/audit.db", "--",
               "C:/path/to/python.exe", "-m", "veriflow_admission.sample_tool"]
    }
  }
}
```

要接入自己的服务，替换 -- 后的可执行文件和参数，并修改策略。请使用可信绝对路径，避免使用 shell。默认初始化和调用超时均为 15 秒，可在 serve 后添加 --timeout 30。stdout 专供协议。上游 stderr 可能含私有数据。

## 策略及凭证

见 [mcp-policy.json](mcp-policy.json)。工具名、参数名和输出字段名限小写字母开头，后续可包含数字或下划线，总长 1 到 64。输入和输出均为扁平对象，所有字段必填，拒绝额外字段。支持 int 和 text，min/max 表示整数范围或 Unicode 码点数闭区间。单个文本最长 8192 码点，每个对象规范化后限 12000 UTF-8 字节。

checks 支持 equal（相等）、length（文本长度）、sha256（原始 UTF-8 文本摘要）。空检查列表只保证结构与范围。策略描述和结构由本地提供。优先处理 structuredContent，否则仅接收单个 JSON 文本对象。代理丢弃上游附带的展示文本和元数据。客户端从成功响应的 _meta.veriflow 获取 head 与 version。应将最新可信 head 独立保存。

```sh
veriflow-mcp export mcp-policy.json demo.db > demo.history.json
veriflow-mcp verify mcp-policy.json demo.history.json TRUSTED_HEAD
```

使用 UTF-8 重定向（Windows 推荐 PowerShell 7）。把 TRUSTED_HEAD 替换为独立保存的 head。验证器无须运行上游，先按 vf/0.1 重放整个日志，再检查每条记录的工具、输入与输出契约。初始 entry 绑定策略摘要，换策略请使用新数据库。每次成功调用分配新的 UUID，重复调用会产生新记录。

## 边界

- 仅将经操作者确认的只读或纯计算工具列入策略。read_only 是操作者声明，无法限制子进程的真实权限。代理不提供系统沙箱，不能撤回已执行的副作用。客户端须无权直接访问被保护工具或数据库。
- 只记录通过检查的结果。数据库异常、上游超时或不合规结果均不返回成功。断线时可能已记录结果，代理不承诺恰好一次。上游结果通过检查仅表示满足显式契约，未证明来源或业务事实。
- 日志含明文参数与结果。请独立保护日志、策略和检查点。未经授权不要记录敏感信息。SDK 解析在策略检查前完成，大小限制不等同于传输层保护。暂不支持多租户、动态变更或远程传输。
