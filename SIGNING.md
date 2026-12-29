# Signed evidence · 签名与独立验证

## Quick start

Use a trusted machine for signing. In a fresh directory outside the repository, create an encrypted Ed25519 private key and an SPKI public key. Install the signing extra from the project root first with `python -m pip install ".[sign]"`.

```sh
veriflow-sign keygen signer.pem public.pem
veriflow-sign sign export.json signer.pem audit.signed.json --head TRUSTED_HEAD
veriflow-sign verify audit.signed.json public.pem --head TRUSTED_HEAD
```

Replace export.json with the complete JSON bundle from **导出证据** in the gateway. Replace TRUSTED_HEAD with the latest SHA-256 head recorded by the trusted host at commit time. The signer checks the head and replays all transitions before signing. Prompts read the passphrase interactively. Files are created exclusively. Existing files are never replaced.

Send only the signed evidence to authorized reviewers. Distribute public.pem through an authenticated channel. With Node.js 22 or later, a reviewer only needs [verify.mjs](verifier/verify.mjs), the signed file and the trusted public key.

```sh
node verify.mjs audit.signed.json public.pem TRUSTED_HEAD
```

Both verifiers print a JSON object containing the receipt count (verified), final head and policy hash, and return exit code 0 on success. Any verification error returns a nonzero exit code. The head argument is optional for verification. Omitting it allows previously signed snapshots. Compare the reported policy hash with your approved policy if policy identity matters.

## 中文操作说明

1. 在源码目录安装 `python -m pip install ".[sign]"`。切换到仓库外受保护的独立目录。执行上方 keygen 命令，输入两次口令。私钥采用加密 PKCS#8 PEM。请备份私钥并使用操作系统权限限制访问。
2. 将网关导出的完整 JSON 保存为 export.json。把 TRUSTED_HEAD 替换为宿主独立保存的最新提交链头，运行 sign 命令。签名程序先核对链头和整个历史，拒绝覆盖已有输出。
3. 审阅者通过可信渠道取得公钥和验证器，执行上方 Node.js 命令。也可使用 Python 的 verify 命令做交叉验证。输出的 verified 为凭证数，head 为最终链头，policy 为策略摘要。需要固定策略时，请另外比对已批准的策略摘要。
4. 私钥和口令不要发送给审阅者，也不要放进项目或网关配置。签名文件含完整明文，只分享给获准查看的人员。保留文件原始字节，格式化或添加换行会导致验证失败。

签名绑定一份完整的已提交历史，覆盖其中的每条凭证。未签署拒绝日志、重试记录、MCP 独立日志或对外操作。签名只能说明持钥者认可该内容。它无法证明模型回答为真，也无法单独发现旧证据包被再次提交。验证时提供可信最新链头可检查这一点。

## Wire format

The file is exactly the UTF-8 encoding of the canonical object below, without BOM, spacing or final newline. The example uses placeholders.

```json
{"bundle":{"head":"...","history":[],"initial":{},"policy":{}},"format":"vf/signed-bundle/1","signature":"..."}
```

Use the restricted JSON from [vf/0.1](PROTOCOL.md). Sort ASCII object keys lexicographically, preserve array order, encode Unicode without normalization and restrict integers to the safe range. Sign the UTF-8 canonical encoding of the array `["vf/signed-bundle/1",bundle]` with Ed25519. Encode the 64-byte signature as 128 lowercase hexadecimal characters. The public key is supplied externally. Any additional envelope fields are rejected.

The reference verifier runs offline. It reconstructs genesis from the policy and initial values, re-applies patches, checks unique request IDs, evaluates rules and recomputes state, warnings, dependency order and hashes. Replay compares the entire reconstructed receipt with the supplied receipt. Verification requires both a valid signature and a consistent history. The verifier reads the entire file into memory, so bound file sizes before processing untrusted input.

## vf/0.2 · Optional intent contracts

See [intent contract rules, gateway grants and replay](INTENT.md). Policies with intent set to required include the host contract in every receipt. Policies without that field retain vf/0.1 behavior.
