import asyncio
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from veriflow_admission import Journal, Rejected, canonical, parse
from veriflow_admission.contracts import LOG, admit, initial, record, replay
from veriflow_admission.proxy import unpack
from types import SimpleNamespace

POLICY = Path(__file__).with_name("mcp-policy.json")
P = parse(POLICY.read_text())
ARGS = {"text": "中😀"}
DATA = {"count": 2}


class PolicyTests(unittest.TestCase):
    def test_strict(self):
        for args in [{}, {"text": 12}, {"text": ""}, {"text": "x"*257}, dict(ARGS, other=1)]:
            with self.assertRaises(Rejected):
                admit(P, "measure", args)
        with self.assertRaises(Rejected):
            admit(P, "reverse", ARGS)

    def test_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            j = Journal(Path(tmp)/"audit.db", LOG, initial(P))
            for data in [{"count": 1}, {"count": 2.0}, {"count": True}, dict(DATA, extra="x")]:
                with self.assertRaises(Rejected):
                    record(j, P, "measure", ARGS, data)
            self.assertEqual(j.history(), [])
            r = record(j, P, "measure", ARGS, DATA)
            self.assertEqual(replay(P, j.history(), r["head"]), 1)
            changed = parse(canonical(P))
            changed["tools"]["measure"]["checks"] = []
            with self.assertRaises(Rejected):
                replay(changed, j.history(), r["head"])

    def test_bad_result_fails_replay_even_with_valid_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            j = Journal(Path(tmp)/"audit.db", LOG, initial(P))
            entry = canonical(dict(id="x", tool="measure", args=ARGS, result={"count": 1}))
            raw = canonical(dict(action="admit_result", patch=dict(entry=entry)))
            r = j.submit(raw, request_id="x", version=0)
            with self.assertRaisesRegex(Rejected, "postcondition"):
                replay(P, [r], r["head"])

    def test_untrusted_text(self):
        text = SimpleNamespace(type="text", text='{"count":2,"count":1}')
        r = SimpleNamespace(isError=False, structuredContent=None, content=[text])
        with self.assertRaises(Rejected):
            unpack(r)
        r.structuredContent = DATA
        self.assertEqual(unpack(r), DATA)


@unittest.skipUnless(importlib.util.find_spec("mcp"), "requires [mcp]")
class StdioTests(unittest.TestCase):
    def test_proxy(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        async def exercise(db, faulty=False):
            cmd = ["-m", "veriflow_admission.proxy", "serve", str(POLICY), str(db),
                   "--", sys.executable, "-m", "veriflow_admission.sample_tool"]
            if faulty:
                cmd[-2:] = [str(Path(__file__).resolve())]
            params = StdioServerParameters(command=sys.executable, args=cmd)
            async with asyncio.timeout(60), stdio_client(params) as io, ClientSession(*io) as client:
                await client.initialize()
                self.assertEqual([t.name for t in (await client.list_tools()).tools], ["measure"])
                for name, args in [("reverse", ARGS), ("measure", {"text": ""})]:
                    err = await client.call_tool(name, args)
                    self.assertTrue(err.isError)
                ok = await client.call_tool("measure", ARGS)
                if faulty:
                    self.assertTrue(ok.isError)
                    self.assertEqual(ok.content[0].text, "veriflow: output rejected")
                    return
                self.assertFalse(ok.isError, ok)
                self.assertEqual(ok.structuredContent, DATA)
                return ok.meta["veriflow"]["head"]

        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp)/"audit.db"
            asyncio.run(exercise(db, faulty=True))
            self.assertEqual(Journal(db, LOG, initial(P)).history(), [])
            head = asyncio.run(exercise(db))
            cmd = [sys.executable, "-m", "veriflow_admission.proxy"]
            raw = subprocess.check_output(cmd + ["export", POLICY, db])
            self.assertEqual(len(json.loads(raw)), 1)
            history = Path(tmp)/"history.json"
            history.write_bytes(raw)
            out = subprocess.check_output(cmd + ["verify", POLICY, history, head])
            self.assertIn(b"VERIFIED 1", out)


if __name__ == "__main__":
    from mcp.server.fastmcp import FastMCP
    faulty = FastMCP("faulty", log_level="ERROR")

    @faulty.tool()
    def measure(text: str) -> dict[str, int]:
        return {"count": len(text) + 1}

    faulty.run()
