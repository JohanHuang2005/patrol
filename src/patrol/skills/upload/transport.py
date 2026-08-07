"""Transports for CRUP: local filesystem and SSH+remote python3."""

from __future__ import annotations

import hashlib
import os
import shlex
import subprocess
from pathlib import Path
from typing import Sequence


class TransportError(RuntimeError):
    pass


class LocalTransport:
    """Filesystem transport for mock / local resumable uploads."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = root

    def _p(self, path: str) -> Path:
        p = Path(path)
        if not p.is_absolute() and self.root is not None:
            p = self.root / p
        return p

    def ensure_parent(self, path: str) -> None:
        self._p(path).parent.mkdir(parents=True, exist_ok=True)

    def write_chunk(self, path: str, offset: int, data: bytes) -> None:
        p = self._p(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        # Ensure file exists and is large enough to seek
        if not p.exists():
            p.touch()
        with p.open("r+b") as f:
            f.seek(offset)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())

    def size(self, path: str) -> int:
        p = self._p(path)
        if not p.exists():
            return 0
        return p.stat().st_size

    def read_text(self, path: str) -> str | None:
        p = self._p(path)
        if not p.exists():
            return None
        return p.read_text(encoding="utf-8")

    def write_text(self, path: str, text: str) -> None:
        p = self._p(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def sha256(self, path: str) -> str:
        p = self._p(path)
        h = hashlib.sha256()
        with p.open("rb") as f:
            while True:
                block = f.read(1024 * 1024)
                if not block:
                    break
                h.update(block)
        return h.hexdigest()

    def rename(self, src: str, dest: str) -> None:
        s, d = self._p(src), self._p(dest)
        d.parent.mkdir(parents=True, exist_ok=True)
        s.replace(d)

    def remove(self, path: str) -> None:
        p = self._p(path)
        if p.exists():
            p.unlink()

    def truncate(self, path: str, length: int) -> None:
        p = self._p(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        if not p.exists():
            p.touch()
        with p.open("r+b") as f:
            f.truncate(length)


def parse_ssh_dest(dest: str) -> tuple[str, str, str]:
    """Parse user@host:path → (user, host, path)."""
    if "@" not in dest or ":" not in dest:
        raise TransportError(f"not an ssh dest: {dest}")
    user_host, path = dest.split(":", 1)
    if "@" not in user_host:
        raise TransportError(f"not an ssh dest: {dest}")
    user, host = user_host.split("@", 1)
    if not path:
        raise TransportError(f"empty remote path: {dest}")
    return user, host, path


class SshTransport:
    """SSH transport using system ssh + remote python3/sha256sum/truncate/mv."""

    def __init__(
        self,
        user: str,
        host: str,
        *,
        port: int | None = None,
        ssh_opts: Sequence[str] | None = None,
        timeout_sec: int = 120,
    ) -> None:
        self.user = user
        self.host = host
        self.port = port
        self.ssh_opts = list(ssh_opts or [])
        self.timeout_sec = timeout_sec

    def _ssh_base(self) -> list[str]:
        cmd = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new"]
        if self.port:
            cmd += ["-p", str(int(self.port))]
        cmd += list(self.ssh_opts)
        cmd.append(f"{self.user}@{self.host}")
        return cmd

    def _run(
        self,
        remote_cmd: str,
        *,
        input_bytes: bytes | None = None,
        check: bool = True,
    ) -> subprocess.CompletedProcess[bytes]:
        cmd = self._ssh_base() + [remote_cmd]
        try:
            proc = subprocess.run(
                cmd,
                input=input_bytes,
                capture_output=True,
                timeout=self.timeout_sec,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise TransportError(f"ssh timeout: {exc}") from exc
        if check and proc.returncode != 0:
            err = (proc.stderr or b"").decode("utf-8", errors="replace").strip()
            raise TransportError(f"ssh failed ({proc.returncode}): {err or remote_cmd}")
        return proc

    def ensure_parent(self, path: str) -> None:
        parent = str(Path(path).parent)
        if parent in ("", "."):
            return
        self._run(f"mkdir -p -- {shlex.quote(parent)}")

    def write_chunk(self, path: str, offset: int, data: bytes) -> None:
        # Remote Python seek+write (faster/safer than dd bs=1 for large offsets).
        # Ensure file exists and is at least `offset` bytes before seek-write.
        remote = (
            "python3 -c "
            + shlex.quote(
                "import os,sys\n"
                "path=sys.argv[1]; off=int(sys.argv[2])\n"
                "data=sys.stdin.buffer.read()\n"
                "fd=os.open(path, os.O_RDWR|os.O_CREAT, 0o644)\n"
                "try:\n"
                "  st=os.fstat(fd)\n"
                "  if st.st_size < off:\n"
                "    os.ftruncate(fd, off)\n"
                "  os.lseek(fd, off, os.SEEK_SET)\n"
                "  os.write(fd, data)\n"
                "  os.fsync(fd)\n"
                "finally:\n"
                "  os.close(fd)\n"
            )
            + f" {shlex.quote(path)} {int(offset)}"
        )
        self._run(remote, input_bytes=data)

    def size(self, path: str) -> int:
        proc = self._run(
            f"if [ -f {shlex.quote(path)} ]; then wc -c < {shlex.quote(path)}; else echo 0; fi",
            check=True,
        )
        out = (proc.stdout or b"").decode("utf-8", errors="replace").strip()
        try:
            return int(out.splitlines()[-1])
        except (ValueError, IndexError) as exc:
            raise TransportError(f"bad size output: {out!r}") from exc

    def read_text(self, path: str) -> str | None:
        proc = self._run(
            f"if [ -f {shlex.quote(path)} ]; then cat {shlex.quote(path)}; fi",
            check=True,
        )
        data = proc.stdout or b""
        if not data:
            # distinguish missing vs empty: check exists
            exists = self._run(
                f"if [ -f {shlex.quote(path)} ]; then echo YES; else echo NO; fi"
            )
            if b"YES" not in (exists.stdout or b""):
                return None
            return ""
        return data.decode("utf-8", errors="replace")

    def write_text(self, path: str, text: str) -> None:
        self.ensure_parent(path)
        self._run(f"cat > {shlex.quote(path)}", input_bytes=text.encode("utf-8"))

    def sha256(self, path: str) -> str:
        proc = self._run(f"sha256sum -- {shlex.quote(path)}")
        out = (proc.stdout or b"").decode("utf-8", errors="replace").strip()
        if not out:
            raise TransportError("empty sha256sum output")
        return out.split()[0]

    def rename(self, src: str, dest: str) -> None:
        self.ensure_parent(dest)
        self._run(f"mv -f -- {shlex.quote(src)} {shlex.quote(dest)}")

    def remove(self, path: str) -> None:
        self._run(f"rm -f -- {shlex.quote(path)}")

    def truncate(self, path: str, length: int) -> None:
        self.ensure_parent(path)
        self._run(
            f"if [ ! -f {shlex.quote(path)} ]; then : > {shlex.quote(path)}; fi; "
            f"truncate -s {int(length)} -- {shlex.quote(path)}"
        )
