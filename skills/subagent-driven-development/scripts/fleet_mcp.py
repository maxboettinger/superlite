#!/usr/bin/env python3
"""MCP servers a fleet worker keeps (#576).

A fleet worker starts lean (`--strict-mcp-config`); implementers, fixers and package reviewers get the servers their project names
(test-cmd.json "mcp"), else the stack default (an Xcode project gets `xcode`), through a generated `--mcp-config` file.
Library: servers, write_config, deny, usage_note, worktree_previews. Stdlib only.
"""
from __future__ import annotations

import hashlib
import json
import os  # noqa: F401 | test_fleet_mcp_576 patches fleet_mcp.os.replace
import subprocess
import sys
from pathlib import Path
from typing import Any

import jsonfile
import testcmd

MCP_ROLES = ("implementer", "fixer", "package-reviewer")
XCODE = {"type": "stdio", "command": "xcrun", "args": ["mcpbridge"]}
BUILTIN = {"xcode": XCODE}
XCODE_DENY = ("mcp__xcode__XcodeOpenWorkspace", "mcp__xcode__XcodeCloseWorkspace")
BAD_MCP = 'test-cmd.json "mcp" must be a list of server names; ignored'
XCODE_HEAD = "Xcode MCP tools (mcp__xcode__...) are connected. After each edit of a Swift file run XcodeRefreshCodeIssuesInFile on it and fix what it reports. "
XCODE_RENDER = "Render every Preview you add or change with RenderPreview before you report DONE. "
XCODE_TAIL = ("Look up Apple APIs with DocumentationSearch. Only the coordinator opens or closes an Xcode workspace; "
              "if none is open for this project, say so in your report instead of opening one.")
XCODE_NOTE = (XCODE_HEAD + "Render every Preview you add or change with RenderPreview before you report DONE, "
              "unless your checkout is a linked git worktree (its .git is a file): RenderPreview renders the workspace Xcode has open, "
              "the main checkout, so there skip it and never report a preview as unrendered. " + XCODE_TAIL)


def _load(path: str | Path) -> dict[str, Any]:  # a JSON object from path, {} when missing, unreadable or not an object
    return jsonfile.read_object(path)


def _names(project: Path, quiet: bool = False) -> list[str]:  # server names from test-cmd.json "mcp", else the stack default
    cfg, _, _ = testcmd.config_source(project)
    if isinstance(cfg, dict) and "mcp" in cfg:
        v = cfg["mcp"]
        if isinstance(v, list) and all(isinstance(x, str) for x in v):
            out: list[str] = []
            for x in (s.strip() for s in v):
                if x and x not in out:
                    out.append(x)
            return out
        if not quiet:
            print(BAD_MCP, file=sys.stderr)
    if sys.platform != "darwin":
        return []
    swift = isinstance(cfg, dict) and cfg.get("language") == "swift"
    try:
        xc = any(q.name.endswith((".xcodeproj", ".xcworkspace")) for q in project.iterdir())
    except OSError:
        xc = False
    return ["xcode"] if swift or xc else []


def _main_key(project: Path) -> Path | None:  # the main checkout's path when project is a linked worktree, else None
    try:
        out = subprocess.run(["git", "-C", str(project), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                             capture_output=True, text=True, timeout=10)
        common = Path(out.stdout.strip())
        if out.returncode != 0 or not out.stdout.strip() or common.name != ".git":
            return None
        main = common.parent.resolve()
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return None if main == project else main


def worktree_previews(project: str | Path) -> Path | None:  # the main checkout when project is a linked worktree whose workers get xcode, else None
    try:
        import state
        p = Path(project)
        if not state.linked_worktree(p) or "xcode" not in _names(p, quiet=True):
            return None
        return _main_key(p)
    except Exception:  # any failure means no preview rule
        return None


def _scope(cj: dict[str, Any], key: object) -> dict[str, Any]:  # the mcpServers of one project entry in .claude.json
    projects = cj.get("projects")
    entry = projects.get(str(key)) if isinstance(projects, dict) else None
    ms = entry.get("mcpServers") if isinstance(entry, dict) else None
    return ms if isinstance(ms, dict) else {}


def servers(role: str, project: str | Path, claude_json: str | Path | None) -> tuple[dict[str, Any], list[str]]:  # (name -> definition kept for role, notes for names left out)
    if role not in MCP_ROLES:
        return {}, []
    return named(_names(Path(project)), project, claude_json)


def named(names: list[str], project: str | Path, claude_json: str | Path | None) -> tuple[dict[str, Any], list[str]]:  # (name -> definition for the given names, notes for names left out)
    project = Path(project)
    resolved = project.resolve()
    cj = _load(claude_json) if claude_json else {}
    main = _main_key(resolved)
    layers: list[dict[str, Any]] = [_scope(cj, resolved)]
    if main is not None:
        layers.append(_scope(cj, main))
    ms = _load(project / ".mcp.json").get("mcpServers")
    layers.append(ms if isinstance(ms, dict) else {})
    us = cj.get("mcpServers")
    layers.append(us if isinstance(us, dict) else {})
    layers.append(BUILTIN)
    kept: dict[str, Any] = {}
    notes: list[str] = []
    for name in names:
        d = next((layer[name] for layer in layers if isinstance(layer.get(name), dict)), None)
        if d is None:
            notes.append(f"mcp: {name} left out: no definition in {project}/.mcp.json, {claude_json} or the built-in list")
        else:
            kept[name] = d
    return kept, notes


def write_config(sd: str | Path, servers: dict[str, Any]) -> Path | None:  # <sd>/fleet/mcp-<hash>.json for the servers, None when there are none
    if not servers:
        return None
    body = json.dumps({"mcpServers": servers}, sort_keys=True, indent=2)
    path = Path(sd) / "fleet" / f"mcp-{hashlib.sha256(body.encode('utf-8')).hexdigest()[:10]}.json"
    jsonfile.write_atomic(path, body + "\n")  # a reader never sees a half-written file while workers spawn together
    return path


def deny(names: list[str]) -> list[str]:  # tools the worker must not call
    return list(XCODE_DENY) if "xcode" in names else []


def usage_note(names: list[str], project: str | Path | None = None) -> str:  # the usage rules for --append-system-prompt; no render rule in a linked worktree (#1021)
    if "xcode" not in names:
        return ""
    if project is None:
        return XCODE_NOTE
    try:
        import state  # noqa: PLC0415
        linked = state.linked_worktree(Path(project))
    except Exception:  # noqa: BLE001
        return XCODE_NOTE
    return XCODE_HEAD + XCODE_TAIL if linked else XCODE_HEAD + XCODE_RENDER + XCODE_TAIL
