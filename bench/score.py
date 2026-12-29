"""Replay recorded responses. Keep task accuracy separate from policy admission."""
import argparse
import json
from pathlib import Path

from .collect import SUITES
from .run import BASE, Case, INITIAL, METHODS, decide
from veriflow_admission import Rejected, parse
from veriflow_admission.scope import check_scope


def summarize(data):
    rows = data["rows"]
    targets = SUITES.get(data["suite"])
    if not targets or [r["id"] for r in rows] != list(range(len(targets))):
        raise ValueError("incomplete or incompatible capture")
    by_method = {m:dict(accepted=0,correct_state=0,wrong_state=0,exact_patch=0)
                 for m in (*METHODS,"scoped","changes_only","required")}
    truncated = 0
    for row,target in zip(rows,targets):
        if row["raw"] is None:
            truncated += 1
            continue
        case = Case("model",False,row["raw"])
        for m,counts in by_method.items():
            if not decide("veriflow" if m in ("scoped","changes_only","required") else m,case):
                continue
            intent = parse(case.raw)
            patch = intent["patch"]
            if m == "scoped" and not patch.keys() <= target.keys():
                continue
            if m in ("changes_only","required"):
                try:
                    check_scope(case.raw, BASE, allowed=set(target),
                                required=set(target) if m=="required" else ())
                except Rejected:
                    continue
            counts["accepted"] += 1
            correct = intent.get("action")=="edit" and (INITIAL | patch)==(INITIAL | target)
            counts["correct_state" if correct else "wrong_state"] += 1
            counts["exact_patch"] += int(correct and patch==target)

    def total(k):
        return sum(r[k] for r in rows) if all(r[k] is not None for r in rows) else None

    return dict(suite=data["suite"],model=data["model"], constrained=data.get("constrained",False), attempts=len(rows), truncated=truncated,
                input_tokens=total("input_tokens"),output_tokens=total("output_tokens"),
                request_ms=round(total("ms"),3),methods=by_method)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("captures", nargs="+",type=Path)
    args = parser.parse_args()
    for file in args.captures:
        print(json.dumps(summarize(json.loads(file.read_text(encoding="utf-8"))),indent=2))
