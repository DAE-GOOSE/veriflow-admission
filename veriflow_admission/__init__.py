"""One SQLite journal per trusted policy and initial state."""
import sqlite3
from contextlib import contextmanager

from .core import (Rejected, canonical, digest, materialize, parse, require,
                   shape, transition, compile_policy)


def genesis(policy, initial):
    p = parse(canonical(policy))
    compile_policy(p)
    shape(initial, p["fields"])
    state = materialize(p, initial)[0]
    return dict(version=0, state=state, head=digest([digest(p), state]))


def snapshot(receipt):
    return {k: receipt[k] for k in ("version", "state", "head")}


def verify(policy, before, receipt):
    """Replay against an independently trusted checkpoint. Raise on mismatch."""
    p = parse(canonical(policy))
    shape(before, ["version", "state", "head"])
    canonical(before)
    require(type(before["version"]) is int and before["version"] >= 0
            and type(before["head"]) is str, "invalid checkpoint")
    require(materialize(p, before["state"])[0] == before["state"], "stale derived state")
    require(type(receipt) is dict and {"intent", "request_id"} <= receipt.keys(),
            "invalid receipt")
    raw = canonical(receipt)
    expected = transition(p, before, receipt["intent"], receipt["request_id"],
                          contract=receipt.get("contract"))
    require(raw == canonical(expected), "receipt mismatch")
    return snapshot(expected)


def verify_chain(policy, initial, receipts, expected_head):
    before = genesis(policy, initial)
    seen = set()
    for r in receipts:
        before = verify(policy, before, r)
        require(r["request_id"] not in seen, "duplicate request")
        seen.add(r["request_id"])
    require(before["head"] == expected_head, "wrong final head")
    return before


class Journal:
    def __init__(self, path, policy, initial):
        self.path = path
        self._policy = canonical(policy)
        root = genesis(parse(self._policy), initial)
        self._root = canonical(root)
        with self._transaction() as db:
            db.execute("CREATE TABLE IF NOT EXISTS root(id INTEGER PRIMARY KEY, data TEXT)")
            db.execute("INSERT OR IGNORE INTO root VALUES(1, ?)", (self._root,))
            db.execute("""CREATE TABLE IF NOT EXISTS events(
                       version INTEGER PRIMARY KEY, request TEXT UNIQUE, data TEXT)""")
            self._read(db)

    @contextmanager
    def _transaction(self):
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        finally:
            db.close()  # uncommitted changes roll back

    def _read(self, db):
        row = db.execute("SELECT data FROM root WHERE id=1").fetchone()
        require(row == (self._root,), "different policy or initial state")
        last = db.execute("SELECT data FROM events ORDER BY version DESC LIMIT 1").fetchone()
        return snapshot(parse(last[0])) if last else parse(self._root)

    def read(self):
        with self._transaction() as db:
            return self._read(db)

    def history(self):
        with self._transaction() as db:
            self._read(db)
            return [parse(row[0]) for row in db.execute("SELECT data FROM events ORDER BY version")]

    def submit(self, raw, *, request_id, version, contract=None):
        require(type(raw) is str and len(raw) <= 65536, "expected bounded JSON text")
        intent = parse(raw)
        with self._transaction() as db:
            return self._submit(db, intent, request_id, version, contract=contract)

    def _submit(self, db, intent, request_id, version, *, contract=None):
        require(not db.execute("SELECT 1 FROM sqlite_master WHERE name='vf_roles'").fetchone(),
                "review required")
        require(type(version) is int and type(request_id) is str, "bad metadata")
        canonical(request_id)
        if contract is not None:
            contract = parse(canonical(contract))
        current = self._read(db)
        old = db.execute("SELECT data FROM events WHERE request=?", (request_id,)).fetchone()
        if old:
            r = parse(old[0])
            require(r["intent"] == intent and r.get("contract") == contract
                    and r["before"]["version"] == version,
                    "request id conflict")
            return r
        require(version == current["version"], "stale version")
        receipt = transition(parse(self._policy), current, intent, request_id, contract=contract)
        self._insert(db, receipt)
        return receipt

    @staticmethod
    def _insert(db, receipt):
        db.execute("INSERT INTO events VALUES(?,?,?)",
                   (receipt["version"], receipt["request_id"], canonical(receipt)))
