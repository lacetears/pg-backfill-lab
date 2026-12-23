"""Disposable PostgreSQL server with a fresh database or schema per order."""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import psycopg
from psycopg import sql

Connection = psycopg.Connection[tuple[object, ...]]


@dataclass(frozen=True)
class Cluster:
    socket: str
    version: int
    isolation: str = "database"

    def trial_session(self, namespace: str) -> Connection:
        if self.isolation == "database":
            return self.connect(namespace)
        return self.connect("scratch", search_path=namespace)

    def connect(
        self, database: str, admin: bool = False, *, search_path: str = ""
    ) -> Connection:
        return psycopg.connect(
            host=self.socket,
            port=5432,
            dbname=database,
            user="postgres" if admin else "actor",
            connect_timeout=3,
            autocommit=True,
            options=(f"-c search_path={search_path} " if search_path else "")
            + "-c statement_timeout=2000 -c lock_timeout=150 -c idle_in_transaction_session_timeout=15000 -c timezone=UTC",
        )


@contextmanager
def cluster(isolation: str = "database") -> Iterator[Cluster]:
    if isolation not in ("database", "schema"):
        raise ValueError("invalid isolation strategy")
    if os.geteuid() == 0:
        raise RuntimeError("PostgreSQL needs a non-root user")
    if any(os.getenv(k) for k in ("PGSERVICE", "PGHOSTADDR")):
        raise RuntimeError("unset PGSERVICE and PGHOSTADDR for disposable clusters")
    init = shutil.which("initdb")
    if not init:
        raise RuntimeError("put the PostgreSQL bin directory on PATH")
    ctl = Path(init).resolve().with_name("pg_ctl")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
    with TemporaryDirectory(prefix="pgbl-", dir="/tmp") as tmp:
        data = Path(tmp) / "data"

        def run(*argv: str | Path) -> None:
            proc = subprocess.run(
                argv, env=env, cwd=tmp, capture_output=True, text=True, timeout=30
            )
            if proc.returncode:
                raise RuntimeError(
                    f"{Path(argv[0]).name} failed: {(proc.stderr or proc.stdout)[-800:].strip()}"
                )

        run(
            Path(init).resolve(),
            "-D",
            data,
            "--no-sync",
            "--locale=C",
            "-E",
            "UTF8",
            "--auth-local=trust",
            "--auth-host=reject",
            "-U",
            "postgres",
        )
        options = (
            f"-k {tmp} -p 5432 -c listen_addresses='' -c unix_socket_permissions=0700 "
            "-c shared_buffers=16MB -c max_connections=20 -c jit=off -c temp_file_limit=32768"
        )
        try:
            run(
                ctl,
                "-D",
                data,
                "-l",
                Path(tmp) / "server.log",
                "-w",
                "-t",
                "15",
                "-o",
                options,
                "start",
            )
            with Cluster(tmp, 0).connect("postgres", True) as session:
                session.execute("CREATE ROLE actor LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE")
                session.execute("REVOKE CONNECT ON DATABASE postgres FROM PUBLIC")
                session.execute("REVOKE CONNECT ON DATABASE template1 FROM PUBLIC")
                if isolation == "schema":
                    session.execute("CREATE DATABASE scratch TEMPLATE template0")
                version = session.info.server_version
            yield Cluster(tmp, version, isolation)
        finally:
            if (data / "postmaster.pid").exists():
                run(ctl, "-D", data, "-w", "-t", "15", "-m", "immediate", "stop")


@contextmanager
def database(server: Cluster) -> Iterator[str]:
    db = "trial_" + uuid4().hex
    identifier = sql.Identifier(db)
    if server.isolation == "schema":
        with server.connect("scratch", True) as admin:
            admin.execute(sql.SQL("CREATE SCHEMA {} AUTHORIZATION actor").format(identifier))
            try:
                yield db
            finally:
                admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(identifier))
        return
    with server.connect("postgres", True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(identifier))
        try:
            with server.connect(db, True) as init:
                init.execute("GRANT CREATE ON SCHEMA public TO actor")
            yield db
        finally:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(identifier))
