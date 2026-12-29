"""Run two rejected proposals and one committed edit without network access."""
from pathlib import Path
from tempfile import TemporaryDirectory

from veriflow_admission.intent import build_candidate
from veriflow_admission import Journal, Rejected, canonical, parse, verify_chain


def run():
    root = Path(__file__).parent
    config = parse((root/"intent-policy.json").read_bytes())
    grant = parse((root/"intent-grants.json").read_bytes())["budget-01"]
    with TemporaryDirectory() as d:
        journal = Journal(Path(d)/"demo.db", **config)
        for patch in ({"budget":500}, {"budget":150,"content":"edited"}, {"budget":150}):
            raw = canonical(dict(action="edit",patch=patch))
            try:
                receipt = journal.submit(raw,request_id="budget-01",**grant)
            except Rejected as exc:
                print("REJECTED", exc)
            else:
                print("COMMITTED", receipt["state"]["budget"])
        next_contract = {"content":dict(op="append",value=" approved")}
        base = journal.read()
        computed = build_candidate(config["policy"],base,next_contract)
        result = journal.submit(computed,request_id="computed",version=base["version"],
                                contract=next_contract)
        print("COMPUTED",result["state"]["content"])
        snap = verify_chain(**config,receipts=journal.history(),expected_head=journal.read()["head"])
        print("VERIFIED",snap["version"],snap["head"])


if __name__ == "__main__":
    run()
