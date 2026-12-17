---
name: safe-cpp
description: >-
  Write or port C++ code to be Safe-C++-legal (verified by the Safe C++
  compiler, safec++ -fsafe-cxx -fsyntax-only, with zero __unsafe escape
  hatches). Use when asked to make a codebase Safe-C++-compliant, port away
  from raw pointers/std::pmr/global streams, or set up a Safe C++ proof check
  (script, CI job, Dockerfile).
license: BSD-3-Clause
compatibility: >-
  Designed for coding agents with shell access (Claude Code, Codex CLI, and
  similar). Requires the Safe C++ toolchain (safec++); the check script skips
  gracefully when it is missing.
disable-model-invocation: false
argument-hint: "[project directory] [TU to check]"
metadata:
  author: Cristian Adam
  version: "1.0"
  category: tool
---

# Safe C++ Porting & Verification

Safe C++ (https://github.com/safe-c-project/safe-c) is a hardened C++
dialect: code that compiles under `safec++ -fsafe-cxx` is *provably* free of
memory-unsafe constructs (no raw pointers, pointer arithmetic, `new`/`delete`,
`reinterpret_cast`, etc.). The goal of a port is zero errors with **zero
`__unsafe` escape hatches** — an escape hatch defeats the proof.

Upstream also ships an official per-file skill
(https://github.com/safe-c-project/safe-c-skill, `skills/safe-cxx`) that
fixes errors one at a time as the compiler reports them. This skill is the
complement: it is for **porting whole codebases**, where the ownership model
must be restructured before error-by-error fixing is feasible. Use upstream's
loop for single-file fixes; use this skill (and its playbook) for ports.

## Setup

1. Check for the compiler: `safec++ --version`. If it is missing:
   - macOS and Linux: `brew install safe-c-project/tap/safe-c`
   - or download a package from
     https://github.com/safe-c-project/safe-c/releases/latest
2. Safe C++ needs libc++ (its bounds checks come from hardened libc++).
3. Install the official upstream skill if you also do single-file fixes:
   Claude Code: `/plugin marketplace add safe-c-project/safe-c-skill` then
   `/plugin install safe-c@safe-c-project` (Codex: `codex plugin marketplace
   add safe-c-project/safe-c-skill` + `codex plugin add safe-c@safe-c-project`).

## Scope

In scope:

- Porting existing C++ (headers, libraries, CLIs) to Safe-C++-legal code.
- Writing new Safe-C++-legal code from scratch.
- Setting up the verification harness: check script, CI job, Dockerfile.

Out of scope:

- Runtime fuzzing / sanitizers (complementary, not part of the proof).
- Non-C++ languages.

## The proof check

The only ground truth is the compiler:

```bash
safec++ -fsafe-cxx -fsyntax-only -std=c++20 -ferror-limit=100000 \
  -I<include-dirs> <TU-that-includes-everything.cc>
```

Zero errors = Safe-C++-legal. Use `-ferror-limit=100000` so one run lists
*all* violations instead of stopping at the first few. Check every
translation unit that must be legal (e.g. the library via a minimal TU that
exercises the public API, plus each executable's `main.cc`).

`scripts/safe-c-check.sh` is a reusable harness: it locates `safec++` via
`$SAFECXX`, then `PATH`, then a configurable local toolchain path, runs the
check over each given TU, and exits non-zero on any error. It skips with a
message (exit 0) when no toolchain is present, so it is safe to call from CI
on machines without it.

## The core constraints (and what to do instead)

Full table with examples: `references/constraints.md`. The ones that shape
the design the most:

1. **No owned-memory + borrow mixing.** A class may not hold both owned
   memory and views into it. AST nodes must *own* their strings
   (`std::string`, not `std::string_view`); documents become self-contained
   and the old "string storage + rebase on copy" machinery disappears.
2. **No borrows live across a call that may change what they point into.**
   A `string_view` of a line buffer cannot stay alive across a member call
   (`Advance()`, a pool insertion, ...). Either copy/move the span out first,
   or compute the dependent values before the call.
3. **No overlapping arguments.** Passing `obj.field` and `obj` together (or a
   scratch vector and the state it lives in) is refused. Move the vector out
   of the state, call, move it back (O(1)); or thread the object through as a
   parameter instead of a member pointer.
4. **No `std::pmr`.** Not on the Safe C++ allowed-library list. Use plain
   `std::vector`/`std::string`/`std::map` with the default allocator.
5. **No global streams.** `std::cout`/`std::cin` are refused. Read stdin with
   `std::getline` in a loop; write with `std::fputs`/`std::fprintf`.
6. **No capturing lambdas that Safe C++ cannot check** (capturing `this` in a
   non-const method, or non-const objects by reference). Replace
   `std::visit` with an `if/else` chain of `std::holds_alternative`/`std::get`;
   replace mutually recursive `std::function` with static free functions that
   thread their arguments.
7. **No addresses, no iterators into containers, no goto.** Select a member
   via a `switch` on an enum; use `contains`/`at` instead of map iterators;
   use flags instead of `goto`/labels.
8. **View classes are `[[gsl::Pointer]]`.** Small structs holding only
   `string_view`s (result pairs, tag tables) must be declared
   `struct [[gsl::Pointer]]` with a constexpr constructor and accessor
   methods; a `std::pair` of views is not allowed.

Upstream's per-error rewrite table (raw pointer → index/`std::span`,
`new`/`delete` → `std::make_unique`/container, overlapping argument → pass
once or copy, etc.) is in
https://github.com/safe-c-project/safe-c-skill (`skills/safe-cxx/SKILL.md`)
and the full rules at
https://github.com/safe-c-project/safe-c/blob/main/safe-c-docs/safe-cxx-rules.md.
The table in `references/constraints.md` covers the same ground plus the
large-scale restructuring patterns upstream's per-file loop does not reach.

## Agent rules (from upstream, applied to ports)

- Never silence an error with `__unsafe` to make a file compile; never change
  compiler flags to make an error go away. If no safe rewrite exists, stop
  and report — don't guess.
- Don't rewrite code the errors don't point at (for ports: restructure only
  what the ownership model forces you to).
- A function's result may borrow from its parameters; it may not borrow from
  a local.
- After the file compiles, build and run the tests: out-of-bounds indexes
  trap at run time under hardened libc++.

## Porting playbook

Step-by-step procedure (design decisions, order of work, verification,
benchmarking): `references/porting-playbook.md`. In short:

1. Get the toolchain, run the check, and triage the error list by category.
2. Fix the *structural* issues first (ownership model: nodes own strings,
   drop pmr/arenas, drop ID-indirection pools in favor of direct values).
3. Fix borrows/overlaps with the move-instead-of-copy patterns.
4. Replace the hand-written SWAR/byte-scan loops with `std::string_view`
   methods (`find`, monotone cursors) — they are both Safe-C++-legal and
   vectorized.
5. Keep the test suite green at every step; compare output byte-for-byte
   against the pre-port version.
6. Re-run the fuzz corpus and benchmark: expect a residual slowdown
   (measured ~1.16-1.6x on a markdown parser) — report it honestly.
7. Add the CI job and Dockerfile so the proof is enforced on every commit.

## Gotchas learned the hard way

- `std::getline` sets `eofbit` exactly when the stored line is the final
  *unterminated* one — use that (not `gcount()`, which is dead code after the
  loop) to preserve stdin bytes exactly when re-joining lines.
- `std::fputs(x.c_str(), ...)` truncates at the first NUL; the output must be
  guaranteed NUL-free (e.g. input NULs replaced with U+FFFD at parse time).
- After removing pmr code, prune the includes: `<optional>` must be added
  explicitly (`Result<T> = std::optional<T>`), and `<memory_resource>`,
  `<deque>`, `<charconv>`, `<cstring>`, `<sstream>` etc. often become unused.
- A Dockerfile for the toolchain should auto-detect the platform via
  `uname -m` (works under qemu/buildx) instead of hard-coding an arch.