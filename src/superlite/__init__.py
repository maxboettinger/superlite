"""superlite's runtime as one package: `core` at the bottom, the domains above it, `cli` on top.

tests/test_layering.py holds the import rules. hooks/_entry.py runs every command through superlite.cli; the only file
left in skills/subagent-driven-development/scripts is the `sl` launcher.
"""
