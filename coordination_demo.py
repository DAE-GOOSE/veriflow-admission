"""Two proposals race for one version. No network, credentials or model required."""
from pathlib import Path
from tempfile import TemporaryDirectory
from veriflow_admission import canonical, parse
from veriflow_admission.coordination import Coordinator


def run():
    config = parse(Path(__file__).with_name("gateway-example.json").read_bytes())
    with TemporaryDirectory() as tmp:
        c = Coordinator(Path(tmp)/"reviews.db", **config, proposers=["alice","bob"],
                        reviewers=["editor","auditor"])
        base = c.read()["version"]
        for author in ("alice","bob"):
            candidate = canonical(dict(action="edit", patch={"content":author + " draft"}))
            c.propose(author, candidate, request_id=author, version=base)
        for reviewer in ("editor","auditor"):
            for item in c.pending(reviewer):
                c.vote(reviewer, item["request_id"], item["token"], "approve")
        for key in ("alice","bob","alice"):
            print(key, c.finish(key)["status"], "version", c.read()["version"])
        print("VERIFIED", len(c.evidence()["history"]), "receipt")


if __name__ == "__main__":
    run()
