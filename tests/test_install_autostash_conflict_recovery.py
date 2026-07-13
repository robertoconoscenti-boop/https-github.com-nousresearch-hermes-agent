"""Regression: installer autostash restore conflicts must not abort the run.

An interrupted/repeated managed install can leave local tracked edits in the
checkout. If upstream then changes the same lines, ``git stash apply`` conflicts
during the repository-update stage. The installer must preserve the stash,
reset the worktree clean, and continue with later stages instead of aborting
the whole install after the code pull already succeeded.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
INSTALL_SH = REPO_ROOT / "scripts" / "install.sh"
INSTALL_PS1 = REPO_ROOT / "scripts" / "install.ps1"

pytestmark = pytest.mark.skipif(
    shutil.which("git") is None or shutil.which("bash") is None,
    reason="needs git and bash",
)


def _git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", *args],
        cwd=cwd,
        check=check,
        capture_output=True,
        text=True,
    )


def _extract_install_sh_restore_block() -> str:
    text = INSTALL_SH.read_text()
    start = text.index('if [ -n "$autostash_ref" ]; then')
    end = text.index("\n        else\n            log_error", start)
    return text[start:end]


@pytest.mark.live_system_guard_bypass
def test_install_sh_keeps_running_when_stash_restore_conflicts(tmp_path: Path) -> None:
    repo = tmp_path / "hermes-agent"
    repo.mkdir()

    _git(repo, "init")
    (repo / "tracked.txt").write_text("base\n")
    _git(repo, "add", "tracked.txt")
    _git(repo, "commit", "-m", "base")

    (repo / "tracked.txt").write_text("local edit\n")
    _git(repo, "stash", "push", "--include-untracked", "-m", "autostash")

    (repo / "tracked.txt").write_text("upstream edit\n")
    _git(repo, "commit", "-am", "upstream")

    script = (
        "set -e\n"
        'log_info() { echo "INFO: $*"; }\n'
        'log_warn() { echo "WARN: $*"; }\n'
        'log_error() { echo "ERROR: $*"; }\n'
        "run() {\n"
        'autostash_ref="stash@{0}"\n'
        'restore_now="yes"\n'
        f"{_extract_install_sh_restore_block()}\n"
        "}\n"
        "run\n"
        'echo "BLOCK_OK"\n'
    )
    res = subprocess.run(
        ["bash", "-c", script],
        cwd=repo,
        capture_output=True,
        text=True,
    )

    assert res.returncode == 0, res.stderr
    assert "BLOCK_OK" in res.stdout
    assert "restoring local changes hit conflicts" in res.stdout
    assert "Conflicted files:" in res.stdout
    assert "tracked.txt" in res.stdout
    assert "Working tree reset to clean state." in res.stdout
    assert "Restore your changes later with: git stash apply stash@{0}" in res.stdout
    assert _git(repo, "status", "--porcelain").stdout.strip() == ""
    assert _git(repo, "stash", "list").stdout.strip(), "stash must be preserved"


def test_install_ps1_conflicts_reset_clean_and_continue() -> None:
    text = INSTALL_PS1.read_text()

    assert "diff --name-only --diff-filter=U" in text, (
        "install.ps1 must detect unmerged files after `git stash apply`"
    )
    assert "reset --hard HEAD" in text, (
        "install.ps1 must reset back to a clean HEAD after a restore conflict"
    )
    assert "Working tree reset to clean state." in text
    assert "Restore your changes later with: git stash apply $autostashRef" in text
    assert 'throw "git stash apply failed after update"' not in text, (
        "install.ps1 must keep the install/update running after stash conflicts"
    )
