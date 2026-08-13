"""Launch a normal Codex TUI on its own injectable local App Server."""

from __future__ import annotations

import json
import math
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, TextIO
from urllib.request import urlopen
from uuid import uuid4

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.10 compatibility
    import tomli as tomllib  # type: ignore[import-not-found,no-redef]

from patrol.cli import project_root
from patrol.codex_bridge import CodexConnection

_LISTENING = re.compile(r"listening on:\s+(ws://\S+)")


def profile_name(args: list[str]) -> str | None:
    """Return the one profile selected with the same forms accepted by Codex."""

    selected: str | None = None
    index = 0
    while index < len(args):
        argument = args[index]
        if argument in {"-p", "--profile"}:
            if index + 1 >= len(args):
                raise ValueError(f"{argument} requires a profile name")
            selected = args[index + 1]
            index += 2
            continue
        if argument.startswith("--profile="):
            selected = argument.split("=", 1)[1]
        index += 1
    return selected


def app_server_config_args(args: list[str], *, codex_home: Path) -> list[str]:
    """Translate the selected profile and explicit config flags for app-server."""

    result: list[str] = []
    selected = profile_name(args)
    if selected:
        if Path(selected).name != selected or selected in {".", ".."}:
            raise ValueError("profile name must not contain a path")
        profile_path = codex_home.expanduser().resolve() / f"{selected}.config.toml"
        try:
            profile = tomllib.loads(profile_path.read_text(encoding="utf-8"))
        except FileNotFoundError as error:
            raise ValueError(f"Codex profile does not exist: {profile_path}") from error
        except tomllib.TOMLDecodeError as error:
            raise ValueError(f"invalid Codex profile {profile_path}: {error}") from error
        for key, value in profile.items():
            if not re.fullmatch(r"[A-Za-z0-9_-]+", key):
                raise ValueError(f"unsupported top-level profile key: {key}")
            result += ["-c", f"{key}={_toml_value(value)}"]

    index = 0
    while index < len(args):
        argument = args[index]
        if argument in {"-m", "--model"}:
            if index + 1 >= len(args):
                raise ValueError(f"{argument} requires a value")
            result += ["-c", f"model={_toml_value(args[index + 1])}"]
            index += 2
            continue
        if argument.startswith("--model="):
            result += ["-c", f"model={_toml_value(argument.split('=', 1)[1])}"]
            index += 1
            continue
        if argument in {"-c", "--config", "--enable", "--disable"}:
            if index + 1 >= len(args):
                raise ValueError(f"{argument} requires a value")
            result += [argument, args[index + 1]]
            index += 2
            continue
        if argument.startswith(("--config=", "--enable=", "--disable=")) or (
            argument == "--strict-config"
        ):
            result.append(argument)
        index += 1
    return result


def build_tui_command(executable: str, args: list[str], endpoint: str) -> list[str]:
    if any(argument == "--remote" or argument.startswith("--remote=") for argument in args):
        raise ValueError("patrol-codex owns --remote; use codex directly for another server")
    return [executable, "--remote", endpoint, *args]


def codex_environment(base: dict[str, str], connection_path: Path) -> dict[str, str]:
    return {**base, "PATROL_CODEX_CONNECTION": str(connection_path.resolve())}


def _toml_value(value: Any) -> str:
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("non-finite profile numbers are unsupported")
        return repr(value)
    if isinstance(value, list):
        return "[" + ",".join(_toml_value(item) for item in value) + "]"
    if isinstance(value, dict):
        fields = []
        for key, item in value.items():
            fields.append(f"{json.dumps(str(key), ensure_ascii=False)}={_toml_value(item)}")
        return "{" + ",".join(fields) + "}"
    raise ValueError(f"unsupported profile value type: {type(value).__name__}")


def _drain_lines(process: subprocess.Popen[str], log: TextIO, lines: queue.Queue[str]) -> None:
    assert process.stdout is not None
    for line in process.stdout:
        log.write(line)
        log.flush()
        lines.put(line)


def _start_app_server(
    executable: str,
    config_args: list[str],
    log: TextIO,
    *,
    env: dict[str, str],
) -> tuple[subprocess.Popen[str], str]:
    process = subprocess.Popen(
        [executable, *config_args, "app-server", "--listen", "ws://127.0.0.1:0"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        start_new_session=True,
        env=env,
    )
    lines: queue.Queue[str] = queue.Queue()
    threading.Thread(target=_drain_lines, args=(process, log, lines), daemon=True).start()
    deadline = time.monotonic() + 15.0
    endpoint = ""
    while time.monotonic() < deadline and process.poll() is None:
        try:
            line = lines.get(timeout=0.1)
        except queue.Empty:
            continue
        match = _LISTENING.search(line)
        if match:
            endpoint = match.group(1)
            break
    if not endpoint:
        _stop_process_group(process)
        raise RuntimeError("Codex App Server did not publish a listening endpoint")

    ready_url = endpoint.replace("ws://", "http://", 1) + "/readyz"
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline and process.poll() is None:
        try:
            with urlopen(ready_url, timeout=0.5) as response:  # noqa: S310 - loopback only
                if response.status == 200:
                    return process, endpoint
        except OSError:
            time.sleep(0.1)
    _stop_process_group(process)
    raise RuntimeError("Codex App Server did not become ready")


def _write_connection(path: Path, connection: CodexConnection) -> None:
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    temporary.write_text(
        json.dumps(connection.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.chmod(0o600)
    os.replace(temporary, path)


def _stop_process_group(process: subprocess.Popen[Any] | None) -> None:
    if process is None or process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=5)
    except (ProcessLookupError, subprocess.TimeoutExpired):
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=5)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    executable = os.environ.get("PATROL_CODEX_BIN") or shutil.which("codex")
    if not executable:
        print("patrol-codex: codex executable not found; set PATROL_CODEX_BIN", file=sys.stderr)
        return 2
    if any(argument in {"-h", "--help", "-V", "--version"} for argument in args):
        return subprocess.call([executable, *args])

    codex_home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    try:
        config_args = app_server_config_args(args, codex_home=codex_home)
    except ValueError as error:
        print(f"patrol-codex: {error}", file=sys.stderr)
        return 2

    runtime_dir = Path(tempfile.mkdtemp(prefix=f"patrol-codex-{os.getuid()}-"))
    runtime_dir.chmod(0o700)
    connection_path = runtime_dir / "connection.json"
    server: subprocess.Popen[str] | None = None
    bridge: subprocess.Popen[bytes] | None = None
    try:
        with (
            (runtime_dir / "app-server.log").open("w", encoding="utf-8") as server_log,
            (runtime_dir / "bridge.log").open("wb") as bridge_log,
        ):
            env = codex_environment(dict(os.environ), connection_path)
            server, endpoint = _start_app_server(
                executable,
                config_args,
                server_log,
                env=env,
            )
            connection = CodexConnection(connection_id=str(uuid4()), endpoint=endpoint)
            _write_connection(connection_path, connection)

            patrol_root = (
                Path(os.environ.get("PATROL_ROOT") or project_root()).expanduser().resolve()
            )
            bridge = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "patrol.codex_bridge",
                    "--root",
                    str(patrol_root),
                    "--connection",
                    str(connection_path),
                    "--poll-seconds",
                    "2",
                ],
                stdout=bridge_log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
            time.sleep(0.1)
            if bridge.poll() is not None:
                raise RuntimeError(
                    f"Codex Bridge failed to start; see {runtime_dir / 'bridge.log'}"
                )

            command = build_tui_command(executable, args, endpoint)
            print(
                f"Patrol injection enabled for this Codex only "
                f"(connection {connection.connection_id[:8]}).",
                flush=True,
            )
            return subprocess.call(command, env=env)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"patrol-codex: {error}", file=sys.stderr)
        return 1
    finally:
        _stop_process_group(bridge)
        _stop_process_group(server)
        shutil.rmtree(runtime_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
