"""Run both TLC checks from any working directory, keeping state files temporary."""
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
SHA256 = "660e7b331afbf57249801377f8352d12d953c838bf94e1dedd6b4c42bc6766c8"


def run(jar, cfg):
    with tempfile.TemporaryDirectory() as tmp:
        command = ["java", "-Xmx512m", "-XX:+UseParallelGC", "-cp", str(jar), "tlc2.TLC",
                   "-noGenerateSpecTE", "-workers", "1", "-config", str(HERE/cfg), "-metadir", tmp, str(HERE/"Review.tla")]
        result = subprocess.run(command, cwd=tmp, capture_output=True, timeout=120)
        log = (result.stdout + result.stderr).decode("utf-8", errors="replace")
        print(log)
        if cfg == "Negative.cfg":
            if result.returncode == 0 or "Invariant Fresh is violated" not in log:
                raise SystemExit("Expected the negative control to violate Fresh")
        elif result.returncode or "No error has been found" not in log:
            raise SystemExit("TLC did not complete successfully")


if __name__ == "__main__":
    jar = Path(sys.argv[1]).resolve()
    if hashlib.sha256(jar.read_bytes()).hexdigest() != SHA256:
        raise SystemExit("Expected the official tla2tools.jar v1.8.0")
    run(jar, "Review.cfg")
    run(jar, "Negative.cfg")
