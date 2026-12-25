# Safe C porting playbook

Order of operations for porting an existing C codebase (or writing new
Safe-C-legal C), distilled from the zlib 1.4 port and the two reference
ports (`safe-c-project/lz4-safe-c`, `safe-c-project/zstd-safe`).

This is the *porting* procedure. For fixing individual files as errors appear,
use the upstream per-file skill
(https://github.com/safe-c-project/safe-c-skill, `skills/safe-c`): check one
file, read the first error, apply its suggested safe rewrite, repeat. The two
approaches compose — fix the annotation/ownership model first (this playbook),
then sweep remaining per-file errors with the upstream loop.

## 0. Prerequisites

- Toolchain: `brew install safe-c-project/tap/safe-c`, or a release package
  (https://github.com/safe-c-project/safe-c/releases/latest), which unpacks
  to a `safe-c-<os>-<arch>` directory. On macOS export
  `SDKROOT=$(xcrun --show-sdk-path)` before compiling.
- A working test suite you can run after every change. The proof check only
  proves *memory safety legality* — it says nothing about behavior.
- A byte-for-byte output comparison harness against the pre-port build
  (compress/decompress, serialize, render — whatever the project does), with
  any nondeterministic fields (timestamps, MTIME) normalized.

## 1. Pick the scope

Port the core; leave the periphery plain. zlib ported the 10 compression
files plus `zutil` and the annotated headers; the `gz*` I/O wrappers and the
test programs stayed plain C. Plain code may call Safe C code — Safe C
objects link with stock objects — so the boundary is free. Say in the port's
PORT.md/README which files are in scope and why.

## 2. Baseline the errors

Write a count script (the zlib port's `safe-c-count.sh` is a good model) that
runs, per in-scope file, two tiers:

```bash
safecc -fsafe-c -fsafe-c-bounds=runtime -fsyntax-only -ferror-limit=0 -w -I. \
  -mllvm -safe-c-ownership=false <file.c>   # front-end tier: the gate
safecc -fsafe-c -fsafe-c-bounds=runtime -fsyntax-only -ferror-limit=0 -w -I. <file.c>   # + ownership
```

Safe C 0.5.28 requires an explicit bounds mode.  Use `runtime` for ports
that rely on hardened runtime checks, or `proven` for a proven-bounds build;
the mode is configuration, not a way to suppress diagnostics.

Then run a warning count (`-w` off, except `-Wunused-unsafe`, which you suppress
with `-Wno-unused-unsafe` — `__unsafe` sites are intentional). Record the
per-file counts; they are your progress bar. `-ferror-limit=0` matters: the
first run on a large file produces hundreds of errors; you need the full list
to triage. Group them by category — they map to `constraints.md`.

## 3. Annotate the public structs first

The annotations shape everything else, so do them before fixing errors:

1. Put every annotation behind a macro (`Z_NULLABLE`, `Z_COUNTED_BY(n)`,
   `Z_OWNED`, `Z_UNCHECKED`, ...) defined in a header that expands to nothing
   for every compiler but Safe C, so the public headers keep their meaning
   everywhere. Note: `-fsafe-c` auto-includes the compiler's own
   `safec.h` (same include guard), so a project-local copy is a no-op under
   the compiler — define the port's macros in a header that is always
   processed (zlib's `zutil.h`). Do not rely on a system header's
   compatibility shim: Apple's SDK `sys/cdefs.h` defines `__counted_by(N)`
   as empty, so raw `__counted_by` in a public header *appears* to work in
   plain macOS builds and breaks on GCC/Linux (libpng's `png.h` hit this;
   the fix was routing everything through `PNG_COUNTED_BY`).
2. Annotate by the contract that holds on *every* path. The gzip-header bug
   class: `name` counted by `name_max` is valid when reading a header but 0
   on the write path — the enforced view was empty and any access trapped.
   When a count is path-dependent, prefer `__null_terminated` (the contract
   that always holds) over a count.
3. `_Nullable` + `__counted_by(n)` for caller buffers paired with a count;
   `_Owned` + `__counted_by(size field)` for internal buffers; `_Unchecked`
   for borrows kept for their value (back pointers, caller-owned state).

## 4. Fix the structural issues

Everything else is local; these change the shape of the code:

1. **Internal buffers: owned + counted, assigned together.** Every state
   buffer gets `_Owned` + `__counted_by(<size field>)` and an allocation
   helper that forges the result with the size asked for (a fresh allocation
   forges cleanly only as *bytes*; cast to the element type in a small
   `__unsafe` function). Assign pointer and count through a `_Set(ptr,
   count, new_ptr, new_count)` helper — the count-group rule refuses
   assigning a counted pointer without its count in the same scope.
2. **Caller buffers: borrows followed only through views forged at entry.**
   `next_in`/`next_out`-style pairs stay `_Unchecked __unsafe_indexable`;
   forge a bounded view of them once, where they come in (`Z_IN`/`Z_OUT`
   style helpers), and follow only the view. Cursor fields that can hold
   one-past-the-end are read through `__unsafe_forge_single` helpers.
3. **Opaque casts: one small function-level `__unsafe` helper per cast.**
   `void*` state casts, the allocator's `voidpf`, `void*` for `memset`.
   Function-level `__unsafe` (not blocks) so the call sites stay ordinary
   code; each helper's comment says what the cast trusts.
4. **Back pointers and caller-owned borrows: read out through helpers.**
   `state->strm`-style fields are `_Unchecked`; a helper reads them out as
   plain pointers. The borrow does not survive calls that may change the
   owner — re-acquire after them (and comment why; future readers will
   "optimize" the re-acquisition away).
5. **Interior cursors** (a pointer into an owned buffer): keep them
   `_Unchecked` or forge per use; arithmetic and copies through them happen
   in `__unsafe` with both sides forged to the exact byte count. Plain
   assignments like `s->pending_out = s->pending_buf;` need no `__unsafe`.
6. **Overlapping copies** (the algorithm's design, not a bug): `__unsafe`
   with both sides forged to the exact byte count. Do not make a helper
   *return* the destination — a returned pointer re-binds the caller's
   cursor to a narrow (or empty) runtime view; return nothing and let the
   caller advance its own cursor.
7. **NUL-terminated caller strings**: `__null_terminated` + the sanctioned
   `__null_terminated_to_indexable` conversion (run-time terminator scan,
   traps on contract violation). The view's upper bound is the terminator's
   address; the length is the distance; loops synthesize the terminator.
8. **Port or deliberately disable SIMD/asm paths under `__SAFE_C__`.** For
   intrinsics, an audited function-level `__unsafe` kernel plus
   `__unsafe_indexable` local cursors (or bounded views) can be used while
   keeping public ABI declarations plain. Assembly paths remain disabled
   unless separately ported. Portable fallbacks must compute identical
   results — the byte-identical gate proves it.

## 5. Drive the front-end tier to zero

Walk the front-end errors file by file. The categories map to
`constraints.md`. Rules:

- Never silence an error with `__unsafe` to make a file compile; never change
  compiler flags to suppress diagnostics. If no safe rewrite exists, stop and
  report. Safe C 0.5.28's explicit bounds-mode flag is a required configuration
  choice, not a diagnostic-suppression flag.
- Don't rewrite code the errors don't point at.
- A function's result may borrow from its parameters; it may not borrow from
  a local.
- Warnings to zero too (except `-Wunused-unsafe`). Where a codebase cannot
  reach zero warnings cheaply — libpng's `pngset.c` carries 37
  `-Wbounds-safety-single-to-count` memcpy warnings, and each real fix is a
  forged view before the copy — a **warning ratchet** is an acceptable,
  documented CI fallback: record per-file warning counts in a baseline file
  and fail only on *regressions* (counts may only decrease; libpng's
  `scripts/safe-c/safe-c-check.sh` ratchets against `final.txt`). Say so in
  PORT.md — the ratchet is a deviation from the zero-warning ideal, not a
  replacement for it; keep driving the counts down.

The ownership tier is *not* a gate: count the remaining errors, group them by
category (casts with no rule, conversions, used-after-the-call borrow
liveness, pointer-to-pointer parameters, may-still-own, two-arguments-same-
owner, frees-of-borrows), and document them in PORT.md. lz4 shipped done at
68; zlib at 104. The suggested fix for most (a small `__unsafe` function per
cast) would hide the trust from the call sites, so they stay — as in lz4.
Fix the ones with a real safe rewrite (`_Take()` before reassignment, pass
once instead of twice).

## 6. Review passes: remove the `__unsafe` that buys no safety

After the gate is green, go through every `__unsafe` site and ask: does this
block/function actually lift a rule the code needs? Patterns that are
removable (each verified against the compiler *and* the test suite — front-end
count unchanged at 0, ownership count not increased, gates still green):

- **Inner blocks inside function-level `__unsafe` functions** — redundant,
  the function-level annotation covers the body.
- **Call-site wrappers around function-level `__unsafe` helpers** — the
  helper is already unsafe; the block adds nothing.
- **Forges that feed a plain assignment** — if the target field is owned and
  *uncounted*, the forge's view is never checked against anything; assign
  plainly.
- **Table/buffer resets from the struct's own array member** — assigning
  `state->lencode = state->codes;` (constant count `ENOUGH`) needs no forge;
  an uncounted owned pointer feeding a counted field "always fails", so those
  keep their forge.
- **Dead forges** — a forge whose branch is never taken (zlib's
  `if (base == NULL)` forge in `inflate_table`: it only ran for CODES, where
  the read branch is unreachable).
- **Copies between already-counted pointers** — if source and destination
  already carry views (an owned buffer and a fresh allocation), the extra
  forge narrows without checking; drop it. Removing such a block can even
  *gain* safety: the checker then forces an explicit null check the old block
  had been hiding.
- **Scalar-field reads and pointer comparisons** through a checked pointer
  need no `__unsafe` at all.

What is *not* removable: reading `_Unchecked` fields (always), forging
caller buffers and fresh allocations (the trusted step), arithmetic on
single pointers (launder blocks), overlapping copies, and the opaque casts.
Some sanctioned conversions are context-dependent (accepted in one function,
refused in an identical one elsewhere): that is a checker inconsistency —
keep the block, comment it, report upstream.

Track the count (zlib: 57 blocks -> 42 across review passes) and record what
was removed and what was tried-and-rejected, with the compiler's exact
message, in PORT.md.

## 7. Verify

1. Full test suite green — **run it against the Safe C artifact, not just a
   Safe C syntax check.** A green front-end gate does not mean the library
   works: ABI breakage (a `__bidi_indexable` public-struct member is a 24-byte
   fat pointer — tinycbor's `sizeof(CborValue)` was 32 plain vs 48 Safe C) and
   run-time traps only appear when the plain-built tests link the Safe C
   library. When swapping the Safe C objects into a plain build tree, swap the
   per-source `.o` files, not the `lib*.a` — make rebuilds the archive from the
   plain objects and silently tests those instead. CMake feature checks
   (`check_symbol_exists`, `check_c_source_compiles`) also fail under safecc
   (their test programs are not Safe-C-legal), so pre-set the affected cache
   variables (e.g. `-DHAVE_OPEN_MEMSTREAM=ON`).
2. Byte-for-byte output diff vs the pre-port build over the test corpus,
   with nondeterministic fields normalized (gzip MTIME: zero bytes 4..7).
3. Cross-decode: each build decodes the other's output.
4. A regression gate per latent bug found (zlib's `test/gzhead_safe.c`:
   `deflateSetHeader` with name/comment/extra/hcrc, large *and* 16-byte
   output buffers — the small one splits the header write across many
   `deflate()` calls, exercising the resume path). The gate must trap on the
   pre-fix build. tinycbor's writer-mode container-inheritance bug (a union
   split into structs dropped the load-bearing `ptr`/`writer` aliasing) was
   caught by the existing `writerApi` tests — audit aliased members whenever a
   union becomes a struct.
5. Front-end tier 0 errors / 0 warnings; ownership counts recorded. Note the
   ownership tier blocks a real build (hundreds of residual errors in
   tinycbor), so the library build passes `-mllvm
   -safe-c-ownership=false`; the gate is the front-end tier. Also compile
   every in-scope file to an object with `safecc`: a green `-fsyntax-only`
   gate does not guarantee codegen works (Safe C 0.5.25 aborts compiling
   libpng's `pngread.c` while the syntax check passes).
6. Benchmark vs the pre-port build and report the residual honestly.  Earlier
   scalar-only measurements include zlib core 1.01-1.03x at levels 6/9
   (inflate at parity), 1.37x at level 1, and end-to-end gzip decompression
   1.88x dominated by the then-disabled hardware CRC-32.  Current zlib, libpng,
   and libjpeg-turbo ports can enable SIMD, so state the SIMD configuration of
   both builds and compare like with like.  Use SIMD-versus-forced-scalar
   output comparisons and isolate core paths from checksum paths before
   drawing conclusions; do not chase the residual with `__unsafe`.
7. Clean rebuilds and optimized benchmarks. Included `.c` files and forced
   CMake compiler configurations may not track dependencies or add Release
   flags. Rebuild from clean, verify `-O3 -DNDEBUG` in the compile commands,
   and only then compare performance. If precision/token-substitution wrappers
   require `-fno-safe-c-link-check`, document that deviation and keep the
   front-end gate without the flag. For SIMD, use the audited function-level
   `__unsafe` plus `__unsafe_indexable` cursor pattern, compile every kernel
   to an object, and compare SIMD with scalar output; do not enable kernels
   just to improve the benchmark.

## 8. Enforce in CI

- A safe-c job: install the Safe C release tarball, run the count script (or
  `scripts/safe-c-check.sh` from this skill) over the in-scope files; fail on
  front-end errors or warnings, record the ownership counts. Pin the release
  version. If the port cannot reach zero warnings (see the ratchet note in
  step 5), the job may fail only on front-end errors and on warning
  *regressions* against a committed baseline — but say so in the project
  docs; the skill's script itself keeps the strict zero-warning default.
- Keep the toolchain lookup portable (no hardcoded user paths): `$SAFECXX`,
  then `safecc`/`safec++` on `PATH`, then `$SAFE_C_LOCAL` (a toolchain bin
  directory or the compiler path), then a documented `~/Tools/safe-c-*`
  convention; skip gracefully (or fail with install instructions) when no
  toolchain is present. Beware the glob picking a stale directory when
  several versions are kept side by side.
- A Dockerfile reproducing the job locally; auto-detect the platform via
  `uname -m` (works under qemu/buildx) instead of hard-coding an arch.
- Document the gates in the project README/PORT.md.

## Anti-patterns (do not do these)

- `__unsafe` blocks to silence errors — defeats the proof. The port's
  `__unsafe` sites are *trusted forges and casts* (caller buffers, fresh
  allocations, opaque casts), each documented with what it trusts; they are
  not error-silencers.
- Changing compiler flags to make an error go away (the one sanctioned flag
  is `-Wno-unused-unsafe`, because `__unsafe` sites are intentional).
- Annotating a field with a count that is only valid on one path (the
  empty-view trap class).
- Handing a `__unsafe_forge_single` pointer back as a write cursor (empty
  runtime view — indexing traps).
- Re-introducing plain pointer arithmetic "for performance" without
  re-running the check.
- Trusting a compiler-miscompile comment without a repro: verify with a
  minimal TU; if it does not reproduce, say "suspected" and keep the
  workaround.
- Guessing when no safe rewrite exists: stop and report the error and the
  file, don't paper over it.