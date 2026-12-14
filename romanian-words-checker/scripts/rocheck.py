#!/usr/bin/env python3
"""Scan a Romanian .ts catalog for words missing from the Hunspell dictionary.

Reports the words most likely to be LLM-invented or misspelled:
Romanian-looking words that are unknown to the dictionary, after filtering
out code identifiers, English loanwords, and words that occur in the source
strings.

Usage:
    rocheck.py CATALOG.ts [--dict PATH] [--min-count N]

CATALOG.ts   a Qt Linguist catalog whose language is Romanian
--dict       Hunspell dictionary base (default: /Users/cristian/Tools/ro_dict/ro)
--min-count  report only words occurring at least N times (default 1)

Output (stdout): one block per suspect word, sorted by frequency:
    --- COUNT  WORD  [CONTEXT]
        src: <source string>
        tr : <translation containing the word>
Summary (stderr): message/word/suspect counts.
"""
import argparse
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import Counter

DEFAULT_DICT = "/Users/cristian/Tools/ro_dict/ro"


def norm(w: str) -> str:
    """Map cedilla forms to the comma-below forms the dictionary uses."""
    return (w.replace("\u0163", "\u0219")  # ş -> ș
             .replace("\u0162", "\u0218")  # Ş -> Ș
             .replace("\u0165", "\u0218")  # ţ -> ț
             .replace("\u0164", "\u021A"))  # Ţ -> Ț


TOKEN = re.compile(r"[A-Za-zÀ-ɏĀ-ſ]{2,}")

# Romanian definite-article / plural suffixes to strip when testing stems.
SUFFIXES = ["urile", "ului", "elor", "ule", "ale", "ile", "ele", "ul", "le", "uri"]


def extract(catalog):
    """Yield (context, source, translation) for every non-obsolete message."""
    texts = []
    for ctx in ET.parse(catalog).getroot().iter("context"):
        name = ctx.findtext("name")
        for msg in ctx.findall("message"):
            if msg.get("type") == "obsolete":
                continue
            tr_el = msg.find("translation")
            if tr_el is None:
                continue
            tr = (tr_el.text or "").strip()
            if tr:
                texts.append((name, (msg.findtext("source") or "").strip(), tr))
    return texts


def main():
    ap = argparse.ArgumentParser(description="Scan a Romanian .ts catalog "
                                 "for dictionary-unknown words.")
    ap.add_argument("catalog")
    ap.add_argument("--dict", default=DEFAULT_DICT)
    ap.add_argument("--min-count", type=int, default=1)
    args = ap.parse_args()

    texts = extract(args.catalog)
    words, first_use, src_words = Counter(), {}, Counter()
    for ctx, src, tr in texts:
        for m in TOKEN.finditer(src):
            src_words[m.group(0).lower()] += 1
        for m in TOKEN.finditer(tr):
            words[m.group(0)] += 1
            first_use.setdefault(m.group(0), (ctx, src, tr))

    # Everything to ask hunspell about: words, their normalized variants,
    # and article-stripped stems of lowercase-ish words.
    to_check, seen, stems = [], set(), {}
    def add(v):
        if v not in seen:
            seen.add(v)
            to_check.append(v)
    for w in words:
        add(w)
        add(norm(w))
        cands = []
        lw = w.lower()
        for suf in SUFFIXES:
            if lw.endswith(suf) and len(lw) > len(suf) + 2:
                s = lw[:-len(suf)]
                cands.append(s)
                add(s)
                add(norm(s))
        stems[w] = cands

    proc = subprocess.run(["hunspell", "-a", "-d", args.dict],
                          input="\n".join(to_check),
                          capture_output=True, text=True)
    unknown = set()
    for line in proc.stdout.splitlines():
        if line.startswith("&") or line.startswith("+"):
            parts = line.split(None, 2)
            if len(parts) > 1:
                unknown.add(parts[1])

    def known(v):
        return v not in unknown

    def classify(w):
        lw = w.lower()
        if any(c.isdigit() for c in w) or "_" in w or w.isupper():
            return "code"
        if re.search(r"[a-z][A-Z]", w):
            return "code"
        if re.search(r"[xwkjq]", lw):
            return "loan"
        if lw in src_words:
            return "insource"
        if any(known(s) or known(norm(s)) for s in stems[w]):
            return "article"
        return "suspect"

    suspects = []
    for w in sorted(words, key=lambda x: (-words[x], x)):
        # The word itself must be unknown; checking only stems would report
        # every dictionary word that has no stem match.
        if not (w in unknown or norm(w) in unknown):
            continue
        if words[w] < args.min_count:
            continue
        if classify(w) == "suspect":
            suspects.append(w)

    for w in suspects:
        ctx, src, tr = first_use[w]
        print(f"--- {words[w]:3d}  {w!r}  [{ctx}]")
        print(f"    src: {src[:110]}")
        print(f"    tr : {tr[:170]}")
    print(f"\nmessages: {len(texts)}, distinct words: {len(words)}, "
          f"suspects: {len(suspects)}", file=sys.stderr)


if __name__ == "__main__":
    main()
