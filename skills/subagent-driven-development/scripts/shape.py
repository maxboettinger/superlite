#!/usr/bin/env python3
"""Build shape: contract examples, removable edges, prune, chain ids, the `shape:` line.

    shape.py prune --plan P [--dir .superlite]     (also: plan_tools prune --plan P)

A task's `e.g.` lines under Produces give hand-built examples of what the producer returns
(`e.g. parse("1+2") -> Binary("+", Num(1), Num(2))`: a call and its result, language-neutral). A consumer is
built and tested against those examples (its fake returns them; the producer's tests assert the same ones),
so it does not have to wait for the producer. Library, used by `plan_tools lint` and `schedule`:
example_issues, edge_notes, removable_edges, split_notes, chain_id, shape_line, prune. Stdlib only.
"""
from __future__ import annotations
from collections.abc import Container, Iterable
from typing import Any
import argparse
import hashlib
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _moved  # noqa: E402,F401 | puts src/ on sys.path for the superlite package
from superlite.core import plan as pt  # noqa: E402
from superlite.plan import graph as plan_graph  # noqa: E402
import _orchestrator_schedule as osched  # noqa: E402

PRIMITIVE = re.compile(r"^(none|void|unit|null|undefined|bool|boolean|int|integer|float|number|str|string|bytes|any)$", re.I)
CALL = re.compile(r"`?(?:(?:let|var|const)\s+\w+\s*(?::[^=]+)?=\s*)?(?:(?:try[?!]?|await|new|return)\s+)*([A-Za-z_][\w.]*)\s*\(")  # await/try/let x = before the call; searched, not anchored: the call may follow prose


def structured(ret: str | None) -> bool:
    """A return type that is more than a primitive: it needs an example to be faked."""
    return bool(ret) and not PRIMITIVE.match(re.sub(r"\s+", "", ret))


def example_names(task: pt.Task) -> set[str]:
    out: set[str] = set()
    for ex in task.examples:
        for m in CALL.finditer(pt.strip_ticks(ex)):  # every call in the line, not only the first: `e.g. after a(): b() -> []`
            out.update((m.group(1), m.group(1).rsplit(".", 1)[-1]))
    return out


def has_example(task: pt.Task, sig: dict[str, Any]) -> bool:
    names = example_names(task)
    return sig["name"] in names or sig["member"] in names


def resolve_consumes(plan: pt.Plan) -> list[tuple[str, dict[str, Any], list[tuple[str, dict[str, Any]]]]]:
    """[(consumer id, consumer sig, [(producer id, producer sig)])] using the lint's matching (name, then Task-id tail)."""
    produced: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for t in plan.tasks:
        for item in t.produces:
            sig = pt.parse_signature(item)
            if sig:
                produced.setdefault(pt.sig_key(sig), []).append((t.id, sig))
    out = []
    for t in plan.tasks:
        for item in t.consumes:
            sig = pt.parse_signature(item)
            if not sig:
                continue
            ref = re.search(pt.REF_TAIL, pt.strip_ticks(item))
            refs = re.findall(pt.TASK_ID, ref.group(1)) if ref else []
            cands = produced.get(pt.sig_key(sig), [])
            if refs:
                cands = [c for c in cands if c[0] in refs]
            out.append((t.id, sig, cands))
    return out


def example_issues(plan: pt.Plan, frozen: Container[str] = ()) -> list[pt.Issue]:
    """EXAMPLE: a consumer of a structured Produces without an `e.g.` line is a fix task until the producer has one;
    a consumer on a hard edge (`A -->|hard| B`) is exempt, as it builds against the real producer."""
    issues: list[pt.Issue] = []
    seen = set()
    hard = plan_graph.hard_edges(plan)  # a hard edge waits for the built producer, so no example stands in for it
    for cid, sig, cands in resolve_consumes(plan):
        if not cands:  # lint reports the missing Produces on its own
            continue
        pid, psig = cands[0]
        for c_id, c_sig in cands:  # the candidate whose parameters match, as the lint does
            if pt.param_names(c_sig["args"]) == pt.param_names(sig["args"]):
                pid, psig = c_id, c_sig
                break
        if (pid, cid) in hard:
            continue
        if structured(psig["ret"]) and not has_example(plan.by_id[pid], psig) and (cid, psig["name"]) not in seen:
            seen.add((cid, psig["name"]))
            existing = f"or drop this Consumes entry or mark it (existing) when {cid} uses only code that exists before the run)"
            hint = (f" (producer {pid} is dispatched and frozen: add the hard edge \"{pid} -->|hard| {cid}\" to the taskgraph "
                    f"so {cid} builds against the built {pid}, {existing}") if pid in frozen else \
                f" (add e.g. lines under {pid}'s Produces, {existing}"
            issues.append(pt.Issue(f"EXAMPLE: {cid} consumes {psig['name']} but its Produces line has no e.g.{hint}", [cid]))
    return issues


def removable_edges(plan: pt.Plan, graph: dict[str, list[str]], skip: Container[str] = ()) -> list[tuple[str, str]]:
    """[(producer, consumer)] edges Tb -> Ta where every interface the consumer takes from the producer has an example.
    An edge that carries no consumed interface is never removable (its tests may run the producer's code), nor is a hard
    edge (`A -->|hard| B` or `%% hard: A->B`: the consumer needs the producer built, e.g. a compiled package)."""
    hard = plan_graph.hard_edges(plan)
    import wave0
    stubbed = wave0.stubbed_ids(plan, pt.stable_root(str(plan.path)) if getattr(plan, "path", None) else None)  # a producer with no stub is not faked: keep its edge
    by_pair: dict[tuple[str, str], list[tuple[dict[str, Any], bool]]] = {}
    for cid, sig, cands in resolve_consumes(plan):
        for pid, psig in cands:
            by_pair.setdefault((pid, cid), []).append((psig, has_example(plan.by_id[pid], psig)))
    out = []
    for b, deps in graph.items():
        for a in deps:
            items = by_pair.get((a, b))
            if items and all(ok for _, ok in items) and b not in skip and a in plan.by_id and a in stubbed and (a, b) not in hard:
                out.append((a, b))
    return out


def drop(graph: dict[str, list[str]], edges: Iterable[tuple[str, str]]) -> dict[str, list[str]]:
    gone = set(edges)
    return {t: [d for d in deps if (d, t) not in gone] for t, deps in graph.items()}


def edge_notes(plan: pt.Plan, graph: dict[str, list[str]], rep: dict[str, Any]) -> list[str]:
    """One advisory EDGE line per removable edge, with the critical path once that edge is dropped."""
    out = []
    for a, b in removable_edges(plan, graph):
        sim = plan_graph.simulate(rep["times"], drop(graph, [(a, b)]), rep["cap"])
        out.append(f"EDGE: {b} waits for {a} only for interfaces that have examples; drop the edge "
                   f"(critical path {' -> '.join(sim['critical_path'])} {sim['critical_path_min']:.1f} min)")
    return out


def split_notes(plan: pt.Plan) -> list[str]:
    """NOTE for a task of two or more components that consumes independent interfaces (different modules)."""
    out = []
    for t in plan.tasks:
        comps = t.explicit_features.get("components", 1)
        mods: dict[str, str] = {}
        for item in t.consumes:
            sig = pt.parse_signature(item)
            if sig:
                mods.setdefault(".".join(sig["module"]) or sig["cls"] or sig["name"], sig["name"])
        if comps >= 2 and len(mods) >= 2:
            out.append(f"NOTE: {t.id} has {comps} components and consumes independent interfaces ({', '.join(sorted(mods.values()))}); "
                       "consider splitting it so each part starts when its own producer is done")
    return out


def chain_id(cp: Iterable[str], ctimes: object = None) -> str:
    """Short hash of the chain's member task ids, sorted: the same members keep the id whatever their minutes or order
    (ctimes stays for callers and is unused), so a ruling written before a minutes edit still matches."""
    key = "|".join(sorted(set(cp)))
    return "chain-" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:4]


def shape_line(plan: pt.Plan, graph: dict[str, list[str]], rep: dict[str, Any]) -> str:
    """shape: chain length, peak width, removable edges, predicted build minutes with and without them."""
    rem = removable_edges(plan, graph)
    cp = rep["critical_path"]
    line = (f"shape: chain {len(cp)} tasks {rep['critical_path_min']:.1f} min, peak width {rep['peak_width']}, "
            f"removable edges {len(rem)}, predicted build {rep['build_min']:.1f} min")
    if rem:
        sim = plan_graph.simulate(rep["times"], drop(graph, rem), rep["cap"])
        line += f" ({sim['build_min']:.1f} min without them)"
    return line


def _rewrite(lines: list[str], removed: set[tuple[str, str]]) -> list[str]:
    """Graph lines without the removed edges: chains and `&` groups are expanded to pair lines, other lines kept."""
    out: list[str] = []
    kept_nodes = set()
    for raw in lines:
        ln = raw.strip()
        if "-->" not in ln or ln.startswith("%%"):
            out.append(raw)
            continue
        tokens = re.split(r"\s*-->\s*(\|[^|]*\|)?\s*", ln)  # [part, label, part, label, ...]
        groups = [[(pt._node_token(p), p.strip()) for p in part.split("&") if p.strip()] for part in tokens[::2]]
        labels = tokens[1::2]  # an edge label (`|hard|`) stays on its pair line
        indent = raw[:len(raw) - len(raw.lstrip())]
        emitted = False
        for left, right, label in zip(groups, groups[1:], labels):
            for a_id, a_raw in left:
                for b_id, b_raw in right:
                    if (a_id, b_id) in removed:
                        continue
                    out.append(f"{indent}{a_raw} -->{label or ''} {b_raw}")
                    kept_nodes.update((a_id, b_id))
                    emitted = True
        if not emitted:  # every edge of the line is gone: keep its nodes so they stay in the graph
            for g in groups:
                for n_id, n_raw in g:
                    if n_id not in kept_nodes:
                        out.append(f"{indent}{n_raw}")
    return out


def prune(plan_path: str, args: argparse.Namespace | None = None, sl_dir: str | Path | None = None) -> list[tuple[str, str]]:
    """Rewrite the taskgraph without the removable edges whose consumer is not dispatched, then recompute the schedule.
    Returns the pruned edges."""
    plan = pt.Plan.load(plan_path)
    graph = pt.parse_taskgraph(plan)
    sl = Path(sl_dir) if sl_dir else pt.stable_root(plan_path) / ".superlite"
    sent = plan_graph.dispatched_tasks(sl)  # tasks already dispatched are frozen: their edges stay
    edges = removable_edges(plan, graph, skip=sent)
    if edges:
        removed = set(edges)
        blocks = pt.find_taskgraph_blocks(plan)
        for b, j in reversed(blocks):  # last block first so earlier line numbers hold
            first, last = b.start + 1 + j + 1, b.end  # graph lines after the `%% taskgraph` marker
            plan.lines[first:last] = _rewrite(plan.lines[first:last], removed)
        assert plan.path is not None  # Plan.load sets the path
        plan.path.write_bytes(plan.to_text().encode("utf-8"))
    args = args or osched.schedule_defaults(plan_path)
    args.insert, args.json = True, False
    fresh = pt.Plan.load(plan_path)
    osched.insert_schedule(fresh, osched.schedule_report(fresh, args))
    return edges


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split(chr(10))[0])
    ap.add_argument("cmd", choices=["prune"])
    ap.add_argument("--plan", required=True)
    ap.add_argument("--dir")
    a = ap.parse_args(argv)
    edges = prune(a.plan, None, a.dir)
    print("pruned: " + (", ".join(f"{x}->{y}" for x, y in edges) if edges else "no removable edges"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
