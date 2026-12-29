import asyncio
import importlib.util
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from veriflow_admission import Rejected, verify_chain


@unittest.skipUnless(all(importlib.util.find_spec(m) for m in ("httpx", "starlette")), "web extras")
class GatewayTests(unittest.TestCase):
    def setUp(self):
        import httpx
        from veriflow_admission.gateway import Gateway, create_app, DEMO
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name)/"test.db"
        self.j = Gateway(self.db, DEMO)
        self.payload = dict(request_id="one", version=0,
                            intent=dict(action="update_document", patch=dict(budget=6500)))
        app = create_app(self.j, 8765)

        async def call(path, headers=None, **kwargs):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                         base_url="http://127.0.0.1:8765") as client:
                return await client.request("POST" if kwargs else "GET", "/api/"+path,
                                            headers={"X-VeriFlow":"1"} if headers is None else headers,
                                            **kwargs)
        self.call = lambda *a, **kw: asyncio.run(call(*a, **kw))

    def test_round_trip(self):
        self.assertEqual(self.call("submit", json=self.payload).status_code, 200)
        r = self.call("receipts/1").json()
        self.assertEqual(r["warnings"], ["review_budget"])
        self.assertEqual(self.call("submit", json=self.payload).json()["status"], "retry")
        self.assertEqual(self.call("submit", json=dict(self.payload, request_id="two")).status_code, 409)
        stats = self.call("overview").json()
        self.assertEqual(stats["counts"], {"committed":1, "retry":1, "rejected":1})
        self.assertEqual(stats["snapshot"]["version"], 1)
        head = {"head":r["head"]}
        self.assertEqual(self.call("verify", json=head).json()["verified"], 1)
        self.assertEqual(self.call("export", json={"head":"stale"}).status_code, 400)
        b = self.call("export", json=head).json()
        self.assertEqual(verify_chain(b["policy"], b["initial"], b["history"], r["head"])["version"], 1)
        self.assertEqual(len(self.call("overview?before=3").json()["items"]), 2)

    def test_reject(self):
        self.payload["intent"]["patch"] = {"budget":-1}
        r = self.call("submit", json=self.payload)
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.json()["reason"], "negative_budget")
        self.assertEqual(self.j.history(), [])
        self.assertEqual(self.call("overview").json()["items"][0]["version"], 0)

    def test_boundary(self):
        for headers in [{},{"Origin":"https://example.org","X-VeriFlow":"1"},
                        {"Host":"example.org","X-VeriFlow":"1"}]:
            self.assertEqual(self.call("overview", headers=headers).status_code, 403)
        self.assertEqual(self.call("submit", content="{}").status_code, 415)
        h = {"X-VeriFlow":"1","content-type":"application/json"}
        self.assertEqual(self.call("submit", headers=h, content='{"v":1,"v":2}').status_code,400)
        self.assertEqual(self.call("submit", headers=h, content="x"*262145).status_code,413)
        self.assertEqual(self.call("overview").json()["counts"], {})

    def test_atomic_failure(self):
        db = sqlite3.connect(self.db)
        db.execute("CREATE TRIGGER fail BEFORE INSERT ON attempts BEGIN SELECT RAISE(FAIL,'stop'); END")
        db.close()
        self.assertEqual(self.call("submit", json=self.payload).status_code, 503)
        self.assertEqual(self.j.history(), [])

    def test_race(self):
        def submit(i):
            return self.j.attempt(dict(self.payload,request_id=str(i)))[1]
        with ThreadPoolExecutor(8) as pool:
            results = list(pool.map(submit,range(16)))
        self.assertEqual(results.count(200),1)
        self.assertEqual(results.count(409),15)

    def test_demo_isolation(self):
        from veriflow_admission.gateway import Gateway, DEMO
        with self.assertRaises(Rejected):
            Gateway(self.db, DEMO, demo=True)
        self.assertEqual(self.j.history(), [])
