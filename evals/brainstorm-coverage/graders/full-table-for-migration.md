---
type: regex
target: {source: file, path: docs/design.md}
pattern: '\*\*Coverage:\*\*\s*compact'
match: not_contains
arm: both
---

This change migrates the stored notes, so the design keeps the full Coverage table: the compact form is only for a plan that migrates no stored data (#1949).
