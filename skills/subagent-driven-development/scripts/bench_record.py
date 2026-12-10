"""Capability benchmark records: usage, call, node, checkpoint, trial and run manifest, JSON round trip and the scoring rule. Stdlib only."""
# Complexity notation:
#   n = nodes of one trial, c = checkpoints of one trial
from __future__ import annotations  # O(1)
from dataclasses import dataclass, field, fields  # O(1)
from typing import Any  # O(1)
import json  # O(1)

SCHEMA = 1  # O(1)
_BUCKETS = ("fresh_input", "cache_write_5m", "cache_write_1h", "cache_read", "output", "reasoning")  # O(1)
_COUNTS = ("api_calls", "turns", "tool_calls", "tool_errors", "cache_misses")  # O(1)
_COMM = ("handoff_in_chars", "intake_tokens", "reply_chars")  # O(1)
_TIMES = ("sent", "stopped", "collected")  # O(1)
_PROCESS = ("cpu_s", "peak_mem_bytes", "method")  # O(1)
_EPS = 1e-9  # O(1)


@dataclass(frozen=True)  # O(1)
class Usage:  # O(1)
    """Disjoint token buckets; `reasoning` is a subset of `output`. Each is an integer or None."""
    fresh_input: int | None = 0  # O(1)
    cache_write_5m: int | None = 0  # O(1)
    cache_write_1h: int | None = 0  # O(1)
    cache_read: int | None = 0  # O(1)
    output: int | None = 0  # O(1)
    reasoning: int | None = None  # O(1)

    def to_dict(self) -> dict[str, int | None]:  # O(1)
        return {k: getattr(self, k) for k in _BUCKETS}  # O(1)

    @staticmethod  # O(1)
    def from_dict(d: dict[str, Any]) -> Usage:  # O(1)
        return Usage(**{k: d.get(k) for k in _BUCKETS})  # O(1)


@dataclass(frozen=True)  # O(1)
class Call:  # O(1)
    """One API message id: the node that made it, its order in that node, its usage."""
    node: str  # O(1)
    seq: int  # O(1)
    usage: Usage  # O(1)


@dataclass  # O(1)
class NodeRecord:  # O(1)
    """One model session inside a trial (design section 2: identity, usage, counts, comm, times, process, status, retry, flags)."""
    id: str  # O(1)
    parent: str | None  # O(1)
    depth: int  # O(1)
    role: str  # O(1)
    launch: str  # O(1)
    model: str | None  # O(1)
    usage: Usage = field(default_factory=Usage)  # O(1)
    api_calls: int = 0  # O(1)
    turns: int = 0  # O(1)
    tool_calls: int = 0  # O(1)
    tool_errors: int = 0  # O(1)
    cache_misses: int = 0  # O(1)
    handoff_in_chars: int | None = None  # O(1)
    intake_tokens: int | None = None  # O(1)
    reply_chars: int | None = None  # O(1)
    sent: int | None = None  # O(1)
    stopped: int | None = None  # O(1)
    collected: int | None = None  # O(1)
    cpu_s: float | None = None  # O(1)
    peak_mem_bytes: int | None = None  # O(1)
    method: str | None = None  # O(1)
    status: str = "unknown"  # O(1)
    retry_of: str | None = None  # O(1)
    retry_kind: str | None = None  # O(1)
    redundant_calls: list[str] = field(default_factory=list)  # O(1)
    stalls: list[str] = field(default_factory=list)  # O(1)

    def to_dict(self) -> dict[str, Any]:  # O(1)
        g = lambda names: {k: getattr(self, k) for k in names}  # noqa: E731  # O(1)
        return {"id": self.id, "parent": self.parent, "depth": self.depth, "role": self.role, "launch": self.launch,  # O(1)
                "model": self.model, "usage": self.usage.to_dict(), "counts": g(_COUNTS), "comm": g(_COMM),  # O(1)
                "times": g(_TIMES), "process": g(_PROCESS), "status": self.status, "retry_of": self.retry_of,  # O(1)
                "retry_kind": self.retry_kind,  # O(1)
                "flags": {"redundant_calls": list(self.redundant_calls), "stalls": list(self.stalls)}}  # O(1)

    @staticmethod  # O(1)
    def from_dict(d: dict[str, Any]) -> NodeRecord:  # O(1)
        flat: dict[str, Any] = {}  # O(1)
        for group in ("counts", "comm", "times", "process", "flags"):  # O(1)
            flat.update(d.get(group) or {})  # O(1)
        keys = ("id", "parent", "depth", "role", "launch", "model", "status", "retry_of", "retry_kind")  # O(1)
        flat.update({k: d[k] for k in keys if k in d})  # O(1)
        flat["usage"] = Usage.from_dict(d.get("usage") or {})  # O(1)
        return NodeRecord(**flat)  # O(1)


@dataclass(frozen=True)  # O(1)
class Checkpoint:  # O(1)
    """One code check. `earned` is the fraction passed times `possible`; weight 0 means `possible` 0."""
    id: str  # O(1)
    passed: bool  # O(1)
    earned: float  # O(1)
    possible: float  # O(1)
    required: bool  # O(1)


@dataclass  # O(1)
class TrialRecord:  # O(1)
    """One trial, one JSON line."""
    run_id: str  # O(1)
    attempt: int  # O(1)
    task: str  # O(1)
    task_version: int  # O(1)
    capability: int  # O(1)
    tier: str  # O(1)
    repeat: int  # O(1)
    stamp: dict[str, Any]  # O(1)
    checkpoints: list[Checkpoint]  # O(1)
    score: float | None  # O(1)
    status: str  # O(1)
    invalid_reason: str | None  # O(1)
    nodes: list[NodeRecord]  # O(1)
    session: Usage | None = None  # O(1)
    collect_s: float = 0.0  # O(1)

    def to_json(self) -> str:  # O(n + c)
        data = {"schema": SCHEMA, "run_id": self.run_id, "attempt": self.attempt, "task": self.task,  # O(1)
                "task_version": self.task_version, "capability": self.capability, "tier": self.tier,  # O(1)
                "repeat": self.repeat, "stamp": self.stamp,  # O(1)
                "outcome": {"checkpoints": [{f.name: getattr(c, f.name) for f in fields(c)} for c in self.checkpoints],  # O(c)
                            "score": self.score, "status": self.status, "invalid_reason": self.invalid_reason},  # O(1)
                "nodes": [n.to_dict() for n in self.nodes],  # O(n)
                "session": None if self.session is None else self.session.to_dict(), "collect_s": self.collect_s}  # O(1)
        return json.dumps(data, sort_keys=True)  # O(n + c)

    @staticmethod  # O(1)
    def from_json(s: str) -> TrialRecord:  # O(n + c)
        d = json.loads(s)  # O(n + c)
        o = d["outcome"]  # O(1)
        sess = d.get("session")  # O(1)
        return TrialRecord(run_id=d["run_id"], attempt=d["attempt"], task=d["task"], task_version=d["task_version"],  # O(1)
                           capability=d["capability"], tier=d["tier"], repeat=d["repeat"], stamp=d["stamp"],  # O(1)
                           checkpoints=[Checkpoint(**c) for c in o["checkpoints"]], score=o["score"],  # O(c)
                           status=o["status"], invalid_reason=o["invalid_reason"],  # O(1)
                           nodes=[NodeRecord.from_dict(n) for n in d["nodes"]],  # O(n)
                           session=None if sess is None else Usage.from_dict(sess), collect_s=d.get("collect_s", 0.0))  # O(1)


@dataclass  # O(1)
class TrialMeta:  # O(1)
    """What the runner knows about one trial before the collectors run. `config_dir` is None for the default Claude folder."""
    run_id: str  # O(1)
    slot: tuple[str, int, int]  # O(1)
    stamp: dict[str, Any]  # O(1)
    process: dict[str, Any] | None  # O(1)
    invalid_reason: str | None  # O(1)
    expected_plugin: str  # O(1)
    config_dir: str | None = None  # O(1)


@dataclass  # O(1)
class RunManifest:  # O(1)
    """`$SUPERLITE_HOME/bench/runs/<run_id>.json`: the request, the stamp a resume must match, verdicts and accepted alarms."""
    request: dict[str, Any]  # O(1)
    stamp: dict[str, Any]  # O(1)
    verdicts: dict[str, Any] = field(default_factory=dict)  # O(1)
    accepted_alarms: list[str] = field(default_factory=list)  # O(1)

    def to_json(self) -> str:  # O(k) in the manifest size
        return json.dumps({"schema": SCHEMA, "request": self.request, "stamp": self.stamp, "verdicts": self.verdicts,  # O(k)
                           "accepted_alarms": self.accepted_alarms}, sort_keys=True)  # O(k)

    @staticmethod  # O(1)
    def from_json(s: str) -> RunManifest:  # O(k)
        d = json.loads(s)  # O(k)
        return RunManifest(d["request"], d["stamp"], d.get("verdicts") or {}, list(d.get("accepted_alarms") or []))  # O(k)


def score_trial(cps: list[Checkpoint], invalid_reason: str | None) -> tuple[float | None, str]:  # O(c)
    """The one scoring rule: earned over possible, then invalid, failure, success, partial (design section 2)."""
    if invalid_reason is not None:  # O(1)
        return None, "invalid"  # O(1)
    possible = sum(c.possible for c in cps)  # O(c)
    score = sum(c.earned for c in cps) / possible if possible > 0 else 0.0  # O(c)
    if score <= _EPS or any(c.required and c.earned < c.possible - _EPS for c in cps):  # O(c)
        return score, "failure"  # O(1)
    return score, "success" if score >= 1 - _EPS else "partial"  # O(1)
