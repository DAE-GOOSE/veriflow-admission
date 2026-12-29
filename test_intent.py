import importlib.util
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from veriflow_admission import Journal, Rejected, canonical, digest, parse, verify_chain
from veriflow_admission.coordination import Coordinator
from veriflow_admission.intent import build_candidate

ROOT = Path(__file__).parent
CFG = parse((ROOT/"intent-policy.json").read_bytes())
GRANTS = parse((ROOT/"intent-grants.json").read_bytes())
ADD = GRANTS["budget-01"]["contract"]


def raw(**patch):
    return canonical(dict(action="edit", patch=patch))


class IntentTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.j = Journal(self.root/"journal.db", **CFG)

    def submit(self, value=150, contract=ADD):
        return self.j.submit(raw(budget=value), request_id="a", version=0, contract=contract)

    def test_required_and_bad_metadata(self):
        for c in (None, {}, [], {"budget":{"op":"add","value":"50"}},
                  {"budget":{"op":"copy","value":"content"}}, {"budget":{"op":"remove","value":50}},
                  {"budget":{"op":"one_of","value":[150,150]}}, {"budget":{"op":"set","value":True}},
                  {"checksum":{"op":"set","value":"abc"}}):
            with self.assertRaises(Rejected):
                self.submit(contract=c)
        with self.assertRaises(Rejected):
            self.j.submit('{"action":"edit","patch":{"budget":150},"contract":{}}',
                          request_id="x",version=0,contract=ADD)
        self.assertEqual(self.j.history(),[])

    def test_value_and_scope(self):
        with self.assertRaisesRegex(Rejected,"intent mismatch"):
            self.submit(500)
        for patch in (dict(budget=150,content="x"),dict(content="unchanged budget")):
            with self.assertRaisesRegex(Rejected,"changed fields"):
                self.j.submit(raw(**patch),request_id="x",version=0,contract=ADD)
        self.assertEqual(self.j.read()["version"],0)
        self.assertEqual(self.submit()["protocol"],"vf/0.2")

    def test_retries_and_precedence(self):
        with self.assertRaisesRegex(Rejected,"budget_limit"):
            self.submit(1001,{"budget":dict(op="set",value=1001)})
        self.assertEqual(self.submit(),self.submit())
        with self.assertRaisesRegex(Rejected,"request id conflict"):
            self.submit(contract={"budget":dict(op="set",value=150)})
        with self.assertRaisesRegex(Rejected,"stale version"):
            self.j.submit(raw(budget=200),request_id="other",version=0,contract=ADD)

    def chain(self):
        self.submit()
        self.j.submit(raw(content="draft approved", backup="draft",status="reviewed"),
                      request_id="b", **GRANTS["edit-02"])
        self.j.submit(raw(content="书😀",budget=150),request_id="c",version=2,
                      contract={"content":dict(op="set",value="书😀")})
        return dict(CFG, history=self.j.history(), head=self.j.read()["head"])

    def test_copy_reads_previous_state(self):
        b = self.chain()
        self.assertEqual(b["history"][1]["state"]["backup"],"draft")
        self.assertEqual(verify_chain(**CFG,receipts=b["history"],expected_head=b["head"]),
                         self.j.read())

    def test_build(self):
        base = self.j.read()
        candidate = build_candidate(CFG["policy"],base,ADD)
        self.assertEqual(candidate,raw(budget=150))
        with self.assertRaisesRegex(Rejected,"ambiguous"):
            build_candidate(CFG["policy"],base,GRANTS["edit-02"]["contract"])
        self.assertEqual(self.j.history(),[])

    def test_coordinator(self):
        c = Coordinator(self.root/"review.db",**CFG,proposers=["author"],reviewers=["editor"])
        for k,amount,outcome in (("a",500,"rejected"),("b",150,"committed")):
            p = c.propose("author",raw(budget=amount),request_id=k,version=0,contract=ADD)
            with self.assertRaises(Rejected):
                c.propose("author",raw(budget=amount),request_id=k,version=0,
                          contract={"budget":dict(op="set",value=amount)})
            c.vote("editor",k,p["token"],"approve")
            self.assertEqual(c.finish(k)["status"],outcome)
        self.assertEqual(c.evidence()["history"][0]["contract"],ADD)

    @unittest.skipUnless(importlib.util.find_spec("starlette"),"requires web")
    def test_gateway_grants(self):
        from veriflow_admission.gateway import Gateway
        db = self.root/"web.db"
        with self.assertRaises(Rejected):
            Gateway(db,CFG)
        gw = Gateway(db,CFG,grants=GRANTS)
        body = dict(request_id="budget-01",version=0,intent=parse(raw(budget=150)))
        for bad in (dict(body,contract=ADD),dict(body,request_id="unlisted"),
                    dict(body,version=1),dict(body,intent=parse(raw(budget=151)))):
            self.assertEqual(gw.attempt(bad)[1],422)
        self.assertEqual(gw.read()["version"],0)
        self.assertEqual(gw.attempt(body)[0]["status"],"committed")
        self.assertEqual(gw.attempt(body)[0]["status"],"retry")

    @unittest.skipUnless(shutil.which("node") and importlib.util.find_spec("cryptography"),"sign+node")
    def test_independent_replay(self):
        from veriflow_admission import signing as s
        key = s.Ed25519PrivateKey.generate()
        pem = self.root/"public.pem"
        pem.write_bytes(key.public_key().public_bytes(s.ser.Encoding.PEM,s.ser.PublicFormat.SubjectPublicKeyInfo))
        def node(text):
            path = self.root/"audit.json"
            path.write_bytes(text.encode())
            return subprocess.run(["node",ROOT/"verifier"/"verify.mjs",path,pem],
                                  capture_output=True,timeout=15)
        b = self.chain()
        good = s.sign(b,key,b["head"])
        self.assertEqual(json.loads(node(good).stdout),s.verify_signed(good,key.public_key()))
        # A signed, hash-consistent receipt with the wrong expected value must fail replay.
        last = b["history"][-1]
        last["contract"]["content"]["value"] = "different"
        last.pop("head")
        b["head"] = last["head"] = digest(last)
        bad = canonical(dict(format=s.FORMAT,bundle=b,signature=key.sign(s.message(b)).hex()))
        with self.assertRaisesRegex(Rejected,"intent mismatch"):
            s.verify_signed(bad,key.public_key())
        self.assertIn(b"intent mismatch",node(bad).stderr)

    @unittest.skipUnless(importlib.util.find_spec("httpx") and importlib.util.find_spec("jsonschema"),
                         "bench extra")
    def test_recordings(self):
        from bench.intent import score, deterministic_baseline
        for file,wrong,correct in (("smollm2-holdout",[2,8,9,10],7),("qwen25-holdout",[],7),
                                   ("smollm2-transforms",[],0),("qwen25-transforms",[0,4,7,11],2)):
            scores = score(json.loads((ROOT/"bench"/(file+".json")).read_bytes()))
            self.assertEqual(scores["fields"]["wrong"],wrong)
            self.assertEqual(scores["contract"]["wrong"],[])
            self.assertEqual(len(scores["contract"]["correct"]),correct)
        self.assertEqual(deterministic_baseline(),12)
