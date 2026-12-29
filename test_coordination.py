import importlib.util
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from veriflow_admission import Journal, Rejected, canonical, parse
from veriflow_admission.coordination import Coordinator

CONFIG = parse(Path(__file__).with_name("gateway-example.json").read_bytes())
ROLES = {"proposers":["alice","bob"], "reviewers":["editor","auditor"]}


def edit(text):
    return canonical(dict(action="edit",patch=dict(content=text)))


class CoordinationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)/"review.db"
        self.c = Coordinator(self.path, **CONFIG, **ROLES)

    def propose(self, key="a", text="draft"):
        return self.c.propose("alice", edit(text), request_id=key, version=0)["token"]

    def ready(self, key="a", text="draft"):
        token = self.propose(key, text)
        for actor in ROLES["reviewers"]:
            self.c.vote(actor, key, token, "approve")
        return token

    def test_tlc_counterexample(self):
        # Exact event order of the negative control, with the real version check.
        self.ready()
        b = self.c.propose("bob",edit("second"),request_id="b",version=0)
        self.assertEqual(self.c.finish("a")["status"], "committed")
        for actor in ROLES["reviewers"]:
            self.c.vote(actor, "b", b["token"], "approve")
        self.assertEqual(self.c.finish("b")["status"], "stale")
        self.assertEqual(self.c.read()["version"], 1)

    def test_roles_and_tokens(self):
        token = self.propose()
        other = self.propose("b")
        with self.assertRaises(Rejected):
            self.c.vote("alice","a",token,"approve")
        with self.assertRaises(Rejected):
            self.c.vote("editor","a",other,"approve")
        with self.assertRaises(Rejected):
            self.c.vote("editor","a",token,"maybe")
        with self.assertRaises(Rejected):
            self.c.propose("editor",edit("x"),request_id="c",version=0)
        with self.assertRaises(Rejected):
            self.propose(text="changed")
        with self.assertRaises(Rejected):
            Coordinator(self.path, **CONFIG, proposers=["alice"],reviewers=["alice"])
        with self.assertRaises(Rejected):
            Coordinator(self.path, **CONFIG, proposers=["alice"],reviewers=["editor"])
        self.assertEqual(self.c.inspect("a")["votes"], {})

    def test_resume_and_idempotency(self):
        token = self.propose()
        for _ in range(2):
            self.c.vote("editor","a",token,"approve")
        self.assertEqual(self.c.pending("editor"),[])
        with self.assertRaises(Rejected):
            self.c.finish("a")
        with self.assertRaises(Rejected):
            self.c.vote("editor","a",token,"reject")
        self.c = Coordinator(self.path, **CONFIG, **ROLES)
        self.assertEqual(self.c.pending("auditor")[0]["token"],token)
        self.c.vote("auditor","a",token,"approve")
        done = self.c.finish("a")
        self.assertEqual(done,self.c.finish("a"))
        self.assertEqual(done,self.c.cancel("a"))
        self.assertEqual(self.propose(),token)
        self.assertEqual(self.c.evidence()["history"],[done["receipt"]])

    def test_veto_and_cancellation(self):
        t = self.propose()
        self.c.vote("editor","a",t,"reject")
        self.assertEqual(self.c.finish("a")["status"],"rejected")
        with self.assertRaises(Rejected):
            self.c.vote("auditor","a",t,"approve")
        for key, make in (("b",self.propose), ("c",self.ready)):
            make(key)
            self.c.cancel(key)
            self.assertEqual(self.c.finish(key)["status"],"cancelled")
        self.assertEqual(self.c.read()["version"],0)

    def test_unanimous_invalid_candidate(self):
        self.ready(text="")
        result = self.c.finish("a")
        self.assertEqual((result["status"],result["reason"]),("rejected","empty"))
        self.assertEqual(self.c.evidence()["history"],[])

    def test_direct_write_blocked(self):
        plain = Journal(self.path, **CONFIG)
        with self.assertRaisesRegex(Rejected,"review required"):
            plain.submit(edit("x"),request_id="x",version=0)
        self.assertEqual(plain.history(),[])

    @unittest.skipUnless(importlib.util.find_spec("starlette"),"requires web extra")
    def test_gateway_isolation(self):
        from veriflow_admission.gateway import Gateway
        with self.assertRaises(Rejected):
            Gateway(self.path, CONFIG)
        other = self.path.with_name("gateway.db")
        Gateway(other, CONFIG)
        with self.assertRaises(Rejected):
            Coordinator(other, **CONFIG, **ROLES)

    def test_rollback(self):
        self.ready()
        db = sqlite3.connect(self.path)
        db.execute("""CREATE TRIGGER fail BEFORE UPDATE ON vf_proposals
                      BEGIN SELECT RAISE(FAIL,'stop'); END""")
        db.close()
        with self.assertRaises(sqlite3.IntegrityError):
            self.c.finish("a")
        self.assertEqual(self.c.read()["version"],0)
        self.assertEqual(self.c.inspect("a")["status"],"ready")

    def test_concurrent_finish(self):
        for key in ("a","b"):
            self.ready(key,key)
        with ThreadPoolExecutor(8) as pool:
            states = list(pool.map(self.c.finish, ["a","b"]*8))
        self.assertEqual([p["status"] for p in states].count("committed"),8)
        self.assertEqual([p["status"] for p in states].count("stale"),8)
        self.assertEqual(len(self.c.evidence()["history"]),1)

    def test_all_70_order_preserving_interleavings(self):
        # Two successful review paths, with each path's local event order fixed.
        for i, positions in enumerate(combinations(range(8),4)):
            c = Coordinator(self.path.with_name(f"schedule-{i}.db"),**CONFIG,**ROLES)
            steps = {"alice":0,"bob":0}
            tokens, bases = {}, {}
            commits = 0
            for k in range(8):
                key = "alice" if k in positions else "bob"
                step = steps[key]
                steps[key] += 1
                if step == 0:
                    bases[key] = commits
                    tokens[key] = c.propose(key,edit(key),request_id=key,version=commits)["token"]
                elif step < 3:
                    c.vote(ROLES["reviewers"][step-1],key,tokens[key],"approve")
                else:
                    expected = "committed" if bases[key] == commits else "stale"
                    self.assertEqual(c.finish(key)["status"],expected,positions)
                    commits += int(expected == "committed")
                self.assertEqual(c.read()["version"],commits)
            self.assertEqual(len(c.evidence()["history"]),commits)
