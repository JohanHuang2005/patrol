from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_patrol_launcher_uses_explicit_python_when_path_contains_bad_python(
    tmp_path: Path,
) -> None:
    bad_python = tmp_path / "python3"
    bad_python.symlink_to("/bin/false")
    env = {
        **os.environ,
        "PATH": f"{tmp_path}:/usr/bin:/bin",
        "PATROL_PYTHON_BIN": sys.executable,
    }

    completed = subprocess.run(
        [str(ROOT / "scripts" / "patrol.sh"), "--help"],
        capture_output=True,
        text=True,
        check=False,
        env=env,
        timeout=10,
    )

    assert completed.returncode == 0, completed.stderr
    assert "usage: patrol" in completed.stdout


def test_patrol_launcher_rejects_non_python_executable() -> None:
    completed = subprocess.run(
        [str(ROOT / "scripts" / "patrol.sh"), "--help"],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "PATROL_PYTHON_BIN": "/bin/true"},
        timeout=10,
    )

    assert completed.returncode == 1
    assert "cannot import yaml" in completed.stderr


def test_pi_launcher_uses_explicit_node_without_path_lookup(tmp_path: Path) -> None:
    fake_node = tmp_path / "node"
    fake_node.write_text(
        "#!/bin/sh\nprintf 'node=%s\\n' \"$1\"\n",
        encoding="utf-8",
    )
    fake_node.chmod(0o755)
    env = {
        **os.environ,
        "PATH": "/usr/bin:/bin",
        "PATROL_NODE_BIN": str(fake_node),
    }

    completed = subprocess.run(
        [str(ROOT / "scripts" / "pi.sh"), "--version"],
        capture_output=True,
        text=True,
        check=False,
        env=env,
        timeout=10,
    )

    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == f"node={ROOT / 'pi' / 'node_modules' / '.bin' / 'pi'}"
