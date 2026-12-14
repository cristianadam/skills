#!/usr/bin/env python3
"""Show one message's source and translations across sibling catalogs.

Usage:
    msg.py CATALOG.ts CONTEXT SOURCE_FRAGMENT [lang ...]

CATALOG.ts is the catalog of the language being checked (its name must end
in _<lang>, e.g. qtcreator_ro.ts). The comparison languages are loaded from
sibling files with the same base name (qtcreator_de.ts, qtcreator_fr.ts).
Default languages: de fr.

Prints SRC and one line per language for every message in CONTEXT whose
source contains SOURCE_FRAGMENT (case-sensitive substring). DE/FR are the
model for re-translating the RO parts that contain invented words.
"""
import os
import re
import sys
import xml.etree.ElementTree as ET


def load(catalog, ctx_filter):
    out = {}
    for ctx in ET.parse(catalog).getroot().iter("context"):
        if ctx.findtext("name") != ctx_filter:
            continue
        for msg in ctx.findall("message"):
            if msg.get("type") == "obsolete":
                continue
            t = msg.find("translation")
            out[(msg.findtext("source") or "").strip()] = (
                (t.text or "").strip() if t is not None else "")
    return out


def main():
    if len(sys.argv) < 4:
        sys.exit(__doc__)
    catalog, ctx_filter, frag = sys.argv[1], sys.argv[2], sys.argv[3]
    langs = sys.argv[4:] or ["de", "fr"]

    d, base = os.path.split(os.path.abspath(catalog))
    stem, _ = os.path.splitext(base)
    m = re.match(r"^(.*)_([a-z]{2})$", stem)
    if not m:
        sys.exit(f"catalog name must end in _<lang>: {base}")
    base_name, own = m.group(1), m.group(2)

    cats = {own: load(catalog, ctx_filter)}
    for l in langs:
        if l != own:
            cats[l] = load(os.path.join(d, f"{base_name}_{l}.ts"), ctx_filter)

    for src, own_tr in cats[own].items():
        if frag not in src:
            continue
        print("=" * 70)
        print(f"CTX : {ctx_filter}")
        print(f"SRC : {src}")
        for l in [own] + [l for l in langs if l != own]:
            print(f"{l.upper():3s} : {cats[l].get(src, '<missing>')}")


if __name__ == "__main__":
    main()
