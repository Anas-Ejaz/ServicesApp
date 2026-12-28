"""Start a temporary local PostgreSQL cluster for tests (free, no Neon usage)."""

import atexit
import os
import re
import shutil
import socket
import subprocess
import tempfile
from pathlib import Path


def _exe(name: str) -> str:
    return name + ".exe" if os.name == "nt" else name


def find_pg_bin() -> Path:
    candidates: list[Path] = []
    env_bin = os.environ.get("PG_BIN")
    if env_bin:
        candidates.append(Path(env_bin))

    for tool in ("pg_ctl", "initdb", "createdb"):
        found = shutil.which(tool)
        if found:
            candidates.append(Path(found).parent)

    if os.name == "nt":
        bases = []
        program_files = os.environ.get("ProgramFiles")
        if program_files:
            bases.append(Path(program_files) / "PostgreSQL")
        program_files_x86 = os.environ.get("ProgramFiles(x86)")
        if program_files_x86:
            bases.append(Path(program_files_x86) / "PostgreSQL")
        for base in bases:
            if base.exists():
                version_dirs = sorted(
                    base.iterdir(),
                    key=lambda p: tuple(
                        int(part) if part.isdigit() else 0
                        for part in re.split(r"(\d+)", p.name)
                    ),
                    reverse=True,
                )
                candidates.extend(
                    version / "bin" for version in version_dirs if (version / "bin").exists()
                )
    else:
        base = Path("/usr/lib/postgresql")
        if base.exists():
            for version in sorted(base.iterdir(), reverse=True):
                if (version / "bin").exists():
                    candidates.append(version / "bin")
        for extra in (Path("/usr/local/pgsql/bin"), Path("/usr/bin"), Path("/usr/local/bin")):
            if extra.exists():
                candidates.append(extra)

    for candidate in candidates:
        if all((candidate / _exe(tool)).exists() for tool in ("pg_ctl", "initdb", "createdb")):
            return candidate

    raise RuntimeError(
        "Could not find local PostgreSQL tools (initdb, pg_ctl, createdb). "
        "Install PostgreSQL or set PG_BIN to its bin folder."
    )


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class LocalPostgres:
    def __init__(self) -> None:
        self.url: str | None = None
        self._bin: Path | None = None
        self._tmpdir: Path | None = None
        self._data_dir: Path | None = None
        atexit.register(self.stop)

    def start(self) -> str:
        self._bin = find_pg_bin()
        self._tmpdir = Path(tempfile.mkdtemp(prefix="servicesapp_pg_"))
        self._data_dir = self._tmpdir / "data"
        log_path = self._tmpdir / "postgres.log"

        initdb = subprocess.run(
            [
                str(self._bin / _exe("initdb")),
                "-D",
                str(self._data_dir),
                "-U",
                "postgres",
                "--auth=trust",
                "--encoding=UTF8",
                "--locale=C",
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=120,
        )
        if initdb.returncode != 0:
            self.stop()
            raise RuntimeError(f"initdb failed: {initdb.stderr.strip()}")

        port = _free_port()
        start = subprocess.run(
            [
                str(self._bin / _exe("pg_ctl")),
                "-D",
                str(self._data_dir),
                "-o",
                f"-p {port} -c listen_addresses=127.0.0.1",
                "-l",
                str(log_path),
                "start",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=60,
        )
        if start.returncode != 0:
            log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
            self.stop()
            raise RuntimeError(f"Could not start local PostgreSQL: {log_text.strip()}")

        createdb = subprocess.run(
            [
                str(self._bin / _exe("createdb")),
                "-h",
                "127.0.0.1",
                "-p",
                str(port),
                "-U",
                "postgres",
                "servicesapp_test",
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if createdb.returncode != 0:
            self.stop()
            raise RuntimeError(f"createdb failed: {createdb.stderr.strip()}")

        self.url = f"postgresql+psycopg://postgres@127.0.0.1:{port}/servicesapp_test"
        return self.url

    def stop(self) -> None:
        if self._tmpdir is None:
            return
        try:
            if (
                self._bin is not None
                and self._data_dir is not None
                and (self._data_dir / "postmaster.pid").exists()
            ):
                subprocess.run(
                    [
                        str(self._bin / _exe("pg_ctl")),
                        "-D",
                        str(self._data_dir),
                        "-m",
                        "fast",
                        "stop",
                    ],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=60,
                )
        finally:
            shutil.rmtree(self._tmpdir, ignore_errors=True)
            self._tmpdir = None
            self._data_dir = None
