"""Tests for hermes -z joining background MCP discovery before the tool snapshot.

Regression: one-shot started MCP discovery on a background thread but never
joined it, so a still-connecting server's tools were silently absent from the
turn. ``_wait_for_mcp_discovery_before_snapshot`` now bounds-joins that thread.
"""

from hermes_cli import mcp_startup
from hermes_cli import oneshot as oneshot_mod


def test_waits_with_bounded_timeout_when_mcp_configured(monkeypatch):
    monkeypatch.setattr(oneshot_mod, "_read_mcp_server_names", lambda: ({"demo"}, set()))
    calls: dict = {}
    monkeypatch.setattr(
        mcp_startup,
        "wait_for_mcp_discovery",
        lambda timeout=None: calls.__setitem__("timeout", timeout),
    )
    monkeypatch.setattr(mcp_startup, "mcp_discovery_in_flight", lambda: False)

    oneshot_mod._wait_for_mcp_discovery_before_snapshot()

    # Bounded join consistent with the TUI's 30s late-refresh wait.
    assert calls["timeout"] == 30.0


def test_no_wait_when_no_mcp_configured(monkeypatch):
    monkeypatch.setattr(oneshot_mod, "_read_mcp_server_names", lambda: (set(), set()))
    called = {"n": 0}
    monkeypatch.setattr(
        mcp_startup,
        "wait_for_mcp_discovery",
        lambda timeout=None: called.__setitem__("n", called["n"] + 1),
    )

    oneshot_mod._wait_for_mcp_discovery_before_snapshot()

    # Zero cost for the common no-MCP path — discovery is never joined.
    assert called["n"] == 0


def test_timeout_warns_and_proceeds(monkeypatch, capsys):
    monkeypatch.setattr(
        oneshot_mod, "_read_mcp_server_names", lambda: ({"demo", "other"}, set())
    )
    monkeypatch.setattr(mcp_startup, "wait_for_mcp_discovery", lambda timeout=None: None)
    # Still in flight after the bound == discovery timed out.
    monkeypatch.setattr(mcp_startup, "mcp_discovery_in_flight", lambda: True)

    # Must not raise — the run proceeds with whatever tools did connect.
    oneshot_mod._wait_for_mcp_discovery_before_snapshot()

    err = capsys.readouterr().err
    assert "MCP discovery" in err
    assert "demo" in err
    assert "other" in err
