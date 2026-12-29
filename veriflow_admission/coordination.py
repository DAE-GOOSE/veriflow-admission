"""Durable proposal review. Only the trusted host assigns roles and calls finish."""
from . import Journal, canonical, digest, parse, verify_chain
from .intent import validate_contract
from .core import name, require, shape, transition, Rejected


class Coordinator:
    def __init__(self, path, policy, initial, *, proposers, reviewers):
        for group in (proposers, reviewers):
            require(type(group) in (list, tuple) and group and all(name(x) for x in group)
                    and len(set(group)) == len(group), "invalid roles")
        require(set(proposers).isdisjoint(reviewers), "overlapping roles")
        self._journal = Journal(path, policy, initial)
        self._roles = canonical(dict(proposers=sorted(proposers), reviewers=sorted(reviewers)))
        self._config = canonical(dict(policy=policy, initial=initial))
        with self._journal._transaction() as db:
            db.execute("CREATE TABLE IF NOT EXISTS vf_roles(id INTEGER PRIMARY KEY, roles TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS vf_proposals(id TEXT PRIMARY KEY, data TEXT)")
            row = db.execute("SELECT roles FROM vf_roles WHERE id=1").fetchone()
            if not row:
                require(self._journal._read(db)["version"] == 0 and not db.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='gateway_mode'").fetchone(),
                    "use a dedicated database")
                db.execute("INSERT INTO vf_roles VALUES(1,?)", (self._roles,))
            else:
                require(row[0] == self._roles, "roles changed")

    def read(self):
        return self._journal.read()

    def evidence(self):
        config = parse(self._config)
        with self._journal._transaction() as db:
            head = self._journal._read(db)["head"]
            records = [parse(row[0]) for row in db.execute("SELECT data FROM events ORDER BY version")]
        verify_chain(**config, receipts=records, expected_head=head)
        return dict(config, history=records, head=head)

    def _get(self, db, request_id):
        require(type(request_id) is str, "bad request id")
        row = db.execute("SELECT data FROM vf_proposals WHERE id=?", (request_id,)).fetchone()
        require(row, "unknown proposal")
        return parse(row[0])

    def _save(self, db, proposal):
        db.execute("UPDATE vf_proposals SET data=? WHERE id=?",
                   (canonical(proposal), proposal["request_id"]))
        return proposal

    def inspect(self, request_id):
        with self._journal._transaction() as db:
            return self._get(db, request_id)

    def pending(self, actor):
        require(actor in parse(self._roles)["reviewers"], "unknown reviewer")
        with self._journal._transaction() as db:
            rows = db.execute("SELECT data FROM vf_proposals ORDER BY rowid")
            return [p for (raw,) in rows if (p := parse(raw))["status"] == "pending"
                    and actor not in p["votes"]]

    def propose(self, actor, raw, *, request_id, version, contract=None):
        require(actor in parse(self._roles)["proposers"], "unknown proposer")
        require(type(request_id) is str and 0 < len(request_id) <= 128 and type(version) is int,
                "bad metadata")
        require(type(raw) is str and len(raw) <= 65536, "expected bounded JSON text")
        intent = parse(raw)
        shape(intent, ("action", "patch"))
        require(type(intent["action"]) is str and type(intent["patch"]) is dict, "invalid intent")
        body = dict(request_id=request_id, version=version, proposer=actor, intent=intent)
        if contract is not None:
            body["contract"] = parse(canonical(contract))
        validate_contract(parse(self._journal._policy), body.get("contract"))
        canonical(body)
        with self._journal._transaction() as db:
            row = db.execute("SELECT data FROM vf_proposals WHERE id=?", (request_id,)).fetchone()
            if row:
                old = parse(row[0])
                require(all(old[k] == v for k,v in body.items()), "request id conflict")
                return old
            before = self._journal._read(db)
            require(before["version"] == version, "stale version")
            token = digest(["vf/review/1", before["head"], parse(self._roles), body])
            proposal = dict(body, token=token, votes={}, status="pending", reason="")
            db.execute("INSERT INTO vf_proposals VALUES(?,?)", (request_id, canonical(proposal)))
            return proposal

    def vote(self, actor, request_id, token, decision):
        reviewers = parse(self._roles)["reviewers"]
        require(actor in reviewers, "unknown reviewer")
        require(decision in ("approve","reject"), "invalid decision")
        with self._journal._transaction() as db:
            p = self._get(db, request_id)
            require(token == p["token"], "proposal mismatch")
            if actor in p["votes"]:
                require(p["votes"][actor] == decision, "vote conflict")
                return p
            require(p["status"] == "pending", "review closed")
            p["votes"][actor] = decision
            if decision == "reject":
                p.update(status="rejected", reason="review veto")
            elif len(p["votes"]) == len(reviewers):
                p["status"] = "ready"
            return self._save(db, p)

    def cancel(self, request_id):
        """Host cancellation, e.g. when an agent misses its deadline."""
        with self._journal._transaction() as db:
            p = self._get(db, request_id)
            if p["status"] in ("pending","ready"):
                p.update(status="cancelled", reason="host cancellation")
                self._save(db, p)
            return p

    def finish(self, request_id):
        with self._journal._transaction() as db:
            p = self._get(db, request_id)
            require(p["status"] != "pending", "awaiting reviews")
            if p["status"] != "ready":
                return p
            roles = parse(self._roles)
            require(p["votes"] == {r:"approve" for r in roles["reviewers"]}, "missing approvals")
            before = self._journal._read(db)
            if before["version"] != p["version"]:
                p.update(status="stale", reason="stale version")
            else:
                body = {k:p[k] for k in ("request_id","version","proposer","intent")}
                if "contract" in p:
                    body["contract"] = p["contract"]
                require(p["token"] == digest(["vf/review/1", before["head"], roles, body]),
                        "proposal mismatch")
                try:
                    receipt = transition(parse(self._journal._policy), before, p["intent"], request_id,
                                         contract=p.get("contract"))
                except Rejected as exc:
                    p.update(status="rejected", reason=str(exc))
                else:
                    self._journal._insert(db, receipt)
                    p.update(status="committed", receipt=receipt)
            return self._save(db, p)
