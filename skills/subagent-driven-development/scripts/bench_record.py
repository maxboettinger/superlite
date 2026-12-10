"""Capability benchmark records: usage, call, node, checkpoint, trial and run manifest, JSON round trip and the scoring rule. Stdlib only."""
from __future__ import annotations
from dataclasses import dataclass, field, fields
from typing import Any
import json

SCHEMA = 1
_BUCKETS = ("fresh_input", "cache_write_5m", "cache_write_1h", "cache_read", "output", "reasoning")
_COUNTS = ("api_calls", "turns", "tool_calls", "tool_errors", "cache_misses")
_COMM = ("handoff_in_chars", "intake_tokens", "reply_chars")
_TIMES = ("sent", "stopped", "collected")
_PROCESS = ("cpu_s", "peak_mem_bytes", "method")
_EPS = 1e-9


@dataclass(frozen=True)
class Usage:
    """Disjoint token buckets; `reasoning` is a subset of `output`. Each is an integer or None."""
    fresh_input: int | None = 0
    cache_write_5m: int | None = 0
    cache_write_1h: int | None = 0
    cache_read: int | None = 0
    output: int | None = 0
    reasoning: int | None = None

    def to_dict(self) -> dict[str, int | None]:
        return {k: getattr(self, k) for k in _BUCKETS}

    @staticmethod
    def from_dict(d: dict[str, Any]) -> Usage:
        return Usage(**{k: d.get(k) for k in _BUCKETS})


@dataclass(frozen=True)
class Call:
    """One API message id: the node that made it, its order in that node, its usage."""
    node: str
    seq: int
    usage: Usage


@dataclass
class NodeRecord:
    """One model session inside a trial (design section 2: identity, usage, counts, comm, times, process, status, retry, flags)."""
    id: str
    parent: str | None
    depth: int
    role: str
    launch: str
    model: str | None
    usage: Usage = field(default_factory=Usage)
    api_calls: int = 0
    turns: int = 0
    tool_calls: int = 0
    tool_errors: int = 0
    cache_misses: int = 0
    handoff_in_chars: int | None = None
    intake_tokens: int | None = None
    reply_chars: int | None = None
    sent: int | None = None
    stopped: int | None = None
    collected: int | None = None
    cpu_s: float | None = None
    peak_mem_bytes: int | None = None
    method: str | None = None
    status: str = "unknown"
    retry_of: str | None = None
    retry_kind: str | None = None
    redundant_calls: list[str] = field(default_factory=list)
    stalls: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        g = lambda names: {k: getattr(self, k) for k in names}  # noqa: E731
        return {"id": self.id, "parent": self.parent, "depth": self.depth, "role": self.role, "launch": self.launch,
                "model": self.model, "usage": self.usage.to_dict(), "counts": g(_COUNTS), "comm": g(_COMM),
                "times": g(_TIMES), "process": g(_PROCESS), "status": self.status, "retry_of": self.retry_of,
                "retry_kind": self.retry_kind,
                "flags": {"redundant_calls": list(self.redundant_calls), "stalls": list(self.stalls)}}

    @staticmethod
    def from_dict(d: dict[str, Any]) -> NodeRecord:
        flat: dict[str, Any] = {}
        for group in ("counts", "comm", "times", "process", "flags"):
            flat.update(d.get(group) or {})
        keys = ("id", "parent", "depth", "role", "launch", "model", "status", "retry_of", "retry_kind")
        flat.update({k: d[k] for k in keys if k in d})
        flat["usage"] = Usage.from_dict(d.get("usage") or {})
        return NodeRecord(**flat)


@dataclass(frozen=True)
class Checkpoint:
    """One code check. `earned` is the fraction passed times `possible`; weight 0 means `possible` 0."""
    id: str
    passed: bool
    earned: float
    possible: float
    required: bool


@dataclass
class TrialRecord:
    """One trial, one JSON line."""
    run_id: str
    attempt: int
    task: str
    task_version: int
    capability: int
    tier: str
    repeat: int
    stamp: dict[str, Any]
    checkpoints: list[Checkpoint]
    score: float | None
    status: str
    invalid_reason: str | None
    nodes: list[NodeRecord]
    session: Usage | None = None
    collect_s: float = 0.0

    def to_json(self) -> str:
        data = {"schema": SCHEMA, "run_id": self.run_id, "attempt": self.attempt, "task": self.task,
                "task_version": self.task_version, "capability": self.capability, "tier": self.tier,
                "repeat": self.repeat, "stamp": self.stamp,
                "outcome": {"checkpoints": [{f.name: getattr(c, f.name) for f in fields(c)} for c in self.checkpoints],
                            "score": self.score, "status": self.status, "invalid_reason": self.invalid_reason},
                "nodes": [n.to_dict() for n in self.nodes],
                "session": None if self.session is None else self.session.to_dict(), "collect_s": self.collect_s}
        return json.dumps(data, sort_keys=True)

    @staticmethod
    def from_json(s: str) -> TrialRecord:
        d = json.loads(s)
        o = d["outcome"]
        sess = d.get("session")
        return TrialRecord(run_id=d["run_id"], attempt=d["attempt"], task=d["task"], task_version=d["task_version"],
                           capability=d["capability"], tier=d["tier"], repeat=d["repeat"], stamp=d["stamp"],
                           checkpoints=[Checkpoint(**c) for c in o["checkpoints"]], score=o["score"],
                           status=o["status"], invalid_reason=o["invalid_reason"],
                           nodes=[NodeRecord.from_dict(n) for n in d["nodes"]],
                           session=None if sess is None else Usage.from_dict(sess), collect_s=d.get("collect_s", 0.0))


@dataclass
class TrialMeta:
    """What the runner knows about one trial before the collectors run. `config_dir` is None for the default Claude folder."""
    run_id: str
    slot: tuple[str, int, int]
    stamp: dict[str, Any]
    process: dict[str, Any] | None
    invalid_reason: str | None
    expected_plugin: str
    config_dir: str | None = None


@dataclass
class RunManifest:
    """`$SUPERLITE_HOME/bench/runs/<run_id>.json`: the request, the stamp a resume must match, verdicts and accepted alarms."""
    request: dict[str, Any]
    stamp: dict[str, Any]
    verdicts: dict[str, Any] = field(default_factory=dict)
    accepted_alarms: list[str] = field(default_factory=list)

    def to_json(self) -> str:  # in the manifest size
        return json.dumps({"schema": SCHEMA, "request": self.request, "stamp": self.stamp, "verdicts": self.verdicts,
                           "accepted_alarms": self.accepted_alarms}, sort_keys=True)

    @staticmethod
    def from_json(s: str) -> RunManifest:
        d = json.loads(s)
        return RunManifest(d["request"], d["stamp"], d.get("verdicts") or {}, list(d.get("accepted_alarms") or []))


def score_trial(cps: list[Checkpoint], invalid_reason: str | None) -> tuple[float | None, str]:
    """The one scoring rule: earned over possible, then invalid, failure, success, partial (design section 2)."""
    if invalid_reason is not None:
        return None, "invalid"
    possible = sum(c.possible for c in cps)
    score = sum(c.earned for c in cps) / possible if possible > 0 else 0.0
    if score <= _EPS or any(c.required and c.earned < c.possible - _EPS for c in cps):
        return score, "failure"
    return score, "success" if score >= 1 - _EPS else "partial"
