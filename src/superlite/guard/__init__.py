"""Layer 1, the guard domain: what a shell command or tool call writes, reads and runs.

`lex` splits a command line into segments, `files` names the paths a file command touches, `tools` reads the code and
arguments of interpreters and other tools. Imports the standard library, `superlite.core` and this folder only.
"""
