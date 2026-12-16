#!/usr/bin/env python3
"""Redact prompt content from agent logs before echoing diagnostics."""

from __future__ import annotations

import re
import sys
from pathlib import Path


def main() -> int:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".reachable/private-agent-logs/agent-batch-1.log")
    if not path.exists():
        print("(agent log missing)")
        return 0

    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    timestamp = re.compile(r"^\d{4}-\d{2}-\d{2}T")
    resume_markers = (
        "ERROR:",
        "WARN ",
        "OpenAI Codex",
        "Claude Code",
        "--------",
        "model:",
        "provider:",
        "approval:",
        "sandbox:",
        "reasoning",
        "session id:",
    )

    sanitized: list[str] = []
    redacting_prompt = False
    for line in lines:
        stripped = line.strip()
        if not redacting_prompt and stripped == "user":
            sanitized.append("user")
            sanitized.append("[prompt redacted]")
            redacting_prompt = True
            continue
        if redacting_prompt:
            if timestamp.match(line) or line.startswith(resume_markers):
                redacting_prompt = False
            else:
                continue
        sanitized.append(line)

    tail = sanitized[-80:] if len(sanitized) > 80 else sanitized
    if not tail:
        print("(agent log empty)")
    else:
        print("\n".join(tail))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
