#!/usr/bin/env python3
"""Second opinions: members, output schema, brief, results files, reject and the review report for `findings route`."""

# Complexity notation:
# f = files in <sd>/opinions, k = findings of one results file, s = bytes of one JSON file, i = brief inputs
from __future__ import annotations  # O(1)

import json  # O(1)
import os  # O(1)
import re  # O(1)
from typing import TYPE_CHECKING, Any  # O(1)

import opinion_git  # O(1)

if TYPE_CHECKING:  # O(1)
    from collections.abc import Mapping, Sequence  # O(1)
    from pathlib import Path  # O(1)

MEMBERS = {"astra": "gpt-6.2-astra", "sol": "gpt-6.2-sol"}  # O(1)
MAX_FINDINGS = 8  # O(1)
MAX_CHARS = 400  # O(1)
TEXTS = ("file", "quote", "problem", "fix")  # O(1)
VERDICTS = {"plan": ("APPROVE", "CHANGES"), "review": ("APPROVED", "CHANGES_REQUESTED")}  # O(1)
SEVERITIES = ("blocker", "should", "nit")  # O(1)
# the tier lines of agents/final-reviewer.md; a test compares them
TIER_RULES = """\
1. Cause known (including a fully specified change: missing import, CRLF, rename, a concrete fix line); fix confined to one module, plus a regression test.
2. Cause known; fix spans modules or a seam, or a known probe class (deep recursion, huge input, protocol edge).
3. Cause unknown and needs diagnosis."""  # O(1)
OPENING = ("You give a second opinion for a superlite run. Read-only: do not edit, create or delete any file, "  # O(1)
           "and run no command that changes the repository.")  # O(1)
RUBRICS = {  # O(1)
    "plan": ("Review the design and the plan: gaps, contradictions, a smaller alternative, missing or misordered tasks, "  # O(1)
             "steps with no test, and claims the code contradicts. Give each finding a severity: blocker, should or nit."),  # O(1)
    "review": ("Review the change in the inputs, the review packet and the full diff: correctness bugs, spec items the diff "  # O(1)
               "misses and missing tests. Review every changed hunk of the full diff, even when the packet says FAST PATH. "  # O(1)
               "Give each finding a tier. Tier N routes the fix:\n" + TIER_RULES),  # O(1)
}
ANSWER = (f"Answer with JSON matching the schema: verdict and at most {MAX_FINDINGS} findings, each field at most "  # O(1)
          f"{MAX_CHARS} characters; quote is the exact text of the line as it is now.")  # O(1)


def schema(stage: str) -> dict[str, Any]:  # O(1)
    extra = ("severity", {"type": "string", "enum": list(SEVERITIES)}) if stage == "plan" else ("tier", {"type": "integer", "minimum": 1, "maximum": 3})  # O(1)
    props: dict[str, Any] = {name: {"type": "string", "maxLength": MAX_CHARS} for name in TEXTS}  # O(1)
    props["line"] = {"type": "integer"}  # O(1)
    props[extra[0]] = extra[1]  # O(1)
    item = {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}  # O(1)
    return {"type": "object", "additionalProperties": False, "required": ["verdict", "findings"], "properties": {  # O(1)
        "verdict": {"type": "string", "enum": list(VERDICTS[stage])},  # O(1)
        "findings": {"type": "array", "maxItems": MAX_FINDINGS, "items": item}}}  # O(1)


def _dir(sd: Path) -> Path:  # O(1)
    return sd / "opinions"  # O(1)


def _load(p: Path) -> dict[str, Any]:  # O(s)
    data: dict[str, Any] = json.loads(p.read_text(encoding="utf-8"))  # O(s)
    return data  # O(1)


def _save(p: Path, data: object) -> None:  # temp file then replace: a reader never sees half a file | O(s)
    tmp = p.with_name(f"{p.name}.{os.getpid()}.tmp")  # O(1)
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")  # O(s)
    os.replace(tmp, p)  # O(1)


def write_schema(sd: Path, stage: str) -> Path:  # O(s)
    _dir(sd).mkdir(parents=True, exist_ok=True)  # O(1)
    p = _dir(sd) / f"schema-{stage}.json"  # O(1)
    _save(p, schema(stage))  # O(s)
    return p  # O(1)


def _check(value: object, spec: Mapping[str, Any], where: str) -> None:  # the subset of JSON Schema that schema() uses | O(s)
    kind = {"object": dict, "array": list, "string": str, "integer": int}[spec["type"]]  # O(1)
    if not isinstance(value, kind) or isinstance(value, bool):  # O(1)
        raise ValueError(f"malformed output: {where} is not of type {spec['type']}")  # O(1)
    if "enum" in spec and value not in spec["enum"]:  # O(1)
        raise ValueError(f"malformed output: {where} is not one of {', '.join(spec['enum'])}")  # O(1)
    if isinstance(value, str) and len(value) > spec.get("maxLength", len(value)):  # O(1)
        raise ValueError(f"malformed output: {where} over {spec['maxLength']} characters")  # O(1)
    if isinstance(value, int) and not spec.get("minimum", value) <= value <= spec.get("maximum", value):  # O(1)
        raise ValueError(f"malformed output: {where} outside {spec['minimum']} to {spec['maximum']}")  # O(1)
    if isinstance(value, list):  # O(1)
        if len(value) > spec["maxItems"]:  # O(1)
            raise ValueError(f"malformed output: {len(value)} {where}, at most {spec['maxItems']}")  # O(1)
        for i, item in enumerate(value):  # O(k) iterations
            _check(item, spec["items"], f"{where}[{i}]")  # O(s)
    if isinstance(value, dict):  # O(1)
        prefix = "" if where == "output" else f"{where}."  # O(1)
        for name in spec["required"]:  # O(1) iterations
            if name not in value:  # O(1)
                raise ValueError(f"malformed output: {prefix}{name} is missing")  # O(1)
        for name, item in value.items():  # O(keys) iterations
            if name not in spec["properties"]:  # O(1)
                raise ValueError(f"malformed output: unknown key {prefix}{name}")  # O(1)
            _check(item, spec["properties"][name], f"{prefix}{name}")  # O(s)


def check_output(stage: str, obj: object) -> dict[str, Any]:  # O(s)
    """`obj` itself when it matches schema(stage); else ValueError("malformed output: ...")."""
    _check(obj, schema(stage), "output")  # O(s)
    assert isinstance(obj, dict)  # O(1)
    return obj  # O(1)


def brief(stage: str, root: Path | None, inputs: Sequence[Path]) -> str:  # O(i)
    files = "\n".join(f"- {p}" for p in inputs)  # O(i)
    top = root or "your current working directory"  # None: a T3 thread reads its own snapshot worktree | O(1)
    where = f"Repository root: {top}. Give every file path relative to the root."  # O(1)
    return f"{OPENING}\n\n{where}\n\n{RUBRICS[stage]}\n\nRead these files in full:\n{files}\n\n{ANSWER}\n"  # O(i)


def rel_file(file: str, root: Path, worktree: str | None) -> str:  # O(len file)
    """`file` relative to the T3 worktree or the root; any other path stays as it is."""
    for base in (worktree, str(root)):  # O(1) iterations (2)
        if base and file.startswith(base.rstrip("/") + "/"):  # O(len file)
            return file[len(base.rstrip("/")) + 1:]  # O(len file)
    t3 = str(opinion_git.t3_worktrees()).rstrip("/") + "/"  # worktree None (thread show failed): <t3 worktrees>/<project>/<worktree>/ | O(1)
    parts = file[len(t3):].split("/", 2) if file.startswith(t3) else []  # O(len file)
    return parts[2] if len(parts) == 3 and parts[0] and parts[1] and parts[2] else file  # O(1)


def _runs(sd: Path, stage: str, suffixes: str) -> list[int]:  # O(f)
    if not _dir(sd).is_dir():  # O(1)
        return []  # O(1)
    pat = re.compile(rf"{re.escape(stage)}-(\d+)\.(?:{suffixes})")  # O(1)
    return [int(m.group(1)) for p in _dir(sd).iterdir() if (m := pat.fullmatch(p.name))]  # O(f)


def next_run(sd: Path, stage: str) -> int:  # O(f)
    return max(_runs(sd, stage, "json|md"), default=0) + 1  # a plan copy (.md) takes its number before the results exist | O(f)


def write_results(sd: Path, stage: str, n: int, input_path: Path, members: Mapping[str, Mapping[str, Any]]) -> Path:  # O(k + s)
    out = {name: {**m, "findings": [{**f, "id": f"{stage}-{n}-{name}-{i}"} for i, f in enumerate(m["findings"], 1)],  # O(k)
                  "rejected": []} for name, m in members.items()}  # O(k)
    _dir(sd).mkdir(parents=True, exist_ok=True)  # O(1)
    p = _dir(sd) / f"{stage}-{n}.json"  # O(1)
    with p.open("x", encoding="utf-8") as fh:  # FileExistsError: results are never overwritten | O(1)
        json.dump({"stage": stage, "input": str(input_path), "members": out}, fh, indent=1, ensure_ascii=False)  # O(s)
    return p  # O(1)


def _report(sd: Path, rnd: int, sol: Mapping[str, Any]) -> Path:  # O(k + s)
    p = _dir(sd) / f"FR{rnd}-sol.json"  # O(1)
    keys = ("file", "line", "quote", "problem", "fix", "tier")  # O(1)
    _save(p, {"label": f"FR{rnd}-sol", "findings": [{key: f[key] for key in keys} for f in sol["findings"]]})  # O(k + s)
    return p  # O(1)


def write_fr(sd: Path, rnd: int, n: int) -> Path | None:  # O(k + s)
    """The `findings route` report of round `rnd` from review run `n`, or None without a usable sol answer.

    Round and run number can differ, so the run's results keep the round for `reject`."""
    results = _dir(sd) / f"review-{n}.json"  # O(1)
    if not results.is_file():  # O(1)
        return None  # O(1)
    data = _load(results)  # O(s)
    sol = data["members"].get("sol")  # O(1)
    if not sol or sol["status"] != "ok":  # O(1)
        return None  # O(1)
    _save(results, {**data, "round": rnd})  # O(s)
    return _report(sd, rnd, sol)  # O(k + s)


def reject(sd: Path, fid: str, why: str) -> Path:  # O(k + s)
    """Move finding `fid` to its member's `rejected`; KeyError for an unknown id, ValueError for a rejected one."""
    m = re.fullmatch(r"(plan|review)-(\d+)-([a-z]+)-\d+", fid)  # O(len fid)
    p = _dir(sd) / f"{m.group(1)}-{m.group(2)}.json" if m else None  # O(1)
    if not m or not p or not p.is_file():  # O(1)
        raise KeyError(fid)  # O(1)
    data = _load(p)  # O(s)
    member = data["members"].get(m.group(3))  # O(1)
    if not member:  # O(1)
        raise KeyError(fid)  # O(1)
    if any(f["id"] == fid for f in member["rejected"]):  # O(k)
        raise ValueError(f"{fid} is already rejected")  # O(1)
    found = next((f for f in member["findings"] if f["id"] == fid), None)  # O(k)
    if found is None:  # O(1)
        raise KeyError(fid)  # O(1)
    member["findings"].remove(found)  # O(k)
    member["rejected"].append({**found, "why": why})  # O(1)
    _save(p, data)  # O(s)
    if m.group(3) == "sol" and "round" in data:  # only a review run that wrote its report holds a round | O(1)
        _report(sd, data["round"], member)  # O(k + s)
    return p  # O(1)
