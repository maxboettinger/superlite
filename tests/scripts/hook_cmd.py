"""The argv that runs one hook check: `hooks/dispatch --only NAME`, the one script every hook event now goes through."""

from pathlib import Path

HOOKS = Path(__file__).resolve().parents[2] / "hooks"
DISPATCH = HOOKS / "dispatch"
SCRIPTS = ("session-start", "block-unsafe-kill", "t3-claude-launch")  # still scripts of their own


def hook_argv(name: str) -> list[str]:
    """Pass it after bash: `[BASH, *hook_argv("block-coordinator-edits")]`."""
    return [str(HOOKS / name)] if name in SCRIPTS else [str(DISPATCH), "--only", name]
