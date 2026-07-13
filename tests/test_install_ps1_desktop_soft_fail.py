"""Regression: Windows desktop build failures must not strand CLI installs.

Issue #60131 reported Hermes-Setup.exe reaching the desktop build after the
Python CLI was installed, then aborting on an npm/Electron failure before the
finalize stages ran.  The user was left with a working venv checkout but no
PATH/config/bootstrap-marker finish.

Linux CI cannot execute the Windows PowerShell installer, so this test locks
the source-level stage contract: desktop packaging is best-effort, reports a
skipped stage with an actionable reason, and leaves finalize stages reachable.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest


INSTALL_PS1 = Path(__file__).resolve().parents[1] / "scripts" / "install.ps1"


@pytest.fixture(scope="module")
def source() -> str:
    return INSTALL_PS1.read_text(encoding="utf-8")


def _function_body(source: str, name: str) -> str:
    """Return the text of a PowerShell ``function <name> { ... }`` block."""
    start = source.index(f"function {name}")
    brace = source.index("{", start)
    depth = 0
    for i in range(brace, len(source)):
        if source[i] == "{":
            depth += 1
        elif source[i] == "}":
            depth -= 1
            if depth == 0:
                return source[brace : i + 1]
    raise AssertionError(f"unterminated function body for {name}")


def test_desktop_stage_soft_fails_build_errors(source: str) -> None:
    body = _function_body(source, "Stage-Desktop")

    assert "try" in body and "Install-Desktop" in body and "catch" in body, (
        "Stage-Desktop must catch Install-Desktop failures instead of letting "
        "the stage driver abort before finalize stages."
    )
    assert "$script:_StageSkippedReason" in body, (
        "desktop build/install failures should surface as a skipped stage in "
        "the JSON protocol so Hermes-Setup.exe can keep finalizing the CLI."
    )
    catch_body = body[body.index("catch") :]
    assert "throw" not in catch_body.lower(), (
        "Stage-Desktop must swallow Install-Desktop build errors after setting "
        "$script:_StageSkippedReason; rethrowing would abort path/config stages."
    )
    assert "Hermes CLI install will continue" in body
    assert "npm install" in body and "npm run pack" in body


def test_desktop_stage_stays_before_finalize_stages(source: str) -> None:
    stage_names = re.findall(r'Name\s*=\s*"([^"]+)"', source)

    assert stage_names.index("node-deps") < stage_names.index("desktop")
    assert stage_names.index("desktop") < stage_names.index("path")
    assert stage_names.index("desktop") < stage_names.index("config-templates")
    assert stage_names.index("desktop") < stage_names.index("bootstrap-marker")
