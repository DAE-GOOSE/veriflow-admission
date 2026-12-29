"""Policy and offline verification for admitted, read-only MCP results."""
from uuid import uuid4

from . import canonical, digest, parse, verify_chain
from .core import derive, name, require, shape

LOG = {"action": "admit_result", "fields": {"entry": "text"},
       "derived": {}, "rules": []}


def initial(policy):
    validate_policy(policy)
    return {"entry": digest(["vf/mcp/1", policy])}


def validate_policy(policy):
    canonical(policy)
    shape(policy, ("tools",))
    require(type(policy["tools"]) is dict and policy["tools"], "expected tools")
    for tool, spec in policy["tools"].items():
        require(name(tool), "bad tool name")
        shape(spec, ("description", "mode", "input", "output", "checks"))
        require(spec["mode"] == "read_only" and type(spec["description"]) is str
                and spec["description"].strip(), "expected read-only description")
        for fields in (spec["input"], spec["output"]):
            require(type(fields) is dict, "bad fields")
            for key, field in fields.items():
                shape(field, ("type", "min", "max"))
                require(name(key) and field["type"] in ("text", "int")
                        and type(field["min"]) is int and type(field["max"]) is int
                        and field["min"] <= field["max"], "bad field")
                if field["type"] == "text":
                    require(0 <= field["min"] <= field["max"] <= 8192, "bad text size")
        require(spec["output"] and type(spec["checks"]) is list, "bad output contract")
        for rule in spec["checks"]:
            shape(rule, ("input", "op", "output"))
            a, b, op = rule["input"], rule["output"], rule["op"]
            require(name(a) and a in spec["input"] and name(b) and b in spec["output"]
                    and op in ("length", "sha256", "equal"), "bad check")
            src, dst = spec["input"][a]["type"], spec["output"][b]["type"]
            require((op == "equal" and src == dst) or
                    (src == "text" and (op, dst) in (("length", "int"), ("sha256", "text"))),
                    "incompatible check")


def schema(fields):
    props = {}
    for key, field in fields.items():
        lo, hi = field["min"], field["max"]
        if field["type"] == "text":
            props[key] = dict(type="string", minLength=lo, maxLength=hi)
        else:
            props[key] = dict(type="integer", minimum=lo, maximum=hi)
    return dict(type="object", properties=props, required=sorted(props),
                additionalProperties=False)


def validate(fields, obj):
    shape(obj, fields)
    require(len(canonical(obj).encode()) <= 12000, "payload too large")
    for key, field in fields.items():
        v = obj[key]
        require(type(v) is (str if field["type"] == "text" else int), "wrong type")
        n = len(v) if type(v) is str else v
        require(field["min"] <= n <= field["max"], "outside policy range")


def admit(policy, tool, args):
    require(name(tool) and tool in policy["tools"], "tool not allowed")
    spec = policy["tools"][tool]
    validate(spec["input"], args)
    return spec


def check_result(spec, args, result):
    validate(spec["output"], result)
    for rule in spec["checks"]:
        value, op = args[rule["input"]], rule["op"]
        expected = value if op == "equal" else derive(op, value)
        require(result[rule["output"]] == expected, "postcondition failed")


def record(journal, policy, tool, args, result):
    check_result(admit(policy, tool, args), args, result)
    uid = uuid4().hex
    entry = canonical(dict(tool=tool, args=args, result=result, id=uid))
    raw = canonical(dict(action=LOG["action"], patch=dict(entry=entry)))
    return journal.submit(raw, request_id=uid, version=journal.read()["version"])


def replay(policy, records, head):
    require(type(records) is list, "expected receipt list")
    snapshot = verify_chain(LOG, initial(policy), records, head)
    for r in records:
        raw = r["state"]["entry"]
        entry = parse(raw)
        shape(entry, ("tool", "args", "result", "id"))
        require(entry["id"] == r["request_id"] and raw == canonical(entry), "bad entry")
        spec = admit(policy, entry["tool"], entry["args"])
        check_result(spec, entry["args"], entry["result"])
    return snapshot["version"]
