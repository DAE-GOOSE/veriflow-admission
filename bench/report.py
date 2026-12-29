"""Generate a self-contained offline report from the six recorded runs."""
from html import escape
import json
from pathlib import Path

from .collect import SUITES
from .score import summarize

ROOT = Path(__file__).parent
FILES = [ROOT/(model+suffix+".json") for suffix in ("","-schema","-holdout")
         for model in ("qwen25","smollm2")]


def render():
    report = json.loads((ROOT/"offline.json").read_bytes())
    result = ["""<!doctype html><html lang="zh-CN"><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>VeriFlow-Bench · 0.6</title>
<style>
*{box-sizing:border-box}body{background:#f4f7fb;color:#17243c;font:15px/1.7 system-ui,sans-serif;margin:0}
header{background:#122441;color:white;padding:36px 6%}header span{color:#7de1cb;letter-spacing:2px}
h1{font-size:clamp(25px,4vw,37px);margin:8px 0}h2{font-size:20px}main{max-width:1120px;margin:24px auto;padding:0 3%}
section{padding:12px 24px 24px;background:white;border-radius:14px;margin:18px 0;border:1px solid #dae5f2;overflow:auto}
table{width:100%;border-collapse:collapse;white-space:nowrap}td,th{padding:10px;text-align:right;border-bottom:1px solid #e5eaf1}
th:first-child,td:first-child{text-align:left}th{background:#f5f7fb;color:#52637b;font-size:13px}
b{color:#b6403d}strong{color:#08785f}p{color:#52637b}summary{cursor:pointer;color:#2355cf;padding:10px 0}
code{white-space:pre-wrap;overflow-wrap:anywhere;display:block;background:#f5f7fb;padding:8px}
</style><header><span>VERIFLOW-BENCH　/　0.6.0</span><h1>状态准入能拦住哪些错误？</h1>
111 个离线样本　·　2 个本地模型　·　72 次推理</header><main>
<section><h2>01　固定候选对照</h2><p>所有方法处理相同的 40 个合法候选和 71 个非法候选。耗时为内存判断，未计数据库写入。</p>
<table><tr><th>方法</th><th>误放 / 71</th><th>误拒 / 40</th><th>P50 µs</th><th>P95 µs</th></tr>"""]
    for name,score in report["scores"].items():
        result.append(f'<tr><td>{name}</td><td>{score["false_accept"]}</td><td>{score["false_reject"]}</td>'
                      f'<td>{score["p50_us"]}</td><td>{score["p95_us"]}</td></tr>')
    result.append("""</table><p>纯 Schema 未发现 12 个版本冲突与 3 个无变化提交。增加状态检查后，两种方案的误放与误拒均为零。</p></section>
<section><h2>02　真实模型输出</h2><p>每行 12 次独立请求。表内三项依次是正确放行、错误放行、未放行。字段约束由宿主提供允许和必须变更的字段名，不提供目标值。</p>
<table><tr><th>模型 / 生成方式</th><th>默认准入</th><th>附加字段约束</th><th>输入 / 输出 tokens</th></tr>""")
    examples = []
    for path in FILES:
        data = json.loads(path.read_bytes())
        score = summarize(data)
        mode = "复测 · 结构化" if "holdout" in path.name else ("结构化" if data["constrained"] else "普通")
        title = ("Qwen2.5 0.5B" if data["model"]=="qwen25" else "SmolLM2 135M")+" / "+mode
        result.append("<tr><td>"+title+"</td>")
        for m in ("veriflow","required"):
            v = score["methods"][m]
            result.append(f'<td><strong>{v["correct_state"]}</strong> / <b>{v["wrong_state"]}</b> / {12-v["accepted"]}</td>')
        result.append(f'<td>{score["input_tokens"]} / {score["output_tokens"]}</td></tr>')
        examples.append("<details><summary>"+title+"</summary>")
        for row,target in zip(data["rows"],SUITES[data["suite"]]):
            examples.append(f'<p>#{row["id"]}　目标补丁　{escape(json.dumps(target,ensure_ascii=False))}</p>'
                            f'<code>{escape(row["raw"] if row["raw"] is not None else "输出截断")}</code>')
        examples.append("</details>")
    result.append("""</table><p>复测中错误放行从 7 次降到 4 次。剩余错误涉及具体值，例如把 two words 改成 Two words。字段约束无法证明值符合意图。</p>
<p>两种小型 Q4_K_M 模型各执行一次固定任务。结果只描述这一组提示词和配置，不代表同系列其他模型。</p></section>
<section><h2>03　逐条核对</h2>""")
    return "".join(result+examples+["</section></main></html>"])


if __name__=="__main__":
    (ROOT/"report.html").write_text(render(),encoding="utf-8")
