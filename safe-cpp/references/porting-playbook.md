# Safe C++ porting playbook

Order of operations for porting an existing C++ codebase (or writing new
Safe-C++-legal code), distilled from the markus pmr/arena → Safe C++ port.

This is the *porting* procedure. For fixing individual files as errors appear,
use the upstream per-file skill
(https://github.com/safe-c-project/safe-c-skill, `skills/safe-cxx`): check one
file, read the first error, apply its suggested safe rewrite, repeat. The two
approaches compose — restructure the ownership model first (this playbook),
then sweep remaining per-file errors with the upstream loop.

## 0. Prerequisites

- Toolchain: `brew install safe-c-project/tap/safe-c`, or a Safe C++ release
  package (https://github.com/safe-c-project/safe-c/releases). On Linux CI use
  `safe-c-linux-x86_64.tar.gz`; on macOS arm64 the local toolchain lives
  wherever you install it (the check script accepts `$SAFECXX`). Safe C++ needs
  libc++ (hardened libc++ provides the bounds checks).
- A working test suite you can run after every change. The proof check only
  proves *memory safety legality* — it says nothing about behavior.
- Ideally a byte-for-byte output comparison harness (render/serialize the
  pre-port version, diff against the ported one on the test corpus + fuzz
  corpus).

## 1. Baseline the errors

Write a minimal TU that includes the whole library and exercises the public
API (parse, render, the streaming/extension entry points), plus one TU per
executable. Run:

```bash
safec++ -fsafe-cxx -fsyntax-only -std=c++20 -ferror-limit=100000 -I. check.cc
```

`-ferror-limit=100000` matters: the first run on a large header produces
thousands of errors; you need the full list to triage. Group them by category
(raw pointer member, pmr, borrow-across-call, lambda capture, ...). The
categories map 1:1 to `constraints.md`.

## 2. Fix the ownership model first

Everything else is local; these are structural and change the shape of the
code:

1. **Nodes own their strings.** Replace `std::string_view content` fields with
   `std::string content`. Delete the shared string-storage/deque/chunk pool
   and any copy-constructor "rebase views" logic — with owned nodes, copies
   are plain deep copies and the document is self-contained.
2. **Delete the ID-indirection pools** if they only existed to keep views
   stable (`std::pmr::vector<BlockNode> block_nodes` + `BlockNodeId`). Hold
   values directly (`std::vector<BlockNode>`); nested containers own their
   children. This also deletes the `AddBlock`/`AddBlockId` plumbing.
3. **Delete pmr/arenas.** `Result<T>` → `std::optional<T>`. Scratch buffers
   become plain `std::vector`/`std::string` members. Replace the arena's role
   (cheap transient content) with moves: nested parsers take content by
   rvalue reference and move it into their line buffer.
4. **Split owned scratch from view classes.** Parser classes become
   `[[gsl::Pointer]]` views borrowing (text, refs, pool, state); an owned
   `InlineState`-style struct holds the scratch vectors, caches, and free
   lists, reused across parses. This is the single most important refactor
   for making the overlap rules bearable.

## 3. Fix borrows and overlaps

Walk every remaining error:

- Borrow across a mutating call → copy/move the span out, or compute the
  dependent values before the call. Add a short comment at each site saying
  why the span is owning (future readers will "optimize" it back to a view).
- Overlapping arguments → move scratch out of the state, call, move back.
- Member pointer threading → pass the object as a parameter (renderers and
  debug printers thread the `Document&` through every method instead of
  storing `doc_`).

## 4. Replace hand-written scanning

SWAR loops, `memcpy`-a-word tests, 8-wide unrolled scans, `FindNextLineEnding`
style helpers: all refuse (pointer math) and all can be replaced by
`std::string_view` methods that are vectorized anyway:

- Single-terminator scans: `sv.find(c, pos)`.
- Multi-terminator (line breaks + NUL): three monotone cursors, each
  `find(c, pos)` re-advanced only when it falls behind the current position —
  O(n) total.
- Escaping/encoding hot paths: `find`-based loop for long spans (>= ~48
  bytes), keep the byte-by-byte table scan for short ones if it benchmarks
  better. Verify byte-identical output.

## 5. Lambdas, visitors, recursion

- `std::visit` + capturing lambda → `if/else` chain of
  `holds_alternative`/`get`. Mechanical, verbose, fine.
- Mutually recursive `std::function` → static free functions with threaded
  arguments.
- Lambdas capturing state that Safe C++ flags as an overlap → promote state to
  members, lambda body to methods.

## 6. I/O

- Input: `std::getline` loop. To preserve bytes exactly, track
  `ends_with_newline = !std::cin.eof()` *inside* the loop and re-append the
  final `\n` only when the input had one. Do not use `gcount()` after the
  loop (dead code).
- Output: `std::fputs(s.c_str(), stdout)` + `std::fflush`. Remember: fputs
  truncates at NUL — guarantee output is NUL-free (parsers should replace
  input NULs with U+FFFD anyway).
- `argv`: build a `std::vector<std::string>` once; Safe C++ refuses indexing
  `argv[i]` directly in some configurations.

## 7. Verify

1. Full test suite green (spec tests + extension tests + unit tests).
2. Byte-for-byte output diff vs the pre-port binary over the test corpus and
   the fuzz corpus.
3. Fuzz corpus replay through both the batch and streaming paths
   (`fuzz_target corpus_dir`), plus a sanitizer build if available.
4. `safe-c-check.sh` (or the raw `safec++` invocation) → 0 errors, 0
   `__unsafe`.
5. Benchmark vs the pre-port version and vs the reference implementations.
   Report the residual honestly (markus: ~1.16x CommonMark, ~1.2-1.6x
   extensions). Do not chase the residual with `__unsafe`.

## 8. Enforce in CI

- A `safe-c` job: ubuntu container, install the Safe C++ release tarball,
  run the check over the library TU and each `main.cc`. Pin the release
  version.
- A Dockerfile reproducing the job locally. Auto-detect the platform:
  `uname -m` inside the build container reports the target arch (including
  under qemu/buildx), so one Dockerfile works on amd64 and arm64; keep a
  `SAFE_C_PLATFORM` build-arg override. Symlink the package's `bin/*` into
  `/usr/local/bin` and register its `lib/` via `ldconfig` (ENV PATH cannot be
  set conditionally from a RUN).
- Document the check in the project README/CLAUDE.md, including how to skip
  it gracefully when the toolchain is absent.

## Anti-patterns (do not do these)

- `__unsafe` blocks to silence errors — defeats the proof. If a construct is
  genuinely needed, restructure instead. (Upstream allows `__unsafe` only for
  code that can't be expressed safely — a system call, a hand-written
  container — kept small, with a comment saying why; for a zero-escape-hatch
  port, use none at all.)
- Changing compiler flags to make an error go away.
- "Fixing" overlap errors with `const_cast` or casts of any kind.
- Re-introducing views into owned storage "for performance" without
  re-running the check.
- Trusting a compiler-miscompile comment without a repro: verify with a
  minimal TU; if it does not reproduce, say "suspected" in the comment and
  keep the workaround.
- Guessing when no safe rewrite exists: stop and report the error and the
  code.