#!/usr/bin/env bash
# Build the fixed app before the proof scan (reach-core REMEDIATION-ACCEPTANCE-CONTRACT.md
# revision 2026-12-19 item 6: the build runs in CI only and comes in through --finalize-ci).
# Used by the Marketplace composite action (action.yml). The reusable workflow
# (.github/workflows/auto-remediate.yml) cannot reach this file, so its build step carries
# this body verbatim; tests/test_auto_remediation_kit.py fails if the two differ.
# The log is the customer's build output and may hold secrets: it goes to a private path
# outside .reachable/ci-artifacts and is never printed.
# Builds every app the fix touched, in any folder: each go.mod, each package.json with a build script,
# and the Python files. REACHABLE_BUILD_BASE (default REACHABLE_CHECKOUT_SHA) is the commit before the fix;
# without it every app is built. An app without its toolchain leaves the check unverifiable, unless another fails.
# Writes to $GITHUB_OUTPUT: build_status = passed | failed | "" (no build ran: unverifiable,
# never passed); build_log = the private log path. A failed build exits 0: the proof scan and
# "Record finding outcomes" still run, and "Stop on a broken build" fails the job before any push.
set -euo pipefail
: "${GITHUB_OUTPUT:?GITHUB_OUTPUT is required}"
# --- shared body (keep identical to the workflow's build step) ---
private_dir=.reachable/private-build
mkdir -p "$private_dir"
build_log="$private_dir/build.log"
base="${REACHABLE_BUILD_BASE:-${REACHABLE_CHECKOUT_SHA:-}}"
changed=""
[ -z "$base" ] || changed="$(git diff --name-only "$base" --)"
built=""
failed=""
not_built=""

# touched DIR: true when the fix changed a file under DIR (always true without a base).
touched() {
  [ -n "$base" ] || return 0
  if [ "$1" = . ]; then [ -n "$changed" ]; return; fi
  while IFS= read -r path; do
    case "$path" in "$1"/*) return 0 ;; esac
  done <<< "$changed"
  return 1
}

# build DIR LABEL COMMAND...: one app, its own log; a failed build is recorded and the next app still builds.
build() {
  local dir="$1" label="$2" rc=0 log
  shift 2
  log="$private_dir/part-$(printf '%s' "$dir-$label" | sed 's/[^A-Za-z0-9]/_/g').log"
  echo "== $dir: $label" > "$log"
  (cd "$dir" && "$@") >> "$log" 2>&1 || rc=$?
  if [ "$rc" -eq 0 ]; then
    built="$built $dir ($label);"
    cat "$log" >> "$private_dir/passed.part"
  else
    failed="$failed $dir ($label, exit $rc);"
    cat "$log" >> "$private_dir/failed.part"
  fi
}
npm_build() { timeout 600 npm ci && timeout 600 npm run build; }

# The core script built this very tree after the agent (its last commit): the same result, not a second build.
tree="$(git rev-parse --verify -q 'HEAD^{tree}' || true)"
if [ -n "$tree" ] && [ -f "$private_dir/passed-tree" ] && [ "$(cat "$private_dir/passed-tree")" = "$tree" ] \
    && git diff --quiet HEAD; then
  echo "build: this tree was already built and passed"
  {
    echo "build_status=passed"
    echo "build_log=$build_log"
  } >> "$GITHUB_OUTPUT"
  exit 0
fi
: > "$private_dir/passed.part"
: > "$private_dir/failed.part"

while IFS= read -r manifest; do
  case "/$manifest" in ""|/|*/node_modules/*|*/vendor/*|*/testdata/*) continue ;; esac
  case "$manifest" in */*) dir="${manifest%/*}" ;; *) dir=. ;; esac
  touched "$dir" || continue
  case "$manifest" in
    *go.mod)
      if command -v go >/dev/null 2>&1; then
        build "$dir" "go build ./..." timeout 600 go build ./...
      else
        not_built="$not_built $dir (Go module but no go toolchain on this image);"
      fi
      ;;
    *package.json)
      grep -q '"build"[[:space:]]*:' "$manifest" || continue
      if ! command -v node >/dev/null 2>&1; then
        not_built="$not_built $dir (npm build script but no node on this image);"
      elif node -e 'process.exit(require(process.argv[1]).scripts?.build ? 0 : 1)' "$PWD/$manifest"; then
        build "$dir" "npm ci && npm run build" npm_build
      fi
      ;;
  esac
done < <(git ls-files -- go.mod '*/go.mod' package.json '*/package.json')

# Python: with a base only the changed files, so an old broken file the fix did not touch stops nothing.
python_files=()
while IFS= read -r path; do
  case "$path" in *.py) [ -f "$path" ] && python_files+=("$path") ;; esac
done < <(if [ -n "$base" ]; then printf '%s\n' "$changed"; else git ls-files -- '*.py'; fi)
if [ "${#python_files[@]}" -gt 0 ]; then
  build . "python3 -m compileall" timeout 300 python3 -m compileall -q "${python_files[@]}"
fi

# Failures last: the end of the log is what the repair and the record read.
cat "$private_dir/passed.part" "$private_dir/failed.part" > "$build_log"
rm -f "$private_dir"/*.part "$private_dir"/part-*.log "$private_dir/passed-tree"
if [ -n "$failed" ]; then
  status="failed"
  echo "::error::the fixed app does not build:$failed the log is kept private, not printed"
elif [ -n "$not_built" ] || [ -z "$built" ]; then
  status=""
  reason="${not_built:- no Go module, no npm build script, no Python files in the change}"
  echo "not built:$reason" >> "$build_log"
  echo "build:$reason no complete build ran, status unverifiable (not passed)"
else
  status="passed"
  [ -z "$tree" ] || printf '%s\n' "$tree" > "$private_dir/passed-tree"
  echo "build: passed:$built"
fi
{
  echo "build_status=$status"
  echo "build_log=$build_log"
} >> "$GITHUB_OUTPUT"
# --- end shared body ---
