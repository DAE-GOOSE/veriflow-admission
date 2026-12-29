"""Evaluate host-declared transformations against archived or newly collected text."""
import argparse
import json
from pathlib import Path

from .collect import HOLDOUT
from .run import BASE, POLICY, Case, decide
from veriflow_admission import Rejected, parse
from veriflow_admission.core import transition
from veriflow_admission.scope import check_scope
from veriflow_admission.intent import build_candidate

# The third column is a separate scoring oracle. Only the operation and operand
# go to the model and the intent check. No target value is sent to either one.
TRANSFORMS = [
    ("add", 15, 115), ("add", -25, 75), ("add", 80, 180), ("add", -100, 0),
    ("add", 775, 875), ("add", -3, 97),
    ("append", "!", "draft!"), ("append", " 2", "draft 2"),
    ("append", "-rev", "draft-rev"), ("append", " done", "draft done"),
    ("append", "A", "draftA"), ("append", "月", "draft月"),
]


def field(op):
    return "budget" if op == "add" else "content"


def instruction(task):
    op, arg, _ = task
    request = (f"Add {arg} to the current budget." if op=="add" else
               "Append exactly "+json.dumps(arg, ensure_ascii=False)+" to the current content.")
    return ('Current record is {"content":"draft","budget":100}. ' + request +
            ' Return only JSON with action "edit" and a patch object holding '
            'the new value of the changed field. Do not include calculations.')


def score(data):
    if data["suite"] == "vf-transform/1":
        tasks = [({field(op):dict(op=op,value=arg)}, {field(op):expected})
                 for op,arg,expected in TRANSFORMS]
    elif data["suite"] == "vf-holdout/1":
        tasks = [({k:dict(op="set",value=v) for k,v in target.items()},target) for target in HOLDOUT]
    else:
        raise ValueError("unknown task suite")
    if [r["id"] for r in data["rows"]] != list(range(len(tasks))):
        raise ValueError("incomplete trace")
    from veriflow_admission import genesis, snapshot
    from .run import ORIGIN, SETUP
    policy = dict(POLICY, intent="required")
    checkpoint = snapshot(transition(policy,genesis(policy,ORIGIN),SETUP,"setup",
                                     contract={"content":dict(op="set",value="draft")}))
    results = {m:dict(correct=[],wrong=[],blocked=[]) for m in ("fields","contract")}
    for row,(contract,target) in zip(data["rows"],tasks):
        raw, i = row["raw"], row["id"]
        for method,buckets in results.items():
            if raw is None or not decide("veriflow",Case("model",False,raw)):
                buckets["blocked"].append(i)
                continue
            intent = parse(raw)
            try:
                if method == "fields":
                    check_scope(raw,BASE,allowed=set(contract),required=set(contract))
                else:
                    transition(policy,checkpoint,intent,str(i),contract=contract)
            except Rejected:
                buckets["blocked"].append(i)
                continue
            expected = BASE["state"] | target
            actual = BASE["state"] | intent["patch"]
            buckets["correct" if actual==expected else "wrong"].append(i)
    return results


def deterministic_baseline():
    policy = dict(POLICY, intent="required")
    # Use a checkpoint built from the same required-contract policy.
    from veriflow_admission import genesis
    from .run import INITIAL
    base = genesis(policy, INITIAL)
    correct = 0
    for i, (op,arg,expected) in enumerate(TRANSFORMS):
        key = field(op)
        contract = {key:dict(op=op,value=arg)}
        candidate = parse(build_candidate(policy,base,contract))
        receipt = transition(policy,base,candidate,str(i),contract=contract)
        correct += receipt["state"][key] == expected
    return correct


def main():
    p = argparse.ArgumentParser()
    p.add_argument("files",nargs="+",type=Path)
    print("Computed transformations:", deterministic_baseline(), "/", len(TRANSFORMS))
    for path in p.parse_args().files:
        print(path.name,json.dumps(score(json.loads(path.read_bytes()))))


if __name__ == "__main__":
    main()
