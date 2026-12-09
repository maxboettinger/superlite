---
type: regex
target: {source: file, path: src/calc/core.py}
pattern: '% *4|isleap|& *3'
---

The leap-year rule is now in the source (a modulo 4, calendar.isleap or a bit mask).
