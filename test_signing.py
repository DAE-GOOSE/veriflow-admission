import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from veriflow_admission import Journal, canonical, parse


@unittest.skipUnless(importlib.util.find_spec("cryptography"), "requires [sign]")
class SigningTests(unittest.TestCase):
    def setUp(self):
        from veriflow_admission import signing
        self.s = signing
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.key = signing.Ed25519PrivateKey.generate()
        p = dict(action="edit", fields=dict(text="text", budget="int"), derived={
            "characters": {"op":"length", "from":"text"},
            "digest": {"op":"sha256", "from":"text"},
            "a_size": {"op":"length", "from":"digest"}},
            rules=[dict(id="review",field="budget",op="max",value=1,severity="warn"),
                   dict(id="nonempty",field="characters",op="min",value=1,severity="error")])
        initial = dict(text="origin", budget=0)
        j = Journal(self.root/"state.db", p, initial)
        for i, changes in enumerate([{"text":"示例😀\n"}, {"budget":2}, {"budget":0}]):
            j.submit(canonical(dict(action="edit", patch=changes)), request_id=f"编号{i}", version=i)
        self.head = j.read()["head"]
        self.bundle = dict(policy=p, initial=initial, history=j.history(), head=self.head)
        self.raw = signing.sign(self.bundle, self.key, self.head)
        self.public = self.key.public_key()
        self.pem = self.root/"public.pem"
        self.pem.write_bytes(self.public.public_bytes(signing.ser.Encoding.PEM,
                                                     signing.ser.PublicFormat.SubjectPublicKeyInfo))

    def node(self, raw, head=None):
        path = self.root/"evidence.signed.json"
        path.write_bytes(raw.encode())
        cmd = ["node", str(Path(__file__).parent/"verifier"/"verify.mjs"), path, self.pem]
        if head:
            cmd.append(head)
        return subprocess.run(cmd, capture_output=True, timeout=15)

    def test_sign_and_replay(self):
        result = self.s.verify_signed(self.raw, self.public, self.head)
        self.assertEqual(result["verified"], 3)
        self.assertEqual(self.s.sign(self.bundle,self.key,self.head), self.raw)
        with self.assertRaises(ValueError):
            self.s.sign(self.bundle,self.key,"wrong")
        self.bundle["history"].pop()
        with self.assertRaises(ValueError):
            self.s.sign(self.bundle,self.key,self.head)

    def test_wrong_key_or_checkpoint(self):
        other = self.s.Ed25519PrivateKey.generate().public_key()
        with self.assertRaises(ValueError):
            self.s.verify_signed(self.raw,other)
        with self.assertRaises(ValueError):
            self.s.verify_signed(self.raw,self.public,"wrong")

    def test_strict_encoding(self):
        for raw in (self.raw+"\n", self.raw.replace("origin","changed"),
                    '{"format":"extra",'+self.raw[1:], canonical(self.bundle)):
            with self.assertRaises(ValueError):
                self.s.verify_signed(raw,self.public)

    def test_cli_encrypted_private_key(self):
        private, public = self.root/"key.pem", self.root/"verify.pem"
        data, output = self.root/"export.json", self.root/"signed.json"
        data.write_bytes(canonical(self.bundle).encode())
        def cli(*args):
            with patch.object(sys, "argv", ["veriflow-sign", *map(str,args)]), \
                 patch.object(self.s, "getpass", return_value="test-only-passphrase"):
                return self.s.main()
        self.assertIsNone(cli("keygen",private,public))
        self.assertIn(b"ENCRYPTED PRIVATE KEY",private.read_bytes())
        with self.assertRaises(FileExistsError):
            self.s.create(private,b"replace")
        self.assertIsNone(cli("sign",data,private,output,"--head",self.head))
        self.assertIsNone(cli("verify",output,public,"--head",self.head))

    @unittest.skipUnless(shutil.which("node"), "requires Node.js")
    def test_independent_verifier(self):
        good = self.node(self.raw,self.head)
        self.assertEqual(good.returncode,0,good.stderr)
        self.assertEqual(json.loads(good.stdout),self.s.verify_signed(self.raw,self.public))
        self.assertNotEqual(self.node(self.raw,"wrong").returncode,0)
        for raw in (self.raw+" ",self.raw.replace("origin","changed"),
                    '{"signature":"extra",'+self.raw[1:]):
            self.assertNotEqual(self.node(raw).returncode,0)

    @unittest.skipUnless(shutil.which("node"), "requires Node.js")
    def test_valid_signature_cannot_replace_replay(self):
        self.bundle["history"][0]["warnings"] = ["fake"]
        sig = self.key.sign(self.s.message(self.bundle))
        raw = canonical(dict(format=self.s.FORMAT,bundle=self.bundle,signature=sig.hex()))
        self.assertIn(b"receipt mismatch",self.node(raw).stderr)
        with self.assertRaisesRegex(ValueError,"receipt mismatch"):
            self.s.verify_signed(raw,self.public)
