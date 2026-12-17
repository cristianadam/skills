# Safe C++ constraint table: rejected construct → Safe-C++-legal replacement

Each row was hit while porting markus (a C++20 markdown library) to Safe C++.
"Refused" means `safec++ -fsafe-cxx` rejects it; the replacement column is the
pattern that worked.

For the generic per-error rewrite table (raw pointer → index/`std::span`,
`new`/`delete` → container, etc.) see the upstream skill
(https://github.com/safe-c-project/safe-c-skill, `skills/safe-cxx/SKILL.md`)
and the full rules (https://github.com/safe-c-project/safe-c/blob/main/safe-c-docs/safe-cxx-rules.md).
This table focuses on the large-scale restructuring patterns a whole-codebase
port needs; rows overlap where the same construct appears at both scales.

## Memory & ownership

| Refused | Replacement |
| --- | --- |
| Raw pointers as members (`Document* doc_`, `std::pmr::memory_resource*`) | References (`Document& doc`), or thread the object through as a parameter. View classes holding references must be `[[gsl::Pointer]]`. |
| `new` / `delete` / placement `new` / `reinterpret_cast` / pointer arithmetic | Hand-rolled `Result<T>` with aligned storage → `template <typename T> using Result = std::optional<T>;` |
| `std::pmr::*` (polymorphic_allocator, monotonic_buffer_resource, arena scratch) | Plain `std::vector` / `std::string` / `std::map` with the default allocator. Arenas are replaced by moving content instead of copying (see "move instead of copy" below). |
| Class holding owned memory **and** a view into it (e.g. `LineBuffer` with `const char* data_ptr_` into `buffer_` or the caller's input) | The buffer owns its text (`std::string input_`); accessors build a fresh `std::string_view` from it. Views never outlive the owning object's guarantee. |
| AST node with `std::string_view content` viewing shared document storage | Nodes own their text: `std::string content`. The document becomes self-contained; the copy-constructor "rebase views" machinery is deleted entirely. |
| `std::deque<std::pmr::string> string_storage` chunk pool | Gone with owned nodes. If decoded strings are needed, they live inside the node that uses them. |

## Borrows & lifetimes

| Refused | Replacement |
| --- | --- |
| A `string_view` kept alive across a member call that may change the buffer (`std::string_view line = CurrentLine(); Advance(); ... line ...`) | Copy/move the span out first (`std::string owning{CurrentLine()};`), or compute everything needed from the view *before* the call. Comment why at each site — this is the most frequent porting error. |
| Passing a borrow and the object that may change it as two arguments (overlap error), e.g. `ProcessEmphasis(state_.vec, state_.other)` | Move the scratch vector *out* of the state, call with the locals, move it back. O(1) and satisfies the checker. |
| `parser.Parse(StableText(node.raw_content, parser))` — argument borrows the object being passed | Swap the raw text out into a local `std::string` first (`StableText` becomes a swap), then parse the local. |
| Returning `input_.substr(...)` from a const member (suspected Apple clang 21 miscompile; unreproducible in isolation) | `std::string_view(input_).substr(...)` — keep the workaround, comment it as suspected-toolchain, revisit on updates. |
| `std::pair<int, std::string_view>` returned from a function | A named `struct [[gsl::Pointer]]` with a constexpr constructor and accessor methods (`HtmlBlockResult`, `HtmlTagPair`). |
| `const char*` tables indexed at runtime (`kOpenTags[level]`, entity-name `const char*` arrays) — indexing a C array is refused even for reading | `std::array<std::string_view, N>` / `std::array<EntityEntry, N>` with constexpr constructors, or a `switch`. Hex-digit tables: compute digits arithmetically instead of indexing `"0123456789ABCDEF"`. |

## Lambdas, visitors, recursion

| Refused | Replacement |
| --- | --- |
| `std::visit` with a lambda capturing `this` (non-const method) or non-const objects by reference | `if/else` chain of `std::holds_alternative<T>(v)` + `std::get<T>(v)`. Verbose but mechanical; apply everywhere (renderer, DebugAst, RecordLastTopBlock, AppendAltText). |
| Mutually recursive `std::function` lambdas capturing `result`/`this` (DebugAst printers) | Static free functions threading `(doc, result, ids, indent)` as parameters. |
| Local lambdas mutating member/outer state that Safe C++ sees as an overlap (`auto flush = [&]() {...}` capturing locals that are actually state) | Promote the captured state to members (`text_start_`, `in_span_`) and the lambda body to methods (`FlushText()`, `StartSpan()`). |
| Taking the address of a member to select between caches (`size_t& miss = kind == A ? missA_ : missB_`) | `switch (kind)` selecting the field directly; two switches (read/write) instead of one reference. |

## Control flow & containers

| Refused | Replacement |
| --- | --- |
| `goto` / labels (e.g. `goto skip_title_done`) | A `bool done` flag + `break`, restructured loop. |
| Map iterators (`auto it = map.find(...)`) | `contains()` + `at()` (copy the value out). |
| `std::cout` / `std::cin` / global streams | `std::getline(std::cin, line)` loop for input; `std::fputs(s.c_str(), stdout/stderr)` + `std::fflush` for output. |
| `std::stringstream << std::cin.rdbuf()` | Same getline loop; re-join lines with `\n`. Detect a final unterminated line via `std::cin.eof()` *inside* the loop (getline sets eofbit exactly then) — `gcount()` after the loop is dead code. |
| Hand-rolled SWAR loops (`memcpy` a word, test bytes) | `std::string_view::find` / `find_first_of` (vectorized memchr underneath). For multi-terminator scans, keep three monotone cursors (`find('\n', pos)`, `find('\r', pos)`, `find('\0', pos)`), each re-advanced only when it lags — O(n) total, no pointer math. |
| `std::to_chars` into a `char buf[N]` | `std::to_string` (allocation is fine; the buffer was the problem). |

## View classes

Anything whose fields are all `string_view`s and which is constructed per-use:

```cpp
struct [[gsl::Pointer]] HtmlTagPair {
  std::string_view open;
  std::string_view close;
  constexpr HtmlTagPair(std::string_view o, std::string_view c)
      : open(o), close(c) {}
  std::string_view Open() const { return open; }
  std::string_view Close() const { return close; }
};
```

The parser class itself (`InlineParser`) is a `[[gsl::Pointer]]` view: it
borrows the text, link references, node pool, and a separate owned `InlineState`
struct (scratch vectors, depth table, free list). One parser is constructed per
text; the state is reused across texts. Splitting owned scratch out of the view
class is what makes the overlap rules tractable.

## Move instead of copy (the performance story)

Safe C++ refuses many zero-copy patterns, but most "forced copies" can be
moves:

- Container content for nested parsing: `LineBuffer::ResetOwned(std::string&&)`
  moves the built buffer into the nested parser's line buffer instead of
  copying it.
- `StableText`: swap the raw text out of the AST node (node keeps an empty
  string; the moved-out string outlives the parser).
- `ProcessEmphasis`: move the result/delimiter scratch vectors out, call, move
  back.
- Link reference labels: copy only the label substring (bounded), not the text.
- Image alt text: read children, or move them out before releasing.

Measured cost of the whole port on markus: ~1.16x slower than the pre-port
pmr/arena version on CommonMark (~1.2-1.6x on extension suites). The residual
is mostly per-node `std::string` ownership and the loss of the arena; it is
the honest price of the proof.