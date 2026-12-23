"""Read-only setup checks. Keep user paths and environment values out of reports."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path


def available(tool: str, directory: Path | None) -> bool:
    path = shutil.which(tool)
    return bool(path and directory and Path(path).resolve().parent == directory)


def diagnose() -> dict[str, str]:
    issues = {}
    if os.geteuid() == 0:
        issues["account"] = "Run under a regular user account. initdb refuses root."
    if any(os.getenv(k) for k in ("PGSERVICE", "PGHOSTADDR")):
        issues["connection"] = "Unset PGSERVICE and PGHOSTADDR for this command."
    if not Path("/tmp").is_dir() or not os.access("/tmp", os.W_OK | os.X_OK):
        issues["temporary"] = "Ask the administrator to check write and search access to /tmp."
    try:
        import psycopg

        if not psycopg.__version__.startswith("3."):
            issues["driver"] = "Install the pinned psycopg 3 dependency."
    except (ImportError, OSError):
        issues["driver"] = "Activate the project environment and install requirements.txt."
    init = shutil.which("initdb")
    directory = Path(init).resolve().parent if init else None
    missing = [
        t for t in ("initdb", "pg_ctl", "postgres", "psql") if not available(t, directory)
    ]
    if missing:
        issues["tools"] = (
            "Put a single PostgreSQL 16 bin directory first on PATH. Check "
            + ", ".join(missing)
            + "."
        )
    elif directory:
        try:
            version = subprocess.run(
                [directory / "postgres", "--version"],
                capture_output=True,
                timeout=3,
                check=True,
            ).stdout
            if not re.search(rb"PostgreSQL\) 16\.", version):
                issues["version"] = "Choose PostgreSQL 16 on PATH for the tested configuration."
        except (OSError, subprocess.SubprocessError):
            issues["version"] = "Verify that postgres --version runs under this account."
    return issues


def report(machine: bool) -> int:
    issues = diagnose()
    if machine:
        print(json.dumps({"verdict": "error" if issues else "pass", "issues": issues}))
    elif issues:
        for key, action in issues.items():
            print(f"[{key}] {action}")
    else:
        print("Setup checks passed. Run the demo to verify database startup.")
    return 2 if issues else 0
