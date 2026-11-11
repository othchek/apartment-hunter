"""The systemd user unit and its install scripts (static checks; nothing is installed)."""
import configparser
import subprocess
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[1] / "deploy"


def _unit() -> configparser.ConfigParser:
    cp = configparser.ConfigParser(strict=False, interpolation=None)
    cp.optionxform = str
    cp.read(DEPLOY / "apartment-hunter.service")
    return cp


def test_unit_runs_serve_from_main_repo_with_absolute_uv():
    svc = _unit()["Service"]
    assert svc["WorkingDirectory"] == "/home/othman/Projects/apartment-hunter"
    exe, *rest = svc["ExecStart"].split()
    assert exe.startswith("/") and exe.endswith("/uv")
    assert rest == ["run", "hunter", "serve", "--port", "8765"]
    assert svc["Restart"] == "on-failure" and svc["RestartSec"] == "30"
    assert svc["Environment"] == "PYTHONUNBUFFERED=1"


def test_unit_starts_with_the_user_session():
    assert _unit()["Install"]["WantedBy"] == "default.target"


def test_scripts_are_executable_valid_bash():
    for name in ("install.sh", "uninstall.sh"):
        p = DEPLOY / name
        assert p.stat().st_mode & 0o111, f"{name} not executable"
        subprocess.run(["bash", "-n", str(p)], check=True)


def test_install_is_idempotent_and_user_scoped():
    s = (DEPLOY / "install.sh").read_text()
    assert "set -euo pipefail" in s
    assert "systemctl --user daemon-reload" in s
    assert "systemctl --user enable" in s and "sudo" not in s
    assert "8765" in s
    u = (DEPLOY / "uninstall.sh").read_text()
    assert "systemctl --user disable --now" in u and "daemon-reload" in u
