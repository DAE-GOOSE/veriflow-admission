"""Restricted JSON, declarative contracts and a pure transition function."""
import hashlib
import json
import re

MAX = 2**53 - 1


class Rejected(ValueError):
    """The caller must discard this candidate."""


def require(ok, reason):
    if not ok:
        raise Rejected(reason)


def check(x, depth=0):
    require(depth <= 32, "too deep")
    if type(x) is dict:
        for k, v in x.items():
            require(type(k) is str and k.isascii(), "ASCII keys required")
            check(v, depth + 1)
    elif type(x) is list:
        for v in x:
            check(v, depth + 1)
    elif type(x) is str:
        try:
            x.encode()
        except UnicodeError as e:
            raise Rejected("invalid Unicode") from e
    else:
        require(type(x) is int and abs(x) <= MAX, "unsupported JSON value")


def canonical(x):
    check(x)
    return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate key")
    return obj


def parse(raw):
    try:
        obj = json.loads(raw, object_pairs_hook=_unique)
    except (ValueError, TypeError, RecursionError) as e:
        raise Rejected("invalid JSON") from e
    check(obj)
    return obj


def digest(x):
    return hashlib.sha256(canonical(x).encode()).hexdigest()


def shape(x, keys):
    require(type(x) is dict and set(x) == set(keys), "unexpected or missing fields")


def name(x):
    return type(x) is str and re.fullmatch("[a-z][a-z0-9_]{0,63}", x)


def derive(op, value):
    if op == "sha256":
        return hashlib.sha256(value.encode()).hexdigest()
    return len(value)


def compile_policy(p):
    required = ["action", "fields", "derived", "rules"]
    if type(p) is dict and "intent" in p:
        require(p["intent"] == "required", "invalid intent mode")
        required.append("intent")
    shape(p, required)
    fields, derived = p["fields"], p["derived"]
    require(name(p["action"]) and type(fields) is dict and fields
            and type(derived) is dict and type(p["rules"]) is list, "bad policy")
    kinds = {}
    for key, kind in fields.items():
        require(name(key) and kind in ("text", "int"), "bad field")
        kinds[key] = kind
    order = []
    todo = derived.copy()
    while todo:
        for key, spec in list(todo.items()):
            shape(spec, ["from", "op"])
            src, op = spec["from"], spec["op"]
            require(name(key) and key not in kinds and name(src)
                    and op in ("sha256", "length"), "bad derivation")
            if src in kinds:
                require(kinds[src] == "text", "expected text source")
                kinds[key] = "text" if op == "sha256" else "int"
                order.append((key, src, op))
                del todo[key]

        if todo and not any(s["from"] in kinds for s in todo.values()):
            raise Rejected("cycle or missing dependency")
    ids = set()
    for rule in p["rules"]:
        shape(rule, ["id", "field", "op", "value", "severity"])
        key = rule["field"]
        require(name(rule["id"]) and rule["id"] not in ids and name(key)
                and kinds.get(key) == "int" and type(rule["value"]) is int
                and rule["severity"] in ("error", "warn")
                and rule["op"] in ("min", "max"), "bad rule")
        ids.add(rule["id"])
    return order


def materialize(p, state, patch=None):
    order = compile_policy(p)
    fields = p["fields"]
    require(type(state) is dict and set(fields) <= state.keys(), "missing state")
    require(state.keys() <= fields.keys() | p["derived"].keys(), "unknown state")
    out = state.copy()
    dirty = set(fields) if patch is None else set()
    if patch is not None:
        require(type(patch) is dict and patch and patch.keys() <= fields.keys(),
                "empty patch or forbidden field")
        dirty = {k for k in patch if patch[k] != state[k]}
        require(dirty, "no change")
        out.update(patch)
    for k, kind in fields.items():
        require(type(out[k]) is (str if kind == "text" else int), "wrong field type")
    updated = []
    for key, src, op in order:
        if src in dirty:
            out[key] = derive(op, out[src])
            dirty.add(key)
            updated.append(key)
    warnings = []
    for rule in p["rules"]:
        v, bound = out[rule["field"]], rule["value"]
        if not (v >= bound if rule["op"] == "min" else v <= bound):
            require(rule["severity"] == "warn", rule["id"])
            warnings.append(rule["id"])
    return out, warnings, updated


def transition(p, before, intent, request_id, *, contract=None):
    from .intent import enforce
    shape(intent, ["action", "patch"])
    require(intent["action"] == p["action"], "wrong action")
    require(type(request_id) is str and 0 < len(request_id) <= 128, "bad request id")
    after, warnings, updated = materialize(p, before["state"], intent["patch"])
    body = dict(protocol="vf/0.1", policy=digest(p), request_id=request_id,
                before=before, intent=intent, state=after, version=before["version"] + 1,
                warnings=warnings, recomputed=updated)
    enforce(p, before["state"], after, contract)
    if contract is not None:
        body.update(protocol="vf/0.2", contract=contract)
    return dict(body, head=digest(body))
