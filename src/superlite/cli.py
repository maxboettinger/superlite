"""Layer 3, the composition root: one entry for every packaged command, `superlite.cli.main([tool, *args])`.

hooks/_entry.py starts it, and `sl <tool>` starts hooks/_entry.py. COMMANDS names the module whose `main(argv) -> int`
runs a tool (ENTRIES names another function where a module has one); a module is imported only when its tool runs.
MODULES keeps the names of the library modules that `sl version` has always listed and that run no command. Exit codes:
the tool's own, 2 for a missing or unknown tool name or a library module.

The `sl` launcher reads the names of both tables from this file without starting Python: every entry stays on a line of
its own, `    "name": "superlite.<module>",`.

`wire()` binds what lower layers look up late: the orchestrator hooks (orchestrator.hooks.NAMES) and the telemetry
commands that live above L0. Each provider imports its module when it runs, so wire() stays cheap and a test's patch of
the provider's attribute holds. main runs it. Inside L2c, fleet.cli installs the pane spawner
(fleet.adapters.install_spawn) and fleet.lead the plan-lead run archive (fleet.io.on_lead_stop) at import.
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
    "telemetry_export": "superlite.reporting.telemetry_export",
    "testcmd": "superlite.testing.testcmd",
    "trees": "superlite.gitops.trees",
    "wave0": "superlite.orchestrator.wave0",
    "worktree": "superlite.workflow.worktree",
}
ENTRIES = {"telemetry_export": "cli"}  # a command whose function is not `main`

MODULES = {  # library modules under the flat names `sl version` lists (tests/contracts/golden.json); they run no command
    "backlog_answer": "superlite.backlog.answer",
    "backlog_brief": "superlite.backlog.brief",
    "backlog_cap": "superlite.backlog.cap",
    "backlog_checks": "superlite.backlog.checks",
    "backlog_followups": "superlite.backlog.followups",
    "backlog_in_progress": "superlite.backlog.in_progress",
    "backlog_intake": "superlite.backlog.intake",
    "backlog_state": "superlite.backlog.state",
    "backlog_tracker": "superlite.backlog.tracker",
    "backlog_undo": "superlite.backlog.undo",
    "batch_cost": "superlite.metrics.cost",
    "batch_grade": "superlite.metrics.grade",
    "batch_waits": "superlite.metrics.kinds",
    "brief_check": "superlite.plan.brief_check",
    "failure_sites": "superlite.testing.failure_sites",
    "feedback_brief": "superlite.feedback.brief",
    "feedback_github": "superlite.feedback.github",
    "feedback_privacy": "superlite.feedback.privacy",
    "feedback_target": "superlite.feedback.target",
    "finding_check": "superlite.workflow.finding_check",
    "fleet_lead": "superlite.fleet.lead",
    "fleet_mcp": "superlite.fleet.mcp",
    "fleet_placement": "superlite.fleet.placement",
    "fleet_rearm": "superlite.fleet.rearm",
    "fleet_remote": "superlite.fleet.remote",
    "fleet_remote_account": "superlite.fleet.remote_account",
    "fleet_remote_collect": "superlite.fleet.remote_collect",
    "fleet_remote_worker": "superlite.fleet.remote_worker",
    "fleet_report": "superlite.fleet.report",
    "fleet_state": "superlite.fleet.state",
    "fleet_t3": "superlite.fleet.t3",
    "fleet_waits": "superlite.fleet.waits",
    "full_gate": "superlite.testing.full_gate",
    "full_queue": "superlite.testing.full_queue",
    "guard_files": "superlite.guard.files",
    "guard_lex": "superlite.guard.lex",
    "guard_tools": "superlite.guard.tools",
    "guard_types": "superlite.guard.types",
    "gui_session": "superlite.testing.gui_session",
    "herdr_client": "superlite.backends.herdr",
    "jsonfile": "superlite.core.jsonfile",
    "machine_load": "superlite.core.machine_load",
    "main_cost": "superlite.reporting.main_cost",
    "mcp_check": "superlite.fleet.mcp_check",
    "opinion_cleanup": "superlite.fleet.opinion_cleanup",
    "opinion_codex": "superlite.opinion.codex",
    "opinion_git": "superlite.opinion.git",
    "opinion_records": "superlite.opinion.records",
    "opinion_results": "superlite.opinion.results",
    "opinion_run": "superlite.fleet.opinion_run",
    "opinion_t3": "superlite.fleet.opinion_t3",
    "predict_live": "superlite.orchestrator.predict_live",
    "pyroots": "superlite.testing.pyroots",
    "release_tag": "superlite.gitops.release_tag",
    "research_inproc": "superlite.fleet.research_inproc",
    "review_gap": "superlite.plan.review_gap",
    "run_archive": "superlite.gitops.run_archive",
    "ship_lock": "superlite.gitops.ship_lock",
    "ship_tool": "superlite.core.ship_tool",
    "split": "superlite.plan.split",
    "start_gate": "superlite.workflow.start_gate",
    "suite_stamp": "superlite.testing.suite_stamp",
    "suite_time": "superlite.testing.suite_time",
    "t3_accounts": "superlite.fleet.t3_accounts",
    "t3_client": "superlite.backends.t3",
    "t3_projects": "superlite.fleet.t3_projects",
    "t3_ready": "superlite.fleet.t3_ready",
    "t3_registry": "superlite.backends.t3_registry",
    "t3_spawn": "superlite.fleet.t3_spawn",
    "telemetry_agents": "superlite.reporting.telemetry_agents",
    "usage_limits": "superlite.core.usage_limits",
    "worker_backend": "superlite.fleet.worker_backend",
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
    if argv and argv[0] in MODULES:
        print(f"superlite: '{argv[0]}' is the library module {MODULES[argv[0]]}, not a command", file=sys.stderr)
        return 2
    if not argv or argv[0] not in COMMANDS:
        what = f"unknown tool '{argv[0]}'" if argv else "no tool named"
        print(f"superlite: {what}; packaged tools: {' '.join(sorted(COMMANDS))}", file=sys.stderr)
        return 2
    tool, *args = argv
    sys.argv = [f"{tool}.py", *args]  # argparse names the tool as its flat script did, not the entry file
    return int(getattr(importlib.import_module(COMMANDS[tool]), ENTRIES.get(tool, "main"))(args) or 0)
