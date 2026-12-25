---
name: safe-c
description: >-
  Write or port C code to be Safe-C-legal (verified by the Safe C compiler,
  safecc -fsafe-c with an explicit bounds mode and -fsyntax-only). Use when
  asked to make a C codebase Safe C-compliant, to annotate buffers/ownership
  (_Owned, __counted_by, _Nullable), to set up a Safe C proof check (script,
  CI job), or to run a review pass that removes __unsafe escape hatches.
license: BSD-3-Clause
compatibility: >-
  Designed for coding agents with shell access (Claude Code, Codex CLI, and
  similar). Requires the Safe C toolchain (safecc); the check script skips
  gracefully when it is missing.
disable-model-invocation: false
argument-hint: "[project directory] [files to check]"
metadata:
  author: Cristian Adam
  version: "1.0"
  category: tool
---

# Safe C Porting & Verification

Safe C (https://github.com/safe-c-project/safe-c) is a hardened C dialect:
code that compiles under `safecc -fsafe-c` is *provably* free of memory-unsafe
constructs outside `__unsafe` (no out-of-bounds access, no use-after-free, no
dangling pointers). Upstream also ships an official per-file skill
(https://github.com/safe-c-project/safe-c-skill, `skills/safe-c`) that fixes
errors one at a time as the compiler reports them. This skill is the
complement: it is for **porting whole codebases** — choosing the annotation
model, restructuring buffers around it, and setting up the verification
harness. Use upstream's loop for single-file fixes; use this skill (and its
playbook) for ports.

Distilled from the zlib 1.4 port (`safe-c` branch), following the conventions
of the two reference ports: `safe-c-project/lz4-safe-c` and
`safe-c-project/zstd-safe`.

## Setup

1. Check for the compiler: `safecc --version`. If it is missing:
   - macOS and Linux: `brew install safe-c-project/tap/safe-c`
   - or download a package from
     https://github.com/safe-c-project/safe-c/releases/latest
     (it unpacks to a `safe-c-<os>-<arch>` directory).
2. Safe C needs a hardened libc++/libc (its bounds checks come from there);
   on macOS export `SDKROOT=$(xcrun --show-sdk-path)` before compiling.
   Safe C 0.5.28 also requires an explicit bounds mode; the runtime-checked
   ports use `-fsafe-c-bounds=runtime` (use `proven` only for a proven-bounds
   build).
3. Install the official upstream skill if you also do single-file fixes:
   Claude Code: `/plugin marketplace add safe-c-project/safe-c-skill` then
   `/plugin install safe-c@safe-c-project` (Codex: `codex plugin marketplace
   add safe-c-project/safe-c-skill` + `codex plugin add safe-c@safe-c-project`).

## The proof check

The only ground truth is the compiler, in two tiers:

```bash
# front-end tier: bounds, null, types, casts — must be ZERO
safecc -fsafe-c -fsafe-c-bounds=runtime -fsyntax-only -ferror-limit=0 -w -I. \
  -mllvm -safe-c-ownership=false <file.c>

# full tier: adds the ownership rules — counted, but NOT a gate
safecc -fsafe-c -fsafe-c-bounds=runtime -fsyntax-only -ferror-limit=0 -w -I. <file.c>
```

For Safe C 0.5.28, the explicit bounds flag is required.  `runtime` matches
ports that rely on hardened runtime checks; `proven` is for code built with a
proven-bounds contract.  Do not use either mode to suppress diagnostics.

The front-end tier is the gate: zero errors, zero warnings (except
`-Wunused-unsafe`, which is suppressed). The ownership tier is *counted and
documented by category, not gated*: the reference ports ship with them (lz4
done at 68; zlib at 104) because the suggested fixes (a small `__unsafe`
function per cast) would hide the trust from the call sites. `scripts/
safe-c-check.sh` wraps both tiers with a portable toolchain lookup.

## The annotation model (what a C port looks like)

Full table with examples: `references/constraints.md`. The pieces that shape
the design the most:

1. **Caller buffers are borrows, followed only through bounded views.**
   A `next_in`/`next_out`-style pair (pointer + count from the API contract)
   is annotated `_Nullable _Unchecked __unsafe_indexable`; the library
   forges a bounded view of it *once*, where it comes in
   (`__unsafe_forge_bidi_indexable(T, p, n)`), and every later access is
   checked against that view at run time.
2. **Internal state buffers are owned and counted.**
   `_Owned` + `__counted_by(<size field>)`, assigned through a `_Set(ptr,
   count, new_ptr, new_count)` helper so pointer and count move together —
   the count-group rule refuses assigning a counted pointer without its
   count in the same scope.
3. **Cursors that can hold one-past-the-end** are read through
   `__unsafe_forge_single` (the sanctioned conversion); such a pointer keeps
   an *empty* runtime view — indexing it traps. Never hand one back as a
   write cursor.
4. **Opaque casts go through small function-level `__unsafe` helpers** —
   `void*` state casts, the allocator's `voidpf`, `void*` for `memset`. One
   documented helper per cast, never an inline cast.
5. **Back pointers and caller-owned borrows are `_Unchecked` fields**, read
   out through small `__unsafe` helpers; the borrow does not survive calls
   that may change the owner — re-acquire after them.
6. **NUL-terminated caller strings** are `__null_terminated` fields, followed
   through the sanctioned `__null_terminated_to_indexable` conversion (a
   run-time terminator scan that traps on a contract violation); the view's
   upper bound is the terminator's address, so the length is the distance.
7. **SIMD/asm paths require an explicit trust review.** Intrinsics can be
   enabled under `__SAFE_C__` when each kernel has an audited function-level
   `__unsafe` boundary and explicitly annotated cursors; assembly paths remain
   disabled unless separately ported. Portable fallbacks must compute
   identical results (a byte-identical-output gate proves it).

### SIMD and assembly paths

Safe C 0.5.27 and later support function-level `__unsafe` for audited SIMD
kernels.  This covers NEON load/store builtin diagnostics such as `SC0043`,
but it does **not** make plain pointer arithmetic or indexing legal.  Use
`__unsafe_indexable` on the kernel's local row/plane/coefficient cursors (or
forge bounded views), while keeping public prototypes and structure layouts
unchanged.  The zlib, libpng, and libjpeg-turbo ports demonstrate this pattern.

Audit every row, plane, block, tail buffer, alignment, and padding extent at
the kernel boundary.  Do not enable a whole SIMD directory merely because
`WITH_SIMD=ON`: compile every in-scope kernel to an object, test the SIMD path
against the portable path byte-for-byte, and retain a scalar fallback where
required.  x86 NASM and other assembly paths remain outside the Safe C core
unless they have their own audited port.  CMake feature probes may need
pre-set cache values under `safecc`, but the actual kernels must still pass
the front-end and object gates.

## Agent rules (from upstream, applied to ports)

- Never silence an error with `__unsafe` to make a file compile; never change
  compiler flags to make an error go away. If no safe rewrite exists, stop
  and report — don't guess.
- Don't rewrite code the errors don't point at (for ports: restructure only
  what the ownership model forces you to).
- A function's result may borrow from its parameters; it may not borrow from
  a local.
- After the file compiles, build and run the tests: out-of-bounds indexes
  trap at run time under hardened libc.
- Every `__unsafe` site carries a comment saying what it trusts and why the
  safe rewrite is impossible.

## Porting playbook

Step-by-step procedure (scope, annotation pass, structural pass, review
passes, verification, benchmarking): `references/porting-playbook.md`. In
short:

1. Get the toolchain, pick the scope (core files; I/O wrappers and tests may
   stay plain C — Safe C objects link with stock objects), baseline the
   error counts per file.
2. Annotate the public structs first (nullable/counted/owned), behind macros
   that expand to nothing for every other compiler.
3. Fix the *structural* issues: internal buffers owned + counted with `_Set`,
   caller buffers as borrows with views forged at entry, opaque casts through
   helpers.
4. Drive the front-end tier to zero errors and zero warnings; document the
   ownership errors by category.
5. Run review passes that remove `__unsafe` blocks which buy no safety
   (patterns listed in the playbook); each removal verified against the
   compiler and the test suite.
6. Verify: build plain and Safe C libraries side by side; round trip,
   byte-identical output, cross-decode, and a regression gate per latent bug
   found.
7. Benchmark and report the residual honestly (zlib core: 1.01-1.03x at
   levels 6/9; end-to-end gzip decompression 1.88x is dominated by the
   disabled hardware CRC-32, not the Safe C code).
8. Add the CI job so the proof is enforced on every commit, with a portable
   toolchain lookup that skips gracefully when the toolchain is absent.

## Gotchas learned the hard way

- `__unsafe_forge_bidi_indexable` is pointer-identity at run time: it records
  the view `[p, p+n)` and every later read/write is checked against it,
  **even inside `__unsafe`** (which lifts compile-time rules only). It
  performs no run-time validation of the range — the forge is a trusted step.
- `__unsafe_forge_single` keeps an **empty** runtime view: indexing it at all
  traps. Never hand such a pointer back as a write cursor.
- Converting a bounded pointer to a plain pointer is checked at run time: it
  traps ("Pointer above bounds while casting") when the pointer sits at or
  above the view's end — e.g. an output cursor after the last buffer byte was
  consumed. Re-forge such a cursor with `__unsafe_forge_single` before
  passing it on.
- Arithmetic on a plain (bounds-less) pointer is a compile error — and a
  *single* pointer's arithmetic is refused even inside an `__unsafe` block.
  For audited SIMD kernels, use function-level `__unsafe` together with
  `__unsafe_indexable` local cursors (or forged bounded views); do not treat
  `__unsafe` alone as permission for pointer arithmetic.
- Assigning an uncounted owned pointer to a counted field "always fails";
  assign from a constant-counted source (an array member of the same struct)
  or forge.
- The ownership checker reports cast/conversion errors even inside
  `__unsafe { }` blocks (a block lifts every rule except ownership).
- A function marked `__unsafe` whose body would pass the checks is *rejected*
  ("keep them on") — put only the lines that need it in `__unsafe { }`
  blocks instead.
- Chained assignment `a = b = expr` to two counted fields crashes the
  checker; split them. Static initializers cannot be checked (ClangIR
  limitation); document them.
- An annotation valid on one path can be empty on another: the gzip-header
  `name` was counted by `name_max`, which is 0 on the write path, so the
  enforced view was empty and any `deflateSetHeader` + `deflate` trapped.
  Test every path that touches an annotated field, not just the read path.
- Sanctioned conversions can be context-dependent (the same
  `__null_terminated_to_indexable` conversion is accepted in one function and
  refused in another): that is a checker inconsistency — keep the `__unsafe`
  block and report it upstream.
- A `~/Tools/safe-c-*` glob for the toolchain can pick a stale directory when
  several versions are kept side by side; set `SAFECXX` explicitly then.
- **A `__bidi_indexable` pointer is a fat pointer (24 bytes: pointer +
  lower/upper bounds), so it must never be a member of a public struct.** It
  changes the struct layout, making a Safe C-built library ABI-incompatible
  with every plain-compiled consumer (tinycbor: `sizeof(CborValue)` was 32
  plain vs 48 Safe C, and every parser test crashed). An `_Unchecked` member
  is 8 bytes but may not be *copied* ("a copy would share it") — fatal for an
  API that copies cursor structs by value. Keep such members **plain** and
  forge the bounded view **per use** over the bytes that remain (tinycbor's
  cursor model). The compiler's front-end tier does not catch this — only
  running the plain-built test suite against the Safe C library does.
- **A green front-end gate does not mean the library works.** The gate is
  `-fsyntax-only`; ABI breakage and run-time traps (one-past-the-end
  conversions, terminator scans, bounds checks) only appear when you build and
  run the tests against the Safe C artifact. Always do the full
  build-and-test cycle, and make sure the artifact under test is really the
  Safe C one: swapping a prebuilt `lib*.a` into a plain build tree gets
  silently overwritten when make rebuilds the archive from the plain objects —
  swap the per-source `.o` files instead.
- **The ownership tier blocks a real build.** `safecc -fsafe-c` with ownership
  on rejects the documented residual (hundreds of errors in tinycbor), so the
  library build passes `-mllvm -safe-c-ownership=false`; the gate is the
  front-end tier, ownership is counted and documented, not gated.
- **CMake feature checks fail under safecc** (`check_symbol_exists`,
  `check_c_source_compiles`): their test programs are not Safe-C-legal
  (pthread, open_memstream, ...), so features get silently disabled. Pre-set
  the affected cache variables (e.g. `-DHAVE_OPEN_MEMSTREAM=ON`).
- **`const char *` parameters are inferred NUL-terminated even when marked
  `_Unchecked`**, and passing a counted/indexable buffer to one triggers a
  run-time terminator scan that traps if the NUL is outside the counted range
  (open_memstream's buffer is terminated at `p[size]`, one past the count).
  `__unsafe_null_terminated_from_indexable` is *not* a pure relabelling — its
  scan runs within the source's view; forge a view that includes the
  terminator byte first. Conversely a `const void *` parameter refuses a
  terminated-string argument ("requires a linear search for the terminator"),
  so pick the parameter type by which caller you can launder.
- **Raw Safe C annotations in public headers can silently "work" in plain
  builds on one platform and break on others.** libpng's `png.h` spelled
  `__counted_by(4)` directly on parameters instead of using its own
  `PNG_COUNTED_BY()` macro; Apple's SDK `sys/cdefs.h` defines
  `__counted_by(N)` as an empty macro, so stock-clang/macOS builds passed
  while a GCC/Linux build would fail to parse the header. Always route
  annotations through the project's own macros that expand to nothing for
  every stock compiler; never rely on a system header's compatibility shim.
- **The checker rejects some legacy libc functions on thread-safety grounds,
  and the sanctioned replacement may itself be unavailable.** `strerror()` is
  refused ("may write its text into one buffer every thread shares, so two
  threads calling it race"); the suggested fix is to print `errno` as a
  number. But libpng restricts itself to the C89/POSIX API (`_POSIX_SOURCE`
  in `pngpriv.h`), which on macOS hides the C99 `snprintf` declaration, so
  the digits must be formatted by hand (libpng's `png_image_error_errno`).
  Do not launder `strerror` with `__unsafe` — the race is real.
- **Passing a local buffer to a function that copies it but does not keep it
  needs `_Noescape`.** The checker refuses: "a buffer passed as a terminated
  string is checked for its terminator only for the call, but 'p' may keep
  the pointer". When the callee genuinely copies (libpng's `png_image_error`
  → `png_safecat`), mark the parameter `_Noescape` behind a project macro
  (`PNG_NOESCAPE`); callers may then pass stack buffers. For a pure copy
  loop over a `const char *` parameter, walking it with `*p`/`p++` is also
  accepted (indexing a `__terminated_by` pointer is not) and is simpler than
  `__null_terminated_to_indexable` when no bounds arithmetic is needed.
- **Splitting a tagged union into plain structs for Safe C can drop load-bearing
  aliasing.** tinycbor's `CborEncoder.data` union aliased `ptr` with `writer`,
  which is how nested containers inherited the caller's sink function in writer
  mode; after the split they called a garbage pointer (SIGSEGV). Audit every
  read/write of the aliased members, and let the test suite gate the result.
- **The address-of-a-local-double-pointer out-parameter pattern can loop the
  checker's own suggestions** (each suggested declaration produces a new
  mismatch). Workaround: a one-field struct slot, e.g.
  `struct { const void *__single chunk; } slot;` — the member carries exactly
  the required annotation and `&slot.chunk` is accepted.
- **Several pointers sharing one count field is not annotatable.** libpng's
  `row_buf`/`prev_row`/`big_row_buf`/`big_prev_row`/`try_row`/`tst_row` all
  describe the same `rowbytes`: `__counted_by(rowbytes)` on any of them makes
  every `rowbytes` assignment demand a paired assignment to *all* of them,
  and `_Set`/self-assignments do not satisfy the checker (assigning a counted
  pointer demands the count in the same scope, which then demands the other
  pointers). Keep the fields plain and forge a bounded view **per use** from
  the struct (`png_row_buf_view(png_ptr)` = forge over `row_buf`/`rowbytes`).
  The same applies to constant counts: `__counted_by(PNG_MAX_PALETTE_LENGTH)`
  on a field that may be `NULL` makes every `= NULL` / fresh-allocation
  assignment "always fail".
- **`__unsafe { }` does not lift count-group or `__sized_by` checks.**
  `memset` on a `__single` pointer, `zstream.avail_in = …` after `next_in`
  was set in another scope, and `rowbytes` assignments all still error inside
  `__unsafe`. Fix with a forged view (`__unsafe_forge_bidi_indexable` inside
  `__unsafe`, then operate on the view) or `_Set(ptr, count, new_ptr,
  new_count)` — but `_Set` errors with "multiple consecutive assignments"
  when the pointer was assigned immediately before; in that case a plain
  assignment in the same scope is already fine.
- **`__unsafe_forge_bidi_indexable` takes a pointer type** (`char *`, not
  `char`), must be called inside `__unsafe`, and its result must be stored in
  a `T * __bidi_indexable` local (guarded with `#ifdef __SAFE_C__` / plain
  fallback). A `PNG_UNSAFE_BEGIN`/`END` pair used as an `if` branch breaks
  `else` binding (`do { … } while (0);` / `__unsafe { … } ;` is a separate
  statement) — wrap the branch in braces.
- **`_Nullable` goes after the `*`** (`void *_Nullable`, `char * PNG_NULLABLE`);
  `_Nullable void *` is rejected ("cannot be applied to non-pointer type").
  Annotating a return type through a macro (`PNG_FUNCTION(void *_Nullable, …)`)
  does not reliably take effect — `return NULL` still errors; wrap legitimate
  NULL returns in `PNG_UNSAFE_BEGIN` instead of fighting the inference.
- **`__null_terminated` on struct fields that are interior pointers into one
  packed allocation hurts.** libpng's `png_text.key`/`lang`/`lang_key`/`text`
  are offsets into a single buffer; annotating them makes arithmetic by more
  than one error ("can only increase the value by one"). Keep them plain
  and forge one bounded view over the whole allocation, setting the fields
  from offsets into the view.
- **A green `-fsyntax-only` gate does not mean `safecc` can codegen the file.**
  Safe C 0.5.25 aborts (SIGABRT, IR generation) compiling `pngread.c` to an
  object while `-fsyntax-only` passes; the crash is flag-independent
  (`-O0`/`-g0`/`-Xclang -disable-llvm-passes` all crash). Compile every
  in-scope file to an object as a separate verification step, and bisect
  crashes by `#if 0`-ing function ranges (cut at function boundaries).
  Report such crashes as compiler bugs, not port errors.
- **Helpers defined only under `__SAFE_C__` in a shared header need plain
  fallbacks in the same header** (`#else` branch with the plain cast), or the
  stock build fails with undeclared-function errors. Per-file local fallbacks
  (as parallel agents will write) then duplicate the header's — centralize
  them and delete the locals.
- **A green front-end count-group pass does not mean the store is safe at run
  time — the extent model is count-driven, not forge-driven.** For a
  `__counted_by` field the run-time extent is the count at the last pointer
  store; a forged extent is ignored after store. A pointer+count store is
  atomic (no check) only when the pointer carries a trust token (a forge, a
  local array, a `malloc`); a self-load (`p = p`) is **not** atomic, and a
  standalone count store of `C` requires `C` ≤ the current extent. In a loop,
  re-store the pointer as a fresh forged pair each iteration
  (`next_in = forge_cbytes_off(base + consumed, remaining); avail_in =
  remaining;`) rather than a self-refresh. The toolchain's `_View z_stream`
  (its own `share/safe-c-types/zlib.h`, which wins over system and port
  `zlib.h`) is the case that bites. Full model + front-end pairing rules:
  `references/constraints.md`.
- **UBSan "Alignment, null, or object-size error" on a plain read of a
  function-pointer-array field** (or a pointer field of a `malloc`'d element
  reached through a large struct) fires when a conditional write to the same
  field is visible in the same function, even though the read is in bounds.
  Read the field through a raw offset load in a small `__unsafe` helper
  (`*(T *)((char *)p + offsetof(struct, field) + i * sizeof(void*))`) — the
  raw load bypasses the check, the plain `s->field[i]` read does not.
- **Every hardened-libc memory/file op checks the runtime view of its buffer
  args** — `memcpy`, `memset`, `memcmp`, `fread`, `fwrite` all trap ("Bounds
  check failed") when the pointer's view is smaller than the operation. A
  plain `T *` has a one-element view, so any multi-byte op on it (or `p[i]`
  with `i > 0`) traps; forge a view — **both sides**, when either is plain —
  before the call. `strlen` is the exception: it scans to NUL and does **not**
  check.
- **`__counted_by(N)` on a *function parameter* is a plain-clang no-op on
  macOS** (the SDK `sys/cdefs.h` shims it empty), so — unlike a counted
  *struct field*, which changes layout — it can sit in shared code without a
  `#ifdef` on that platform (still prefer the project macro for portability).
  When enforced, `N` must be ≤ the buffer extent the caller actually passes,
  or the hardened call traps: annotate by the bytes the callee genuinely
  touches (libpng's `optimize_cmf` reads only `data[0]`/`data[1]` →
  `__counted_by(2)`, not the larger `data_size`).
- **Forging a view at the wrong offset is a silent data-corruption bug the
  syntax gate won't catch.** libpng's `png_combine_row` forged the row view
  over `row_buf` (offset 0 = the filter byte) instead of `row_buf + 1` (the
  data); every decoded row came out shifted one byte (the filter value leaked
  into pixel 0) and the front-end gate stayed green (the view was wide
  enough). Only a byte-for-byte decode comparison against the pre-port build
  caught it. When a buffer has a leading header byte, forge over the full
  `n + 1` buffer and step the view past the header.

## Additional lessons from libjpeg-turbo

- **`__unsafe_forge_bidi_indexable` takes a byte count, not an element
  count.** Use separate project macros for element-count and byte-count
  callers (for example, multiply by `sizeof(*(T)0)` in the former), and audit
  every call site. A short view can pass `-fsyntax-only` and still trap on the
  first out-of-range access at run time.
- **Never wrap `setjmp()` in a helper function.** The jump target must be in
  the function that owns the `jmp_buf`; use direct calls in that function and
  isolate only the libc non-local-exit boundary with a narrow `__unsafe` block
  when required.
- **Precision or token-substitution wrappers can make Safe C link signatures
  incompatible.** If `-fno-safe-c-link-check` is unavoidable, document the
  reason and keep the front-end gate running without that flag; never use it
  to hide front-end errors.
- **Forge the actual allocation extent, not just the logical element count.**
  Zero-component loops must remain valid, and allocations rounded up for MCU
  alignment need views covering the rounded extent.
- **Clean rebuilds matter.** Included `.c` files and forced-CMake-compiler
  setups may not track header dependencies or add Release optimization flags.
  Rebuild from clean and explicitly verify `-O3 -DNDEBUG` before benchmarking.
- **SIMD builtins need their own trust review.** NEON load/store builtins can
  fail with `SC0043`; Safe C 0.5.27+ function-level `__unsafe` can cover those
  diagnostics, but plain cursor arithmetic still needs `__unsafe_indexable`
  or bounded views. Keep public ABI declarations plain, audit all extents,
  compile every kernel to an object, and compare SIMD with scalar output.
  See “SIMD and assembly paths” above.
