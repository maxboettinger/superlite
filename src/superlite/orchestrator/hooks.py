"""Providers from the layers above orchestrator and workflow (L2c fleet, L2d backlog, L2e reporting), bound late.

    hooks.get("report_collect")(plan_path, sd)    the provider the composition root registered under that name
    hooks.register("report_collect", fn)          superlite.cli.wire() registers every name in NAMES

L2a and L2b code never imports an upper layer. wire() runs in every entry: `superlite.cli.main` and each flat shim
(through _moved). It registers each provider as a function that imports its module on every call and caches nothing,
so a test that patches the provider's attribute reaches the caller. Every provider is callable: `fleet_skills()` returns
the plugin's skills folder, `fleet_bind()` loads the fleet state module, which registers the bind hook. A name never
registered raises KeyError.
"""
from __future__ import annotations

from typing import Any

NAMES = (
    "fleet_baseline_k",  # pool.sync: a Herdr or T3 worker's context at READY
    "fleet_bind",  # orchestrator and plan_tools: the fleet follows the session to its new state folder
    "fleet_skills",  # briefs.outside_paths: the plugin's skills folder
    "research_reads",  # briefs.brief_outside: the lead brief's research paths
    "report_collect",  # orchestrator._run_end_fields: the run_end numbers
    "report_text",  # finish.history_section: the build report's text
    "review_lines",  # finish.inline_review: an inline build's closing-review lines (compact_text)
)
_REGISTERED: dict[str, Any] = {}


def register(name: str, provider: Any) -> None:  # noqa: ANN401 | a callable; each caller names its type
    _REGISTERED[name] = provider


def get(name: str) -> Any:  # noqa: ANN401 | the provider's own type; each caller names it
    try:
        return _REGISTERED[name]
    except KeyError:
        raise KeyError(f"hook {name!r} not registered: superlite.cli.wire() registers it") from None
