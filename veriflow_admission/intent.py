"""Trusted host contracts over before/after values of writable fields."""
from .core import Rejected, canonical, name, require, shape


def validate_contract(policy, contract):
    fields = policy["fields"]
    if "intent" not in policy:
        require(contract is None, "enable required intent contracts in policy")
        return
    require(type(contract) is dict and contract, "intent contract required")
    canonical(contract)
    for key, rule in contract.items():
        require(key in fields, "unknown contract field")
        shape(rule, ("op", "value"))
        kind = fields[key]
        op, arg = rule["op"], rule["value"]
        expected = str if kind == "text" else int
        if op == "set":
            require(type(arg) is expected, "invalid set value")
        elif op == "add":
            require(kind == "int" and type(arg) is int, "invalid increment")
        elif op == "append":
            require(kind == "text" and type(arg) is str, "invalid suffix")
        elif op == "copy":
            require(name(arg) and fields.get(arg) == kind, "invalid source field")
        elif op == "one_of":
            require(type(arg) is list and arg and all(type(v) is expected for v in arg)
                    and len(set(arg)) == len(arg), "invalid alternatives")
        else:
            raise Rejected("unsupported contract operation")


def _options(before, key, rule):
    op, arg = rule["op"], rule["value"]
    if op == "one_of":
        return arg
    if op == "copy":
        return [before[arg]]
    if op in ("add", "append"):
        return [before[key] + arg]
    return [arg]


def enforce(policy, before, after, contract):
    validate_contract(policy, contract)
    if contract is None:
        return
    changed = {k for k in policy["fields"] if before[k] != after[k]}
    require(changed == contract.keys(), "changed fields differ from contract")
    for key, rule in contract.items():
        require(after[key] in _options(before, key, rule), "intent mismatch: " + key)


def build_candidate(policy, snapshot, contract):
    """Compute one unambiguous candidate. No write or implicit fallback."""
    from .core import compile_policy
    compile_policy(policy)
    validate_contract(policy, contract)
    require(contract is not None, "intent contract required")
    shape(snapshot, ["head", "version", "state"])
    state = snapshot["state"]
    require(type(state) is dict, "invalid state")
    for k, kind in policy["fields"].items():
        require(type(state.get(k)) is (str if kind == "text" else int), "invalid state")
    patch = {}
    for key, rule in contract.items():
        options = _options(state, key, rule)
        require(len(options) == 1, "ambiguous contract")
        patch[key] = options[0]
    enforce(policy, state, state | patch, contract)
    return canonical(dict(action=policy["action"], patch=patch))
