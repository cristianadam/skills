#!/usr/bin/env bash
# Verify that the given translation units are accepted by the Safe C++
# compiler (safec++). This is a *proof* check: zero errors means the code is
# Safe-C++-legal (no raw pointers, no unsafe constructs, etc.).
#
# Usage: ./safe-c-check.sh <TU> [TU ...]
#   e.g. ./safe-c-check.sh safe-c-check/check.cc main.cc
#
# Environment:
#   SAFECXX       path to safec++ (overrides PATH lookup)
#   SAFE_C_LOCAL  fallback toolchain path (default:
#                 /Users/cristian/Tools/safe-c-macos-arm64/bin/safec++)
#
# The script looks for safec++ in this order:
#   1. $SAFECXX environment variable
#   2. safec++ on PATH
#   3. $SAFE_C_LOCAL (or the default local dev path)
# If no toolchain is found it prints a skip message and exits 0, so it is
# safe to call from CI on machines without the toolchain (CI can instead use
# a Dockerfile bundling the Safe C release package).
set -u

# Check translation units relative to the caller's working directory (the
# project being verified), not relative to this script's location.

find_safecxx() {
  if [ -n "${SAFECXX:-}" ] && command -v "$SAFECXX" >/dev/null 2>&1; then
    echo "$SAFECXX"
    return 0
  fi
  if command -v safec++ >/dev/null 2>&1; then
    echo "safec++"
    return 0
  fi
  local local_toolchain="${SAFE_C_LOCAL:-/Users/cristian/Tools/safe-c-macos-arm64/bin/safec++}"
  if [ -x "$local_toolchain" ]; then
    echo "$local_toolchain"
    return 0
  fi
  return 1
}

SAFECXX_PATH=$(find_safecxx) || {
  echo "safe-c-check: safec++ not found; skipping (set SAFECXX or add it to PATH, or use the Dockerfile)"
  exit 0
}

echo "safe-c-check: using $SAFECXX_PATH"

TUS=("$@")
if [ ${#TUS[@]} -eq 0 ]; then
  echo "usage: $0 <TU> [TU ...]" >&2
  exit 2
fi

status=0
for tu in "${TUS[@]}"; do
  echo "safe-c-check: checking $tu..."
  if ! "$SAFECXX_PATH" -fsafe-cxx -fsyntax-only -std=c++20 -ferror-limit=100000 \
       -I. "$tu"; then
    status=1
  fi
done

if [ "$status" -eq 0 ]; then
  echo "safe-c-check: OK (0 errors)"
else
  echo "safe-c-check: FAILED" >&2
fi
exit "$status"