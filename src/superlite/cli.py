"""Layer 3, the composition root: one entry for every packaged command, `superlite.cli.main([tool, *args])`.

hooks/_entry.py starts it. COMMANDS names the module whose `main(argv) -> int` runs a tool; a module is imported only
when its tool runs. Exit codes: the tool's own, 2 for a missing or unknown tool name.

`wire()` binds what lower layers look up late: the orchestrator hooks (orchestrator.hooks.NAMES) and the telemetry
commands that live above L0. Each provider imports its module when it runs, so wire() stays cheap and a test's patch of
the provider's attribute holds. main runs it; every flat shim (_moved) runs wire_hooks, and the flat telemetry shim wire_telemetry. Inside L2c, fleet.cli installs the
pane spawner (fleet.adapters.install_spawn) and fleet.lead the plan-lead run archive (fleet.io.on_lead_stop) at import.
"""
from __future__ import annotations

import argparse
import importlib
import sys
from collections.abc import Callable, Sequence
from typing import Any

COMMANDS = {
    "accounts": "superlite.core.accounts",
    "assign": "superlite.workflow.assign",
    "autocommit": "superlite.gitops.autocommit",
    "backlog": "superlite.backlog.cli",
    "backlog_run": "superlite.backlog.run",
    "backlog_ship": "superlite.backlog.ship",
    "budget": "superlite.orchestrator.budget",
    "build_prime": "superlite.workflow.build_prime",
    "commit_task": "superlite.workflow.commit_task",
    "compact_due": "superlite.core.compact_due",
    "compact_text": "superlite.reporting.compact_text",
    "corrections": "superlite.orchestrator.corrections",
    "coverage": "superlite.plan.coverage",
    "dispatch": "superlite.workflow.dispatch",
    "experiment": "superlite.reporting.experiment",
    "feedback": "superlite.feedback.cli",
    "findings": "superlite.workflow.findings",
    "finish": "superlite.workflow.finish",
    "fleet": "superlite.fleet.cli",
    "fleet_io": "superlite.fleet.io",
    "fleet_layer": "superlite.fleet.layer",
    "fleet_restore": "superlite.fleet.restore",
    "fleet_resume": "superlite.fleet.resume",
    "fleet_roles": "superlite.fleet.roles",
    "format_edit": "superlite.workflow.format_edit",
    "graphify_gate": "superlite.orchestrator.graphify_gate",
    "guard_judge": "superlite.guard.judge",
    "history": "superlite.orchestrator.history",
    "hold": "superlite.workflow.hold",
    "incident": "superlite.orchestrator.incident",
    "member_call": "superlite.fleet.member_call",
    "metrics": "superlite.metrics.usage",
    "mutate": "superlite.workflow.mutate",
    "next_tasks": "superlite.plan.next_tasks",
    "opinion": "superlite.fleet.opinion",
    "orchestrator": "superlite.orchestrator.orchestrator",
    "plan_tools": "superlite.workflow.plan_tools",
    "pool": "superlite.orchestrator.pool",
    "predict": "superlite.orchestrator.predict",
    "pt_review": "superlite.workflow.pt_review",
    "remote_apply": "superlite.workflow.remote_apply",
    "render_edit": "superlite.workflow.render_edit",
    "report": "superlite.reporting.report",
    "routing": "superlite.orchestrator.routing",
    "run": "superlite.reporting.run",
    "run_config": "superlite.core.run_config",
    "run_tests": "superlite.workflow.run_tests",
    "scoreboard": "superlite.reporting.scoreboard",
    "shape": "superlite.orchestrator.shape",
    "state": "superlite.core.state",
    "status": "superlite.reporting.status",
    "task": "superlite.workflow.task",
    "telemetry": "superlite.core.telemetry",
    "testcmd": "superlite.testing.testcmd",
    "trees": "superlite.gitops.trees",
    "wave0": "superlite.orchestrator.wave0",
    "worktree": "superlite.workflow.worktree",
}


def _late(module: str, attr: str) -> Callable[..., Any]:
    """A function that calls module.attr, imported and looked up on every call."""
    def call(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 | the provider's own types
        return getattr(importlib.import_module(module), attr)(*args, **kwargs)
    return call


def _telemetry(module: str) -> Callable[[argparse.Namespace], int]:
    def run(a: argparse.Namespace) -> int:
        return int(importlib.import_module(module).main(a) or 0)
    return run


_WIRED: set[str] = set()


def wire_hooks() -> None:
    """Register the orchestrator hooks once per process, and bind superlite.gitops.unrecorded_hint; imports nothing but
    orchestrator.hooks and the gitops package."""
    if "hooks" in _WIRED:
        return
    _WIRED.add("hooks")
    import superlite.gitops
    from superlite.orchestrator import hooks
    superlite.gitops.unrecorded_hint = _late("superlite.workflow.commit_task", "unrecorded")
    hooks.register("fleet_baseline_k", _late("superlite.fleet.io", "baseline_k"))
    hooks.register("fleet_bind", lambda: importlib.import_module("superlite.fleet.state"))  # its import registers the bind hook
    hooks.register("fleet_skills", lambda: importlib.import_module("superlite.fleet.roles").SKILLS)
    hooks.register("research_reads", _late("superlite.fleet.brief_rules", "research_reads"))
    hooks.register("report_collect", _late("superlite.reporting.report", "collect"))
    hooks.register("report_text", _late("superlite.reporting.report", "report_text"))
    hooks.register("review_lines", _late("superlite.reporting.compact_text", "review_lines"))


def wire_telemetry() -> None:
    """Register the telemetry commands that live above L0 (agent-stop, export) once per process."""
    if "telemetry" in _WIRED:
        return
    _WIRED.add("telemetry")
    from superlite.core import telemetry
    telemetry.SUBCOMMANDS.update({"agent-stop": _telemetry("superlite.reporting.telemetry_agents"),
                                  "export": _telemetry("superlite.reporting.telemetry_export")})


def wire() -> None:
    """Register every late-bound provider: the orchestrator hooks and the telemetry commands."""
    wire_hooks()
    wire_telemetry()


def main(argv: Sequence[str]) -> int:
    wire()
    if not argv or argv[0] not in COMMANDS:
        what = f"unknown tool '{argv[0]}'" if argv else "no tool named"
        print(f"superlite: {what}; packaged tools: {' '.join(sorted(COMMANDS))}", file=sys.stderr)
        return 2
    tool, *args = argv
    sys.argv = [f"{tool}.py", *args]  # argparse names the tool as its flat script did, not the entry file
    return int(importlib.import_module(COMMANDS[tool]).main(args) or 0)
