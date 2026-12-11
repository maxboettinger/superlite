"""A brief's `Output:` line: the label pattern and the one file it names (W3-B, from fleet_roles; fleet_roles re-exports both)."""
from __future__ import annotations

import re

OUTPUT_LABEL = re.compile(r"^\s*(?:(?:[-*+>]|\d+[.)])\s+)*(?:\*\*|__)?Output(?:\*\*|__)?:(?:\*\*|__)?(.*)$")  # one Output: label with list marker, bold, quote (#1363)


def output_line(text: str) -> tuple[str | None, str | None]:
    """The brief's first `Output:` line as (path, None), (None, the bad line) when it names no path, (None, None) without a label (#1363)."""
    for line in text.splitlines():
        m = OUTPUT_LABEL.match(line)
        if not m:
            continue
        rest: str = m.group(1).strip()
        if rest[:1] in ("`", '"', "'"):
            tok = rest[1:].split(rest[0], 1)[0].strip()
        else:
            tok = (rest.split() or [""])[0]
        tok = tok.rstrip(".,;:")
        if tok and (("/" in tok and not tok.endswith("/")) or re.search(r"\w\.\w", tok)):
            return tok, None
        return None, line.strip()
    return None, None
