import json
import os
import subprocess
import sys

from backfill_lab import doctor


def test_installed():
    result = subprocess.run(
        [sys.executable, "-m", "backfill_lab", "doctor", "--json"],
        capture_output=True,
        check=True,
        timeout=10,
    )
    assert json.loads(result.stdout) == {"verdict": "pass", "issues": {}}


def test_missing_tools_and_driver():
    env = dict(os.environ, PATH="", PGSERVICE="private_service", PGHOSTADDR="private_host")
    result = subprocess.run(
        [sys.executable, "-S", "-m", "backfill_lab", "doctor", "--json"],
        capture_output=True,
        env=env,
        timeout=10,
    )
    assert result.returncode == 2
    assert set(json.loads(result.stdout)["issues"]) >= {"connection", "driver", "tools"}
    assert b"private_" not in result.stdout + result.stderr


def test_permissions(monkeypatch):
    monkeypatch.setattr(doctor.os, "geteuid", lambda: 0)
    monkeypatch.setattr(doctor.os, "access", lambda *args: False)
    assert {"account", "temporary"} <= doctor.diagnose().keys()


def test_unsupported_version(monkeypatch):
    monkeypatch.setattr(
        doctor.subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(
            [], 0, stdout=b"postgres (PostgreSQL) 15.9"
        ),
    )
    assert "version" in doctor.diagnose()


def test_version_timeout(monkeypatch):
    def unavailable(*args, **kwargs):
        raise subprocess.TimeoutExpired("postgres", 3)

    monkeypatch.setattr(doctor.subprocess, "run", unavailable)
    assert "version" in doctor.diagnose()
