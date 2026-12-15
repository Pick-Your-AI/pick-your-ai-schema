"""Throwaway PostgreSQL cluster for the storage smoke tests (stdlib only).

The cluster lives in a fresh temporary directory, listens only on a Unix
socket inside that directory (no TCP), uses trust auth for the local OS user
and is removed on stop. Binaries come from $PG_BIN, else from PATH.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

STORAGE = Path(__file__).resolve().parents[1]
V1_SQL = STORAGE / "vendor" / "contracts-v1" / "sql" / "postgres_reference.sql"
DDL_FILES = [
    STORAGE / "sql" / name
    for name in (
        "010_registries.sql",
        "020_items.sql",
        "030_rates_rules_edges.sql",
        "040_publication.sql",
    )
]
ROLES_SQL = STORAGE / "sql" / "090_roles.sql"


def find_bin(name: str) -> str | None:
    pg_bin = os.environ.get("PG_BIN")
    if pg_bin:
        candidate = Path(pg_bin) / name
        return str(candidate) if candidate.is_file() else None
    return shutil.which(name)


def binaries_available() -> bool:
    return all(find_bin(n) for n in ("initdb", "pg_ctl", "psql"))


class SqlError(RuntimeError):
    def __init__(self, stderr: str):
        super().__init__(stderr.strip())
        self.stderr = stderr


class TempCluster:
    def __init__(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="pya-storage-pg-"))
        self.data = self.root / "data"
        self.sock = self.root / "sock"
        self.sock.mkdir()
        self.port = "54141"
        self.initdb = find_bin("initdb")
        self.pg_ctl = find_bin("pg_ctl")
        self.psql_bin = find_bin("psql")
        self.started = False

    def start(self) -> None:
        subprocess.run(
            [self.initdb, "-D", str(self.data), "-U", "postgres", "--auth=trust",
             "--encoding=UTF8", "--locale=C", "--no-sync", "--no-instructions"],
            check=True, capture_output=True, text=True)
        opts = (f"-c listen_addresses='' -c unix_socket_directories='{self.sock}' "
                f"-p {self.port} -c fsync=off -c synchronous_commit=off "
                f"-c full_page_writes=off -c timezone=UTC")
        subprocess.run(
            [self.pg_ctl, "-D", str(self.data), "-o", opts, "-l",
             str(self.root / "server.log"), "-w", "-t", "60", "start"],
            check=True, capture_output=True, text=True)
        self.started = True

    def stop(self) -> None:
        try:
            if self.started:
                subprocess.run(
                    [self.pg_ctl, "-D", str(self.data), "-m", "immediate", "-w", "stop"],
                    capture_output=True, text=True)
        finally:
            shutil.rmtree(self.root, ignore_errors=True)

    def _base(self, db: str) -> list[str]:
        return [self.psql_bin, "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1",
                "-h", str(self.sock), "-p", self.port, "-U", "postgres", "-d", db]

    def sql(self, statement: str, db: str = "postgres", env: dict | None = None) -> str:
        """Run SQL from stdin in one psql session; raise SqlError on failure."""
        proc = subprocess.run(self._base(db), input=statement, capture_output=True,
                              text=True, env={**os.environ, "PGTZ": "UTC", **(env or {})})
        if proc.returncode != 0:
            raise SqlError(proc.stderr)
        return proc.stdout.strip()

    def popen(self, statement: str, db: str) -> subprocess.Popen:
        """Start SQL in a separate psql session without waiting for it."""
        proc = subprocess.Popen(self._base(db), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True)
        proc.stdin.write(statement)
        proc.stdin.close()
        return proc

    def sql_file(self, path: Path, db: str) -> None:
        proc = subprocess.run(self._base(db) + ["-f", str(path)], capture_output=True,
                              text=True)
        if proc.returncode != 0:
            raise SqlError(f"{path.name}: {proc.stderr}")

    def server_version(self) -> str:
        return self.sql("SHOW server_version;")


def dollar(text: str, tag: str = "doc") -> str:
    """Quote text as a dollar-quoted literal; refuses text containing the tag."""
    marker = f"${tag}$"
    if marker in text:
        raise ValueError("dollar-quote tag occurs in text")
    return f"{marker}{text}{marker}"
