"""The build step builds every app the fix touched, in any folder (reach-core docs/design/REMEDIATION-SPEED.md section 2)."""
from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "build-fixed-app.sh"


class BuildCoversEveryChangedApp(unittest.TestCase):
    def _run(self, *changed: str) -> tuple[dict[str, str], str, Path]:
        """services/a builds, services/b does not; the fix changes `changed`."""
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        repo, bin_dir = root / "repo", root / "bin"
        bin_dir.mkdir()
        go = bin_dir / "go"
        go.write_text('#!/bin/sh\n[ ! -f broken ] || { echo "undefined: $(basename "$PWD")"; exit 1; }\n')
        go.chmod(0o755)
        for name in ("a", "b"):
            (repo / "services" / name).mkdir(parents=True)
            (repo / "services" / name / "go.mod").write_text(f"module {name}\n")
        (repo / "services" / "b" / "broken").write_text("")

        def git(*args: str) -> str:
            return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=repo,
                                  check=True, capture_output=True, text=True).stdout.strip()
        git("init", "-q"); git("add", "-A"); git("commit", "-qm", "before")
        base = git("rev-parse", "HEAD")
        for path in changed:
            (repo / path).write_text("x = 1\n")
        git("add", "-A"); git("commit", "-qm", "fix")
        out = root / "out"
        out.write_text("")
        env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "GITHUB_OUTPUT": str(out), "REACHABLE_CHECKOUT_SHA": base}
        proc = subprocess.run(["bash", str(SCRIPT)], cwd=repo, env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return dict(line.split("=", 1) for line in out.read_text().splitlines()), proc.stdout, repo

    def test_an_app_in_a_subfolder_is_built_and_an_untouched_broken_one_stops_nothing(self) -> None:
        outputs, printed, _ = self._run("services/a/main.go")
        self.assertEqual(outputs["build_status"], "passed", printed)
        self.assertIn("services/a (go build", printed)

    def test_a_touched_app_that_does_not_build_fails_with_its_error_last(self) -> None:
        outputs, _, repo = self._run("services/a/main.go", "services/b/main.go")
        self.assertEqual(outputs["build_status"], "failed")
        self.assertEqual((repo / outputs["build_log"]).read_text().splitlines()[-1], "undefined: b")


if __name__ == "__main__":
    unittest.main()
