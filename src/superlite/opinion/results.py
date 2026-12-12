"""Second opinions: members, output schema, brief, results files, reject and the review report for `findings route`."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any

from superlite.core import jsonfile
from superlite.opinion import git as opinion_git

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

MEMBERS = {"astra": "gpt-6.2-astra", "sol": "gpt-6.2-sol"}
MAX_FINDINGS = 8
MAX_CHARS = 400
TEXTS = ("file", "quote", "problem", "fix")
VERDICTS = {"plan": ("APPROVE", "CHANGES"), "review": ("APPROVED", "CHANGES_REQUESTED")}
SEVERITIES = ("blocker", "should", "nit")
# the tier lines of agents/final-reviewer.md; a test compares them
TIER_RULES = """\
1. Cause known (including a fully specified change: missing import, CRLF, rename, a concrete fix line); fix confined to one module, plus a regression test.
2. Cause known; fix spans modules or a seam, or a known probe class (deep recursion, huge input, protocol edge).
3. Cause unknown and needs diagnosis."""
OPENING = ("You give a second opinion for a superlite run. Read-only: do not edit, create or delete any file, "
           "and run no command that changes the repository.")
RUBRICS = {
    "plan": ("Review the design and the plan: gaps, contradictions, a smaller alternative, missing or misordered tasks, "
             "steps with no test, and claims the code contradicts. Give each finding a severity: blocker, should or nit."),
    "review": ("Review the change in the inputs, the review packet and the full diff: correctness bugs, spec items the diff "
               "misses and missing tests. Review every changed hunk of the full diff, even when the packet says FAST PATH. "
               "Give each finding a tier. Tier N routes the fix:\n" + TIER_RULES),
}
ANSWER = (f"Answer with JSON matching the schema: verdict and at most {MAX_FINDINGS} findings, each field at most "
          f"{MAX_CHARS} characters; quote is the exact text of the line as it is now.")


def schema(stage: str) -> dict[str, Any]:
    extra = ("severity", {"type": "string", "enum": list(SEVERITIES)}) if stage == "plan" else ("tier", {"type": "integer", "minimum": 1, "maximum": 3})
    props: dict[str, Any] = {name: {"type": "string", "maxLength": MAX_CHARS} for name in TEXTS}
    props["line"] = {"type": "integer"}
    props[extra[0]] = extra[1]
    item = {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}
    return {"type": "object", "additionalProperties": False, "required": ["verdict", "findings"], "properties": {
        "verdict": {"type": "string", "enum": list(VERDICTS[stage])},
        "findings": {"type": "array", "maxItems": MAX_FINDINGS, "items": item}}}


def _dir(sd: Path) -> Path:
    return sd / "opinions"


def _load(p: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(p.read_text(encoding="utf-8"))
    return data


def _save(p: Path, data: object) -> None:  # temp file then replace: a reader never sees half a file
    jsonfile.write_atomic(p, json.dumps(data, indent=1, ensure_ascii=False) + "\n", mkdir=False)


def write_schema(sd: Path, stage: str) -> Path:
    _dir(sd).mkdir(parents=True, exist_ok=True)
    p = _dir(sd) / f"schema-{stage}.json"
    _save(p, schema(stage))
    return p


def _check(value: object, spec: Mapping[str, Any], where: str) -> None:  # the subset of JSON Schema that schema() uses
    kind = {"object": dict, "array": list, "string": str, "integer": int}[spec["type"]]
    if not isinstance(value, kind) or isinstance(value, bool):
        raise ValueError(f"malformed output: {where} is not of type {spec['type']}")
    if "enum" in spec and value not in spec["enum"]:
        raise ValueError(f"malformed output: {where} is not one of {', '.join(spec['enum'])}")
    if isinstance(value, str) and len(value) > spec.get("maxLength", len(value)):
        raise ValueError(f"malformed output: {where} over {spec['maxLength']} characters")
    if isinstance(value, int) and not spec.get("minimum", value) <= value <= spec.get("maximum", value):
        raise ValueError(f"malformed output: {where} outside {spec['minimum']} to {spec['maximum']}")
    if isinstance(value, list):
        if len(value) > spec["maxItems"]:
            raise ValueError(f"malformed output: {len(value)} {where}, at most {spec['maxItems']}")
        for i, item in enumerate(value):
            _check(item, spec["items"], f"{where}[{i}]")
    if isinstance(value, dict):
        prefix = "" if where == "output" else f"{where}."
        for name in spec["required"]:
            if name not in value:
                raise ValueError(f"malformed output: {prefix}{name} is missing")
        for name, item in value.items():
            if name not in spec["properties"]:
                raise ValueError(f"malformed output: unknown key {prefix}{name}")
            _check(item, spec["properties"][name], f"{prefix}{name}")


def check_output(stage: str, obj: object) -> dict[str, Any]:
    """`obj` itself when it matches schema(stage); else ValueError("malformed output: ...")."""
    _check(obj, schema(stage), "output")
    assert isinstance(obj, dict)
    return obj


def brief(stage: str, root: Path | None, inputs: Sequence[Path]) -> str:
    files = "\n".join(f"- {p}" for p in inputs)
    top = root or "your current working directory"  # None: a T3 thread reads its own snapshot worktree
    where = f"Repository root: {top}. Give every file path relative to the root."
    return f"{OPENING}\n\n{where}\n\n{RUBRICS[stage]}\n\nRead these files in full:\n{files}\n\n{ANSWER}\n"


def rel_file(file: str, root: Path, worktree: str | None) -> str:
    """`file` relative to the T3 worktree or the root; any other path stays as it is."""
    for base in (worktree, str(root)):
        if base and file.startswith(base.rstrip("/") + "/"):
            return file[len(base.rstrip("/")) + 1:]
    t3 = str(opinion_git.t3_worktrees()).rstrip("/") + "/"  # worktree None (thread show failed): <t3 worktrees>/<project>/<worktree>/
    parts = file[len(t3):].split("/", 2) if file.startswith(t3) else []
    return parts[2] if len(parts) == 3 and parts[0] and parts[1] and parts[2] else file


def _runs(sd: Path, stage: str, suffixes: str) -> list[int]:
    if not _dir(sd).is_dir():
        return []
    pat = re.compile(rf"{re.escape(stage)}-(\d+)\.(?:{suffixes})")
    return [int(m.group(1)) for p in _dir(sd).iterdir() if (m := pat.fullmatch(p.name))]


def next_run(sd: Path, stage: str) -> int:
    return max(_runs(sd, stage, "json|md"), default=0) + 1  # a plan copy (.md) takes its number before the results exist


def write_results(sd: Path, stage: str, n: int, input_path: Path, members: Mapping[str, Mapping[str, Any]], head: str = "") -> Path:
    out = {name: {**m, "findings": [{**f, "id": f"{stage}-{n}-{name}-{i}"} for i, f in enumerate(m["findings"], 1)],
                  "rejected": []} for name, m in members.items()}
    _dir(sd).mkdir(parents=True, exist_ok=True)
    p = _dir(sd) / f"{stage}-{n}.json"
    with p.open("x", encoding="utf-8") as fh:  # FileExistsError: results are never overwritten
        json.dump({"stage": stage, "input": str(input_path), **({"head": head} if head else {}), "members": out}, fh, indent=1, ensure_ascii=False)
    return p


def _report(sd: Path, rnd: int, sol: Mapping[str, Any]) -> Path:
    p = _dir(sd) / f"FR{rnd}-sol.json"
    keys = ("file", "line", "quote", "problem", "fix", "tier")
    _save(p, {"label": f"FR{rnd}-sol", "findings": [{key: f[key] for key in keys} for f in sol["findings"]]})
    return p


def write_fr(sd: Path, rnd: int, n: int) -> Path | None:
    """The `findings route` report of round `rnd` from review run `n`, or None without a usable sol answer.

    Round and run number can differ, so the run's results keep the round for `reject`."""
    results = _dir(sd) / f"review-{n}.json"
    if not results.is_file():
        return None
    data = _load(results)
    sol = data["members"].get("sol")
    if not sol or sol["status"] != "ok":
        return None
    _save(results, {**data, "round": rnd})
    return _report(sd, rnd, sol)


def reject(sd: Path, fid: str, why: str) -> Path:
    """Move finding `fid` to its member's `rejected`; KeyError for an unknown id, ValueError for a rejected one."""
    m = re.fullmatch(r"(plan|review)-(\d+)-([a-z]+)-\d+", fid)
    p = _dir(sd) / f"{m.group(1)}-{m.group(2)}.json" if m else None
    if not m or not p or not p.is_file():
        raise KeyError(fid)
    data = _load(p)
    member = data["members"].get(m.group(3))
    if not member:
        raise KeyError(fid)
    if any(f["id"] == fid for f in member["rejected"]):
        raise ValueError(f"{fid} is already rejected")
    found = next((f for f in member["findings"] if f["id"] == fid), None)
    if found is None:
        raise KeyError(fid)
    member["findings"].remove(found)
    member["rejected"].append({**found, "why": why})
    _save(p, data)
    if m.group(3) == "sol" and "round" in data:  # only a review run that wrote its report holds a round
        _report(sd, data["round"], member)
    return p
