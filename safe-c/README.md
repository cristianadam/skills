# Safe C Porting & Verification

Write or port C code to be Safe-C-legal — verified by the Safe C compiler
(`safecc -fsafe-c -fsafe-c-bounds=runtime -fsyntax-only` for runtime-checked
ports), with the front-end tier at zero errors and `__unsafe` used only for
trusted forges, casts, and audited SIMD kernels, never to silence errors.

This skill is for **porting whole codebases**: choosing the annotation model
(caller buffers as borrows with bounded views, internal buffers owned and
counted, opaque casts through small helpers), driving the proof check to
green, running review passes that remove the `__unsafe` that buys no safety,
and setting up the verification harness (count script, byte-identical gates,
CI job).

For fixing individual files as errors appear, use the official upstream
skill instead: https://github.com/safe-c-project/safe-c-skill
(`skills/safe-c`). The two compose — restructure around the annotation model
first, then sweep per-file errors with the upstream loop.

## What's in it

- `SKILL.md` — the two-tier proof check, the annotation model, audited SIMD
  trust boundaries, the agent rules, and the porting playbook summary.
- `references/constraints.md` — refused-construct → replacement table from a
  real port (zlib 1.4), organized by category: caller buffers, internal
  state buffers, opaque casts, strings and byte scans, checker mechanics.
- `references/porting-playbook.md` — step-by-step porting procedure: scope,
  baseline, annotate the public structs, fix the structural issues, drive the
  front-end tier to zero, review passes, verify, enforce in CI.
- `scripts/safe-c-check.sh` — reusable proof-check harness. Locates `safecc`
  via `$SAFECXX`, `PATH`, `$SAFE_C_LOCAL`, or the `~/Tools/safe-c-*`
  convention; reports front-end / ownership / warning counts per file; skips
  gracefully when no toolchain is present.

## Usage

```bash
# Check files (front-end tier is the gate; ownership is counted)
./scripts/safe-c-check.sh deflate.c inflate.c

# Point at a specific toolchain
SAFECXX=/path/to/safecc ./scripts/safe-c-check.sh deflate.c
```

## Setup

```bash
brew install safe-c-project/tap/safe-c
# or download a package from
# https://github.com/safe-c-project/safe-c/releases/latest
```

On macOS, export `SDKROOT=$(xcrun --show-sdk-path)` before compiling (the
check script does it for you). Safe C's bounds checks come from the hardened
libc. Safe C 0.5.28 requires an explicit bounds mode; the script defaults to
`runtime`, and `SAFE_C_BOUNDS=proven` selects a proven-bounds build.

## License

BSD-3-Clause