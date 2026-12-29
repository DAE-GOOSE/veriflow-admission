"""Single-user loopback HTTP service. No remote or multi-tenant deployment."""
import argparse
import sqlite3
import time
from importlib.resources import files
from pathlib import Path

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from . import Journal, Rejected, canonical, parse, verify_chain
from .core import require, shape
from .intent import validate_contract

DEMO = {
    "policy": {
        "action": "update_document",
        "fields": {"title": "text", "content": "text", "budget": "int"},
        "derived": {"checksum": {"op": "sha256", "from": "content"},
                    "characters": {"op": "length", "from": "content"}},
        "rules": [
            dict(id="empty_document", field="characters", op="min", value=1, severity="error"),
            dict(id="negative_budget", field="budget", op="min", value=0, severity="error"),
            dict(id="review_budget", field="budget", op="max", value=5000, severity="warn")
        ],
    },
    "initial": {"title": "产品简报", "content": "第一版", "budget": 1000}
}


class Gateway(Journal):
    def __init__(self, db, config, demo=False, *, grants=None):
        shape(config, ("policy", "initial"))
        self.config = parse(canonical(config))
        self.demo = demo
        self._grants = parse(canonical(grants)) if grants is not None else {}
        require(type(self._grants) is dict, "expected a grant map")
        super().__init__(db, config["policy"], config["initial"])
        require(bool(self._grants) == ("intent" in config["policy"]),
                "required intent mode and operator grants must be configured together")
        for request_id, grant in self._grants.items():
            shape(grant, ("version","contract"))
            require(0 < len(request_id) <= 128 and type(grant["version"]) is int
                    and grant["version"] >= 0, "invalid grant")
            validate_contract(self.config["policy"], grant["contract"])
        with self._transaction() as conn:
            require(not conn.execute("SELECT 1 FROM sqlite_master WHERE name='vf_roles'").fetchone(),
                    "use a dedicated gateway database")
            conn.execute("""CREATE TABLE IF NOT EXISTS attempts(
                seq INTEGER PRIMARY KEY, at INTEGER, status TEXT, body TEXT,
                reason TEXT, version INTEGER, elapsed INTEGER)""")
            conn.execute("CREATE TABLE IF NOT EXISTS gateway_mode(demo INTEGER)")
            row = conn.execute("SELECT demo FROM gateway_mode").fetchone()
            if row is None:
                require(self._read(conn)["version"] == 0, "use a dedicated gateway database")
                conn.execute("INSERT INTO gateway_mode VALUES(?)", (int(demo),))
                if demo:
                    self._seed(conn)
            else:
                require(row[0] == demo, "gateway mode mismatch")

    def _seed(self, conn):
        for i, patch in enumerate([
            {"title": "产品周报"}, {"budget": 3200}, {"content": "确定性准入协议"},
            {"budget": -100}, {"content": "执行凭证与重放"}, {"budget": 5400},
            {"title": "发布说明"}, {"checksum": "old"}, {"budget": 4600},
            {"content": ""}, {"title": "VeriFlow 0.3"}, {"content": "本地网关已就绪"}
        ]):
            self._attempt(conn, dict(request_id=f"demo-{i+1:03}", version=self._read(conn)["version"],
                                     intent=dict(action="update_document", patch=patch)))

    def _attempt(self, conn, body):
        started = time.perf_counter_ns()
        current = self._read(conn)
        version = current["version"]
        receipt = None
        reason = ""
        code = 200
        try:
            shape(body, ("request_id", "version", "intent"))
            raw = canonical(body["intent"])
            require(len(raw) <= 65536, "candidate too large")
            contract = None
            if self._grants:
                rid = body["request_id"]
                require(type(rid) is str and rid in self._grants, "no host grant")
                grant = self._grants[rid]
                require(body["version"] == grant["version"], "grant version mismatch")
                contract = grant["contract"]
            receipt = self._submit(conn, parse(raw), body["request_id"], body["version"],
                                   contract=contract)
            version = receipt["version"]
            status = "retry" if version <= current["version"] else "committed"
        except Rejected as exc:
            reason = str(exc)
            code = 409 if reason in ("stale version", "request id conflict") else 422
            status = "rejected"
        elapsed = (time.perf_counter_ns() - started) // 1000
        cur = conn.execute("INSERT INTO attempts(at,status,body,reason,version,elapsed) VALUES(?,?,?,?,?,?)",
                           (time.time_ns() // 1000000, status, canonical(body), reason, version, elapsed))
        return dict(seq=cur.lastrowid, status=status, reason=reason, receipt=receipt), code

    def attempt(self, body):
        with self._transaction() as conn:
            return self._attempt(conn, body)

    def overview(self, before):
        with self._transaction() as conn:
            snap = self._read(conn)
            counts = dict(conn.execute("SELECT status,count(*) FROM attempts GROUP BY status"))
            rows = conn.execute("""SELECT seq,at,status,body,reason,version,elapsed
                                   FROM attempts WHERE seq < ? ORDER BY seq DESC LIMIT 51""", (before,)).fetchall()
            items = [dict(seq=i, at=t, status=s, body=parse(b), reason=r, version=v, micros=u)
                     for i, t, s, b, r, v, u in rows[:50]]
            return dict(self.config, demo=self.demo, snapshot=snap, counts=counts,
                        items=items, more=len(rows) > 50)

    def evidence(self, head):
        records = self.history()
        snap = verify_chain(**self.config, receipts=records, expected_head=head)
        return dict(self.config, history=records, head=snap["head"])


def create_app(journal, port):
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    async def asset(req):
        key = req.path_params.get("asset", "index.html")
        types = {"index.html": "text/html", "console.js": "application/javascript", "style.css": "text/css"}
        if key not in types:
            return Response(status_code=404)
        return Response(files(__package__).joinpath("web", key).read_bytes(), media_type=types[key])

    def overview(req):
        try:
            cursor = int(req.query_params.get("before", 2**63-1))
            require(0 < cursor < 2**63, "bad cursor")
            return JSONResponse(journal.overview(cursor))
        except ValueError:
            return JSONResponse({"error": "bad cursor"}, 400)

    def receipt(req):
        version = req.path_params["version"]
        if version >= 2**63:
            return Response(status_code=404)
        with journal._transaction() as conn:
            row = conn.execute("SELECT data FROM events WHERE version=?", (version,)).fetchone()
        return Response(row[0], media_type="application/json") if row else JSONResponse({"error":"missing"},404)

    async def post(req):
        if req.headers.get("content-type", "").split(";")[0].strip() != "application/json":
            return JSONResponse({"error": "expected application/json"}, 415)
        data = bytearray()
        async for chunk in req.stream():
            if len(data) + len(chunk) > 262144:
                return JSONResponse({"error": "payload too large"}, 413)
            data.extend(chunk)
        try:
            body = parse(data.decode("utf-8"))
            if req.url.path == "/api/submit":
                value, code = await run_in_threadpool(journal.attempt, body)
                return JSONResponse(value, code)
            shape(body, ["head"])
            bundle = await run_in_threadpool(journal.evidence, body["head"])
            if req.url.path == "/api/verify":
                return JSONResponse(dict(head=bundle["head"], verified=len(bundle["history"])))
            return JSONResponse(bundle, headers={"Content-Disposition": "attachment; filename=evidence.json"})
        except (UnicodeError, Rejected) as exc:
            return JSONResponse({"error": str(exc)}, 400)

    app = Starlette(routes=[
        Route("/api/overview", overview),
        Route("/api/receipts/{version:int}", receipt),
        *[Route("/api/" + path, post, methods=["POST"]) for path in ("submit", "verify", "export")],
        Route("/", asset), Route("/{asset}", asset)
    ])

    from starlette.middleware.base import BaseHTTPMiddleware
    async def local_only(req, call_next):
        host = req.headers.get("host")
        if (host not in hosts or req.headers.get("origin", "http://" + host) != "http://" + host
                or req.headers.get("sec-fetch-site") == "cross-site"
                or (req.url.path.startswith("/api/") and req.headers.get("x-veriflow") != "1")):
            return Response(status_code=403)
        try:
            resp = await call_next(req)
        except (sqlite3.Error, Rejected):
            return JSONResponse({"error": "journal unavailable"}, 503)
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        return resp
    app.add_middleware(BaseHTTPMiddleware, dispatch=local_only)
    return app


def main():
    import uvicorn
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--db", type=Path)
    p.add_argument("--config", type=Path)
    p.add_argument("--grants", type=Path)
    opts = p.parse_args()
    if opts.config and not opts.db:
        p.error("provide a dedicated --db for custom policy")
    config = parse(opts.config.read_text(encoding="utf-8-sig")) if opts.config else DEMO
    db = opts.db or Path("veriflow-demo.db")
    grants = parse(opts.grants.read_text(encoding="utf-8-sig")) if opts.grants else None
    app = create_app(Gateway(db, config, demo=not opts.config, grants=grants), opts.port)
    uvicorn.run(app, host="127.0.0.1", port=opts.port, proxy_headers=False, access_log=False)


if __name__ == "__main__":
    main()

