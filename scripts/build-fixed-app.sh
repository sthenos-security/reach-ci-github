#!/usr/bin/env bash
# Build the fixed app before the proof scan (reach-core REMEDIATION-ACCEPTANCE-CONTRACT.md
# revision 2026-12-19 item 6: the build runs in CI only and comes in through --finalize-ci).
# Used by the Marketplace composite action (action.yml). The reusable workflow
# (.github/workflows/auto-remediate.yml) cannot reach this file, so its build step carries
# this body verbatim; tests/test_auto_remediation_kit.py fails if the two differ.
# The log is the customer's build output and may hold secrets: it goes to a private path
# outside .reachable/ci-artifacts and is never printed.
# Writes to $GITHUB_OUTPUT: build_status = passed | failed | "" (no build ran: unverifiable,
# never passed); build_log = the private log path. A failed build exits 0: the proof scan and
# "Record finding outcomes" still run, and "Stop on a broken build" fails the job before any push.
set -euo pipefail
: "${GITHUB_OUTPUT:?GITHUB_OUTPUT is required}"
# --- shared body (keep identical to the workflow's build step) ---
private_dir=.reachable/private-build
mkdir -p "$private_dir"
build_log="$private_dir/build.log"
build_cmd=""
build_rc=0
if [ -f go.mod ]; then
  build_cmd="go build ./..."
  timeout 600 go build ./... > "$build_log" 2>&1 || build_rc=$?
elif [ -f package.json ] && node -e 'process.exit(require("./package.json").scripts?.build ? 0 : 1)'; then
  build_cmd="npm ci && npm run build"
  { timeout 600 npm ci && timeout 600 npm run build; } > "$build_log" 2>&1 || build_rc=$?
elif git ls-files '*.py' | grep -q .; then
  build_cmd="python3 -m compileall"
  timeout 300 python3 -m compileall -q . > "$build_log" 2>&1 || build_rc=$?
fi
echo "build_log=$build_log" >> "$GITHUB_OUTPUT"
if [ -z "$build_cmd" ]; then
  echo "no Go module, no npm build script, no Python files: no build ran" > "$build_log"
  echo "build_status=" >> "$GITHUB_OUTPUT"
  echo "build: no Go module, no npm build script, no Python files; no build ran, status unverifiable (not passed)"
elif [ "$build_rc" -eq 0 ]; then
  echo "build_status=passed" >> "$GITHUB_OUTPUT"
  echo "build: $build_cmd passed"
else
  echo "build_status=failed" >> "$GITHUB_OUTPUT"
  echo "::error::the fixed app does not build ($build_cmd, exit $build_rc); the log is kept private, not printed"
fi
# --- end shared body ---
