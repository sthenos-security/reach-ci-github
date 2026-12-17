"""The toolkit's own sub-actions must run the code of the release that calls them.

2026-12-16: auto-remediate.yml and action.yml called
`reach-ci-github/actions/{setup-reachable,remediation-core,open-remediation-pr}@v1`.
`v1` had not moved since September, so v1.2.0-v1.2.2 shipped fixes in those
actions (AI key check, private agent log, loop stop) that no run executed.
Every internal reference names one exact release tag, the one being cut.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = [ROOT / ".github" / "workflows" / "auto-remediate.yml", ROOT / "action.yml"]
REF = re.compile(r"uses:\s*sthenos-security/reach-ci-github/actions/[\w-]+@(\S+)")
EXACT = re.compile(r"^v\d+\.\d+\.\d+$")


def _refs() -> list[tuple[str, str]]:
    found = []
    for path in FILES:
        for ref in REF.findall(path.read_text(encoding="utf-8")):
            found.append((path.name, ref))
    return found


def test_internal_actions_are_referenced() -> None:
    assert len(_refs()) >= 6


def test_internal_refs_are_one_exact_release() -> None:
    refs = _refs()
    floating = [f"{name}@{ref}" for name, ref in refs if not EXACT.match(ref)]
    assert not floating, f"internal action refs must be an exact vX.Y.Z tag, not a moving one: {floating}"
    assert len({ref for _, ref in refs}) == 1, f"internal action refs disagree: {sorted(set(refs))}"
