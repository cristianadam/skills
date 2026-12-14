# Romanian checker — verified knowledge

Facts established during a full pass over the Qt Creator catalog
(`share/qtcreator/translations/qtcreator_ro.ts`), with the user confirming
the language judgments. Use these as ground truth; on any conflict with the
Hunspell dictionary, the entries here win (the dictionary has gaps).

## Dictionary facts

- `ro.dic` has 181,357 entries, mostly lowercase lemmas with suffix flags
  (`/A`, `/L`, `/F`, `/Q`, …). It uses comma-below ș/ț (U+0219/U+0218) and
  precomposed î (U+00EE); no cedilla forms, no combining marks.
- It misses many valid words and verb forms, so **absence ≠ invention**:
  `inserează` is missing although `inserez/inserezi/inserat/inserare` are
  present; `salvează`, `șterge`, `depregătește`-style forms of common verbs
  are often absent. Always check the word's family before flagging it.
- Legitimate words/neologisms not in the dictionary (do not "fix" these):
  Evaluează (a evalua), anotații (a anota), comitează/commituri (a comite,
  VCS sense), eșantionator (a eșantiona), ghilimeală, macrocomandă,
  intermițență, evidențiator, subproiect, tabulatori, supralimită, randate
  (a randa, accepted IT jargon), a escapa/echapa, a parsa, a reseta,
  a aleatoriza, a jurnaliza, a indenta, a scripta, a dezmarchea,
  a demanglea, a reparsa, a majuscula, a minusculea, a interfera,
  a precompleta, instanțiat (a instanția — but `instantiat` without ț is a
  misspelling), a randa, a comite, reeșantioane, a suprascrie.

## Invented words → correct form

Misspellings of real words:

| invented | correct |
|---|---|
| unelta, unaalta | unealta (tool) |
| steargând | ștergând (gerund of a șterge) |
| compileți | compilați (să compilați, a compila) |
| retesteați | retestați (a retesta) |
| redenumice | redenumiște (3rd sing. of a redenumi) |
| redenumearea | redenumirea (noun of a redenumi) |
| apeșați, Apasați | apăsați, Apăsați |
| distrugeti | distrugeți |
| rulari | rulări |
| urmarire | urmărire |
| instantiat | instanțiat |
| centrand | centrând |
| dispăruțe | dispărute |
| conȘinutul (uppercase Ș U+021B mid-word) | conținutul |

Wrong word choice / calques (with the DE/FR model in parentheses):

| bad | good | source string |
|---|---|---|
| linișiată (calm) | liniată | "Dash Underline" (DE gestrichelt) |
| caractele albe | spațiul alb | "whitespace" (DE Leerzeichen) |
| Sursarea | Execuția | "Sourcing a script" (DE Auslesen, FR exécution) |
| Dezsetați | Eliminați | "Unset X" (DE Entfernen Sie) |
| Inline-izează | Inserează … inline | "Inline Function Call" (DE inline einfügen) |
| agentică / agentice | bazată / bazate pe agenți | "Agentic AI Chat" (FR de l'agent IA) |
| resamploare | reeșantioane | "resamples" (FR rééchantillons) |
| percentila | procentul | "99th percentile" |
| negoală / negolă | (valoare) care nu este goală | "non-empty value" |
| gâtuile de performanță | puncte de blocaj | "bottlenecks" (FR goulots d'étranglement) |
| ratarea / raterile asociate | erorile asociate | "predictor misses" (DE Fehler) |
| să-i schimbiți sursa | să-i schimbați sursa | subjunctive after să |

Conjugation facts:

- a redenumi: redenumesc, redumești, **redenumiște** (3rd sing., with *i*),
  redenumim, redenumiți, redenumesc; noun **redenumire**.
  (`redenumiște` with *e* is wrong.)
- a compila: … voi compilați, subjunctive **să compilați** (not *compileți*).
- a șterge: gerund **ștergând** (not *șteargând*).
- a insera: 3rd sing. **inserează**.
- a apăsa: **apăsați** (ă required).

## Git staging terminology (verified)

`a depregăti` / `depregătit` do **not** exist, and *pregătit/nepregătit*
("prepared") is the wrong concept for git's staged/unstaged. There is no
Romanian git translation (`git/po` has no ro.po); the model is git's German
translation (`git/po/de.po`):

    staged    = "zur Staging-Area hinzugefügt"
    unstaged  = "aus Staging-Area entfernt"
    Unstage X = "X aus der Staging-Area entfernen"
    Stage X   = "X der Staging-Area hinzufügen"

Romanian rendering used:

- staging area → **zona de staging**
- staged → **adăugat în zona de staging**
- unstaged → **neadăugat în zona de staging** (state) / **scos din zona de staging** (result of an action)
- Stage X → **Adaugă X în zona de staging**
- Unstage X → **Scoate X din zona de staging**
- when the source explicitly says "from Commit" (e.g. "Unstage File from
  Commit", "Unstage Chunk" in the commit editor, DE "aus Commit entfernen") →
  **… din commit**

## Shell / tooling pitfalls

- Typed diacritics get mangled in transit (cedilla vs comma-below,
  precomposed vs combining). Use `\uXXXX` escapes in Python; `find_msgs.py`
  accepts them in needles.
- Verify code points of any word you are about to "fix" or "keep":
  `' '.join(f'{ord(c):04X}' for c in w)`.
- In `.ts` files `&` is `&amp;`, quotes are `&quot;`; menu mnemonics
  (`Diferen&țe`) split words and create fake "words" in scans.
- Edit batches are atomic: keep them ≤ ~8 edits; disambiguate with
  `</translation>`; watch for one oldText being a substring of another in
  the same batch.
- When scanning for a family of variants, use the shortest common substring
  (`reg\u0103t` catches pregăt/nepregăt/depregăt; `epreg\u0103t` misses
  plain *pregăt*).
- `hunspell -a` prints `*` for known words and `& word …` for unknown ones;
  pipe input one word per line.
