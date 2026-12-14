#!/usr/bin/env python3
"""List all messages in a .ts catalog whose translation contains a needle.

Usage:
    find_msgs.py CATALOG.ts NEEDLE [NEEDLE ...]

Prints, per matching message, the context, the source, and the full
translation (repr-escaped so code points are visible on request).

Needles may use \\uXXXX escapes for diacritics. Typed diacritics are not
reliable through shells, so prefer escapes:
    find_msgs.py qtcreator_ro.ts 'ap\\u0103sa\\u021bi'
    find_msgs.py qtcreator_ro.ts 'reg\\u0103t'   # pregăt/nepregăt/depregăt

Choose the needle as the shortest substring common to all the variants you
want to catch.
"""
import re
import sys
import xml.etree.ElementTree as ET


def unescape(s):
    return re.sub(r"\\u([0-9a-fA-F]{4})",
                  lambda m: chr(int(m.group(1), 16)), s)


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    catalog = sys.argv[1]
    needles = [unescape(n) for n in sys.argv[2:]]
    n = 0
    for ctx in ET.parse(catalog).getroot().iter("context"):
        name = ctx.findtext("name")
        for msg in ctx.findall("message"):
            if msg.get("type") == "obsolete":
                continue
            tr = msg.findtext("translation") or ""
            hits = [x for x in needles if x in tr]
            if not hits:
                continue
            n += 1
            src = (msg.findtext("source") or "").replace("\n", "\\n")
            print(f"### [{name}] hits={hits}")
            print(f"SRC: {src[:140]}")
            print(f"TR : {tr!r}")
            print()
    print(f"total: {n}", file=sys.stderr)


if __name__ == "__main__":
    main()
