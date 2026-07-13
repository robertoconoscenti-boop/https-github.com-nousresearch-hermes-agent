"""The tui_gateway ``shell.exec`` handler must not leak process credentials.

Regression: ``shell.exec`` ran ``subprocess.run(..., shell=True)`` with no
``env=``, so the spawned shell inherited the whole ``os.environ`` — every
provider key, gateway bot token, etc. The sibling ``cli.exec`` handler in the
same module already sanitizes via ``hermes_subprocess_env``; this brings
``shell.exec`` in line so a command run through it cannot read Tier-1 secrets.
"""
from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture()
def server():
    with patch.dict(
        "sys.modules",
        {
            "hermes_constants": MagicMock(
                get_hermes_home=MagicMock(return_value="/tmp/hermes_test")
            ),
            "hermes_cli.env_loader": MagicMock(),
            "hermes_cli.banner": MagicMock(),
            "hermes_state": MagicMock(),
        },
    ):
        import importlib

        mod = importlib.import_module("tui_gateway.server")
        yield mod
        mod._sessions.clear()
        mod._pending.clear()
        mod._answers.clear()


def test_shell_exec_scrubs_credentials_end_to_end(server, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-leak-secret-xyz")
    resp = server._methods["shell.exec"](1, {"command": 'echo "leak=$OPENAI_API_KEY"'})
    assert "result" in resp, resp  # command was allowed and ran
    out = resp["result"]["stdout"]
    assert "leak=" in out  # the command executed
    assert "sk-leak-secret-xyz" not in out  # but the secret was scrubbed


def test_shell_exec_passes_sanitized_env(server, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-leak-secret-xyz")
    captured = {}

    def fake_run(*args, **kwargs):
        # patch() replaces run on the shared subprocess module, so keep only
        # the handler's (first) call and return a stub — never re-enter run.
        captured.setdefault("env", kwargs.get("env"))
        stub = MagicMock()
        stub.stdout = ""
        stub.stderr = ""
        stub.returncode = 0
        return stub

    with patch("tui_gateway.server.subprocess.run", side_effect=fake_run):
        server._methods["shell.exec"](1, {"command": "echo hi"})

    assert "env" in captured
    env = captured["env"]
    assert env is not None  # env is explicitly passed, not inherited
    assert "OPENAI_API_KEY" not in env  # Tier-1 secret removed
    assert "PATH" in env  # benign vars preserved so commands still work
