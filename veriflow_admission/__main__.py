import argparse
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from . import Journal, Rejected, canonical, parse, verify_chain


def demo():
    policy = dict(action="edit", fields={"content": "text"}, derived={
        "checksum": {"from": "content", "op": "sha256"},
        "size": {"from": "content", "op": "length"}},
        rules=[dict(id="empty", field="size", op="min", value=1, severity="error")])
    with TemporaryDirectory() as tmp:
        j = Journal(Path(tmp)/"demo.db", policy, {"content": "original"})
        for patch in [{"content": "new", "checksum": "old"}, {"content": ""}]:
            try:
                j.submit(canonical(dict(action="edit", patch=patch)), request_id="a", version=0)
            except Rejected as exc:
                print("REJECTED", exc)
        r = j.submit('{"action":"edit","patch":{"content":"new"}}', request_id="b", version=0)
        print("COMMITTED", canonical(r["state"]))
        verify_chain(policy, {"content": "original"}, j.history(), r["head"])
        print("VERIFIED", r["head"])


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(required=True, dest="cmd")
    sub.add_parser("demo")
    bundle = sub.add_parser("verify-bundle")
    bundle.add_argument("file", type=Path)
    bundle.add_argument("head")
    v = sub.add_parser("verify")
    for arg in ("policy", "initial", "history", "head"):
        v.add_argument(arg)
    args = parser.parse_args()
    if args.cmd == "demo":
        return demo()
    try:
        if args.cmd == "verify-bundle":
            from .core import shape, require
            b = parse(args.file.read_text(encoding="utf-8-sig"))
            shape(b, ["policy", "initial", "history", "head"])
            require(b["head"] == args.head and type(b["history"]) is list, "bad evidence")
            snap = verify_chain(b["policy"], b["initial"], b["history"], args.head)
            print("VERIFIED", snap["version"], snap["head"])
            return
        data = [parse(Path(f).read_text(encoding="utf-8-sig"))
                for f in (args.policy, args.initial, args.history)]
        if type(data[2]) is not list:
            raise Rejected("history must be a list")
        print(canonical(verify_chain(*data, args.head)))
    except (OSError, ValueError) as exc:
        print("FAILED", exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
