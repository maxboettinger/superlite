"""Named run configs (#681): lead model, build lead model, effort, autocompact window, cache TTL, denied tools, MCP servers, worker models.

    run_config.py show [--config NAME] [--project P]
    run_config.py list [--project P]

Three layers, later wins per key: built-in config/run-configs.json, machine $SUPERLITE_HOME/run-configs.json,
project <P>/.superlite/run-configs.json. A run's active config is the snapshot <state dir>/run-config.json.
Library: ConfigError, load_text, resolve, write_active, active, package_reviews.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
from pathlib import Path
from collections.abc import Sequence
from typing import Any, NoReturn

from superlite.core import jsonfile, state
from superlite.core.harness import PLUGIN_ROOT

BUILTIN = PLUGIN_ROOT / "skills" / "subagent-driven-development" / "config" / "run-configs.json"
EFFORTS = ("low", "medium", "high", "xhigh", "max")
VARIANTS = ("default", "lean")  # lead brief text ids
TTLS = (None, "5m", "1h")
ROLES = ("implementer", "fixer", "package-reviewer", "final-reviewer", "research", "checker", "writer")
SECTIONS = ("lead", "cache_ttl", "workers")
LEAD_KEYS = ("model", "effort", "autocompact", "deny", "mcp", "text", "build_model", "build_effort", "idle_minutes", "package_reviews")
PACKAGE_REVIEWS = ("all", "selective")  # lead.package_reviews; absent means all


class ConfigError(ValueError):
    pass


def _bad(src: str, name: str, where: str, why: str) -> NoReturn:
    raise ConfigError(f"{src}: {name}: {where}: {why}")


def _strs(v: object) -> bool:
    return isinstance(v, list) and all(isinstance(s, str) and s for s in v)


def _word(v: object) -> bool:  # a non-empty string without whitespace
    return isinstance(v, str) and bool(v) and not any(ch.isspace() for ch in v)


def _lead(src: str, name: str, lead: dict[str, Any]) -> None:
    for k, v in lead.items():
        w = f"lead.{k}"
        if k not in LEAD_KEYS:
            _bad(src, name, "lead", f"unknown key {k}")
        if k == "model" and not _word(v):
            _bad(src, name, w, "must be a non-empty string without whitespace")
        elif k == "effort" and v not in EFFORTS:
            _bad(src, name, w, f"{v} is not one of {', '.join(EFFORTS)}")
        elif k == "build_model" and v is not None and not _word(v):
            _bad(src, name, w, "must be null or a model string without whitespace")
        elif k == "build_effort" and v is not None and v not in EFFORTS:
            _bad(src, name, w, f"{v} is not one of {', '.join(EFFORTS)}")
        elif k == "autocompact" and v is not None and (isinstance(v, bool) or not isinstance(v, int) or not 100000 <= v <= 1000000):
            _bad(src, name, w, f"{v} must be null or an integer from 100000 to 1000000")
        elif k == "idle_minutes" and v is not None and (isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 1440):
            _bad(src, name, w, "must be null or an integer from 0 to 1440")
        elif k == "deny" and not _strs(v):
            _bad(src, name, w, "must be a list of non-empty strings")
        elif k == "mcp" and v != "project" and not _strs(v):
            _bad(src, name, w, 'must be "project" or a list of non-empty strings')
        elif k == "text" and v not in VARIANTS:
            _bad(src, name, w, f"{v} is not one of {', '.join(VARIANTS)}")
        elif k == "package_reviews" and v not in PACKAGE_REVIEWS:
            _bad(src, name, w, f"{v} is not one of {', '.join(PACKAGE_REVIEWS)}")


def _check(src: str, name: str, cfg: object) -> None:
    if not isinstance(cfg, dict):
        _bad(src, name, "config", "not an object")
    for sec, val in cfg.items():
        if sec not in SECTIONS:
            _bad(src, name, "config", f"unknown key {sec}")
        if not isinstance(val, dict):
            _bad(src, name, sec, "not an object")
    _lead(src, name, cfg.get("lead", {}))
    for k, v in cfg.get("cache_ttl", {}).items():
        if k not in ("lead", "workers"):
            _bad(src, name, "cache_ttl", f"unknown key {k}")
        if v not in TTLS:
            _bad(src, name, f"cache_ttl.{k}", f"{v} is not one of null, 5m, 1h")
    for k, v in cfg.get("workers", {}).items():
        if k not in ROLES:
            _bad(src, name, "workers", f"unknown key {k}")
        if v is not None and not _word(v):
            _bad(src, name, f"workers.{k}", "must be null or a model string")


def load_text(text: str, source: str = "<text>") -> dict[str, Any]:
    try:
        data = json.loads(text)
    except ValueError as e:
        raise ConfigError(f"{source}: invalid JSON: {e}") from None
    if not isinstance(data, dict):
        raise ConfigError(f"{source}: not a JSON object")
    d = data.get("default")
    if d is not None and not isinstance(d, str):
        raise ConfigError(f"{source}: default: must be a string or null")
    cfgs = data.get("configs", {})
    if not isinstance(cfgs, dict):
        raise ConfigError(f"{source}: configs: not an object")
    for name, cfg in cfgs.items():
        _check(source, name, cfg)
    return {"default": d, "configs": cfgs}


def _read(path: str | Path, source: str) -> dict[str, Any]:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return {"default": None, "configs": {}}
    except OSError as e:
        raise ConfigError(f"{source}: unreadable: {e}") from None
    return load_text(text, str(path))


def _layers(project: str | Path | None, only_builtin: bool = False) -> list[tuple[str, dict[str, Any]]]:
    out = [("builtin", _read(BUILTIN, "builtin"))]
    if only_builtin:
        return out
    out.append(("machine", _read(state.home() / "run-configs.json", "machine")))
    if project:
        out.append(("project", _read(Path(project) / ".superlite" / "run-configs.json", "project")))
    return out


def _id(name: str, cfg: dict[str, Any]) -> str:
    body = json.dumps({s: cfg[s] for s in SECTIONS}, sort_keys=True, separators=(",", ":"))
    return f"{name}-{hashlib.sha256(body.encode('utf-8')).hexdigest()[:8]}"


def _resolve(layers: list[tuple[str, dict[str, Any]]], name: str | None, overrides: dict[str, Any] | None) -> dict[str, Any]:
    known = sorted({n for _, d in layers for n in d["configs"]})
    if name is None:
        name = next((d["default"] for _, d in reversed(layers) if d["default"]), "default")
    if name not in known:
        raise ConfigError(f"run config {name}: not defined; known: {', '.join(known)}")
    cfg = copy.deepcopy(layers[0][1]["configs"].get("default", {}))
    for sec in SECTIONS:
        cfg.setdefault(sec, {})
    sources = []
    for src, d in layers:
        if name in d["configs"]:
            sources.append(src)
            for sec, val in copy.deepcopy(d["configs"][name]).items():
                cfg[sec].update(val)
    for sec, val in copy.deepcopy(overrides or {}).items():
        if sec not in SECTIONS or not isinstance(val, dict):
            raise ConfigError(f"run config {name}: bad override {sec}")
        cfg[sec].update(val)
    _check("merged", name, cfg)
    return {"name": name, "id": _id(name, cfg), "sources": sources, **cfg}


def resolve(name: str | None = None, project: str | Path | None = None, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    return _resolve(_layers(project), name, overrides)


def write_active(sd: str | Path, cfg: dict[str, Any]) -> Path:
    dest = Path(sd) / "run-config.json"
    jsonfile.write_atomic(dest, json.dumps(cfg, indent=1, sort_keys=True))
    return dest


def active(sd: str | Path, project: str | Path | None = None) -> dict[str, Any]:
    snap = Path(sd) / "run-config.json"
    if snap.exists():
        try:
            cfg = json.loads(snap.read_text(encoding="utf-8"))
            if isinstance(cfg, dict) and all(isinstance(cfg.get(s), dict) for s in SECTIONS) and cfg.get("id"):
                return cfg
            raise ValueError("not a run config snapshot")
        except (OSError, ValueError) as e:
            print(f"run config: {snap}: {e}; using the default", file=sys.stderr)
            return _resolve(_layers(None, True), None, None)
    try:
        return resolve(None, project)
    except ConfigError as e:
        print(f"run config: {e}; using the built-in default", file=sys.stderr)
        return _resolve(_layers(None, True), None, None)


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="run_config.py",
                                 epilog="--plan P (anywhere): accepted and ignored; lead briefs pass it to every sl call (#336)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("show")
    s.add_argument("--config")
    s.add_argument("--project")
    ls = sub.add_parser("list")
    ls.add_argument("--project")
    ap.add_argument("--plan", help="accepted and ignored (#336)")
    for sp in dict.fromkeys(sub.choices.values()):
        if "--plan" not in sp._option_string_actions:
            sp.add_argument("--plan", default=argparse.SUPPRESS, help="accepted and ignored (#336)")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "show":
            print(json.dumps(resolve(a.config, a.project), indent=1, sort_keys=True))
            return 0
        layers = _layers(a.project)
        names = sorted({n for _, d in layers for n in d["configs"]})
        for n in names:
            print(n, ",".join(src for src, d in layers if n in d["configs"]))
        print("default:", _resolve(layers, None, None)["name"])
        return 0
    except ConfigError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


def package_reviews(rc: dict[str, Any]) -> str:
    """The config's package review mode: `selective` reviews only tasks with a review reason, `all` (absent) also reviews every package."""
    return "selective" if (rc.get("lead") or {}).get("package_reviews") == "selective" else "all"


def build_lead(rc: dict[str, Any]) -> dict[str, Any] | None:
    """Copy of a resolved config with the lead on build_model (and build_effort when set); None without build_model."""
    lead = rc.get("lead", {})
    if not lead.get("build_model"):
        return None
    out = copy.deepcopy(rc)
    out["lead"]["model"] = lead["build_model"]
    if lead.get("build_effort"):
        out["lead"]["effort"] = lead["build_effort"]
    return out


if __name__ == "__main__":
    sys.exit(main())
