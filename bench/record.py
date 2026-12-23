"""Record actual human-mode stdout for the two demo cases in asciicast v2."""

import json
import subprocess
import sys
import time
from pathlib import Path


def main() -> None:
    start = time.monotonic()
    events = [
        json.dumps(
            {
                "version": 2,
                "width": 110,
                "height": 20,
                "title": "A backfill race and a guarded repair",
            }
        )
    ]
    for variant, status in [("broken", 1), ("fixed", 0)]:
        args = ["-m", "backfill_lab", "explore", f"cases/stale_{variant}.json"]
        events.append(
            json.dumps([time.monotonic() - start, "o", "$ python " + " ".join(args) + "\r\n"])
        )
        run = subprocess.run(
            [sys.executable, *args], text=True, capture_output=True, timeout=45
        )
        if run.returncode != status:
            raise RuntimeError(run.stderr or run.stdout)
        events.append(
            json.dumps([time.monotonic() - start, "o", run.stdout.replace("\n", "\r\n")])
        )
    events.append(json.dumps([time.monotonic() - start, "o", "$ "]))
    Path("docs/demo.cast").write_text("\n".join(events) + "\n")


if __name__ == "__main__":
    main()
