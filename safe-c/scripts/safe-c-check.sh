#!/usr/bin/env bash
# Verify that the given C files are accepted by the Safe C compiler (safecc).
# This is a *proof* check: zero front-end errors means the code is Safe-C-legal
# (no out-of-bounds access, no use-after-free, no dangling pointers outside
# __unsafe). The ownership tier is counted but not gated (the reference ports
# ship with documented ownership errors; see the skill's playbook).
#
# Usage: ./safe-c-check.sh <file.c> [file.c ...]
#
# Environment:
#   SAFECXX       path to the Safe C compiler (overrides PATH lookup)
#   SAFE_C_LOCAL  fallback: a toolchain bin directory or the compiler path
#   SAFE_C_BOUNDS bounds mode (default: runtime; use proven for a proven-bounds
#                 build).  Safe C 0.5.28 requires an explicit mode.
#
# The script looks for the compiler in this order:
#   1. $SAFECXX environment variable
#   2. safecc / safec++ on PATH
#   3. $SAFE_C_LOCAL (a bin directory or the compiler path)
#   4. ~/Tools/safe-c-*/bin/safecc (release packages unpack to such a
#      directory; set SAFECXX if you keep several versions side by side)
# If no toolchain is found it prints a message and exits 0, so it is safe to
# call from CI on machines without the toolchain (CI can instead use a
# Dockerfile bundling the Safe C release package).
#
# This script enforces the strict gate: zero front-end errors AND zero
# warnings (except -Wunused-unsafe).  Ports that cannot reach zero warnings
# cheaply may instead use a warning *ratchet* (per-file baseline counts, fail
# only on regressions) — see the ratchet note in step 5 of
# references/porting-playbook.md (libpng's port does this).  A ratcheting
# variant must document the deviation in the project's PORT.md.
set -u

find_safecc() {
  if [ -n "${SAFECXX:-}" ] && command -v "$SAFECXX" >/dev/null 2>&1; then
    echo "$SAFECXX"; return 0
  fi
  if command -v safecc >/dev/null 2>&1; then
    echo "safecc"; return 0
  fi
  if command -v safec++ >/dev/null 2>&1; then
    echo "safec++"; return 0
  fi
  if [ -n "${SAFE_C_LOCAL:-}" ]; then
    if command -v "$SAFE_C_LOCAL" >/dev/null 2>&1; then
      echo "$SAFE_C_LOCAL"; return 0
    fi
    if [ -x "$SAFE_C_LOCAL/safecc" ]; then
      echo "$SAFE_C_LOCAL/safecc"; return 0
    fi
  fi
  local c
  for c in "$HOME"/Tools/safe-c-*/bin/safecc; do
    if [ -x "$c" ]; then echo "$c"; return 0; fi
  done
  return 1
}

SAFECC=$(find_safecc) || {
  echo "safe-c-check: Safe C compiler not found; skipping" \
       "(set SAFECXX or SAFE_C_LOCAL, add it to PATH, or use the Dockerfile:" \
       "https://github.com/safe-c-project/safe-c/releases)"
  exit 0
}

# Safe C needs the macOS SDK (hardened libc bounds checks); elsewhere leave it.
if [ -z "${SDKROOT:-}" ] && command -v xcrun >/dev/null 2>&1; then
  SDKROOT=$(xcrun --show-sdk-path 2>/dev/null) || SDKROOT=
  export SDKROOT
fi

SAFE_C_BOUNDS=${SAFE_C_BOUNDS:-runtime}
case $SAFE_C_BOUNDS in
  runtime|proven) ;;
  *) echo "safe-c-check: SAFE_C_BOUNDS must be runtime or proven" >&2; exit 2 ;;
esac

if [ $# -eq 0 ]; then
  echo "usage: $0 <file.c> [file.c ...]" >&2
  exit 2
fi

echo "safe-c-check: using $SAFECC"
status=0
for f in "$@"; do
  echo "safe-c-check: checking $f ..."
  # Front-end tier (the gate): bounds, null, types, casts.
  fe=$("$SAFECC" -fsafe-c -fsafe-c-bounds="$SAFE_C_BOUNDS" -fsyntax-only -ferror-limit=0 -w -I. \
        -mllvm -safe-c-ownership=false "$f" 2>&1)
  nfe=$(printf '%s\n' "$fe" | grep -c ' error: ')
  # Full tier: adds the ownership rules (counted, not gated).
  all=$("$SAFECC" -fsafe-c -fsafe-c-bounds="$SAFE_C_BOUNDS" -fsyntax-only -ferror-limit=0 -w -I. "$f" 2>&1)
  nall=$(printf '%s\n' "$all" | grep -c ' error: ')
  # Warnings (front-end rules; -Wunused-unsafe is suppressed on purpose).
  nw=$("$SAFECC" -fsafe-c -fsafe-c-bounds="$SAFE_C_BOUNDS" -fsyntax-only -ferror-limit=0 \
        -Wno-unused-unsafe -I. "$f" 2>&1 | grep -c ' warning: ')
  printf 'safe-c-check: %s: front=%d ownership=%d warnings=%d\n' \
         "$f" "$nfe" "$((nall - nfe))" "$nw"
  [ "$nfe" -gt 0 ] && { printf '%s\n' "$fe" | grep -A3 ' error: ' | head -40; status=1; }
  [ "$nw" -gt 0 ] && status=1
done
exit $status