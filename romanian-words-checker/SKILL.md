---
name: romanian-words-checker
description: >-
  Find LLM-invented, misspelled, or wrong Romanian words in .ts translation
  catalogs by spell-checking every translation against the Romanian Hunspell
  dictionary (ro.dic/ro.aff). Use when asked to check, proofread, or clean up
  a Romanian translation for invented words, wrong conjugations, missing or
  wrong diacritics, or bad terminology.
license: BSD-3-Clause
compatibility: >-
  Designed for coding agents with shell access (Claude Code, Codex CLI, and
  similar). Requires hunspell and Python 3.
disable-model-invocation: false
argument-hint: "<catalog.ts> [--dict PATH]"
metadata:
  author: Cristian Adam
  version: "1.0"
  category: tool
---

# Romanian Words Checker

Check an existing Romanian `.ts` translation for **invented words**: words an
LLM made up that are not real Romanian (misspelled real words, invented
conjugations, calques of English forms, missing/wrong diacritics, wrong
terminology). The DE and FR sibling catalogs serve as the reference for
re-translating the affected parts.

## Scope

In scope:

- Spell-checking all non-obsolete translations against the Hunspell
  dictionary and reporting the words most likely to be invented.
- Reviewing each suspect against the DE/FR translations and fixing the
  affected strings in place.
- Fixing missing or wrong diacritics found along the way.

Out of scope:

- Translating unfinished strings (use the `translations` skill / lupdate).
- Re-translating whole messages that are merely stylistically imperfect.
- Compiling `.qm` files.

## Prerequisites

- `hunspell` on PATH (`brew install hunspell`).
- The Romanian dictionary `ro.dic` + `ro.aff` (default:
  `/Users/cristian/Tools/ro_dict/ro`; pass `--dict` otherwise).
- Sibling `*_de.ts` / `*_fr.ts` catalogs next to the RO catalog for
  reference.
- The Romanian translator's guide at `/Users/cristian/Projects/github/ghid.txt`
  (addressing forms, neologism rules, quotes, capitalization) — follow it for
  any judgment call.

## Unicode — read this first

The dictionary and the catalogs spell the Romanian letters with **comma-below**
forms. All code points matter; the cedilla forms do not occur in the
dictionary:

| letter | code point | wrong variant (not in dict) |
|--------|-----------|-----------------------------|
| ă      | U+0103    | —                           |
| â      | U+00E2    | —                           |
| î      | U+00EE    | i + U+0302 (combining)      |
| ș      | U+0219    | U+0163 (cedilla)            |
| ț      | U+0218    | U+0165 (cedilla)            |
| Ș      | U+021B    | U+0162 (cedilla)            |
| Ț      | U+021A    | U+0164 (cedilla)            |

`rocheck.py` normalizes cedilla→comma-below before checking, so catalogs
using either form work.

**Shell corruption warning (hard-won):** typed diacritics are *not* reliable
through bash, heredocs, or even tool arguments — the character you type may
silently arrive as a different code point (cedilla instead of comma-below,
or a combining mark). Rules:

- In Python, write diacritics as explicit `\uXXXX` escapes, never typed.
- When searching for a word with diacritics, prefer `find_msgs.py`, which
  accepts `\uXXXX` escapes in its needles.
- When a word "doesn't match", print its code points before assuming the file
  is right or wrong:
  `' '.join(f'{ord(c):04X}' for c in word)`
- Both directions have bitten: a word can *look* wrong but be fine
  (Evaluează), and can *look* right but contain a wrong code point
  (conȘinutul with an uppercase Ș U+021B mid-word instead of ț U+0218).

## Workflow

1. **Scan.**
   `python3 scripts/rocheck.py <catalog>.ts`
   It prints one block per suspect word (count, word, context, source, first
   translation), sorted by frequency, plus a summary on stderr. Expect a few
   hundred suspects for a large catalog; the vast majority are false positives
   (see below).

2. **Triage.** Read the suspect list top-down (most frequent first). Real
   problems cluster into a few shapes:
   - misspelled common words (*unelta* → *unealta*, *unaalta* → *unealta*)
   - invented conjugations (*compileți* → *compilați*, *șteargând* →
     *ștergând*, *retesteați* → *retestați*, *redenumice* → *redenumiște*)
   - missing diacritics (*apeșați* → *apăsați*, *rulari* → *rulări*,
     *centrand* → *centrând*)
   - wrong word choice (*linișiată* for "Dash" → *liniată*; *caractele albe*
     for "whitespace" → *spațiul alb*)
   - calques of English (*agentică* → *bazată pe agenți*, *Inline-izează* →
     *Inserează … inline*, *resamploare* → *reeșantioane*)
   - wrong terminology (*percentila* → *procentul*; see
     `references/notes.md` for the git staging vocabulary)

3. **Get context** for each real problem before fixing:
   - `python3 scripts/msg.py <ro_catalog>.ts <Context> <source fragment>`
     prints SRC + DE + FR + RO for the message (DE/FR are the model).
   - `python3 scripts/find_msgs.py <ro_catalog>.ts <needle> ...`
     lists *all* messages containing the needle, so one fix covers every
     occurrence. Choose the needle as the shortest substring common to all
     variants (for pregăt/nepregăt/depregăt use `reg\u0103t`, not
     `epreg\u0103t` — the latter misses plain *pregăt*).

4. **Decide the fix** from the DE/FR rendering + the dictionary + the guide.
   Verify the replacement word actually exists:
   `printf '<word>\n' | hunspell -a -d /Users/cristian/Tools/ro_dict/ro`
   (`*` = known). Beware dictionary gaps: absence is not proof of invention
   (e.g. *inserează* is missing although *inserez/inserat* are present).
   When the user corrects a word choice, the correction wins.

5. **Apply the fixes** in small edit batches (≤ ~8 edits per call):
   - Batches are atomic — one failure rolls back the whole batch, so keep
     them small to fail fast.
   - In `.ts` files, `&` is stored as `&amp;` and quotes as `&quot;`; match
     the escaped form.
   - Disambiguate with the trailing `</translation>` when a short
     translation also occurs as a prefix of a longer one.
   - Check substring collisions: an oldText that is a substring of another
     oldText in the same batch matches twice.
   - Use `replace_all` when the identical translation covers several messages
     that all need the same fix.
   - If a needed character cannot be typed reliably (e.g. an uppercase Ș
     mid-word that is the *target* of a fix), match around it and fix the
     code point with a Python script using explicit escapes.

6. **Verify.**
   - XML is still well-formed: `python3 -c "import xml.etree.ElementTree as ET; ET.parse('<catalog>')"`
   - No leftover problem words: re-run `find_msgs.py` with the old needles.
   - Re-run `rocheck.py`; the remaining suspects should all be explainable
     (dictionary gaps, loanwords, accelerator fragments).

## Interpreting the suspect list

`rocheck.py` filters, in order:

- **code** — digits, camelCase, snake_case, all-caps.
- **loan** — words containing x/w/k/j/q (letters Romanian doesn't use);
  technical loanwords like *widget*, *zip*, *json*. This filter can also hide
  a real error, so don't trust it blindly.
- **insource** — the word (lowercased) occurs in a source string → an
  untranslated technical term, not an invention.
- **article** — the word itself is unknown but a stem after stripping a
  Romanian article/plural suffix (-ul, -uri, -ului, -urile, -elor, -ele,
  -ale, -ile, -le) is known → loanword with attached article
  (*commiturile*, *preseturile*, *tokenuri*).

Everything else is reported. Common false positives to expect:

- **Dictionary gaps.** The dictionary misses many valid words and verb forms:
  *Evaluează* (a evalua), *anotații* (a anota), *comitează/commituri*
  (a comite, VCS sense), *eșantionator* (a eșantiona), *ghilimeală*,
  *macrocomandă*, *intermițență*, *evidențiator*, *supralimită*, *subproiect*,
  *tabulatori*, *randate* (a randa — accepted IT jargon), *a escapa/echapa*,
  *a parsa*, *a reseta*, *a aleatoriza*, *a jurnaliza*, *a indenta*,
  *a scripta*, *a dezmarchea*, *a demanglea*, *a reparsa*, *a majuscula*,
  *a minusculea*, *a interfera*, *a precompleta*, *a suprascrie* forms,
  *a instanția* → *instanțiat* (but *instantiat* without ț is a misspelling).
- **Accelerator fragments.** Menu mnemonics split words: *Diferen&țe* →
  "Diferen" + "țe", *T&aie* → "aie". Always check the source for `&`.
- **HTML entities / markup** in rich strings (`&lt;p&gt;`, `&quot;`).
- **Legitimate neologisms** following the guide's composition rules
  (prefixes without hyphen: *reeșantioane*, *dezalocat*, *neautenticat*).

The full list of verified corrections from a real pass over the Qt Creator
catalog — including the git *staging* vocabulary — is in
`references/notes.md`.
