"""Optional host-side field checks for a versioned snapshot."""
from .core import parse, require, shape, name


def check_scope(raw, snapshot, *, allowed, required=()):
    """Check changed field names only. Submit the same raw text at snapshot.version."""
    require(type(raw) is str and len(raw) <= 65536, "expected bounded JSON text")
    intent = parse(raw)
    shape(intent, ["action","patch"])
    shape(snapshot, ["head","version","state"])
    state, patch = snapshot["state"], intent["patch"]
    require(type(state) is dict and type(patch) is dict, "expected state and patch")
    for group in (allowed, required):
        require(type(group) in (set, frozenset, list, tuple) and all(name(k) for k in group),
                "invalid field scope")
    require(set(required) <= set(allowed) <= state.keys(), "inconsistent field scope")
    changed = {k for k,v in patch.items() if k not in state or state[k] != v}
    require(changed <= set(allowed), "change outside field scope")
    require(set(required) <= changed, "missing required change")
    return intent
