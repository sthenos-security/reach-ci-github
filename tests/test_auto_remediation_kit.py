from __future__ import annotations

import stat
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ROOT_ACTION = (ROOT / "action.yml").read_text(encoding="utf-8")
WORKFLOW = (ROOT / ".github" / "workflows" / "auto-remediate.yml").read_text(encoding="utf-8")
VALIDATOR = (ROOT / "scripts" / "validate-workflows.py").read_text(encoding="utf-8")
RUN_AGENT = (ROOT / "scripts" / "run-agent.sh").read_text(encoding="utf-8")
REMEDIATION_CORE = (ROOT / "scripts" / "remediation-core.sh").read_text(encoding="utf-8")
SETUP_ACTION = (ROOT / "actions" / "setup-reachable" / "action.yml").read_text(encoding="utf-8")


class WorkflowContractTests(unittest.TestCase):
    def test_mode_aliases_and_model_override_are_supported(self) -> None:
        self.assertIn("openai-codex openai-gpt anthropic-claude copilot-github", WORKFLOW)
        self.assertIn("ai_mode=openai-gpt is scan-only", WORKFLOW)
        self.assertIn("REACHABLE_PROOF_FAIL_ON", WORKFLOW)
        self.assertIn('if [ -z "${REACHABLE_AGENT_MODEL:-}" ]; then', WORKFLOW)
        self.assertIn('echo "REACHABLE_AGENT_MODEL=gpt-5.4-mini" >> "$GITHUB_ENV"', WORKFLOW)
        self.assertIn('echo "REACHABLE_AGENT_MODEL=claude-sonnet-4-5-20250929" >> "$GITHUB_ENV"', WORKFLOW)
        self.assertIn("--sarif .reachable/ci-artifacts/reachable-after-final.sarif", WORKFLOW)
        self.assertIn("openai-codex openai-gpt anthropic-claude copilot-github", ROOT_ACTION)
        self.assertIn("ai_mode=openai-gpt is scan-only", ROOT_ACTION)
        self.assertIn("openai_api_key", ROOT_ACTION)
        self.assertIn("anthropic_api_key", ROOT_ACTION)

    def test_copilot_lane_dispatches_async_tasks_without_local_agent_execution(self) -> None:
        for text in (WORKFLOW, ROOT_ACTION):
            self.assertIn("REACHABLE_COPILOT_USER_TOKEN", text)
            self.assertIn("ai_mode=copilot-github requires REACHABLE_COPILOT_USER_TOKEN for dispatch.", text)
            self.assertIn("reachctl remediate . \\", text)
            self.assertIn("--agent copilot", text)
            self.assertIn("--output-dir .reachable/remediation-bundle", text)
            self.assertIn("reachctl copilot doctor", text)
            self.assertIn('--repo "${GITHUB_REPOSITORY}"', text)
            self.assertIn("--dispatch-kind agent_task", text)
            self.assertIn("reachctl copilot dispatch", text)
            self.assertIn("--bundle .reachable/remediation-bundle/bundle.json", text)
            self.assertIn("--mode reachable-high", text)
            self.assertIn(".reachable/ci-artifacts/copilot-bundle.json", text)
            self.assertIn(".reachable/ci-artifacts/copilot-pre-dispatch.repo.db", text)
            self.assertIn(".reachable/ci-artifacts/copilot-doctor.json", text)
            self.assertIn(".reachable/ci-artifacts/copilot-dispatch.json", text)
            self.assertIn("REACHABLE_REQUIRE_COPILOT_TASKS=true", text)
            self.assertIn("env.REACHABLE_AI_MODE != 'copilot-github'", text)
            self.assertIn("env.REACHABLE_AI_MODE == 'copilot-github'", text)
        self.assertIn("issues: write", WORKFLOW)
        self.assertNotIn("npm install -g @github/copilot", WORKFLOW)
        self.assertNotIn("npm install -g @github/copilot", ROOT_ACTION)

    def test_publish_report_skips_when_reachable_setup_never_happened(self) -> None:
        self.assertIn('if ! command -v reachctl >/dev/null 2>&1; then', WORKFLOW)
        self.assertIn('echo "Reachable CLI is unavailable; skipping report publication."', WORKFLOW)
        self.assertIn('if ! python -c "import reachable.ci.proof_page" >/dev/null 2>&1; then', WORKFLOW)
        self.assertIn('echo "Reachable Python package is unavailable; skipping report publication."', WORKFLOW)
        self.assertIn('if ! command -v reachctl >/dev/null 2>&1; then', ROOT_ACTION)
        self.assertIn('echo "Reachable CLI is unavailable; skipping report publication."', ROOT_ACTION)
        self.assertIn('if ! python -c "import reachable.ci.proof_page" >/dev/null 2>&1; then', ROOT_ACTION)
        self.assertIn('echo "Reachable Python package is unavailable; skipping report publication."', ROOT_ACTION)

    def test_publish_report_deploys_public_pages_when_proof_exists(self) -> None:
        self.assertIn("uses: actions/configure-pages@v6", WORKFLOW)
        self.assertIn("uses: actions/upload-pages-artifact@v5", WORKFLOW)
        self.assertIn("uses: actions/deploy-pages@v5", WORKFLOW)
        self.assertIn("hashFiles('.reachable/ci-artifacts/release-proof/index.html') != ''", WORKFLOW)
        self.assertIn("path: .reachable/ci-artifacts/release-proof", WORKFLOW)
        self.assertIn("uses: actions/configure-pages@v6", ROOT_ACTION)
        self.assertIn("uses: actions/upload-pages-artifact@v5", ROOT_ACTION)
        self.assertIn("uses: actions/deploy-pages@v5", ROOT_ACTION)
        self.assertIn("hashFiles('.reachable/ci-artifacts/release-proof/index.html') != ''", ROOT_ACTION)
        self.assertIn("path: .reachable/ci-artifacts/release-proof", ROOT_ACTION)

    def test_optional_exports_warn_instead_of_silent_true(self) -> None:
        self.assertIn("::warning title=Reachable JSON export unavailable::", WORKFLOW)
        self.assertIn("::warning title=Reachable summary export unavailable::", WORKFLOW)
        self.assertNotIn("reachable-report.json || true", WORKFLOW)
        self.assertNotIn("reachable-summary.txt || true", WORKFLOW)
        self.assertIn("::warning title=Reachable JSON export unavailable::", ROOT_ACTION)
        self.assertIn("::warning title=Reachable summary export unavailable::", ROOT_ACTION)

    def test_marketplace_action_uploads_reachable_artifacts_on_failure(self) -> None:
        self.assertIn("if: ${{ always() && inputs.upload_artifacts == 'true' }}", ROOT_ACTION)

    def test_secrets_are_not_persisted_to_github_env(self) -> None:
        for text in (WORKFLOW, ROOT_ACTION):
            self.assertNotIn('echo "REACHABLE_API_KEY=', text)
            self.assertNotIn('echo "REACHABLE_GITHUB_TOKEN=', text)
            self.assertNotIn('echo "REACHABLE_COPILOT_USER_TOKEN=', text)
            self.assertNotIn('echo "MCP_GITHUB_TOKEN=', text)
            self.assertNotIn('echo "OPENAI_API_KEY=', text)
            self.assertNotIn('echo "ANTHROPIC_API_KEY=', text)
            self.assertNotIn('echo "GITHUB_TOKEN=', text)
            self.assertNotIn("RUNNER_TEMP}/secrets", text)
            self.assertNotIn("API_KEY_FILE", text)
            self.assertNotIn("AUTH_TOKEN_FILE", text)
            self.assertNotIn("--api-key ${", text)
            self.assertIn("codex login --with-api-key >/dev/null 2>&1", text)

    def test_reusable_workflow_does_not_give_every_step_vendor_secrets(self) -> None:
        job_env = WORKFLOW.split("    steps:", 1)[0]
        self.assertNotIn("secrets.REACHABLE_API_KEY", job_env)
        self.assertNotIn("secrets.REACHABLE_GITHUB_TOKEN", job_env)
        self.assertNotIn("secrets.REACHABLE_COPILOT_USER_TOKEN", job_env)
        self.assertNotIn("secrets.MCP_GITHUB_TOKEN", job_env)
        self.assertNotIn("secrets.OPENAI_API_KEY", job_env)
        self.assertNotIn("secrets.ANTHROPIC_API_KEY", job_env)

    def test_claude_lane_uses_non_interactive_prompt_with_stdin(self) -> None:
        self.assertIn("--permission-mode bypassPermissions", RUN_AGENT)
        self.assertIn("--no-session-persistence", RUN_AGENT)
        self.assertIn("--verbose", RUN_AGENT)
        self.assertIn("--output-format stream-json", RUN_AGENT)
        self.assertIn("Apply the Reachable remediation task provided on stdin", RUN_AGENT)
        # The wrapper text is factored into $claude_wrapper (G1 refactor); the
        # contract is that BOTH invocation branches pass it via -p and the prompt
        # arrives on stdin -- not the literal inline string the old assertion pinned.
        self.assertIn('claude_wrapper="Apply the Reachable remediation task provided on stdin', RUN_AGENT)
        self.assertIn('claude "${claude_args[@]}" -p "$claude_wrapper"', RUN_AGENT)
        self.assertIn('claude "${claude_args[@]}" -p "$claude_wrapper" < "$PROMPT_PATH"', RUN_AGENT)
        self.assertNotIn('claude "${claude_args[@]}" < .reachable/remediation-bundle/prompt.md', RUN_AGENT)
        self.assertNotIn("                  --print\n", RUN_AGENT)

    def test_cloud_publish_is_an_explicit_input_on_both_entrypoints(self) -> None:
        # reachctl scan auto-publishes to the Security Center whenever
        # REACHABLE_API_KEY resolves, CI included. The kit must expose that as
        # a named switch and must not let per-batch rescans upload.
        for surface in (ROOT_ACTION, WORKFLOW):
            self.assertIn("publish_cloud:", surface)
            self.assertIn("REACHABLE_PUBLISH_CLOUD: ${{ inputs.publish_cloud }}", surface)
            self.assertIn('normalize_bool publish_cloud "${REACHABLE_PUBLISH_CLOUD}"', surface)
            self.assertIn('echo "REACHABLE_AUTO_PUBLISH=0" >> "$GITHUB_ENV"', surface)
        self.assertIn("upload the final proof scan", ROOT_ACTION)
        self.assertIn("never uploaded", ROOT_ACTION)
        self.assertIn('reachctl scan . --ci --no-publish --fail-on any --branch "$branch"', REMEDIATION_CORE)
        # The dashboard follows the command line, not a CI variable, so a
        # pipeline that does not publish it must say so.
        self.assertIn('--commit "$(git rev-parse HEAD)" --no-dashboard', REMEDIATION_CORE)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("| `publish_cloud` | `false` |", readme)
        self.assertNotIn("Optional Reachable product/cloud entitlement or enrichment token", readme)

    def test_validator_tracks_publish_and_claude_contracts(self) -> None:
        self.assertIn("Reachable Python package is unavailable; skipping report publication.", VALIDATOR)
        self.assertIn("Apply the Reachable remediation task provided on stdin", VALIDATOR)
        self.assertIn("ai_mode=openai-gpt is scan-only", VALIDATOR)
        self.assertIn("copilot-github", VALIDATOR)
        self.assertIn('run_with_timeout \\"$agent_timeout_sec\\"', VALIDATOR)
        self.assertIn("marketplace action contract ok", VALIDATOR)

    def test_setup_installs_from_one_place_and_pr_action_reports_rejection(self) -> None:
        setup = (ROOT / "actions" / "setup-reachable" / "action.yml").read_text(encoding="utf-8")
        pr_action = (ROOT / "actions" / "open-remediation-pr" / "action.yml").read_text(encoding="utf-8")
        self.assertIn("dist-base-url:", setup)
        self.assertIn('export REACHABLE_DIST_BASE_URL="${{ inputs.dist-base-url }}"', setup)
        self.assertIn('public_installer_url="https://sthenosec.com/download/install.sh"', setup)
        # One installer, no fallback (Al, 2026-11-02).
        self.assertNotIn("fallback_installer_url", setup)
        self.assertNotIn("reach-dist/main/install.sh", setup)
        self.assertNotIn("dist-repo", setup)
        self.assertIn("for attempt in 1 2 3", setup)
        self.assertIn("Reachable installer failed after", setup)
        self.assertIn("pr-created=false", pr_action)
        self.assertIn("GitHub rejected automatic PR creation", pr_action)
        self.assertIn("open a PR manually", pr_action)
        self.assertIn("grep -Eom1 '^https?://[^[:space:]]+$'", pr_action)
        self.assertNotIn("awk '/^https?:\\\\/\\\\// {print; exit}'", pr_action)

    def test_candidate_dist_override_threads_through_public_surfaces(self) -> None:
        self.assertIn("reachable_dist_base_url", WORKFLOW)
        self.assertIn("dist-base-url: ${{ inputs.reachable_dist_base_url }}", WORKFLOW)
        self.assertIn("reachable_dist_base_url", ROOT_ACTION)
        self.assertIn("dist-base-url: ${{ inputs.reachable_dist_base_url }}", ROOT_ACTION)

    def test_portable_timeout_wrapper_is_embedded_in_remediation_core(self) -> None:
        self.assertIn('run_with_timeout() {', REMEDIATION_CORE)
        self.assertIn('if command -v timeout >/dev/null 2>&1; then', REMEDIATION_CORE)
        self.assertIn('subprocess.run(cmd, check=False, timeout=timeout_s).returncode', REMEDIATION_CORE)
        self.assertIn('run_with_timeout "$agent_timeout_sec"', REMEDIATION_CORE)
        self.assertIn('--output-dir .reachable/remediation-bundle', REMEDIATION_CORE)
        self.assertIn('reachctl remediate . --output-dir .reachable/remediation-bundle --cleanup', REMEDIATION_CORE)

    def test_root_action_is_the_marketplace_entrypoint(self) -> None:
        self.assertIn("name: Reachable CI Auto Remediation", ROOT_ACTION)
        self.assertIn("branding:", ROOT_ACTION)
        self.assertIn("icon: shield", ROOT_ACTION)
        self.assertIn("color: red", ROOT_ACTION)
        self.assertIn("uses: sthenos-security/reach-ci-github/actions/setup-reachable@v1", ROOT_ACTION)
        self.assertIn("uses: sthenos-security/reach-ci-github/actions/remediation-core@v1", ROOT_ACTION)
        self.assertIn("uses: sthenos-security/reach-ci-github/actions/open-remediation-pr@v1", ROOT_ACTION)
        self.assertIn("Reachable CI Action requires a checked-out repository.", ROOT_ACTION)
        self.assertIn("upload_artifacts", ROOT_ACTION)
        self.assertIn("publish_pages", ROOT_ACTION)


class MarketplaceSourceRefTests(unittest.TestCase):
    def test_source_ref_is_optional_and_the_default_installs_the_released_wheel(self) -> None:
        import re

        for name in ("reachable_source_ref", "reach_core_token"):
            match = re.search(rf"\n  {name}:\n((?:    .*\n)+)", ROOT_ACTION)
            self.assertIsNotNone(match, name)
            self.assertIn("required: false", match.group(1))
            self.assertIn('default: ""', match.group(1))
        self.assertIn("source-ref: ${{ inputs.reachable_source_ref }}", ROOT_ACTION)
        self.assertIn("source-token: ${{ inputs.reach_core_token }}", ROOT_ACTION)
        source_step = SETUP_ACTION.split("- name: Install Reachable FROM SOURCE\n", 1)[1].split("\n", 1)[0]
        wheel_step = SETUP_ACTION.split("- name: Install Reachable\n", 1)[1].split("\n", 1)[0]
        self.assertEqual(source_step.strip(), "if: ${{ inputs.source-ref != '' }}")
        self.assertEqual(wheel_step.strip(), "if: ${{ inputs.source-ref == '' }}")

    def test_source_install_without_a_token_fails_by_name(self) -> None:
        self.assertIn("neither source-token nor REACH_CORE_TOKEN is set", SETUP_ACTION)
        self.assertIn('echo "::add-mask::${SOURCE_TOKEN}"', SETUP_ACTION)
        self.assertIn("--max-time 60", SETUP_ACTION)


class SetupCacheAndInstallTests(unittest.TestCase):
    def test_scan_results_are_kept_after_the_scan_and_only_by_the_default_branch(self) -> None:
        """reach-core docs/design/REMEDIATION-SPEED.md section 1. The cache was saved before the scan, once per version,
        so no scan's results were ever kept."""
        self.assertNotIn("actions/cache/save", SETUP_ACTION)  # nothing is saved before the scan
        self.assertIn("-${{ steps.version.outputs.version }}-${{ github.run_id }}-${{ github.run_attempt }}", SETUP_ACTION)

        def results_paths(text: str) -> list[str]:
            block = text[text.index("          path: |\n" if "          path: |\n" in text else "        path: |\n"):]
            lines = [line.strip() for line in block.splitlines()[1:]]
            return lines[:next(n for n, line in enumerate(lines) if "~/.reachable" not in line)]
        kept = results_paths(SETUP_ACTION)
        # A new folder must be checked for keys first; the whole ~/.reachable holds keys, credentials and the config.
        self.assertEqual(kept, [
            "~/.reachable/cache/*", "!~/.reachable/cache/grype-db", "~/.reachable/venv", "~/.reachable/tools",
            "~/.reachable/vendor-wheels", "~/.reachable/yara-rules", "~/.reachable/repository-ids", "~/.reachable/scans",
            "~/.reachable/registry.db*"])
        for text in (WORKFLOW, ROOT_ACTION):
            start = text.index("- name: Keep the scan results\n")
            save = text[start:text.index("- name: Create remediation branch", start)]
            self.assertEqual(results_paths(save), kept)  # GitHub finds a cache only under the same paths
            self.assertIn("github.ref_name == github.event.repository.default_branch", save)
            self.assertIn("steps.baseline-scan.outcome == 'failure'", save)  # findings that fail the job keep the results
            self.assertLess(text.index("- name: Baseline scan\n"), start)
            self.assertLess(start, text.index("- name: Remediate and verify\n"))  # before the agent can change them
        self.assertIn('pointer="https://sthenosec.com/download/manifest.json"', SETUP_ACTION)
        self.assertIn('pointer="${DIST_BASE_URL%/}/latest.json"', SETUP_ACTION)

    def test_hardened_example_installs_scanner_only(self) -> None:
        hardened = (ROOT / "examples" / "hardened-scan" / ".github" / "workflows" / "reachable-hardened.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("reach-dist/main/install.sh | bash -s -- --no-vibe", hardened)


def _probe_step_script() -> str:
    """The `run:` body of setup-reachable's AI key probe step, dedented as the runner sees it."""
    step = SETUP_ACTION[SETUP_ACTION.index("    - name: Prove the AI key works"):]
    body = step[step.index("      run: |\n") + len("      run: |\n"):]
    return textwrap.dedent(body)


class AiKeyProbeTests(unittest.TestCase):
    """Run the probe step against a fake reachctl: the doctor reports a usable OpenAI key and an
    out-of-credit Anthropic key, and refuses to run with more than one AI key in its env."""

    FAKE_REACHCTL = """#!/usr/bin/env bash
n=0
for k in OPENAI_API_KEY ANTHROPIC_API_KEY OPENROUTER_API_KEY XAI_API_KEY; do [ -n "${!k:-}" ] && n=$((n+1)); done
[ "$n" -eq 1 ] || exit 3
[ "$*" = "doctor --agent-safe --check-keys --json" ] || exit 4
echo "venv bootstrap banner"
if [ -n "${OPENAI_API_KEY:-}" ]; then
  echo '{"connections":[{"id":"ai","state":"working","provider":"openai"}]}'
else
  echo '{"connections":[{"id":"ai","state":"failing","provider":"anthropic","reason_code":"credit_exhausted"}]}'
fi
"""
    DUMMY_KEY = "-----BEGIN DUMMY-----\nnot-a-key\n-----END DUMMY-----"

    def _run(self, agent: str, keys: tuple[str, ...]) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "reachctl"
            fake.write_text(self.FAKE_REACHCTL, encoding="utf-8")
            fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
            env = {"PATH": f"{tmp}:/usr/bin:/bin", "HOME": tmp, "AGENT": agent}
            env.update({name: self.DUMMY_KEY for name in keys})
            return subprocess.run(
                ["bash", "-c", _probe_step_script()], env=env, capture_output=True, text=True, check=False
            )

    def test_working_key_passes_and_each_key_is_named(self) -> None:
        proc = self._run("codex", ("OPENAI_API_KEY", "ANTHROPIC_API_KEY"))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("AI key OPENAI_API_KEY: working", proc.stdout)
        self.assertIn("AI key ANTHROPIC_API_KEY: credit_exhausted", proc.stdout)
        self.assertIn("Working AI keys: OPENAI_API_KEY", proc.stdout)
        self.assertNotIn("not-a-key", proc.stdout + proc.stderr)

    def test_out_of_credit_key_fails_before_the_scan(self) -> None:
        proc = self._run("claude", ("OPENAI_API_KEY", "ANTHROPIC_API_KEY"))
        self.assertEqual(proc.returncode, 2)
        self.assertIn("agent=claude needs ANTHROPIC_API_KEY, and it is credit_exhausted", proc.stdout)
        self.assertNotIn("not-a-key", proc.stdout + proc.stderr)

    def test_missing_key_fails_by_name(self) -> None:
        proc = self._run("codex", ())
        self.assertEqual(proc.returncode, 2)
        self.assertIn("agent=codex needs OPENAI_API_KEY, and it is not-set", proc.stdout)

    def test_callers_pass_the_agent_only_when_the_run_uses_ai(self) -> None:
        gate = "(env.REACHABLE_REQUIRE_AI == 'true' || env.REACHABLE_REMEDIATE_ENABLED == 'true') && env.REACHABLE_AGENT"
        self.assertIn(gate, WORKFLOW)
        self.assertIn(gate, ROOT_ACTION)


class RemediationCoreAgentLogAndStopTests(unittest.TestCase):
    """B3: the coding agent echoes its input, so its output must stay out of the
    (public) job log. B4: the batch loop stops on reachctl's exit code once the
    rescan leaves nothing actionable. The scenarios run in
    scripts/test-remediation-core-sanitizers.sh against a fake reachctl/agent."""

    def test_core_runs_the_private_log_and_stop_scenarios(self) -> None:
        proc = subprocess.run(
            ["bash", str(ROOT / "scripts" / "test-remediation-core-sanitizers.sh")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("remediation-core sanitizer smoke ok (13 cases)", proc.stdout)

    def test_agent_output_goes_to_the_private_log_only(self) -> None:
        self.assertIn('agent_log_dir="${REACHABLE_AGENT_LOG_DIR:-.reachable/private-agent-logs}"', REMEDIATION_CORE)
        self.assertIn('> "$agent_log" 2>&1 || agent_status=$?', REMEDIATION_CORE)
        self.assertIn('exit "$agent_status"', REMEDIATION_CORE)
        action = (ROOT / "actions" / "remediation-core" / "action.yml").read_text(encoding="utf-8")
        self.assertIn('export REACHABLE_SANITIZE_AGENT_LOG_PY="$toolkit_root/scripts/sanitize-agent-log.py"', action)

    def test_finalize_runs_after_the_final_proof_scan_and_keeps_the_export_private(self) -> None:
        """Change set 2026-12-19 G2: the outcomes are written after the proof scan, pass or fail;
        dispositions.json goes with the artifacts, the private export never does on a public repo."""
        proof = WORKFLOW.index("      - name: Final proof scan\n")
        finalize = WORKFLOW.index("      - name: Record finding outcomes\n")
        upload = WORKFLOW.index("      - name: Upload Reachable artifacts\n")
        self.assertLess(proof, finalize)
        self.assertLess(finalize, upload)
        step = WORKFLOW[finalize:WORKFLOW.index("\n      - name:", finalize + 1)]
        self.assertIn("steps.final-proof-scan.outcome == 'success' || steps.final-proof-scan.outcome == 'failure'", step)
        self.assertIn("--finalize-ci", step)
        self.assertIn('--run-id="${REACHABLE_REMEDIATION_RUN_ID}"', step)
        self.assertIn('REACHABLE_REMEDIATION_RUN_ID="${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT:-1}"', step)
        self.assertIn("--output-dir=.reachable/ci-artifacts", step)
        self.assertIn("--private-export=.reachable/private-outcomes/outcomes.json", step)
        self.assertNotIn("ci-artifacts", step.split("--private-export=", 1)[1].splitlines()[0])
        private = WORKFLOW[WORKFLOW.index("      - name: Upload private outcome export\n"):]
        private = private[: private.index("\n      - name:", 1)]
        self.assertIn("github.event.repository.private == true", private)
        self.assertIn("\n            .reachable/private-outcomes/outcomes.json\n", private)

    @staticmethod
    def _build_step_script() -> str:
        start = WORKFLOW.index("      - name: Build the fixed app\n")
        step = WORKFLOW[start : WORKFLOW.index("\n      - name:", start + 1)]
        body = step.split("        run: |\n", 1)[1]
        return textwrap.dedent(body)

    def _run_build_step(
        self, files: dict[str, str], script: str | None = None
    ) -> tuple[subprocess.CompletedProcess[str], dict[str, str], Path]:
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", str(tmp)], check=False))
        git = ["git", "-c", "user.email=t@example.invalid", "-c", "user.name=t", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", "init", "-q", str(tmp)], check=True)
        (tmp / "README").write_text("base\n", encoding="utf-8")
        subprocess.run([*git, "-C", str(tmp), "add", "README"], check=True)
        subprocess.run([*git, "-C", str(tmp), "commit", "-q", "-m", "base"], check=True)
        sha = subprocess.run(["git", "-C", str(tmp), "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
        for name, text in files.items():
            (tmp / name).write_text(text, encoding="utf-8")
        subprocess.run([*git, "-C", str(tmp), "add", *files], check=True)
        output = tmp / "github_output"
        output.write_text("", encoding="utf-8")
        proc = subprocess.run(
            ["bash", "-c", script if script is not None else self._build_step_script()],
            cwd=tmp,
            env={"PATH": "/usr/bin:/bin:/opt/homebrew/bin", "REACHABLE_CHECKOUT_SHA": sha, "GITHUB_OUTPUT": str(output)},
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
        outputs = dict(line.split("=", 1) for line in output.read_text(encoding="utf-8").splitlines() if "=" in line)
        return proc, outputs, tmp

    def test_a_failed_build_is_handed_on_privately_and_never_skips_the_proof_scan(self) -> None:
        """REMEDIATION-ACCEPTANCE-CONTRACT.md revision 2026-12-19 item 6: the build runs in CI only and
        comes in through --finalize-ci. A failed build must reach the proof scan and the outcome record
        as a status; the customer's build log stays private (never printed, never in the public artifacts)."""
        marker = "AKIAFAKEBUILDLOGMARKER"
        proc, outputs, tmp = self._run_build_step({"app.py": f'key = "{marker}"\ndef broken(:\n'})
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(outputs.get("build_status"), "failed", outputs)
        self.assertNotIn(marker, proc.stdout + proc.stderr)
        self.assertNotIn("def broken", proc.stdout + proc.stderr)
        log = outputs["build_log"]
        self.assertNotIn("ci-artifacts", log)
        self.assertTrue((tmp / log).is_file())
        self.assertFalse((tmp / ".reachable" / "ci-artifacts" / "build.log").exists())
        # The job still fails on the broken build, after the outcomes and before any push.
        record = WORKFLOW.index("      - name: Record finding outcomes\n")
        stop = WORKFLOW.index("      - name: Stop on a broken build\n")
        self.assertLess(record, stop)
        self.assertLess(stop, WORKFLOW.index("      - name: Push remediation branch\n"))
        gate = WORKFLOW[stop : WORKFLOW.index("\n      - name:", stop + 1)]
        self.assertIn("steps.build-fixed-app.outputs.build_status == 'failed'", gate)
        self.assertIn("exit 1", gate)
        finalize = WORKFLOW[record : WORKFLOW.index("\n      - name:", record + 1)]
        self.assertIn("steps.build-fixed-app.outputs.build_status", finalize)

    def test_no_build_is_unverifiable_never_passed(self) -> None:
        proc, outputs, _ = self._run_build_step({"notes.txt": "no code\n"})
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(outputs.get("build_status"), "", outputs)
        self.assertIn("unverifiable", proc.stdout)
        self.assertNotIn("build_status=passed", "\n".join(f"{k}={v}" for k, v in outputs.items()))
        self.assertNotIn(" passed\n", proc.stdout)
        self.assertNotIn("build: ok", proc.stdout)

    @staticmethod
    def _action_build_script() -> str:
        """The Marketplace action's build step, as the runner executes it (action_path = this repo)."""
        start = ROOT_ACTION.index("    - name: Build the fixed app\n")
        step = ROOT_ACTION[start : ROOT_ACTION.index("\n    - name:", start + 1)]
        run = step.split("      run: ", 1)[1].splitlines()[0]
        return run.replace("${{ github.action_path }}", str(ROOT))

    def test_the_marketplace_action_builds_privately_and_hands_the_status_on(self) -> None:
        """REMEDIATION-ACCEPTANCE-CONTRACT.md revision 2026-12-19 item 6, Marketplace path (root action.yml):
        the build runs in CI, its log stays private, a failed build reaches the proof scan and the
        outcome record as a status, and the job fails before any push."""
        marker = "AKIAFAKEBUILDLOGMARKER"
        proc, outputs, tmp = self._run_build_step(
            {"app.py": f'key = "{marker}"\ndef broken(:\n'}, script=self._action_build_script()
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(outputs.get("build_status"), "failed", outputs)
        self.assertNotIn(marker, proc.stdout + proc.stderr)
        self.assertNotIn("def broken", proc.stdout + proc.stderr)
        self.assertNotIn("ci-artifacts", outputs["build_log"])
        self.assertTrue((tmp / outputs["build_log"]).is_file())
        proc, outputs, _ = self._run_build_step({"app.py": "ok = 1\n"}, script=self._action_build_script())
        self.assertEqual((proc.returncode, outputs.get("build_status")), (0, "passed"), proc.stdout + proc.stderr)
        proc, outputs, _ = self._run_build_step({"notes.txt": "no code\n"}, script=self._action_build_script())
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(outputs.get("build_status"), "", outputs)
        self.assertIn("unverifiable", proc.stdout)
        build = ROOT_ACTION.index("    - name: Build the fixed app\n")
        proof = ROOT_ACTION.index("    - name: Final proof scan\n")
        record = ROOT_ACTION.index("    - name: Record finding outcomes\n")
        stop = ROOT_ACTION.index("    - name: Stop on a broken build\n")
        self.assertLess(build, proof)
        self.assertLess(record, stop)
        self.assertLess(stop, ROOT_ACTION.index("    - name: Push remediation branch\n"))
        gate = ROOT_ACTION[stop : ROOT_ACTION.index("\n    - name:", stop + 1)]
        self.assertIn("steps.build-fixed-app.outputs.build_status == 'failed'", gate)
        finalize = ROOT_ACTION[record : ROOT_ACTION.index("\n    - name:", record + 1)]
        self.assertIn("steps.build-fixed-app.outputs.build_status", finalize)

    def test_the_workflow_and_the_action_build_with_one_body(self) -> None:
        script = (ROOT / "scripts" / "build-fixed-app.sh").read_text(encoding="utf-8")
        body = script.split("# --- shared body (keep identical to the workflow's build step) ---\n", 1)[1]
        body = body.split("# --- end shared body ---", 1)[0]
        self.assertIn(body, self._build_step_script())

    def test_the_marketplace_action_finalizes_the_same_way(self) -> None:
        action = (ROOT / "action.yml").read_text(encoding="utf-8")
        proof = action.index("    - name: Final proof scan\n")
        finalize = action.index("    - name: Record finding outcomes\n")
        self.assertLess(proof, finalize)
        self.assertLess(finalize, action.index("    - name: Upload Reachable artifacts\n"))
        self.assertIn("--private-export=.reachable/private-outcomes/outcomes.json", action)
        self.assertIn("github.event.repository.private == true", action)

    @staticmethod
    def _record_step_script(text: str, indent: str) -> str:
        start = text.index(f"{indent}- name: Record finding outcomes\n")
        step = text[start : text.index(f"\n{indent}- name:", start + 1)]
        return textwrap.dedent(step.split(f"{indent}  run: |\n", 1)[1])

    def _run_record_step(self, script: str, *, status: str, log: str, reachctl_exit: int) -> tuple[int, list[str], str]:
        """Run the record step with a stub reachctl that records its argv and exits as told."""
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", str(tmp)], check=False))
        stub = tmp / "bin" / "reachctl"
        stub.parent.mkdir()
        stub.write_text(f'#!/bin/bash\nprintf "%s\\n" "$@" > "{tmp}/argv"\nexit {reachctl_exit}\n', encoding="utf-8")
        stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
        summary = tmp / "summary"
        summary.write_text("", encoding="utf-8")
        proc = subprocess.run(
            ["bash", "-c", script],
            cwd=tmp,
            env={"PATH": f"{stub.parent}:/usr/bin:/bin:/opt/homebrew/bin", "GITHUB_RUN_ID": "1",
                 "GITHUB_OUTPUT": str(tmp / "output"),
                 "GITHUB_STEP_SUMMARY": str(summary), "REACHABLE_BUILD_STATUS": status, "REACHABLE_BUILD_LOG": log},
            capture_output=True, text=True, timeout=60, check=False,
        )
        argv = (tmp / "argv").read_text(encoding="utf-8").splitlines() if (tmp / "argv").exists() else []
        self.record_output = (tmp / "output").read_text(encoding="utf-8") if (tmp / "output").exists() else ""
        return proc.returncode, argv, proc.stdout + proc.stderr + summary.read_text(encoding="utf-8")

    def test_the_record_step_hands_the_build_status_on_and_treats_exit_9_as_recorded(self) -> None:
        """REMEDIATION-ACCEPTANCE-CONTRACT.md revision 2026-12-19 item 6: the build status and log reach
        `reachctl remediate --finalize-ci`; exit 9 (incomplete) is recorded, not a crash; any other
        non-zero exit fails the step. Both the reusable workflow and the Marketplace action."""
        for name, script in (
            ("workflow", self._record_step_script(WORKFLOW, "      ")),
            ("action", self._record_step_script(ROOT_ACTION, "    ")),
        ):
            with self.subTest(name):
                rc, argv, out = self._run_record_step(script, status="failed", log="/tmp/b.log", reachctl_exit=9)
                self.assertEqual(rc, 0, out)
                self.assertIn("--build-status=failed", argv)
                self.assertIn("--build-log=/tmp/b.log", argv)
                self.assertIn("incomplete, recorded", out)
                self.assertEqual(self.record_output, "remediation_outcome=incomplete\n")
                rc, argv, out = self._run_record_step(script, status="passed", log="", reachctl_exit=0)
                self.assertEqual(rc, 0, out)
                self.assertEqual(self.record_output, "")
                self.assertIn("--build-status=passed", argv)
                self.assertFalse([a for a in argv if a.startswith("--build-log")], argv)
                rc, argv, out = self._run_record_step(script, status="", log="", reachctl_exit=0)
                self.assertEqual(rc, 0, out)
                self.assertFalse([a for a in argv if a.startswith("--build-")], argv)
                rc, _, out = self._run_record_step(script, status="passed", log="", reachctl_exit=3)
                self.assertEqual(rc, 3, out)
                self.assertNotIn("incomplete, recorded", out)

    def test_the_upload_and_the_broken_build_stop_run_whatever_the_record_step_did(self) -> None:
        for text, indent in ((WORKFLOW, "      "), (ROOT_ACTION, "    ")):
            for name in ("Upload private build log", "Stop on a broken build"):
                start = text.index(f"{indent}- name: {name}\n")
                step = text[start : text.index(f"\n{indent}- name:", start + 1)]
                self.assertIn("if: ${{ !cancelled() &&", step)

    def test_unfinished_remediation_fails_the_run_before_any_push(self) -> None:
        """Contract revision 2026-12-19 item 3: exit 9 fails the run even when the proof scan is green."""
        for text, indent in ((WORKFLOW, "      "), (ROOT_ACTION, "    ")):
            step = _step_named(text, indent, "Stop on unfinished remediation")
            self.assertIn("steps.record-outcomes.outputs.remediation_outcome == 'incomplete'", step)
            self.assertIn(f"{indent}  id: record-outcomes\n", _step_named(text, indent, "Record finding outcomes"))
            proc = subprocess.run(["bash", "-c", _step_script(step, indent)], capture_output=True, text=True, check=False)
            self.assertEqual(proc.returncode, 9)
            stop = text.index("- name: Stop on unfinished remediation\n")
            self.assertLess(text.index("- name: Record finding outcomes\n"), stop)
            self.assertLess(stop, text.index("- name: Push remediation branch\n"))

    def test_the_record_step_runs_after_each_batch_on_the_private_log(self) -> None:
        self.assertIn('--record-agent-output="$agent_log" --run-id="$run_id"', REMEDIATION_CORE)
        self.assertIn('REACHABLE_REMEDIATION_RUN_ID="$ci_run_id"', REMEDIATION_CORE)

    def test_rescan_gates_on_reachctl_exit_code(self) -> None:
        self.assertIn("--fail-on any", REMEDIATION_CORE)
        self.assertIn('case "$rescan_status" in', REMEDIATION_CORE)
        self.assertNotIn("ACTION REQUIRED   ", REMEDIATION_CORE)



def _trim_step(step: str) -> str:
    """Drop the comment block that introduces the NEXT step (it sits at step indent, before its `- name:`)."""
    lines = step.rstrip("\n").split("\n")
    while lines and (not lines[-1].strip() or lines[-1].lstrip().startswith("#")):
        lines.pop()
    return "\n".join(lines) + "\n"


def _steps_between(text: str, indent: str, first: str, last: str) -> list[str]:
    """The steps of a workflow/action text strictly between the steps named `first` and `last`."""
    start = text.index(f"{indent}- name: {first}\n")
    end = text.index(f"{indent}- name: {last}\n")
    chunks = text[start:end].split(f"\n{indent}- name: ")[1:]
    return [_trim_step(f"{indent}- name: {c}") for c in chunks]


def _step_named(text: str, indent: str, name: str) -> str:
    start = text.index(f"{indent}- name: {name}\n")
    return _trim_step(text[start : text.index(f"\n{indent}- name:", start + 1)])


def _step_script(step: str, indent: str) -> str:
    """The bash the runner executes for a step: the inline `run: |` body, or the action's script file."""
    if f"{indent}  run: |\n" in step:
        return textwrap.dedent(step.split(f"{indent}  run: |\n", 1)[1])
    line = step.split(f"{indent}  run: ", 1)[1].splitlines()[0]
    return line.replace("${{ github.action_path }}", str(ROOT))


def _step_text_with_files(step: str) -> str:
    """The step plus the body of any repo script it runs, so a step is judged by what it executes."""
    text = step
    for name in ("build-fixed-app.sh", "keep-remediation-patch.sh"):
        if f"scripts/{name}" in step:
            text += (ROOT / "scripts" / name).read_text(encoding="utf-8")
    return text


class FailedProofKeepsTheRecordTests(unittest.TestCase):
    """Go run 50543937142 (2026-12-19, DEMO-PROOF-go-2026-12-20.md blocker 1/2): the final proof scan
    failed, the push was skipped, and the fix commit 67695b6 existed only on the runner: no patch, no
    repo.db. Rule: a failed or incomplete run always uploads the agent's code as a patch (every repo:
    it is the repo's own code), the outcome record (dispositions.json; the private export from private
    repos only) and repo.db (private repos only, as the private export); it never pushes and never
    opens a PR; if the patch cannot be made, the step fails by name."""

    LANES = (("workflow", WORKFLOW, "      "), ("action", ROOT_ACTION, "    "))
    GIT = ["git", "-c", "user.email=t@example.invalid", "-c", "user.name=t", "-c", "commit.gpgsign=false"]

    def _scratch_repo(self) -> tuple[Path, str]:
        """A repo whose remediation branch carries the agent's commit, as remediation-core leaves it."""
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", str(tmp)], check=False))
        repo = tmp / "repo"
        subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
        (repo / "handler.py").write_text("def handler(q):\n    return run(q)\n", encoding="utf-8")
        subprocess.run([*self.GIT, "-C", str(repo), "add", "handler.py"], check=True)
        subprocess.run([*self.GIT, "-C", str(repo), "commit", "-q", "-m", "base"], check=True)
        base = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
        subprocess.run(["git", "-C", str(repo), "switch", "-q", "-c", "reachable-remediate-x"], check=True)
        (repo / "handler.py").write_text("def handler(q):\n    return run(escape_query(q))\n", encoding="utf-8")
        (repo / "sanitize.py").write_text("def escape_query(q):\n    return q.replace(\"'\", \"''\")\n", encoding="utf-8")
        subprocess.run([*self.GIT, "-C", str(repo), "add", "handler.py", "sanitize.py"], check=True)
        subprocess.run([*self.GIT, "-C", str(repo), "commit", "-q", "-m", "fix: reachable remediation"], check=True)
        return repo, base

    @staticmethod
    def _run(script: str, cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", "-c", script], cwd=cwd, capture_output=True, text=True, timeout=300, check=False,
            env={"PATH": "/usr/bin:/bin:/opt/homebrew/bin", **env},
        )

    def test_a_failed_proof_scan_still_leaves_the_remediation_patch_for_upload(self) -> None:
        for lane, text, indent in self.LANES:
            with self.subTest(lane):
                repo, base = self._scratch_repo()
                out = repo.parent / "github_output"
                out.write_text("", encoding="utf-8")
                env = {"REACHABLE_CHECKOUT_SHA": base, "REACHABLE_REMEDIATION_COMMITTED": "true", "GITHUB_OUTPUT": str(out)}
                # Every step the runner reaches after the remediation and before the proof scan,
                # that keeps the patch. None on the Marketplace action before this fix.
                keepers = [
                    s for s in _steps_between(text, indent, "Remediate and verify", "Final proof scan")
                    if "remediation.patch" in _step_text_with_files(s)
                ]
                self.assertTrue(keepers, f"{lane}: no step keeps remediation.patch between the remediation and the proof scan")
                for step in keepers:
                    self.assertIn("always()", step.split(f"{indent}  if: ", 1)[1].splitlines()[0], f"{lane}: {step.splitlines()[0]}")
                    proc = self._run(_step_script(step, indent), repo, env)
                    self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                # The final proof scan fails (reachctl --fail-on exit 2), as in run 50543937142.
                stub = repo.parent / "bin" / "reachctl"
                stub.parent.mkdir()
                stub.write_text("#!/bin/bash\necho 'ACTION REQUIRED 4'\nexit 2\n", encoding="utf-8")
                stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
                proof = _step_script(_step_named(text, indent, "Final proof scan"), indent).replace("${{ inputs.target_branch }}", "main")
                proc = self._run(proof, repo, {
                    "PATH": f"{stub.parent}:/usr/bin:/bin:/opt/homebrew/bin", "REACHABLE_TARGET_BRANCH": "main",
                    "REACHABLE_REMEDIATION_BRANCH": "reachable-remediate-x", "REACHABLE_PUBLISH_CLOUD": "false",
                    "REACHABLE_PROOF_FAIL_ON": "any", "GITHUB_RUN_ID": "1",
                    # Non-empty, so the step's arrays are set under macOS bash 3.2 `set -u` (the runner has bash 5).
                    "REACHABLE_LLM_PROVIDER": "openai", "REACHABLE_SCAN_EXTRA_FLAGS": "--no-color",
                })
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                patch = repo / ".reachable" / "ci-artifacts" / "remediation.patch"
                self.assertTrue(patch.is_file(), f"{lane}: {patch} missing after a failed proof scan")
                diff = patch.read_text(encoding="utf-8")
                self.assertIn("+    return run(escape_query(q))", diff)
                self.assertIn("-    return run(q)", diff)
                self.assertIn("diff --git a/sanitize.py b/sanitize.py", diff)
                # The patch rebuilds the agent's code on the baseline: a reviewer can read and apply it.
                check = repo.parent / "check"
                subprocess.run(["git", "clone", "-q", str(repo), str(check)], check=True)
                subprocess.run(["git", "-C", str(check), "checkout", "-q", base], check=True)
                applied = subprocess.run(["git", "-C", str(check), "apply", "--check", str(patch)], capture_output=True, text=True, check=False)
                self.assertEqual(applied.returncode, 0, applied.stderr)
                # The patch rides in the artifact that is uploaded on every run, pass or fail.
                upload = _step_named(text, indent, "Upload Reachable artifacts")
                self.assertIn("always()", upload)
                self.assertIn("path: .reachable/ci-artifacts/**", upload)
                # A failed proof scan still pushes nothing and opens no PR: the push runs only on success.
                push_if = _step_named(text, indent, "Push remediation branch").split(f"{indent}  if: ", 1)[1].splitlines()[0]
                for word in ("always()", "!cancelled()", "failure()"):
                    self.assertNotIn(word, push_if)
                self.assertIn("env.REACHABLE_BRANCH_PUSHED == 'true'", _step_named(text, indent, "Open remediation PR"))

    def test_the_patch_step_fails_by_name_when_no_patch_can_be_made(self) -> None:
        for lane, text, indent in self.LANES:
            with self.subTest(lane):
                script = _step_script(_step_named(text, indent, "Keep the remediation patch"), indent)
                repo, base = self._scratch_repo()
                proc = self._run(script, repo, {"REACHABLE_REMEDIATION_COMMITTED": "true"})
                self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
                self.assertIn("Keep the remediation patch: REACHABLE_CHECKOUT_SHA is empty", proc.stderr)
                proc = self._run(script, repo, {"REACHABLE_CHECKOUT_SHA": "0" * 40, "REACHABLE_REMEDIATION_COMMITTED": "true"})
                self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
                self.assertIn("Keep the remediation patch: git diff against 000000000000 failed", proc.stderr)
                head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
                proc = self._run(script, repo, {"REACHABLE_CHECKOUT_SHA": head, "REACHABLE_REMEDIATION_COMMITTED": "true"})
                self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
                self.assertIn("the remediation commit exists but the patch", proc.stderr)
                # Runs whenever the remediation ran, even when it failed.
                self.assertIn("steps.remediate.outcome == 'failure'", _step_named(text, indent, "Keep the remediation patch"))
                self.assertIn(f"{indent}  id: remediate\n", _step_named(text, indent, "Remediate and verify"))
                # The baseline the patch is diffed against is recorded where the branch is made.
                self.assertIn('echo "REACHABLE_CHECKOUT_SHA=$(git rev-parse HEAD)" >> "$GITHUB_ENV"', _step_named(text, indent, "Create remediation branch"))

    def test_the_workflow_and_the_action_keep_the_patch_with_one_body(self) -> None:
        script = (ROOT / "scripts" / "keep-remediation-patch.sh").read_text(encoding="utf-8")
        body = script.split("# --- shared body (keep identical to the workflow's patch step) ---\n", 1)[1]
        body = body.split("# --- end shared body ---", 1)[0]
        self.assertIn(body, _step_script(_step_named(WORKFLOW, "      ", "Keep the remediation patch"), "      "))

    def test_a_failed_proof_scan_keeps_repo_db_for_the_private_record_only(self) -> None:
        for lane, text, indent in self.LANES:
            with self.subTest(lane):
                keepers = [
                    s for s in _steps_between(text, indent, "Record finding outcomes", "Upload private outcome export")
                    if "repo.db" in s
                ]
                self.assertTrue(keepers, f"{lane}: no step keeps repo.db after the outcome record")
                self.assertEqual(len(keepers), 1)
                step = keepers[0]
                step_if = step.split(f"{indent}  if: ", 1)[1].splitlines()[0]
                self.assertIn("github.event.repository.private == true", step_if)
                self.assertIn("steps.remediate.outcome == 'failure'", step_if)
                self.assertNotIn("final-proof-scan.outcome == 'success'", step_if)
                tmp = Path(tempfile.mkdtemp())
                self.addCleanup(lambda: subprocess.run(["rm", "-rf", str(tmp)], check=False))
                db = tmp / "home" / "scans" / "r" / "repo.db"
                db.parent.mkdir(parents=True)
                db.write_bytes(b"SQLite format 3\x00scratch")
                work = tmp / "work"
                work.mkdir()
                stub = tmp / "bin" / "python"
                stub.parent.mkdir()
                stub.write_text(f'#!/bin/bash\n[ "$1" = -c ] && [[ "$2" == *find_latest_repo_db* ]] || exit 64\necho "{db}"\n', encoding="utf-8")
                stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
                proc = self._run(_step_script(step, indent), work, {"PATH": f"{stub.parent}:/usr/bin:/bin:/opt/homebrew/bin"})
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                kept = work / ".reachable" / "private-outcomes" / "repo.db"
                self.assertEqual(kept.read_bytes(), db.read_bytes())
                self.assertFalse((work / ".reachable" / "ci-artifacts").exists())
                # No repo.db: the step fails by name, never a silent skip.
                stub.write_text("#!/bin/bash\necho 'FileNotFoundError: no repo.db found' >&2\nexit 1\n", encoding="utf-8")
                proc = self._run(_step_script(step, indent), tmp / "work", {"PATH": f"{stub.parent}:/usr/bin:/bin:/opt/homebrew/bin"})
                self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
                self.assertIn("Keep repo.db: find_latest_repo_db found no repo.db", proc.stderr)
                # Uploaded with the private export, from private repos only, and a missing upload fails.
                upload = _step_named(text, indent, "Upload private outcome export")
                self.assertIn("github.event.repository.private == true", upload)
                self.assertIn(".reachable/private-outcomes/repo.db", upload)
                self.assertIn(".reachable/private-outcomes/outcomes.json", upload)
                self.assertIn("if-no-files-found: error", upload)
                self.assertIn("steps.record-outcomes.outcome == 'success'", upload)
                self.assertNotIn("repo.db", _step_named(text, indent, "Upload Reachable artifacts").replace("copilot", ""))

class PagesPublishTests(unittest.TestCase):
    """A failed run must never replace the last good public proof page; its
    report still goes to the run's artifacts."""

    def _step_if(self, name: str) -> str:
        step = WORKFLOW[WORKFLOW.index(f"      - name: {name}\n"):]
        step = step[: step.index("\n      - name:", 1)] if "\n      - name:" in step[1:] else step
        for line in step.splitlines():
            if line.strip().startswith("if:"):
                return line.strip()
        self.fail(f"step {name!r} has no if:")

    def test_pages_steps_run_only_on_success(self) -> None:
        for name in ("Configure Pages", "Upload Pages artifact", "Deploy Pages"):
            with self.subTest(step=name):
                cond = self._step_if(name)
                self.assertIn("success() && inputs.publish_report", cond)
                self.assertNotIn("always()", cond)

    def test_artifact_upload_still_runs_on_failure(self) -> None:
        self.assertEqual(self._step_if("Upload Reachable artifacts"), "if: always()")


def _push_step_script(text: str) -> str:
    """The `run:` body of a "Push remediation branch" step, dedented as the runner sees it."""
    step = text[text.index("- name: Push remediation branch"):]
    body = step[step.index("run: |\n") + len("run: |\n"):]
    body = body[: body.index("\n\n")] + "\n"
    return textwrap.dedent(body)


class PushRemediationBranchTests(unittest.TestCase):
    """The base branch can move while the run works (reach-testbed-github-go run
    49933256895: main gained a workflow-file commit, and GitHub refused the
    GITHUB_TOKEN push of a branch cut from the old main). The push step replays
    the remediation commit on the current base, fails by name on a conflict, and
    refuses a branch that changes .github/workflows/."""

    def _git(self, cwd: Path, *args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
        ).stdout.strip()

    def _commit(self, cwd: Path, files: dict[str, str], message: str) -> None:
        for name, content in files.items():
            path = cwd / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        self._git(cwd, "add", "-A")
        self._git(cwd, "commit", "-qm", message)

    def _scenario(self, base_change: dict[str, str] | None, fix: dict[str, str]):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(subprocess.run, ["rm", "-rf", str(tmp)], check=False)
        origin, seed, work = tmp / "origin.git", tmp / "seed", tmp / "work"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
        subprocess.run(["git", "clone", "-q", f"file://{origin}", str(seed)], check=True, capture_output=True)
        self._git(seed, "config", "user.name", "t")
        self._git(seed, "config", "user.email", "t@example.com")
        self._commit(seed, {"app.go": "package app\n", ".github/workflows/ci.yml": "uses: kit@v1.2.0\n"}, "initial")
        self._git(seed, "push", "-q", "origin", "HEAD:main")
        # The run: a depth-1 checkout, then the remediation commit on a new branch.
        subprocess.run(["git", "clone", "-q", "--depth=1", "-b", "main", f"file://{origin}", str(work)], check=True, capture_output=True)
        self._git(work, "config", "user.name", "reachable-remediation-bot")
        self._git(work, "config", "user.email", "bot@example.com")
        self._git(work, "switch", "-qc", "reachable-remediate-test")
        self._commit(work, fix, "fix: reachable remediation")
        if base_change is not None:
            # Main moves while the run works.
            self._commit(seed, base_change, "ci: bump toolkit")
            self._git(seed, "push", "-q", "origin", "HEAD:main")
        env_file = tmp / "github_env"
        env = {
            "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
            "HOME": str(tmp),
            "GITHUB_ENV": str(env_file),
            "REACHABLE_REMEDIATION_COMMITTED": "true",
            "REACHABLE_REMEDIATION_BRANCH": "reachable-remediate-test",
            "REACHABLE_BASE_BRANCH": "main",
        }
        proc = subprocess.run(
            ["bash", "-c", _push_step_script(WORKFLOW)], cwd=work, env=env, capture_output=True, text=True, check=False
        )
        return proc, origin, seed, env_file

    def test_both_entrypoints_run_the_same_push_step(self) -> None:
        self.assertEqual(_push_step_script(WORKFLOW), _push_step_script(ROOT_ACTION))
        self.assertIn("REACHABLE_BASE_BRANCH: ${{ inputs.target_branch }}", WORKFLOW)
        self.assertIn("REACHABLE_BASE_BRANCH: ${{ env.REACHABLE_TARGET_BRANCH }}", ROOT_ACTION)

    def test_base_moved_with_a_workflow_change_rebases_and_pushes(self) -> None:
        proc, origin, seed, env_file = self._scenario(
            {".github/workflows/ci.yml": "uses: kit@v1.2.1\n"}, {"app.go": "package app // fixed\n"}
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("Base branch main moved during the run", proc.stdout)
        main_sha = self._git(origin, "rev-parse", "main")
        self.assertEqual(self._git(origin, "rev-parse", "reachable-remediate-test~1"), main_sha)
        self.assertEqual(self._git(origin, "diff", "--name-only", "main", "reachable-remediate-test"), "app.go")
        self.assertIn("REACHABLE_BRANCH_PUSHED=true", env_file.read_text(encoding="utf-8"))

    def test_base_unchanged_pushes_without_rebase(self) -> None:
        proc, origin, _, _ = self._scenario(None, {"app.go": "package app // fixed\n"})
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertNotIn("moved during the run", proc.stdout)
        self.assertEqual(self._git(origin, "diff", "--name-only", "main", "reachable-remediate-test"), "app.go")

    def test_conflict_with_the_moved_base_fails_by_name(self) -> None:
        proc, origin, _, env_file = self._scenario(
            {"app.go": "package app // changed on main\n"}, {"app.go": "package app // fixed\n"}
        )
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn(
            "ERROR: base branch main moved during the run and the remediation commit conflicts with it in: app.go",
            proc.stderr,
        )
        self.assertNotIn("reachable-remediate-test", self._git(origin, "branch", "--list"))
        self.assertNotIn("REACHABLE_BRANCH_PUSHED=true", env_file.read_text(encoding="utf-8"))

    def test_a_branch_that_changes_workflow_files_is_refused_by_name(self) -> None:
        proc, origin, _, _ = self._scenario(None, {".github/workflows/ci.yml": "uses: kit@evil\n"})
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("ERROR: the remediation branch changes workflow files (.github/workflows/ci.yml)", proc.stderr)
        self.assertNotIn("reachable-remediate-test", self._git(origin, "branch", "--list"))


if __name__ == "__main__":
    unittest.main()


class ScanRoleStampTests(unittest.TestCase):
    """Every scan this kit spawns must say what it is.

    PUBLISH-BY-SCAN-ROLE-v15 §2.2: the loop stamps `scan_role` and
    `run_id` on every scan it spawns, and §5 forbids a `campaign_attempt`
    from publishing. Before this the per-batch rescan was held back by a
    hand-placed `--no-publish` at one call site, so the next rescan anyone
    added would have published a half-fixed tree by default.
    """

    #: Must match reachable/core/scan_roles.py::VALID_SCAN_ROLES. A value
    #: outside this set does not degrade quietly -- reachctl RAISES on an
    #: unrecognised role, so a typo here fails every customer scan.
    VALID_ROLES = frozenset(
        {"observation", "campaign_entry", "campaign_attempt", "campaign_final"}
    )

    def _stamped_roles(self, text: str) -> set[str]:
        import re

        return set(re.findall(r"REACHABLE_SCAN_ROLE=([A-Za-z_]+)", text))

    def test_every_stamped_role_is_one_reachctl_accepts(self) -> None:
        for name, text in (
            ("action.yml", ROOT_ACTION),
            ("auto-remediate.yml", WORKFLOW),
            ("remediation-core.sh", REMEDIATION_CORE),
        ):
            for role in self._stamped_roles(text):
                with self.subTest(file=name, role=role):
                    self.assertIn(
                        role,
                        self.VALID_ROLES,
                        f"{name} stamps {role!r}, which reachctl rejects -- "
                        f"every scan in this pipeline would fail",
                    )

    def test_the_per_batch_rescan_is_an_attempt_and_never_publishes(self) -> None:
        self.assertIn("REACHABLE_SCAN_ROLE=campaign_attempt", REMEDIATION_CORE)
        # Belt kept alongside the role: an older reachctl that predates
        # roles still honours the flag.
        self.assertIn("--no-publish", REMEDIATION_CORE)

    def test_the_baseline_is_an_entry_only_when_remediation_follows(self) -> None:
        """With remediate=false nothing is being fixed, so the baseline is
        a plain observation -- labelling it `campaign_entry` would open a
        campaign that never happens."""
        for name, text in (("action.yml", ROOT_ACTION), ("auto-remediate.yml", WORKFLOW)):
            with self.subTest(file=name):
                self.assertIn("REACHABLE_SCAN_ROLE=campaign_entry", text)
                self.assertIn("REACHABLE_SCAN_ROLE=observation", text)
                self.assertIn('if [ "${REACHABLE_REMEDIATE_ENABLED}" = "true" ]; then', text)

    def test_the_final_proof_scan_is_stamped_final(self) -> None:
        for name, text in (("action.yml", ROOT_ACTION), ("auto-remediate.yml", WORKFLOW)):
            with self.subTest(file=name):
                self.assertIn("REACHABLE_SCAN_ROLE=campaign_final", text)

    def test_the_campaign_carries_one_run_id(self) -> None:
        for name, text in (("action.yml", ROOT_ACTION), ("auto-remediate.yml", WORKFLOW)):
            with self.subTest(file=name):
                self.assertIn("REACHABLE_REMEDIATION_RUN_ID", text)

    def test_only_the_final_scan_can_publish(self) -> None:
        """Owner rule: nothing publishes during a remediation run; only the
        final proof scan, and only when publish_cloud is true."""
        for name, text in (("action.yml", ROOT_ACTION), ("auto-remediate.yml", WORKFLOW)):
            with self.subTest(file=name):
                # Remediation follows: baseline never publishes. No
                # remediation: the baseline is the only scan and publishes
                # when publish_cloud is true.
                self.assertIn("# Remediation follows: the baseline is never published.", text)
                self.assertIn("# No remediation: this baseline is the run's only and final scan", text)
                self.assertEqual(text.count("export REACHABLE_AUTO_PUBLISH=1"), 2)
                self.assertEqual(text.count("publish_args=(--no-publish)"), 3)
                self.assertEqual(text.count('"${publish_args[@]}"'), 2)
                self.assertNotIn('echo "REACHABLE_AUTO_PUBLISH=1"', text)
        self.assertRegex(WORKFLOW, r"publish_cloud:\n\s+type: boolean\n\s+default: false")
        self.assertRegex(ROOT_ACTION, r"publish_cloud:\n.*\n\s+required: false\n\s+default: \"false\"")

    def test_publishing_is_switched_on_explicitly_not_inferred(self) -> None:
        """reachctl no longer publishes from CI just because a key
        resolves -- a key on a build agent is not consent. The kit must
        set the switch ON, or every customer's uploads stop silently."""
        for name, text in (("action.yml", ROOT_ACTION), ("auto-remediate.yml", WORKFLOW)):
            with self.subTest(file=name):
                self.assertIn("REACHABLE_AUTO_PUBLISH=1", text)
                self.assertIn("REACHABLE_AUTO_PUBLISH=0", text)


class HardenedLaneEgressTests(unittest.TestCase):
    """The egress allowlist must follow the configured endpoint.

    The hardened example routes all traffic through an allowlist proxy.
    It named `sthenosec.com` literally, so a customer pointing reachctl
    at dev, staging or an air-gap mirror had their publish refused by
    their own proxy with a TCP_DENIED for a host they never typed --
    and the fix looked like "edit the allowlist", creating a second
    place the endpoint is configured.
    """

    HARDEN = (
        ROOT / "examples" / "hardened-scan" / ".github" / "workflows"
        / "harden-egress.sh"
    ).read_text(encoding="utf-8")
    HARDENED_WORKFLOW = (
        ROOT / "examples" / "hardened-scan" / ".github" / "workflows"
        / "reachable-hardened.yml"
    ).read_text(encoding="utf-8")

    def test_the_publish_host_is_derived_from_the_product_variable(self) -> None:
        """REACHABLE_ENDPOINT is what reachctl itself reads. Reading the
        same one keeps a single source of truth instead of adding a knob."""
        self.assertIn("REACHABLE_ENDPOINT", self.HARDEN)
        self.assertIn("reachable_endpoint_host", self.HARDEN)

    def test_the_derived_host_is_added_to_the_allowlist(self) -> None:
        self.assertIn('ALLOWED_HOSTS="${ALLOWED_HOSTS} ${cloud_host}"', self.HARDEN)

    def test_it_falls_back_to_the_production_default(self) -> None:
        """An unset endpoint must still allow production, or the default
        configuration breaks."""
        self.assertIn('${REACHABLE_ENDPOINT:-https://sthenosec.com}', self.HARDEN)

    def test_the_template_says_not_to_hand_edit_the_host(self) -> None:
        """Without this the obvious fix is to add a second host by hand,
        which is the drift the derivation removes."""
        self.assertIn("Do not edit this line to change where scans go", self.HARDENED_WORKFLOW)
        self.assertIn("reachctl doctor set reachable-endpoint", self.HARDENED_WORKFLOW)


class FinalOnlyRescanTests(unittest.TestCase):
    """G2 (change set 2026-12-19): the default rescan strategy is final_only, one
    final proof scan judges, and every scan in the job uses the entry scan's AI
    provider. Behaviour is proved in test-remediation-core-sanitizers.sh cases 6-7."""

    def test_default_strategy_is_final_only_everywhere(self) -> None:
        declared = WORKFLOW[WORKFLOW.index("      rescan_strategy:\n"):]
        declared = declared[: declared.index("\n      fail_on:")]
        self.assertIn("        default: final_only", declared)
        self.assertIn("  rescan_strategy:\n    description: Rescan after each batch or only once at the end.\n    required: false\n    default: final_only\n", ROOT_ACTION)
        self.assertIn('sanitize_token "${REACHABLE_RESCAN_STRATEGY-}" final_only', REMEDIATION_CORE)

    def test_each_batch_stays_available(self) -> None:
        self.assertIn("each_batch|final_only)", REMEDIATION_CORE)
        self.assertIn('"${REACHABLE_RESCAN_STRATEGY}" each_batch final_only', WORKFLOW)

    def test_every_scan_in_the_workflow_gets_the_entry_provider(self) -> None:
        for name in ("Baseline scan", "Final proof scan"):
            step = WORKFLOW[WORKFLOW.index(f"      - name: {name}"):]
            step = step[: step.index("\n      - name: ", 10)]
            self.assertIn('provider_args+=(--ai-provider "$REACHABLE_LLM_PROVIDER")', step, name)
            self.assertIn('"${provider_args[@]}"', step, name)


def _version_gate_script() -> str:
    step = SETUP_ACTION[SETUP_ACTION.index("    - name: Require the minimum reachctl version"):]
    body = step[step.index("      run: |\n") + len("      run: |\n"):]
    lines = []
    for line in body.splitlines():
        if line.strip() and not line.startswith("        "):
            break  # the run block ends at the first line indented less than it
        lines.append(line)
    return textwrap.dedent("\n".join(lines) + "\n")


class ReachctlVersionGateTests(unittest.TestCase):
    """The tag declares the oldest reachctl it works with and stops, naming the
    version to install, when the installed one is older. No skip."""

    def _run(self, version_output: str, minimum: str) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "reachctl"
            fake.write_text(
                "#!/usr/bin/env bash\n[ \"$*\" = version ] || exit 4\nprintf '%s\\n' \"$FAKE_VERSION_OUTPUT\"\n",
                encoding="utf-8",
            )
            fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
            env = {
                "PATH": f"{tmp}:/usr/bin:/bin",
                "HOME": tmp,
                "FAKE_VERSION_OUTPUT": version_output,
                "REACHABLE_MIN_REACHCTL_VERSION": minimum,
            }
            return subprocess.run(
                ["bash", "-c", _version_gate_script()], env=env, capture_output=True, text=True, check=False
            )

    def test_older_reachctl_stops_with_the_version_to_install(self) -> None:
        proc = self._run("venv bootstrap banner\nREACHABLE 1.0.0rc9\n\nPython: 3.12", "1.0.0rc10")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("install reachctl >= 1.0.0rc10", proc.stdout + proc.stderr)
        self.assertIn("1.0.0rc9", proc.stdout + proc.stderr)

    def test_same_or_newer_reachctl_passes(self) -> None:
        for installed in ("1.0.0rc10", "1.0.0", "1.0.1rc1", "1.1.0", "2.0.0+local.3"):
            proc = self._run(f"REACHABLE {installed}", "1.0.0rc10")
            self.assertEqual(proc.returncode, 0, installed + proc.stdout + proc.stderr)

    def test_prerelease_is_older_than_its_release(self) -> None:
        proc = self._run("REACHABLE 1.0.0rc12", "1.0.0")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("install reachctl >= 1.0.0", proc.stdout + proc.stderr)

    def test_unreadable_version_stops(self) -> None:
        proc = self._run("something else", "1.0.0rc10")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("install reachctl >= 1.0.0rc10", proc.stdout + proc.stderr)

    def test_the_minimum_is_declared_in_the_action_and_runs_on_both_installs(self) -> None:
        self.assertRegex(SETUP_ACTION, r"REACHABLE_MIN_REACHCTL_VERSION: \"\d+\.\d+\.\d+[^\"]*\"")
        step = SETUP_ACTION[SETUP_ACTION.index("    - name: Require the minimum reachctl version"):]
        step = step[: step.index("\n    - name: ", 10)]
        self.assertNotIn("if:", step)
