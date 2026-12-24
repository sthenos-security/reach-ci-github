#!/usr/bin/env bash
# Runs scripts/remediation-core.sh against a fake reachctl and a fake coding
# agent. Proves input sanitizing, that the agent's output (which echoes the
# private prompt) stays out of the job log, and that the batch loop stops on
# reachctl's own exit code once the rescan leaves nothing actionable.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
tmpdir="$(mktemp -d)"
trap 'rm -rf "$tmpdir"' EXIT

bin_dir="$tmpdir/bin"
mkdir -p "$bin_dir"
PROMPT_MARKER="PRIVATE-PROMPT-7f3a remediation instructions"

# Fake reachctl. Each bundle gets run id fake-run-N. The per-batch rescan exits
# 2 (findings remain) until scan number FAKE_CLEAN_AFTER_SCANS, then 0;
# FAKE_SCAN_EXIT forces an exit code (scan error).
cat > "$bin_dir/reachctl" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
case "${1:-}" in
  remediate)
    printf '%s\n' "$*" >> "$PWD/remediate-args.log"
    output_dir=""; cleanup=false; emit_prompt=false; run_id=""; record_log=""; build_log=""
    while [[ $# -gt 0 ]]; do
      case "$1" in
        --record-agent-output=*) record_log="${1#*=}"; shift ;;
        --run-id=*) run_id="${1#*=}"; shift ;;
        --output-dir) output_dir="${2:-}"; shift 2 ;;
        --cleanup) cleanup=true; shift ;;
        --build-log=*) build_log="${1#*=}"; shift ;;
        --emit-prompt) emit_prompt=true; shift ;;
        --run-id) run_id="${2:-}"; shift 2 ;;
        *) shift ;;
      esac
    done
    if [[ -n "$record_log" ]]; then
      # The record step reads the private log in place, for the dispatch just
      # issued, under the CI run id; it never prints the log.
      test -f "$record_log" || { echo "record step: no log at $record_log" >&2; exit 2; }
      test -n "${REACHABLE_REMEDIATION_RUN_ID:-}" || { echo "record step: no CI run id" >&2; exit 2; }
      printf 'record %s %s %s\n' "$run_id" "$record_log" "$REACHABLE_REMEDIATION_RUN_ID" >> "$PWD/record-args.log"
      echo "Recorded the agent's answer for dispatch ${run_id}: 0 verdict(s)"
      exit 0
    fi
    if [[ "$emit_prompt" == "true" ]]; then
      # The prompt is recomposed from the database by run id, on stdout.
      # Refuse an id never issued: a fake that answers any id would let the
      # core pass while parsing the wrong line.
      issued="$(cat "$PWD/.fake-bundles" 2>/dev/null || echo 0)"
      if [[ "$run_id" != "fake-run-${issued}" ]]; then
        echo "emit-prompt asked for unknown run id: $run_id" >&2
        exit 2
      fi
      if [[ -n "$build_log" && "${FAKE_OLD_REACHCTL:-}" != "1" ]]; then
        printf '# Reachable build repair\n%s\n' "$(cat "$build_log")"
        exit 0
      fi
      printf '%s\n' "$FAKE_PROMPT"
      exit 0
    fi
    if [[ "$output_dir" != ".reachable/remediation-bundle" ]]; then
      echo "missing expected --output-dir .reachable/remediation-bundle" >&2
      exit 2
    fi
    if [[ "$cleanup" == "true" ]]; then
      rm -rf "$output_dir"
      exit 0
    fi
    n=$(( $(cat "$PWD/.fake-bundles" 2>/dev/null || echo 0) + 1 ))
    echo "$n" > "$PWD/.fake-bundles"
    mkdir -p "$output_dir"
    printf '%s\n' "$FAKE_PROMPT" > "$output_dir/prompt.md"
    printf '{"selected_rule_count":14}\n' > "$output_dir/bundle.json"
    printf 'remediation bundle written\n  run id: fake-run-%s\n' "$n"
    ;;
  scan)
    printf '%s\n' "$*" >> "$PWD/scan-args.log"
    n=$(( $(cat "$PWD/.fake-scans" 2>/dev/null || echo 0) + 1 ))
    echo "$n" > "$PWD/.fake-scans"
    if [[ -n "${FAKE_SCAN_EXIT:-}" ]]; then
      exit "$FAKE_SCAN_EXIT"
    fi
    case " $* " in
      *" --fail-on any "*) ;;
      *) echo "rescan must gate with --fail-on any: $*" >&2; exit 9 ;;
    esac
    # The banner is printed either way; the core must not read it.
    if [[ "$n" -ge "${FAKE_CLEAN_AFTER_SCANS:-99}" ]]; then
      printf '  ACTION REQUIRED   0\n'
      exit 0
    fi
    printf '  ACTION REQUIRED   0\n'
    exit 2
    ;;
  *)
    echo "unexpected reachctl command: $*" >&2
    exit 2
    ;;
esac
SH
chmod +x "$bin_dir/reachctl"

# Fake coding agent: echoes its input the way codex does (a "user" block with
# the prompt), edits a file, and exits FAKE_AGENT_EXIT.
cat > "$bin_dir/fake-agent.sh" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
agent="${1:?agent required}"
prompt="${2:?prompt required}"
# The core pipes the prompt on stdin ("-"); it must not be read from disk.
test "$prompt" = "-"
prompt_text="$(cat)"
case "$prompt_text" in
  "# Reachable build repair"*)
    echo "budget=${CLAUDE_MAX_BUDGET_USD:-unset}" >> "$FAKE_STATE/repairs"
    [ "${FAKE_REPAIR_WORKS:-1}" = 1 ] && echo repaired > app.txt
    exit 0
    ;;
esac
test "$prompt_text" = "$FAKE_PROMPT"
echo '{"type":"result","total_cost_usd":1.25}'
echo "OpenAI Codex v0.0.0 (fake)"
echo "--------"
echo "user"
printf '%s\n' "$prompt_text"
echo "2026-12-16T00:00:00Z ERROR: fake agent diagnostic line"
printf 'agent=%s\n' "$agent" >> remediation.txt
exit "${FAKE_AGENT_EXIT:-0}"
SH
chmod +x "$bin_dir/fake-agent.sh"

sanitizer="$ROOT/scripts/sanitize-agent-log.py"
test -f "$sanitizer"

# run_case NAME AGENT_EXIT CLEAN_AFTER_SCANS MAX_BATCHES [SCAN_EXIT]
# Leaves the repo in $tmpdir/NAME/repo, output in core.out/core.err, and the
# core's exit status in $tmpdir/NAME/status.
run_case() {
  local name="$1" agent_exit="$2" clean_after="$3" max_batches="$4" scan_exit="${5:-}"
  local dir="$tmpdir/$name" status=0
  mkdir -p "$dir/repo"
  (
    cd "$dir/repo"
    git init -q
    git config user.name "reachable-test"
    git config user.email "reachable-test@example.com"
    printf 'initial\n' > README.md
    git add README.md
    git commit -qm "initial"
    git switch -c reachable-test -q
  )
  (
    cd "$dir/repo"
    PATH="$bin_dir:$PATH" \
      FAKE_PROMPT="$PROMPT_MARKER" \
      FAKE_AGENT_EXIT="$agent_exit" \
      FAKE_CLEAN_AFTER_SCANS="$clean_after" \
      FAKE_SCAN_EXIT="$scan_exit" \
      REACHABLE_AGENT_TIMEOUT_SEC=' "not-a-number" ' \
      REACHABLE_MAX_BATCHES=" \"$max_batches\" " \
      REACHABLE_RESCAN_STRATEGY="${CASE_STRATEGY- \"EACH_BATCH\" }" \
      REACHABLE_LLM_PROVIDER="${CASE_PROVIDER:-}" \
      REACHABLE_SIGNAL_TYPES=' "ALL" ' \
      REACHABLE_REMEDIATION_BRANCH="reachable-test" \
      REACHABLE_AGENT="codex" \
      REACHABLE_AGENT_RUNNER="$bin_dir/fake-agent.sh" \
      REACHABLE_STAGE_PATHS_PY="$ROOT/scripts/stage-paths.py" \
      REACHABLE_SANITIZE_AGENT_LOG_PY="$sanitizer" \
      RUNNER_TEMP="$dir" \
      GITHUB_RUN_ID="4242" \
      bash "$ROOT/scripts/remediation-core.sh" > "$dir/core.out" 2> "$dir/core.err"
  ) || status=$?
  echo "$status" > "$dir/status"
}

fail() {
  local name="$1"; shift
  echo "FAIL [$name]: $*" >&2
  echo "--- stdout" >&2; cat "$tmpdir/$name/core.out" >&2
  echo "--- stderr" >&2; cat "$tmpdir/$name/core.err" >&2
  exit 1
}

# The prompt must never appear in what the job prints (stdout + stderr).
assert_prompt_private() {
  local name="$1" log="$tmpdir/$1/repo/.reachable/private-agent-logs/agent-batch-1.log"
  if cat "$tmpdir/$name/core.out" "$tmpdir/$name/core.err" | grep -qF "PRIVATE-PROMPT-7f3a"; then
    fail "$name" "prompt text reached the job log"
  fi
  grep -qF "$PROMPT_MARKER" "$log" || fail "$name" "prompt missing from the private agent log"
  grep -q "OpenAI Codex v0.0.0 (fake)" "$tmpdir/$name/core.out" && fail "$name" "agent output reached the job log"
  return 0
}

batches_run() { grep -c "^== Reachable remediation batch" "$tmpdir/$1/core.out" || true; }

# 1. Agent exit 0; the first rescan leaves nothing actionable: one batch, stop.
run_case clean1 0 1 3
[ "$(cat "$tmpdir/clean1/status")" = 0 ] || fail clean1 "exit $(cat "$tmpdir/clean1/status")"
[ "$(batches_run clean1)" = 1 ] || fail clean1 "ran $(batches_run clean1) batches, want 1"
grep -q "Reachable agent batch 1: exit 0 (agent log kept private)" "$tmpdir/clean1/core.out" || fail clean1 "no status line"
grep -q "nothing actionable left (reachctl scan --fail-on any exit 0); stopping batch loop." "$tmpdir/clean1/core.out" || fail clean1 "no stop line"
grep -q "REACHABLE_AGENT_TIMEOUT_SEC was invalid; defaulting to 1800." "$tmpdir/clean1/core.err" || fail clean1 "timeout not sanitized"
grep -q "Reachable agent timeout for this batch: 1800s" "$tmpdir/clean1/core.out" || fail clean1 "timeout line"
grep -q -- "--branch reachable-test" "$tmpdir/clean1/repo/scan-args.log" || fail clean1 "scan branch"
test ! -e "$tmpdir/clean1/repo/.reachable/remediation-bundle/prompt.md" || fail clean1 "bundle not cleaned"
assert_prompt_private clean1
(
  cd "$tmpdir/clean1/repo"
  git log --oneline -1 | grep -q "fix: reachable remediation"
  git show --name-only --oneline -1 | grep -q "remediation.txt"
  # The private agent log is never committed.
  ! git show --name-only --oneline -1 | grep -q "private-agent-logs"
) || fail clean1 "remediation commit wrong"

# 2. Findings remain after batch 1 (exit 2), clean after batch 2: two batches.
run_case clean2 0 2 3
[ "$(cat "$tmpdir/clean2/status")" = 0 ] || fail clean2 "exit $(cat "$tmpdir/clean2/status")"
[ "$(batches_run clean2)" = 2 ] || fail clean2 "ran $(batches_run clean2) batches, want 2"
grep -q "Reachable rescan after batch 1: actionable findings remain (reachctl scan --fail-on any exit 2)." "$tmpdir/clean2/core.out" || fail clean2 "no remain line"
test -f "$tmpdir/clean2/repo/.reachable/private-agent-logs/agent-batch-2.log" || fail clean2 "no batch-2 log"
assert_prompt_private clean2

# 3. Never clean: the loop is bounded by REACHABLE_MAX_BATCHES.
run_case bounded 0 99 2
[ "$(cat "$tmpdir/bounded/status")" = 0 ] || fail bounded "exit $(cat "$tmpdir/bounded/status")"
[ "$(batches_run bounded)" = 2 ] || fail bounded "ran $(batches_run bounded) batches, want 2"

# 4. Agent exit 3: the job fails with 3 and prints only a redacted tail.
run_case agentfail 3 1 3
[ "$(cat "$tmpdir/agentfail/status")" = 3 ] || fail agentfail "exit $(cat "$tmpdir/agentfail/status"), want 3"
grep -q "Reachable agent batch 1: exit 3 (agent log kept private)" "$tmpdir/agentfail/core.out" || fail agentfail "no status line"
grep -q "\[prompt redacted\]" "$tmpdir/agentfail/core.err" || fail agentfail "no redacted tail"
grep -q "ERROR: fake agent diagnostic line" "$tmpdir/agentfail/core.err" || fail agentfail "tail lost the diagnostic"
[ "$(batches_run agentfail)" = 1 ] || fail agentfail "kept going after the agent failed"
assert_prompt_private agentfail

# 5. Rescan error (exit 1) fails the job; it is not read as "clean".
run_case scanerr 0 1 3 1
[ "$(cat "$tmpdir/scanerr/status")" = 1 ] || fail scanerr "exit $(cat "$tmpdir/scanerr/status"), want 1"
grep -q "Reachable rescan after batch 1 failed (reachctl scan exit 1)." "$tmpdir/scanerr/core.err" || fail scanerr "no failure line"

# 1b. each_batch keeps reachctl's own batch size, and with no provider resolved
# the rescan passes none (reachctl auto-detects, as before).
grep -q -- "--max-batch-rules" "$tmpdir/clean1/repo/remediate-args.log" && fail clean1 "each_batch pinned the batch size"
grep -q -- "--ai-provider" "$tmpdir/clean1/repo/scan-args.log" && fail clean1 "rescan passed a provider nobody resolved"

# 6. Default strategy is final_only (AOR "CI Control Loop"): reachctl selects
# rules from the latest repo.db, and with no rescan that db does not change, so
# a second handoff would hand the same rules again. One handoff carries the
# whole queue (--max-batch-rules 0), max_batches is not looped, and the core
# runs no scan at all: the workflow's final proof scan is the only judge.
CASE_STRATEGY="" run_case finalonly 0 99 3
[ "$(cat "$tmpdir/finalonly/status")" = 0 ] || fail finalonly "exit $(cat "$tmpdir/finalonly/status")"
[ "$(batches_run finalonly)" = 1 ] || fail finalonly "ran $(batches_run finalonly) batches, want 1"
[ "$(grep -c -- "--context ci" "$tmpdir/finalonly/repo/remediate-args.log")" = 1 ] || fail finalonly "more than one bundle was built"
grep -q -- "--context ci .*--max-batch-rules 0" "$tmpdir/finalonly/repo/remediate-args.log" || fail finalonly "the one handoff does not carry the whole queue"
test ! -e "$tmpdir/finalonly/repo/scan-args.log" || fail finalonly "final_only ran a rescan between batches"
grep -q "rescan_strategy=final_only: one handoff carries the whole queue" "$tmpdir/finalonly/core.out" || fail finalonly "no final_only line"
assert_prompt_private finalonly

# 7. each_batch rescans use the entry scan's provider, so the AI cache of the
# entry scan is reused (Go run 50543937142: entry openai, rescans claude).
CASE_PROVIDER=openai run_case provider 0 2 3
[ "$(cat "$tmpdir/provider/status")" = 0 ] || fail provider "exit $(cat "$tmpdir/provider/status")"
[ "$(grep -c -- "--ai-provider openai" "$tmpdir/provider/repo/scan-args.log")" = 2 ] || fail provider "a rescan did not use the entry scan's provider"

# 8. After each batch the record step reads that batch's private log, for that
# batch's dispatch, under the CI run id (change set 2026-12-19 G2), before the
# batch's rescan; nothing is recorded for a batch whose agent failed.
[ "$(cat "$tmpdir/clean2/repo/record-args.log")" = "record fake-run-1 .reachable/private-agent-logs/agent-batch-1.log 4242-1
record fake-run-2 .reachable/private-agent-logs/agent-batch-2.log 4242-1" ] || fail clean2 "record step did not run once per batch on its own log"
grep -q "Recorded the agent's answer for dispatch fake-run-1" "$tmpdir/clean2/core.out" || fail clean2 "no record line"
[ "$(wc -l < "$tmpdir/finalonly/repo/record-args.log" | tr -d ' ')" = 1 ] || fail finalonly "final_only did not record its one handoff"
test ! -e "$tmpdir/agentfail/repo/record-args.log" || fail agentfail "recorded after a failed agent"
awk '/--record-agent-output/{r=NR} /^ *reachctl scan \. /{if(!s)s=NR} END{exit !(r && s && r<s)}' "$ROOT/scripts/remediation-core.sh" \
  || fail clean2 "the record step is not before the per-batch rescan"

# The one build repair (REACHABLE_PIPELINE_BUILDS=true). The fake build fails until app.txt says repaired.
cat > "$bin_dir/fake-build.sh" <<'SH'
#!/usr/bin/env bash
mkdir -p .reachable/private-build; echo x >> "$FAKE_STATE/builds"
echo "undefined: helper" > .reachable/private-build/build.log
status=failed; grep -qs repaired app.txt && status=passed
{ echo "build_status=$status"; echo "build_log=.reachable/private-build/build.log"; } >> "$GITHUB_OUTPUT"
SH
# run_repair NAME [VAR=VALUE...]
run_repair() {
  local name="$1"; shift
  export FAKE_STATE="$tmpdir/$name"; mkdir -p "$FAKE_STATE"; : > "$FAKE_STATE/repairs"; : > "$FAKE_STATE/builds"
  export REACHABLE_BUILD_SCRIPT="$bin_dir/fake-build.sh" REACHABLE_PIPELINE_BUILDS=true
  ( [ "$#" -eq 0 ] || export "$@"; CASE_STRATEGY=final_only run_case "$name" 0 1 1 )
  unset REACHABLE_BUILD_SCRIPT REACHABLE_PIPELINE_BUILDS
}
lines() { wc -l < "$1" | tr -d ' '; }

run_repair repair
[ "$(cat "$tmpdir/repair/status")" = 0 ] || fail repair "exit $(cat "$tmpdir/repair/status")"
[ "$(cat "$tmpdir/repair/repairs")" = "budget=3.75" ] || fail repair "want one repair with the money left (3.75): $(cat "$tmpdir/repair/repairs")"
git -C "$tmpdir/repair/repo" show HEAD:app.txt | grep -q repaired || fail repair "the repair is not committed"
grep -q "undefined: helper" "$tmpdir/repair/core.out" "$tmpdir/repair/core.err" && fail repair "the build log reached the job log"

# A repair that does not help is not tried again; the template's own build then stops the job.
run_repair no_help FAKE_REPAIR_WORKS=0
[ "$(cat "$tmpdir/no_help/status")" = 0 ] || fail no_help "exit $(cat "$tmpdir/no_help/status")"
[ "$(lines "$tmpdir/no_help/repairs")" = 1 ] || fail no_help "want exactly one repair"

# No money left: no repair.
run_repair no_money CLAUDE_MAX_BUDGET_USD=1.25
[ "$(lines "$tmpdir/no_money/repairs")" = 0 ] || fail no_money "a repair ran without money left"

# A reachctl without the repair prompt answers with the whole first prompt: that must never reach the agent again.
run_repair old_reachctl FAKE_OLD_REACHCTL=1
[ "$(cat "$tmpdir/old_reachctl/status")" != 0 ] || fail old_reachctl "an old reachctl was accepted"

# Switched off: the core builds nothing.
export FAKE_STATE="$tmpdir/off_state"; mkdir -p "$FAKE_STATE"; : > "$FAKE_STATE/builds"
CASE_STRATEGY=final_only run_case switched_off 0 1 1
[ "$(lines "$FAKE_STATE/builds")" = 0 ] || fail switched_off "built without REACHABLE_PIPELINE_BUILDS"

echo "remediation-core sanitizer smoke ok (13 cases)"
