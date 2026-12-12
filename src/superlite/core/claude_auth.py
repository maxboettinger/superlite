"""Read Claude's account for the exact command environment. Never print account data."""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import cast


def status(claude: str, env: Mapping[str, str], cwd: Path | None = None) -> tuple[bool, dict[str, object]]:
    if os.environ.get("SUPERLITE_AUTH_STATUS_LIVE") == "0":
        return False, {}
    try:
        proc = subprocess.run([claude, "auth", "status", "--json"], env=env, cwd=cwd,
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
        data = json.loads(proc.stdout)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return False, {}
    return proc.returncode == 0, cast("dict[str, object]", data) if isinstance(data, dict) else {}


def auth_override(env: Mapping[str, str]) -> bool:
    # A headless invocation can use an API credential even with a signed-in Claude.ai account.
    return any(env.get(k) for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL",
                                    "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY",
                                    "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_SIMPLE"))


def _project_auth_override(cwd: Path) -> bool:
    # Claude -p applies project settings that auth status can miss.
    folder = cwd / ".claude"
    try:
        if folder.is_symlink():
            return True
        for name in ("settings.json", "settings.local.json"):
            path = folder / name
            try:
                mode = path.lstat().st_mode
            except FileNotFoundError:
                continue
            if not stat.S_ISREG(mode):
                return True
            settings = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(settings, dict) or settings.get("apiKeyHelper"):
                return True
            env = settings.get("env", {})
            if not isinstance(env, dict) or auth_override(env):
                return True
    except (OSError, ValueError, RecursionError):
        return True
    return False


def subscription(claude: str, env: Mapping[str, str], cwd: Path | None = None) -> bool:
    if auth_override(env) or _project_auth_override(cwd or Path(".")):
        return False
    ok, data = status(claude, env, cwd)
    return (ok and data.get("loggedIn") is True and data.get("authMethod") == "claude.ai"
            and data.get("apiProvider") == "firstParty" and not data.get("apiKeySource")
            and data.get("subscriptionType") in ("pro", "max", "team", "enterprise", "ultra"))


def budget_args(claude: str, env: Mapping[str, str], cwd: Path, budget: str) -> list[str]:
    return [] if subscription(claude, env, cwd) else ["--max-budget-usd", budget]


if __name__ == "__main__":  # scripts/evals.sh
    sys.exit(0 if subscription("claude", os.environ) else 1)
