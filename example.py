"""Export replay inputs. Keep the printed head separately in real applications."""
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp

from veriflow_admission import Journal, canonical

policy = {
    "action": "edit",
    "fields": {"content": "text", "title": "text"},
    "derived": {
        "checksum": {"op": "sha256", "from": "content"},
        "size": {"op": "length", "from": "content"},
    },
    "rules": [
        {"id": "empty", "field": "size", "op": "min", "value": 1, "severity": "error"},
        {"id": "long", "field": "size", "op": "max", "value": 5, "severity": "warn"},
    ],
}
initial = {"content": "hello", "title": "notes"}


def run():
    output = Path(mkdtemp(prefix="evidence-", dir=".")).name
    with TemporaryDirectory() as tmp:
        journal = Journal(Path(tmp)/"notes.db", policy, initial)
        for version, patch in enumerate([{"content": "hello world"}, {"title": "report"}]):
            raw = canonical({"action": "edit", "patch": patch})
            receipt = journal.submit(raw, version=version, request_id=f"edit-{version}")
            print(receipt["version"], receipt["warnings"], receipt["recomputed"])
        paths = []
        for name, value in [("policy", policy), ("initial", initial), ("history", journal.history())]:
            file = Path(output)/(name + ".json")
            file.write_text(canonical(value), encoding="utf-8")
            paths.append(file.as_posix())
        print("python -m veriflow_admission verify", *paths, journal.read()["head"])


if __name__ == "__main__":
    run()
