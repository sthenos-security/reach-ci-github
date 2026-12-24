#!/usr/bin/env bash
set -euo pipefail

sanitize_token() {
  local raw_value="${1-}"
  local default_value="${2:?default value required}"
  local cleaned

  cleaned="$(printf '%s' "${raw_value:-$default_value}" | tr '[:upper:]' '[:lower:]' | tr -d '\r\n[:space:]')"
  case "$cleaned" in
    \"*\") cleaned="${cleaned#\"}"; cleaned="${cleaned%\"}" ;;
    \'*\') cleaned="${cleaned#\'}"; cleaned="${cleaned%\'}" ;;
  esac
  printf '%s\n' "$cleaned"
}

sanitize_positive_int() {
  local raw_value="${1-}"
  local default_value="${2:?default value required}"
  local name="${3:?name required}"
  local cleaned

  cleaned="$(sanitize_token "$raw_value" "$default_value")"
  if ! printf '%s' "$cleaned" | grep -Eq '^[0-9]+$' || [ "${cleaned:-0}" -lt 1 ]; then
    echo "${name} was invalid; defaulting to ${default_value}." >&2
    printf '%s\n' "$default_value"
    return 0
  fi
  printf '%s\n' "$cleaned"
}

run_with_timeout() {
  local timeout_sec="${1:?timeout seconds required}"
  shift

  if command -v timeout >/dev/null 2>&1; then
    timeout --kill-after=30s "${timeout_sec}s" "$@"
    return $?
  fi

  python3 - "$timeout_sec" "$@" <<'PY'
import subprocess
import sys

timeout_s = int(sys.argv[1])
cmd = sys.argv[2:]
try:
    raise SystemExit(subprocess.run(cmd, check=False, timeout=timeout_s).returncode)
except subprocess.TimeoutExpired:
    print(f"command timed out after {timeout_s}s: {' '.join(cmd)}", file=sys.stderr)
    raise SystemExit(124)
PY
}

agent_timeout_sec="$(sanitize_positive_int "${REACHABLE_AGENT_TIMEOUT_SEC-}" 1800 REACHABLE_AGENT_TIMEOUT_SEC)"
max_batches="$(sanitize_positive_int "${REACHABLE_MAX_BATCHES-}" 3 REACHABLE_MAX_BATCHES)"
# AGENT-ORCHESTRATED-REMEDIATION.md "CI Control Loop": the default is one
# final proof scan (the workflow's "Final proof scan" step). each_batch is for
# debugging or per-batch proof artifacts.
rescan_strategy="$(sanitize_token "${REACHABLE_RESCAN_STRATEGY-}" final_only)"
signal_types="$(sanitize_token "${REACHABLE_SIGNAL_TYPES-}" all)"
# Profile is owned by the installed reachctl (default balanced). Do not pass
# --profile from CI/CD.
branch="${REACHABLE_REMEDIATION_BRANCH:?REACHABLE_REMEDIATION_BRANCH is required}"
agent_runner="${REACHABLE_AGENT_RUNNER:-./scripts/run-agent.sh}"
stage_paths_py="${REACHABLE_STAGE_PATHS_PY:-./scripts/stage-paths.py}"
outputs_path="${REACHABLE_CORE_OUTPUTS_PATH:-}"
proof_commit="$(git rev-parse HEAD)"
remediation_committed="false"
agent_seconds=0

case "$rescan_strategy" in
  each_batch|final_only) ;;
  *)
    echo "REACHABLE_RESCAN_STRATEGY must be each_batch or final_only." >&2
    exit 2
    ;;
esac

# Every scan in the job uses the provider the entry (baseline) scan used, so the
# AI answers it cached are reused. Unset means reachctl auto-detects, as the
# baseline did. `reachctl scan` has no model flag: the provider owns the model.
provider_args=()
if [ -n "${REACHABLE_LLM_PROVIDER:-}" ]; then
  provider_args+=(--ai-provider "$REACHABLE_LLM_PROVIDER")
fi

# reachctl selects a batch from the latest scan in repo.db and has no flag to
# leave out rules an earlier handoff already carried. Without a rescan between
# handoffs that scan does not change, so a second handoff would carry the SAME
# rules again. final_only therefore makes ONE handoff with the whole queue
# (--max-batch-rules 0 lifts reachctl's per-pass rule cap; its queue hard limit
# still applies and fails by name). each_batch keeps reachctl's own batch size:
# its rescan refreshes repo.db before the next selection.
batch_args=()
if [ "$rescan_strategy" = "final_only" ]; then
  if [ "$max_batches" -gt 1 ]; then
    echo "rescan_strategy=final_only: one handoff carries the whole queue; REACHABLE_MAX_BATCHES=${max_batches} applies to each_batch only."
  else
    echo "rescan_strategy=final_only: one handoff carries the whole queue."
  fi
  max_batches=1
  batch_args=(--max-batch-rules 0)
fi

signal_args=()
# signal_types=all means "use reachctl default scope" (config default is all
# families). Do not pass --all: that flag only exists to override a narrowed
# config. Depth beyond defaults is --deep-remediation, not --all.
if [ "$signal_types" != "all" ]; then
  IFS=',' read -ra families <<< "$signal_types"
  for family in "${families[@]}"; do
    family="$(echo "$family" | xargs)"
    [ -n "$family" ] && signal_args+=(--signal-type "$family")
  done
fi

write_outputs() {
  if [ -n "$outputs_path" ]; then
    {
      echo "REACHABLE_PROOF_COMMIT=$proof_commit"
      echo "REACHABLE_REMEDIATION_COMMITTED=$remediation_committed"
    } > "$outputs_path"
  fi
}

# The CI run id every outcome of this campaign is keyed on: the same value the
# workflow's final proof scan and finalize step use (change set 2026-12-19 G2).
ci_run_id="${REACHABLE_REMEDIATION_RUN_ID:-${GITHUB_RUN_ID:?GITHUB_RUN_ID or REACHABLE_REMEDIATION_RUN_ID is required}-${GITHUB_RUN_ATTEMPT:-1}}"

bundle_log="${RUNNER_TEMP:-/tmp}/reachable-bundle-output.txt"
for batch in $(seq 1 "$max_batches"); do
  echo "== Reachable remediation batch ${batch}/${max_batches} =="
  echo "Reachable agent timeout for this batch: ${agent_timeout_sec}s"
  rm -rf .reachable/remediation-bundle

  # CI adapters need a deterministic workspace-local private handoff because
  # the selected coding agent reads prompt.md from the checked-out repository.
  # reachctl's default CI output stays in user-scoped transient state unless an
  # orchestrator opts into a path, so keep this explicit and clean the same path.
  # Standard path-B argv: ci/branch handoff. Do not pin --profile / --all /
  # --batch-size / --max-iterations. max_batches is adapter handoffs, not
  # reachctl iteration math. batch_args is set only by final_only (see above).
  reachctl remediate . \
    --context ci \
    --output-dir .reachable/remediation-bundle \
    --agent "${REACHABLE_AGENT}" \
    --mode branch \
    --branch-name "$branch" \
    ${batch_args[@]+"${batch_args[@]}"} \
    ${signal_args[@]+"${signal_args[@]}"} | tee "$bundle_log"

  if [ ! -f .reachable/remediation-bundle/prompt.md ]; then
    echo "No remediation bundle was produced; stopping batch loop."
    break
  fi

  # The prompt comes from the DATABASE, not from the file on disk.
  #
  # prompt.md is still written -- the bundle carries rules.json and ai-rules/
  # that other steps consume -- but it is EVIDENCE of what was composed, not the
  # input. Reading it back would reopen a window in which anything else running
  # in this job (a dependency's install hook, a compromised earlier step) can
  # rewrite the file between our write and the agent's read, while the agent is
  # instructed to treat it as authoritative.
  #
  # `--emit-prompt --run-id` recomposes from remediation.db with the same
  # composer the local path uses, so the text is byte-identical to what was
  # recorded, and nothing on disk sits between the two.
  run_id="$(sed -n 's/^ *run id: *//p' "$bundle_log" | tail -1)"
  if [ -z "$run_id" ]; then
    echo "remediate --context ci printed no run id; refusing to fall back to reading prompt.md from the workspace." >&2
    exit 1
  fi

  # The agent's output stays out of the job log. Coding agents echo their
  # input, so the job log would carry the private remediation prompt that the
  # bundle says must never be published (public repos have public job logs).
  # The full log goes to the private agent-log dir, which is never uploaded
  # or committed; on failure only a prompt-redacted tail is printed.
  agent_log_dir="${REACHABLE_AGENT_LOG_DIR:-.reachable/private-agent-logs}"
  mkdir -p "$agent_log_dir"
  agent_log="${agent_log_dir}/agent-batch-${batch}.log"
  agent_status=0
  agent_started=$SECONDS
  run_with_timeout "$agent_timeout_sec" \
    bash -c 'reachctl remediate . --emit-prompt --run-id "$1" | "$2" "$3" -' \
    _ "$run_id" "$agent_runner" "${REACHABLE_AGENT}" > "$agent_log" 2>&1 || agent_status=$?
  agent_seconds=$((agent_seconds + SECONDS - agent_started))
  echo "Reachable agent batch ${batch}: exit ${agent_status} (agent log kept private)"
  if [ "$agent_status" -ne 0 ]; then
    echo "Reachable agent failed; prompt-redacted tail of its log:" >&2
    python3 "${REACHABLE_SANITIZE_AGENT_LOG_PY:?REACHABLE_SANITIZE_AGENT_LOG_PY is required}" "$agent_log" >&2 || true
    exit "$agent_status"
  fi

  # CI reads the agent's answer (change set 2026-12-19 G2): reachctl parses the
  # private log on the runner against this batch's selected rules only and
  # records the verdicts under the CI run id. It reads the log in place and
  # prints counts only; the log itself is never uploaded or printed.
  REACHABLE_REMEDIATION_RUN_ID="$ci_run_id" \
    reachctl remediate . --record-agent-output="$agent_log" --run-id="$run_id"

  reachctl remediate . --output-dir .reachable/remediation-bundle --cleanup || true

  if [ "$rescan_strategy" = "each_batch" ]; then
    rescan_status=0
    # Intermediate proof only. A campaign_attempt measures a half-fixed
    # tree -- some findings closed, others mid-edit -- which is a true
    # statement about nothing, so it must never publish
    # (PUBLISH-BY-SCAN-ROLE-v15 5). The role is what enforces that now:
    # --no-publish said the same thing, but only here, by hand, so the
    # next rescan anybody adds would have published by default. With the
    # role stamped the scan refuses on its own, and it skips building a
    # cloud payload at all (2.3). --no-publish is kept as a belt: an
    # older reachctl that does not know about roles still honours it.
    REACHABLE_SCAN_ROLE=campaign_attempt \
    REACHABLE_REMEDIATION_RUN_ID="${REACHABLE_REMEDIATION_RUN_ID:-}" \
      reachctl scan . --ci --no-publish --fail-on any --branch "$branch" --commit "$(git rev-parse HEAD)" --no-dashboard \
        ${provider_args[@]+"${provider_args[@]}"} || rescan_status=$?
    # The stop signal is reachctl's own exit code (0 pass, 1 scan error,
    # 2 findings at the threshold), never the printed banner. --fail-on any
    # counts every row that is not NOT_REACHABLE, not NON_PROD and not settled
    # as not exploitable: a superset of ACTION REQUIRED, so the loop never
    # stops while action-required rows remain. reachctl has no exit mode equal
    # to ACTION REQUIRED, and the bundle's selected_rule_count does not fall as
    # findings are fixed, so neither can be the stop signal.
    case "$rescan_status" in
      0)
        echo "Reachable rescan after batch ${batch}: nothing actionable left (reachctl scan --fail-on any exit 0); stopping batch loop."
        break
        ;;
      2)
        echo "Reachable rescan after batch ${batch}: actionable findings remain (reachctl scan --fail-on any exit 2)."
        ;;
      *)
        echo "Reachable rescan after batch ${batch} failed (reachctl scan exit ${rescan_status})." >&2
        exit "$rescan_status"
        ;;
    esac
  fi
done

# commit_changes MESSAGE: commits what the agent changed, without generated files. Sets `committed`.
commit_changes() {
  local stage_list candidate_list
  committed=false
  stage_list="$(mktemp)"
  candidate_list="$(mktemp)"
  git ls-files --modified --others --exclude-standard -z > "$candidate_list"
  python3 "$stage_paths_py" "$candidate_list" "$stage_list"
  rm -f "$candidate_list"
  if [ -s "$stage_list" ]; then
    git add --pathspec-from-file="$stage_list" --pathspec-file-nul
    if ! git diff --cached --quiet; then
      git commit -m "$1"
      committed=true
    fi
  fi
  rm -f "$stage_list"
}

commit_changes "fix: reachable remediation"
if [ "$committed" != "true" ]; then
  echo "No remediation changes to commit."
  write_outputs
  exit 0
fi
remediation_committed="true"

# One build repair (reach-core docs/design/REMEDIATION-SPEED.md section 2, option B). The agent did not build, because
# the pipeline does. When that build fails, the same dispatch gets the redacted end of the log once, inside the time and
# cost this run has left. The template builds again and decides: a second failure stops the job before any push.
repair_build() {
  local outputs status left budget repair_log rc=0
  outputs="$(mktemp)"
  rm -rf .reachable/private-build
  GITHUB_OUTPUT="$outputs" bash "$build_script"
  status="$(sed -n 's/^build_status=//p' "$outputs")"
  build_log="$(sed -n 's/^build_log=//p' "$outputs")"
  rm -f "$outputs"
  [ "$status" = "failed" ] || return 0

  left=$((agent_timeout_sec - agent_seconds))
  if [ "$left" -lt 60 ]; then
    echo "Build repair: not started, ${left}s of the agent's ${agent_timeout_sec}s are left."
    return 0
  fi
  # Claude Code reports what it spent; its repair gets the rest of the limit. Codex has no money limit, only the time.
  budget="$(python3 - "$agent_log" "${CLAUDE_MAX_BUDGET_USD:-5}" <<'PY'
import re, sys

spent = re.findall(r'"total_cost_usd":\s*([0-9.]+)', open(sys.argv[1], encoding="utf-8", errors="replace").read())
print(f"{float(sys.argv[2]) - (float(spent[-1]) if spent else 0):.2f}")
PY
)"
  case "$budget" in
    -*|0.0*) echo "Build repair: not started, the agent's cost limit is used up."; return 0 ;;
  esac
  repair_prompt="$(reachctl remediate . --emit-prompt --run-id="$run_id" --build-log="$build_log")"
  case "$repair_prompt" in
    "# Reachable build repair"*) ;;
    *) echo "ERROR: this reachctl has no build repair prompt; update it." >&2; return 1 ;;
  esac
  repair_log="${agent_log_dir}/agent-build-repair.log"
  echo "Build repair: the agent gets the build error once (${left}s left)."
  printf '%s\n' "$repair_prompt" | CLAUDE_MAX_BUDGET_USD="$budget" run_with_timeout "$left" \
    "$agent_runner" "${REACHABLE_AGENT}" - > "$repair_log" 2>&1 || rc=$?
  echo "Build repair: agent exit ${rc} (agent log kept private)"
  commit_changes "fix: repair the build of the reachable remediation"
}
if [ "${REACHABLE_PIPELINE_BUILDS:-false}" = "true" ]; then
  build_script="${REACHABLE_BUILD_SCRIPT:?REACHABLE_BUILD_SCRIPT is required when REACHABLE_PIPELINE_BUILDS=true}"
  repair_build
fi
proof_commit="$(git rev-parse HEAD)"
write_outputs
