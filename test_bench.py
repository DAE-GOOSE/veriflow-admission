import importlib.util
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).parent/"bench"


@unittest.skipUnless(all(importlib.util.find_spec(x) for x in ("jsonschema","httpx")), "requires bench")
class BenchmarkTests(unittest.TestCase):
    def test_corpus(self):
        from bench.run import fixtures, run
        reference = json.loads((ROOT/"offline.json").read_bytes())
        report = run(rounds=1,store=False)
        self.assertEqual(report["corpus_sha256"],reference["corpus_sha256"])
        self.assertEqual((report["valid"],report["invalid"]),(40,71))
        self.assertEqual(len(set(fixtures(42))),111)
        for method,count in zip(["direct","schema","schema_state","veriflow"],[65,15,0,0]):
            score = report["scores"][method]
            self.assertEqual((score["false_accept"],score["false_reject"]),(count,0))
            self.assertLessEqual(score["p50_us"],score["p95_us"])

    def test_storage(self):
        from bench.run import exercise_store, fixtures
        counts = exercise_store(fixtures(42))
        self.assertEqual(counts["accepted"]["count"],40)
        self.assertEqual(counts["rejected"]["count"],71)

    def test_captures(self):
        from bench.score import summarize
        qwen,smol = [summarize(json.loads((ROOT/n).read_bytes()))
                     for n in ("qwen25.json","smollm2.json")]
        self.assertEqual(qwen["methods"]["veriflow"]["correct_state"],11)
        self.assertEqual(qwen["methods"]["scoped"]["correct_state"],9)
        self.assertEqual(qwen["methods"]["changes_only"]["correct_state"],11)
        self.assertEqual(smol["methods"]["veriflow"]["wrong_state"],1)
        self.assertEqual(smol["methods"]["changes_only"]["wrong_state"],0)
        self.assertEqual(smol["truncated"],4)
        with self.assertRaises(ValueError):
            summarize({"suite":"vf-edit/1","rows":[]})

    def test_scope_does_not_prove_intent(self):
        from bench.score import summarize
        data = json.loads((ROOT/"qwen25.json").read_bytes())
        data["rows"][0]["raw"] = '{"action":"edit","patch":{"budget":123}}'
        self.assertEqual(summarize(data)["methods"]["changes_only"]["wrong_state"],1)

    def test_collection(self):
        import httpx
        from bench.collect import collect, TARGETS
        def respond(request):
            self.assertEqual(json.loads(request.content)["temperature"],0)
            return httpx.Response(200,json={"choices":[{"finish_reason":"length"}]})
        with httpx.Client(transport=httpx.MockTransport(respond)) as client:
            rows = collect(client,"http://127.0.0.1:11434","test",TARGETS[:1],42,None)["rows"]
            self.assertIsNone(rows[0]["raw"])
            self.assertIsNone(rows[0]["input_tokens"])
            with self.assertRaises(ValueError):
                collect(client,"http://example.org","test",TARGETS,42,"placeholder")

    def test_holdout(self):
        from bench.score import summarize
        for model, before, after in [("qwen25",2,0), ("smollm2",5,4)]:
            report = summarize(json.loads((ROOT/(model+"-holdout.json")).read_bytes()))
            scores = report["methods"]
            self.assertEqual(scores["veriflow"]["wrong_state"],before)
            self.assertEqual(scores["required"]["wrong_state"],after)
            self.assertEqual(scores["required"]["correct_state"],7)

    def test_scope(self):
        from bench.run import BASE, edit
        from veriflow_admission import Rejected
        from veriflow_admission.scope import check_scope
        scope = dict(allowed={"content"},required={"content"})
        check_scope(edit(content="ok",budget=100),BASE,**scope)
        for raw in (edit(content="draft"),edit(content="ok",budget=101),edit(budget=101)):
            with self.assertRaises(Rejected):
                check_scope(raw,BASE,**scope)

    def test_report(self):
        from bench.report import render
        self.assertEqual(render(),(ROOT/"report.html").read_text(encoding="utf-8"))
