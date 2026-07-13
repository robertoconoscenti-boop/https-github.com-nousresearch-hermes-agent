import psutil

from hermes_cli import main as hermes_main


def test_is_orphaned_true_when_ppid_changes():
    # Parent went away and we were reparented to a subreaper/init.
    assert hermes_main._backend_is_orphaned(1234, 1.0, getppid=lambda: 999999) is True


def test_is_orphaned_true_when_parent_create_time_mismatch():
    # Same ppid but a different create_time means the PID was reused.
    me = psutil.Process()
    assert hermes_main._backend_is_orphaned(me.pid, 0.0, getppid=lambda: me.pid) is True


def test_is_orphaned_false_when_parent_alive_and_matches():
    me = psutil.Process()
    assert (
        hermes_main._backend_is_orphaned(me.pid, me.create_time(), getppid=lambda: me.pid)
        is False
    )


def test_watchdog_noop_without_desktop_env(monkeypatch):
    # Standalone `hermes serve` (no HERMES_DESKTOP) must NOT self-terminate when
    # its launching shell exits — arming here would break nohup/systemd/`&`.
    monkeypatch.delenv("HERMES_DESKTOP", raising=False)
    started = []
    monkeypatch.setattr(
        hermes_main.threading,
        "Thread",
        lambda *a, **k: started.append((a, k)) or _DummyThread(),
    )
    hermes_main._arm_desktop_orphan_watchdog()
    assert started == []


def test_watchdog_noop_when_disabled(monkeypatch):
    monkeypatch.setenv("HERMES_DESKTOP", "1")
    monkeypatch.setenv("HERMES_DISABLE_ORPHAN_WATCHDOG", "1")
    started = []
    monkeypatch.setattr(
        hermes_main.threading,
        "Thread",
        lambda *a, **k: started.append((a, k)) or _DummyThread(),
    )
    hermes_main._arm_desktop_orphan_watchdog()
    assert started == []


def test_watchdog_arms_daemon_thread_under_desktop(monkeypatch):
    monkeypatch.setenv("HERMES_DESKTOP", "1")
    monkeypatch.delenv("HERMES_DISABLE_ORPHAN_WATCHDOG", raising=False)
    started = []

    def _fake_thread(*a, **k):
        started.append(k)
        return _DummyThread()

    monkeypatch.setattr(hermes_main.threading, "Thread", _fake_thread)
    hermes_main._arm_desktop_orphan_watchdog()
    assert len(started) == 1
    assert started[0].get("daemon") is True


class _DummyThread:
    def start(self):
        pass
