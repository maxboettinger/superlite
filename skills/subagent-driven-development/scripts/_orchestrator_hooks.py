"""Providers from the layers above orchestrator and workflow (L2c fleet, L2d backlog, L2e reporting), bound late.

    hooks.get("report_collect")(plan_path, sd)    the provider registered under that name, else its default
    hooks.register("report_collect", fn)          replace a default (the composition root, superlite/cli.py, from W3.9)

L2a and L2b code never imports an upper layer. Until W3.9 makes superlite/cli.py the composition root, the flat entry
points have none, so each hook names its default provider as a (module, attribute) pair. `get` imports that module by
name on every call and caches nothing: a test that patches the provider's attribute reaches the caller. W3.9 registers
every hook in cli.py and deletes DEFAULTS. A name missing from both raises KeyError.
"""
from __future__ import annotations

import importlib
from typing import Any

DEFAULTS: dict[str, tuple[str, str]] = {
    "fleet_baseline_k": ("fleet_io", "baseline_k"),  # pool.sync: a Herdr or T3 worker's context at READY
    "fleet_bind": ("fleet_state", "_follow_bound"),  # loading fleet_state registers state's bind hook: the fleet follows the session
    "fleet_skills": ("fleet_roles", "SKILLS"),  # _workflow_briefs.outside_paths: the plugin's skills folder
    "research_reads": ("backlog_brief", "research_reads"),  # _workflow_briefs.brief_outside: the lead brief's research paths
    "report_collect": ("report", "collect"),  # orchestrator._run_end_fields: the run_end numbers
    "report_text": ("report", "report_text"),  # finish.history_section: the build report's text
}
_REGISTERED: dict[str, Any] = {}


def register(name: str, provider: Any) -> None:  # noqa: ANN401 | a callable or a value, as the hook's callers use it
    _REGISTERED[name] = provider


def get(name: str) -> Any:  # noqa: ANN401 | the provider's own type; each caller names it
    if name in _REGISTERED:
        return _REGISTERED[name]
    module, attr = DEFAULTS[name]
    return getattr(importlib.import_module(module), attr)
