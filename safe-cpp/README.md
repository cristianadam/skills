# Safe C++ Porting & Verification

Write or port C++ code to be Safe-C++-legal — verified by the Safe C++
compiler (`safec++ -fsafe-cxx -fsyntax-only`) with zero `__unsafe` escape
hatches.

This skill is for **porting whole codebases**: restructuring the ownership
model (nodes own their strings, drop `std::pmr`/arenas, drop ID-indirection
pools), applying move-instead-of-copy patterns, and setting up the
verification harness (check script, CI job, Dockerfile).

For fixing individual files as errors appear, use the official upstream
skill instead: https://github.com/safe-c-project/safe-c-skill
(`skills/safe-cxx`). The two compose — restructure first, then sweep
per-file errors with the upstream loop.

## What's in it

- `SKILL.md` — the proof check, the core constraints, and the porting
  playbook summary.
- `references/constraints.md` — rejected-construct → replacement table from a
  real port (markus, a C++20 markdown library), organized by category.
- `references/porting-playbook.md` — step-by-step porting procedure:
  baseline errors, restructure ownership, fix borrows/overlaps, replace
  hand-written scanning, verify, enforce in CI.
- `scripts/safe-c-check.sh` — reusable proof-check harness. Locates `safec++`
  via `$SAFECXX`, `PATH`, or a local toolchain path; skips gracefully when no
  toolchain is present.

## Usage

```bash
# Check translation units (relative to the project directory)
./scripts/safe-c-check.sh safe-c-check/check.cc main.cc

# Point at a specific toolchain
SAFECXX=/path/to/safec++ ./scripts/safe-c-check.sh check.cc
```

## Setup

```bash
brew install safe-c-project/tap/safe-c
# or download a package from
# https://github.com/safe-c-project/safe-c/releases/latest
```

Safe C++ needs libc++ (its bounds checks come from hardened libc++).

## License

BSD-3-Clause