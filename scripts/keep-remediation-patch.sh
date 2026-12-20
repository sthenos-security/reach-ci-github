#!/usr/bin/env bash
# Keep the agent's code as a patch, pass or fail, before the build and the final proof scan.
# Go run 50543937142 (2026-12-19): the proof scan failed, the push was skipped, and the fix
# commit existed only on the runner, so nobody could read the code of the run that most needed
# reading. The patch goes to .reachable/ci-artifacts, which "Upload Reachable artifacts" uploads
# on every run (always()), public repos included: it is the repo's own code, written by the agent.
# Nothing here pushes; a failed proof scan still pushes nothing and opens no PR.
# Used by the Marketplace composite action (action.yml). The reusable workflow
# (.github/workflows/auto-remediate.yml) cannot reach this file, so its patch step carries
# this body verbatim; tests/test_auto_remediation_kit.py fails if the two differ.
# Needs REACHABLE_CHECKOUT_SHA (the commit the remediation branch started from, set by
# "Create remediation branch"). If the patch cannot be made, the step fails by name.
set -euo pipefail
# --- shared body (keep identical to the workflow's patch step) ---
base="${REACHABLE_CHECKOUT_SHA:-}"
if [ -z "$base" ]; then
  echo "::error::Keep the remediation patch: REACHABLE_CHECKOUT_SHA is empty, so there is no baseline to diff against; no patch was made" >&2
  exit 1
fi
out=.reachable/ci-artifacts
mkdir -p "$out"
if ! git diff --binary "$base" -- . ':(exclude).reachable' > "$out/remediation.patch"; then
  echo "::error::Keep the remediation patch: git diff against ${base:0:12} failed; no patch was made" >&2
  exit 1
fi
if ! git status --porcelain --untracked-files=all -- . ':(exclude).reachable' > "$out/remediation.status"; then
  echo "::error::Keep the remediation patch: git status failed; remediation.status was not written" >&2
  exit 1
fi
changed="$(grep -c '^diff --git' "$out/remediation.patch" || true)"
if [ "${REACHABLE_REMEDIATION_COMMITTED:-false}" = "true" ] && [ "$changed" -eq 0 ]; then
  echo "::error::Keep the remediation patch: the remediation commit exists but the patch against ${base:0:12} is empty" >&2
  exit 1
fi
echo "patch: ${changed} file(s) changed against ${base:0:12} (remediation.patch); uncommitted and new files listed in remediation.status"
# --- end shared body ---
