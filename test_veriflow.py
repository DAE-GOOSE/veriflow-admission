import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from veriflow_admission import Journal, Rejected, verify_chain
from veriflow_admission.adapters import candidate

P = dict(action="edit", fields=dict(text="text", budget="int"), derived={
    "chars": dict(op="length", **{"from": "text"}),
    "hash": dict(op="sha256", **{"from": "text"}),
    "digest_size": dict(op="length", **{"from": "hash"})},
    rules=[dict(id="negative", field="budget", op="min", value=0, severity="error"),
           dict(id="large", field="budget", op="max", value=10, severity="warn")])
I = dict(text="hello", budget=3)
RAW = '{"action":"edit","patch":{"text":"你好"}}'


class TestJournal(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"test.db"
        self.j = Journal(self.path, P, I)

    def send(self, raw=RAW, key="x", v=0):
        return self.j.submit(raw, request_id=key, version=v)

    def test_fail_closed(self):
        for raw in ["", "[]", RAW + RAW, RAW.replace("edit", "delete"),
                    RAW.replace("text", "hash"), RAW.replace("text", "other"),
                    RAW.replace('"你好"', 'true'), RAW.replace('"你好"', 'NaN'),
                    RAW.replace('"你好"', '1.0'), RAW.replace('"你好"', '"a","text":"b"'),
                    '{"action":"edit","patch":{"budget":-1}}', " " * 65537]:
            with self.subTest(raw=raw[:80]), self.assertRaises(Rejected):
                self.send(raw)
        self.assertEqual(self.j.history(), [])

    def test_dependency_and_reopen(self):
        r = self.send()
        self.assertEqual(r["state"]["chars"], 2)
        self.assertEqual(r["state"]["digest_size"], 64)
        self.assertNotEqual(r["state"]["hash"], r["before"]["state"]["hash"])
        self.assertEqual(Journal(self.path, P, I).read(), self.j.read())
        with self.assertRaises(Rejected):
            Journal(self.path, P, dict(I, budget=1))

    def test_warning_and_incremental(self):
        r = self.send('{"action":"edit","patch":{"budget":11}}')
        self.assertEqual(r["warnings"], ["large"])
        self.assertEqual(r["recomputed"], [])

    def test_retry(self):
        self.assertEqual(self.send(), self.send())
        self.assertEqual(len(self.j.history()), 1)
        with self.assertRaises(Rejected):
            self.send(RAW.replace("你好", "changed"))

    def test_concurrent(self):
        def submit(i):
            try:
                self.send(key=str(i))
                return 1
            except Rejected as e:
                self.assertEqual(str(e), "stale version")
                return 0
        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(sum(pool.map(submit, range(16))), 1)

    def test_rollback(self):
        db = sqlite3.connect(self.path)
        db.execute("CREATE TRIGGER fail AFTER INSERT ON events BEGIN SELECT RAISE(FAIL,'oops'); END")
        db.close()
        with self.assertRaises(sqlite3.IntegrityError):
            self.send()
        self.assertEqual(self.j.read()["version"], 0)

    def test_verify(self):
        a = self.send()
        b = self.send(RAW.replace("你好", "abc"), "next", 1)
        def replay(rs):
            return verify_chain(P, I, rs, b["head"])
        self.assertEqual(replay([a, b]), self.j.read())
        for bad in [[a], [b, a], [a, a], [dict(a, warnings=["fake"]), b],
                    [a, dict(b, state=I)]]:
            with self.assertRaises(Rejected):
                replay(bad)

    def test_bad_policy(self):
        with self.assertRaises(Rejected):
            Journal(self.path, dict(P, derived={"a":{"from":"a","op":"length"}}), I)

    def test_adapters(self):
        msg = dict(content=RAW)
        part = dict(type="text", text=RAW)
        samples = dict(chat=dict(choices=[dict(message=msg, finish_reason="stop")]),
                       responses=dict(status="completed", output=[dict(type="message",
                                      content=[dict(type="output_text", text=RAW)])]),
                       anthropic=dict(content=[part], stop_reason="end_turn"),
                       gemini=dict(candidates=[dict(finishReason="STOP", content=dict(parts=[part]))]),
                       ollama=dict(done=True, done_reason="stop", message=msg))
        for api, envelope in samples.items():
            self.assertEqual(self.send(candidate(api, envelope)), self.send())
            with self.assertRaises(Rejected):
                candidate(api, {})

