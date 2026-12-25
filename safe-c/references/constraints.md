# Safe C constraint table: refused construct → Safe-C-legal replacement

Each row was hit while porting zlib 1.4 (the `safe-c` branch), the reference
ports (`safe-c-project/lz4-safe-c`, `safe-c-project/zstd-safe`), tinycbor 7.2
(the `safe-c` branch), and libjpeg-turbo.
"Refused" means `safecc -fsafe-c` rejects it (front-end tier) or the runtime
bounds model traps on it; the replacement column is the pattern that worked.
Safe C 0.5.28 proof commands must also specify `-fsafe-c-bounds=runtime` for
runtime-checked ports (or `proven` for a proven-bounds build).

For the generic per-error rewrite table see the upstream skill
(https://github.com/safe-c-project/safe-c-skill, `skills/safe-c/SKILL.md`)
and the full rules at
https://github.com/safe-c-project/safe-c/blob/main/safe-c-docs/rules.md.
This table focuses on the whole-codebase patterns a port needs; rows overlap
where the same construct appears at both scales.

## Caller buffers (stream in/out pairs)

| Refused | Replacement |
| --- | --- |
| Following a caller buffer pointer (`next_in`, a dictionary, a user string) anywhere in the library | Annotate the field/parameter `_Nullable _Unchecked __unsafe_indexable`; forge a bounded view of it *once* where it comes in — `__unsafe_forge_bidi_indexable(T, p, n)` with the API's count `n` — and follow only the view. The API pairs each pointer with its count; that pairing is the trusted contract, documented at each forge. **Exception — public, copyable cursor structs:** a `__bidi_indexable` member is a 24-byte fat pointer (ABI break for plain consumers) and an `_Unchecked` member may not be copied; keep such members plain and forge the view *per use* over the remaining bytes (tinycbor's `CborValue`/`CborEncoder` model). |
| A public cursor struct whose members would need a bounded view | Plain members + per-use forgery: reads/writes forge the remaining-range view (`[ptr, end)`); advances launder through a view forged over exactly the advanced count and re-forge the result as a single pointer (the advanced cursor sits one past the view, where a plain conversion traps). |
| A helper returning a caller buffer as a plain pointer | Return the *view* (its result type carries `__counted_by(n)`), or read the cursor out through a small function-level `__unsafe` helper (`__unsafe_forge_single`) and forge the view at the call site. |
| Keeping a view of a caller buffer across a call that may re-read the cursor | Re-acquire the view after the call; the borrow does not survive it. |
| A cursor field that can hold one-past-the-end (the output cursor after the last byte) | It is `__unsafe_indexable`; read it through `__unsafe_forge_single` (the sanctioned conversion). The result keeps an *empty* runtime view: indexing it traps, and converting it back to a plain pointer traps when it sits at/above the old view's end ("Pointer above bounds while casting"). Re-forge with `__unsafe_forge_single` before handing it to code that passes it on (zlib's `inf_leave` / `updatewindow`). |

## Internal state buffers

| Refused | Replacement |
| --- | --- |
| A state buffer as a plain pointer (`Bytef *window`, `Pos *head`, ...) | `_Owned` + `__counted_by(<size field>)` (`wsize`, `pending_buf_size`, `items * size`, ...), allocated through a helper that forges the result with the size asked for. |
| Assigning a counted pointer without its count ("count-group rule": the checker refuses) | A `_Set(ptr, count, new_ptr, new_count)` helper that assigns both, read and checked before either is set. A copy from a *second* local (`z_size_t n2 = n; ... n = n2;`) satisfies the rule without a plain-build `-Wself-assign`. When the rule fires on a *paired* field whose value has not changed (zlib's `z_stream`: `next_out` is `__counted_by_or_null(avail_out)`, so assigning either field demands a corresponding assignment to the other), the checker suggests a literal `x = x` self-assignment — but that warns under `-Wself-assign` in plain builds (verified: clang and GCC both warn under `-Wall`); use a refresh macro that expands to nothing outside Safe C (libpng's `PNG_ZS_REFRESH(field)` in `pngpriv.h`). |
| A count-group store that **passes the front end but traps at run time** ("Bounds check failed" on the count store) | The run-time extent of a `__counted_by` field is **the count at the time of the last pointer store**, and a forged extent is **ignored after store**. A pointer store + adjacent count store is **atomic** (extent set to the new count, no check) only when the stored pointer carries a *trust token* — a forged view, a local array, or a `malloc` result. A **self-load** store (`p = p`, i.e. `PNG_ZS_REFRESH` / `_Set(p, n, p, x)`) is **not** atomic, and a **standalone** count store of `C` requires `C` ≤ the current extent (monotonic non-increase between pointer stores). **Loop pattern:** whenever a loop must set the count to a value that could exceed the current extent, re-store the pointer as a fresh forged pair in the same block each iteration — `zs.next_in = forge_cbytes_off(base + consumed, remaining); zs.avail_in = remaining;` — forging from a tracked base + offset, **not** from the loaded field (self-referential forges are rejected by the front end). Count 0 and NULL stores always pass; the library's own calls (zlib `inflate`/`deflate`) only *decrease* the counts, so they are safe. This is the model behind the toolchain's `_View z_stream` — it ships `share/safe-c-types/zlib.h`, which `#include_next`s the real header and re-declares `z_stream` as `struct _View z_stream_s` with explicit `__counted_by(avail_in) next_in` / `__counted_by(avail_out) next_out`, and it wins over both system and port `zlib.h`. |
| A forged count-group pointer store the front end **won't pair** with its count store | Pairing is **per branch/basic block** and **by matching the extent expression**: the forged store and the count store must be in the same branch, and the checker matches them by the extent expression — two separate macro recomputations of the extent fail, while a single shared local used for both passes. The "multiple consecutive assignments to a dynamic count [pointer] must be simplified" rule spans **both** members: a `PNG_ZS_REFRESH` (self-assign) followed by any later assignment to the same member (even with the other member's stores in between) is an error. |
| Storing a malloc-style allocator result directly | Forge it with the size asked for (`__unsafe_forge_bidi_indexable(void*, p, items * size)`), then cast to the element type in a small `__unsafe` function: a fresh allocation forges cleanly only as *bytes* (a multi-byte element type trips the runtime forge bounds check). |
| Freeing through the stream's allocator while the field is a borrow | Pass the field out with `_Take()` (move, leaving null) or keep a small function-level `__unsafe` free helper; "passed to Z_FREE: this is a borrow, not an owner" is a documented ownership-category error otherwise. |
| An interior cursor (a pointer into an owned buffer, e.g. `pending_out` into `pending_buf`) | `_Unchecked` (kept for its value) or forged per use; arithmetic and copies through it happen in `__unsafe` with both sides forged to the exact byte count. A plain assignment like `s->pending_out = s->pending_buf;` needs no `__unsafe`. |

## Opaque pointers and casts

| Refused | Replacement |
| --- | --- |
| Casting `void*` state to the concrete struct inline (`(deflate_state *)strm->state`) | A small function-level `__unsafe` helper that only casts (`Z_deflate_state_cast`), returning null for null; the call site stays ordinary code. One helper per cast, each with a comment saying the memory holds no pointers the cast would forge. |
| The allocator's `voidpf`/`void*` parameters | A small function-level `__unsafe` helper per direction (allocate-forge, cast-to-voidpf, zero-a-struct). |
| A back pointer (`state->strm`) followed anywhere | `_Unchecked` field; read it out through a small `__unsafe` helper (`Z_of_strm`) that returns a plain pointer. The borrow does not survive calls that may change the owner — re-acquire after `deflate()`/`flush()`-style calls (the "used after the call" ownership category). |
| A caller-owned borrow stored in state (`gzhead`) | Same: `_Unchecked`, read out through a helper, checked for null, then followed as a plain pointer. |
| Taking the address of a field to pass it to a `T**` parameter ("pointer to a pointer parameter has no rule") | Thread a local (`code *__single z_next = state->next; f(&z_next, ...); state->next = z_next;`) and document the error as accepted, as lz4 does. |

## Strings and byte scans

| Refused | Replacement |
| --- | --- |
| Following a NUL-terminated caller string (`gz_header.name`) | Annotate the field `__null_terminated` (the API contract); follow it through the sanctioned `__null_terminated_to_indexable` conversion — a run-time terminator scan that traps if the caller broke the contract. The view's upper bound is the terminator's address (the NUL is *not* in the view), so the length is `__ptr_upper_bound(q) - q`, and loops that write the string synthesize the terminator at the end. |
| Indexing a NUL-terminated parameter (`s[i]`) in a pure copy loop | Refused: "array subscript on '__terminated_by' pointer ... is not allowed". Two sanctioned alternatives: the `__null_terminated_to_indexable` conversion above (when you need bounds/length arithmetic), or a plain pointer walk (`*p`, `p++`) — simpler and what libpng's `png_image_error_errno` uses to copy the message into a local buffer. |
| Passing a local buffer to a function that copies it but does not keep it | Refused: "a buffer passed as a terminated string is checked for its terminator only for the call, but 'p' may keep the pointer". When the callee genuinely copies (libpng's `png_image_error` → `png_safecat`), mark the parameter `_Noescape` behind a project macro (`PNG_NOESCAPE`, empty for stock compilers); callers may then pass stack buffers. Do not launder with `__unsafe` — the annotation is the honest contract. |
| A libc function the checker rejects for thread safety (`strerror`: "may write its text into one buffer every thread shares, so two threads calling it race") | Use the checker's suggested alternative (`perror`, or print `errno` as a number). If the project's API restrictions also block the alternative — libpng's `_POSIX_SOURCE` hides the C99 `snprintf` declaration on macOS — format the number by hand into a local buffer (libpng's `png_image_error_errno`). Do not launder `strerror` with `__unsafe`: the race is real. |
| Annotating a string field with a count that is only valid on one path | The gzip-header bug class: `name` counted by `name_max` is fine when *reading* a header but 0 on the *write* path, so the enforced view was empty and any access trapped. Annotate by the contract that holds on every path (`__null_terminated`), and test every path. |
| Hand-written byte-scan/SWAR loops with pointer arithmetic | `string_view`-style monotone cursors and `find`-based loops where the language has them; in C, keep the loop but index through a forged counted view — the checks are per-access, and the portable path must compute identical results (byte-identical gate). |
| A helper parameter that takes both NUL-terminated strings and raw buffers | `const char *` params are inferred terminated *even with `_Unchecked`* (a counted buffer passed to one is terminator-scanned and traps if the NUL is outside the count); `const void *` params refuse terminated-string args. Pick the type by which caller you can launder, and for a counted buffer whose NUL sits one past the count (open_memstream: `p[size]`), forge a view *including* the terminator before `__unsafe_null_terminated_from_indexable` — its run-time scan stays within the source's view. |
| `memcpy` between two views that overlap by design (window copies, match copies) | `__unsafe` with both sides forged to the exact byte count; the overlap is the algorithm, not a bug. A helper that *returns* the destination would re-bind the caller's cursor to a narrow (or empty) view — return nothing and let the caller advance its own cursor. |

## Control flow and checker mechanics

| Refused / refused-in-practice | Replacement |
| --- | --- |
| `goto` / labels | The port kept zlib's `goto inf_leave` (Safe C has no rule against it in C); in code without such a structure, use flags. Do not restructure what the errors do not point at. |
| Chained assignment `a = b = expr` to two counted fields (crashes the checker: `FinalizePreAssignCheck` assert) | Split into two assignments. |
| Static initializers of pointer fields ("cannot check static initializers", ClangIR limitation) | Document them as a known limitation; the fields are borrows of global data. |
| A function marked `__unsafe` whose body would pass the checks | Rejected by the compiler ("keep them on"): put only the lines that need it in `__unsafe { }` blocks instead. |
| The address of a local `T *` passed to a `T **` out-parameter (the checker's suggested declarations loop — each fix produces a new mismatch) | A one-field struct slot: `struct { T *__single x; } slot; f(&slot.x, ...);` — the member carries exactly the required annotation and its address is accepted. |
| An `__unsafe { }` block inside a function-level `__unsafe` function | Redundant — the function-level annotation already covers the body; review passes remove these. |
| Assigning an uncounted owned pointer to a counted field | "Assigning ... with count value of N ... always fails": assign from a constant-counted source (an array member of the same struct, e.g. `state->lencode = state->codes;`) or forge. |
| Arithmetic on a *single* (bounds-less) pointer | Refused even inside an `__unsafe` block. For audited SIMD kernels, use function-level `__unsafe` together with `__unsafe_indexable` local cursors or bounded views; otherwise launder through a local inside a small `__unsafe` block. |
| A function-pointer-array field (or a pointer field of a `malloc`'d element reached through a large struct) that **traps at run time** with a UBSan "Alignment, null, or object-size error" on a plain read | The trap fires when a **conditional write to the same field is visible in the same function** (e.g. `if (s->read_filter[0] == NULL) init(s); … s->read_filter[i](…)`), even though the read itself is in bounds. Reading the field alone, or with no visible write, is fine. Workaround: read the field through a **raw offset load** — `char * __unsafe_indexable b; __unsafe { b = (char *)p; return *(T *)(b + offsetof(struct, field) + i * sizeof(void*)); }` in a small `__unsafe` helper (the same pattern as reading `__single` struct fields out). Verified: the raw load bypasses the object-size check; the plain `s->field[i]` read does not. |
| A sanctioned conversion refused in one function but accepted in an identical one elsewhere | Checker inconsistency (seen with `__null_terminated_to_indexable` in `deflateBound` vs `deflate`): keep the `__unsafe` block, comment it, report upstream. |

## Whole-codebase and build-system lessons

| Refused / trap | Replacement |
| --- | --- |
| A forge view is too short at run time even though the front-end gate passes | `__unsafe_forge_bidi_indexable(T, p, n)` takes **bytes**. Use an element-count wrapper that multiplies by `sizeof(*(T)0)` and a separate byte-count macro; audit every call site and run runtime tests. |
| `setjmp()`/`longjmp()` error recovery breaks after being wrapped in a helper | Call `setjmp()` directly in the function owning the `jmp_buf`; never use a helper for the jump target. A narrow `__unsafe` block can isolate the libc boundary without changing that ownership. |
| Safe C link signatures differ across precision or token-substitution wrappers | If `-fno-safe-c-link-check` is unavoidable, document the reason and keep the front-end gate without that flag. Do not use it to suppress front-end diagnostics. |
| A valid zero-element loop or rounded allocation traps after adding invariant checks | Skip work when the logical count is zero, and forge the actual allocated extent (including alignment padding), rather than aborting valid legacy paths. |
| A forced-CMake-compiler build is unoptimized or does not rebuild included sources | Clean rebuild, explicitly verify Release flags such as `-O3 -DNDEBUG`, and do not trust incremental dependency tracking for included `.c` files. Benchmark only after confirming the flags. |
| NEON load/store builtins fail with `SC0043` | Safe C 0.5.27+ function-level `__unsafe` can cover the builtin diagnostics, but plain cursor arithmetic still fails. Use `__unsafe_indexable` local cursors or bounded views, keep public ABI declarations plain, audit row/plane/block/tail extents, compile every kernel to an object, and compare SIMD with scalar output. Do not enable SIMD merely with `WITH_SIMD=ON`. |
