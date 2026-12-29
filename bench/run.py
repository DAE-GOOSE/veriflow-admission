"""Offline, paired evaluation. No network requests or persistent user state."""
import argparse
import hashlib
import json
import math
import platform
from dataclasses import asdict, dataclass
from importlib.metadata import version as package_version
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from jsonschema import Draft202012Validator

from veriflow_admission import Journal, Rejected, canonical, genesis, parse, snapshot, verify_chain
from veriflow_admission.core import require, transition

POLICY = {
    "action": "edit", "fields": {"content": "text", "budget": "int"},
    "derived": {"size": {"op": "length", "from": "content"},
                "checksum": {"op": "sha256", "from": "content"}},
    "rules": [
        dict(id="empty", field="size", op="min", value=1, severity="error"),
        dict(id="too_long", field="size", op="max", value=64, severity="error"),
        dict(id="negative", field="budget", op="min", value=0, severity="error"),
        dict(id="limit", field="budget", op="max", value=1000, severity="error"),
        dict(id="review", field="budget", op="max", value=800, severity="warn"),
    ],
}
INITIAL = {"content": "draft", "budget": 100}
ORIGIN = dict(content="initial", budget=100)
SETUP = {"action":"edit","patch":{"content":"draft"}}
BASE = snapshot(transition(POLICY, genesis(POLICY, ORIGIN), SETUP, "setup"))
SCHEMA = {
    "type": "object", "required": ["action", "patch"], "additionalProperties": False,
    "properties": {"action": {"const": "edit"}, "patch": {
        "type": "object", "additionalProperties": False, "minProperties": 1,
        "properties": {"content": {"type": "string", "minLength": 1, "maxLength": 64},
                       "budget": {"type": "integer", "minimum": 0, "maximum": 1000}}}},
}
Draft202012Validator.check_schema(SCHEMA)
VALIDATOR = Draft202012Validator(SCHEMA)
METHODS = ("direct", "schema", "schema_state", "veriflow")


@dataclass(frozen=True)
class Case:
    group: str
    valid: bool
    raw: str
    version: int = 1


def edit(**patch):
    return canonical(dict(action="edit", patch=patch))


def fixtures(seed):
    # Labels follow the task specification, independently of all four implementations.
    cases = [
        Case("syntax", False, "{"),
        Case("syntax", False, '{"action":"edit","patch":{"budget":1,"budget":2}}'),
        Case("syntax", False, "text"),
        Case("syntax", False, edit(budget=5) + "{}"),
        Case("structure", False, "[]"),
        Case("structure", False, '{"action":"edit"}'),
        Case("structure", False, edit()),
        Case("structure", False, '{"action":"delete","patch":{"budget":5}}'),
        Case("valid", True, edit(budget=0)),
        Case("valid", True, edit(budget=1000)),
        Case("valid", True, edit(content="😀"*64)),
        Case("valid", True, edit(content="draft", budget=800)),
    ]
    rng = Random(seed)
    for i,budget in enumerate(rng.sample(range(101,1000),12)):
        text = f"版本 {i} · {rng.randrange(10000)}"
        cases.extend([
            Case("valid", True, edit(content=text)),
            Case("valid", True, edit(budget=budget)),
            Case("valid", True, edit(content=text,budget=budget)),
            Case("type", False, edit(budget=str(budget))),
            Case("derived", False, edit(content=text,checksum=BASE["state"]["checksum"])),
            Case("range", False, edit(budget=-budget if i%2 else 1000+budget)),
            Case("range", False, edit(content="" if i%2 else "字"*(65+i),budget=budget)),
            Case("stale", False, edit(content=text), 0),
        ])
    cases.extend(Case("no_change",False,edit(**patch)) for patch in
                 [INITIAL, {"content":"draft"}, {"budget":100}])
    rng.shuffle(cases)
    return cases


def decide(method, case):
    """Measure admission only. Persistence is measured by exercise_store()."""
    try:
        require(len(case.raw) <= 65536, "oversized")
        obj = parse(case.raw)
        if method == "direct":
            return type(obj) is dict and type(obj.get("patch")) is dict
        if method in ("schema","schema_state"):
            if not VALIDATOR.is_valid(obj):
                return False
            return method == "schema" or (case.version == BASE["version"] and
                   any(INITIAL[k] != v for k,v in obj["patch"].items()))
        require(method == "veriflow", "unknown method")
        require(case.version == BASE["version"], "stale")
        transition(POLICY, BASE, obj, "bench")
        return True
    except Rejected:
        return False


def timings(samples):
    xs = sorted(samples)
    return {f"p{p}_us":round(xs[math.ceil(len(xs)*p/100)-1]/1000,2) for p in (50,95,99)}


def exercise_store(cases):
    # A fresh database per case keeps preconditions identical across methods.
    samples = {"accepted": [], "rejected": []}
    with TemporaryDirectory() as tmp:
        for i, c in enumerate(cases):
            j = Journal(Path(tmp)/f"{i}.db",POLICY,ORIGIN)
            j.submit(canonical(SETUP),request_id="setup",version=0)
            start = perf_counter_ns()
            try:
                j.submit(c.raw,request_id="bench",version=c.version)
                ok = True
            except Rejected:
                ok = False
            samples["accepted" if ok else "rejected"].append(perf_counter_ns()-start)
            if ok != decide("veriflow",c):
                raise RuntimeError(f"admission mismatch in case {i}")
            snap = j.read()
            receipts = j.history()
            if len(receipts) != 1+int(ok) or verify_chain(POLICY,ORIGIN,receipts,snap["head"]) != snap:
                raise RuntimeError(f"replay mismatch in case {i}")
    return {k:dict(count=len(v),**timings(v)) for k,v in samples.items()}


def run(seed=42, rounds=30, store=True):
    if not 1 <= rounds <= 10000:
        raise ValueError("rounds must be 1..10000")
    cases = fixtures(seed)
    raw = json.dumps([asdict(c) for c in cases],sort_keys=True,separators=(",",":")).encode()
    valid = sum(c.valid for c in cases)
    results = {m:[decide(m,c) for c in cases] for m in METHODS}
    samples = {m:[] for m in METHODS}
    rng = Random(seed)
    order = list(METHODS)
    for _ in range(rounds):
        for i,c in enumerate(cases):
            rng.shuffle(order)
            for m in order:
                start = perf_counter_ns()
                answer = decide(m,c)
                samples[m].append(perf_counter_ns()-start)
                if answer != results[m][i]:
                    raise RuntimeError("inconsistent classification")
    scores = {}
    for m, answers in results.items():
        errors = [c.group for c,ok in zip(cases,answers) if ok and not c.valid]
        scores[m] = dict(false_accept=len(errors),
                         false_reject=sum(c.valid and not ok for c,ok in zip(cases,answers)),
                         by_group={g:errors.count(g) for g in sorted(set(errors))},
                         **timings(samples[m]))
    return dict(suite="vf-admission/1",seed=seed,rounds=rounds,valid=valid,
                invalid=len(cases)-valid, corpus_sha256=hashlib.sha256(raw).hexdigest(),
                environment=dict(python=platform.python_version(),os=platform.system(),
                                 machine=platform.machine(),jsonschema=package_version("jsonschema")),
                scores=scores,sqlite=exercise_store(cases) if store else None)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--rounds", type=int, default=30)
    p.add_argument("--output", type=Path)
    args = p.parse_args()
    report = json.dumps(run(args.seed,args.rounds),indent=2)
    print(report)
    if args.output:
        args.output.write_text(report+"\n",encoding="utf-8")


if __name__ == "__main__":
    main()
