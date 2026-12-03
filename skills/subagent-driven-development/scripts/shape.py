#!/usr/bin/env python3
"""Build shape: contract examples, removable edges, prune, chain ids, the `shape:` line.

    shape.py prune --plan P [--dir .superlite]     (also: plan_tools prune --plan P)

A task's `e.g.` lines under Produces give hand-built examples of what the producer returns
(`e.g. parse("1+2") -> Binary("+", Num(1), Num(2))`: a call and its result, language-neutral). A consumer is
built and tested against those examples (its fake returns them; the producer's tests assert the same ones),
so it does not have to wait for the producer. Library, used by `plan_tools lint` and `schedule`:
example_issues, edge_notes, removable_edges, split_notes, chain_id, shape_line, prune. Stdlib only.
"""
# Complexity notation:
#   n = tasks, e = edges, q = Consumes items overall, L = plan lines
from __future__ import annotations  # O(1)
from collections.abc import Container, Iterable  # O(1)
from typing import Any  # O(1)
import argparse  # O(1)
import hashlib  # O(1)
import re  # O(1)
import sys  # O(1)
from pathlib import Path  # O(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))  # O(1)
import plan_tools as pt  # noqa: E402 | O(1)

PRIMITIVE = re.compile(r"^(none|void|unit|null|undefined|bool|boolean|int|integer|float|number|str|string|bytes|any)$", re.I)  # O(1)
CALL = re.compile(r"`?(?:(?:let|var|const)\s+\w+\s*(?::[^=]+)?=\s*)?(?:(?:try[?!]?|await|new|return)\s+)*([A-Za-z_][\w.]*)\s*\(")  # await/try/let x = before the call; searched, not anchored: the call may follow prose | O(1)


def structured(ret: str | None) -> bool:  # O(s)
    """A return type that is more than a primitive: it needs an example to be faked."""
    return bool(ret) and not PRIMITIVE.match(re.sub(r"\s+", "", ret))  # O(s)


def example_names(task: pt.Task) -> set[str]:  # O(k*s)
    out: set[str] = set()  # O(1)
    for ex in task.examples:  # O(k)
        for m in CALL.finditer(pt.strip_ticks(ex)):  # every call in the line, not only the first: `e.g. after a(): b() -> []` | O(s)
            out.update((m.group(1), m.group(1).rsplit(".", 1)[-1]))  # O(1)
    return out  # O(1)


def has_example(task: pt.Task, sig: dict[str, Any]) -> bool:  # O(k*s)
    names = example_names(task)  # O(k*s)
    return sig["name"] in names or sig["member"] in names  # O(1)


def resolve_consumes(plan: pt.Plan) -> list[tuple[str, dict[str, Any], list[tuple[str, dict[str, Any]]]]]:  # O(n*q)
    """[(consumer id, consumer sig, [(producer id, producer sig)])] using the lint's matching (name, then Task-id tail)."""
    produced: dict[str, list[tuple[str, dict[str, Any]]]] = {}  # O(1)
    for t in plan.tasks:  # O(n)
        for item in t.produces:  # O(q)
            sig = pt.parse_signature(item)  # O(s)
            if sig:  # O(1)
                produced.setdefault(pt.sig_key(sig), []).append((t.id, sig))  # O(1)
    out = []  # O(1)
    for t in plan.tasks:  # O(n)
        for item in t.consumes:  # O(q)
            sig = pt.parse_signature(item)  # O(s)
            if not sig:  # O(1)
                continue  # O(1)
            ref = re.search(pt.REF_TAIL, pt.strip_ticks(item))  # O(s)
            refs = re.findall(pt.TASK_ID, ref.group(1)) if ref else []  # O(s)
            cands = produced.get(pt.sig_key(sig), [])  # O(1)
            if refs:  # O(1)
                cands = [c for c in cands if c[0] in refs]  # O(cands)
            out.append((t.id, sig, cands))  # O(1)
    return out  # O(q)


def example_issues(plan: pt.Plan, frozen: Container[str] = ()) -> list[pt.Issue]:  # O(n*q)
    """EXAMPLE: a consumer of a structured Produces without an `e.g.` line is a fix task until the producer has one;
    a consumer on a hard edge (`A -->|hard| B`) is exempt, as it builds against the real producer."""
    issues: list[pt.Issue] = []  # O(1)
    seen = set()  # O(1)
    hard = pt.hard_edges(plan)  # a hard edge waits for the built producer, so no example stands in for it | O(L*s)
    for cid, sig, cands in resolve_consumes(plan):  # O(q)
        if not cands:  # lint reports the missing Produces on its own | O(1)
            continue  # O(1)
        pid, psig = cands[0]  # O(1)
        for c_id, c_sig in cands:  # the candidate whose parameters match, as the lint does | O(cands)
            if pt.param_names(c_sig["args"]) == pt.param_names(sig["args"]):  # O(s)
                pid, psig = c_id, c_sig  # O(1)
                break  # O(1)
        if (pid, cid) in hard:  # O(1)
            continue  # O(1)
        if structured(psig["ret"]) and not has_example(plan.by_id[pid], psig) and (cid, psig["name"]) not in seen:  # O(k*s)
            seen.add((cid, psig["name"]))  # O(1)
            existing = f"or drop this Consumes entry or mark it (existing) when {cid} uses only code that exists before the run)"  # O(1)
            hint = (f" (producer {pid} is dispatched and frozen: add the hard edge \"{pid} -->|hard| {cid}\" to the taskgraph "  # O(1)
                    f"so {cid} builds against the built {pid}, {existing}") if pid in frozen else \
                f" (add e.g. lines under {pid}'s Produces, {existing}"  # O(1)
            issues.append(pt.Issue(f"EXAMPLE: {cid} consumes {psig['name']} but its Produces line has no e.g.{hint}", [cid]))  # O(1)
    return issues  # O(q)


def removable_edges(plan: pt.Plan, graph: dict[str, list[str]], skip: Container[str] = ()) -> list[tuple[str, str]]:  # O(e*q)
    """[(producer, consumer)] edges Tb -> Ta where every interface the consumer takes from the producer has an example.
    An edge that carries no consumed interface is never removable (its tests may run the producer's code), nor is a hard
    edge (`A -->|hard| B` or `%% hard: A->B`: the consumer needs the producer built, e.g. a compiled package)."""
    hard = pt.hard_edges(plan)  # O(L*s)
    import wave0  # O(1)
    stubbed = wave0.stubbed_ids(plan, pt.stable_root(str(plan.path)) if getattr(plan, "path", None) else None)  # a producer with no stub is not faked: keep its edge | O(n*q*s)
    by_pair: dict[tuple[str, str], list[tuple[dict[str, Any], bool]]] = {}  # O(1)
    for cid, sig, cands in resolve_consumes(plan):  # O(q)
        for pid, psig in cands:  # O(cands)
            by_pair.setdefault((pid, cid), []).append((psig, has_example(plan.by_id[pid], psig)))  # O(k*s)
    out = []  # O(1)
    for b, deps in graph.items():  # O(n)
        for a in deps:  # O(deg)
            items = by_pair.get((a, b))  # O(1)
            if items and all(ok for _, ok in items) and b not in skip and a in plan.by_id and a in stubbed and (a, b) not in hard:  # O(items)
                out.append((a, b))  # O(1)
    return out  # O(e)


def drop(graph: dict[str, list[str]], edges: Iterable[tuple[str, str]]) -> dict[str, list[str]]:  # O(n + e)
    gone = set(edges)  # O(e)
    return {t: [d for d in deps if (d, t) not in gone] for t, deps in graph.items()}  # O(n + e)


def _path_text(rep: dict[str, Any]) -> str:  # O(path)
    return f"{' -> '.join(rep['critical_path'])} {rep['critical_path_min']:.1f} min"  # O(path)


def edge_notes(plan: pt.Plan, graph: dict[str, list[str]], rep: dict[str, Any]) -> list[str]:  # O(e*(n*(n + e)))
    """One advisory EDGE line per removable edge, with the critical path once that edge is dropped."""
    out = []  # O(1)
    for a, b in removable_edges(plan, graph):  # O(e*q)
        sim = pt.simulate(rep["times"], drop(graph, [(a, b)]), rep["cap"])  # O(n*(n + e))
        out.append(f"EDGE: {b} waits for {a} only for interfaces that have examples; drop the edge "  # O(1)
                   f"(critical path {' -> '.join(sim['critical_path'])} {sim['critical_path_min']:.1f} min)")
    return out  # O(e)


def split_notes(plan: pt.Plan) -> list[str]:  # O(n*q)
    """NOTE for a task of two or more components that consumes independent interfaces (different modules)."""
    out = []  # O(1)
    for t in plan.tasks:  # O(n)
        comps = t.explicit_features.get("components", 1)  # O(k*s)
        mods: dict[str, str] = {}  # O(1)
        for item in t.consumes:  # O(q)
            sig = pt.parse_signature(item)  # O(s)
            if sig:  # O(1)
                mods.setdefault(".".join(sig["module"]) or sig["cls"] or sig["name"], sig["name"])  # O(1)
        if comps >= 2 and len(mods) >= 2:  # O(1)
            out.append(f"NOTE: {t.id} has {comps} components and consumes independent interfaces ({', '.join(sorted(mods.values()))}); "
                       "consider splitting it so each part starts when its own producer is done")  # O(1)
    return out  # O(n)


def chain_id(cp: Iterable[str], ctimes: object = None) -> str:  # O(path log path)
    """Short hash of the chain's member task ids, sorted: the same members keep the id whatever their minutes or order
    (ctimes stays for callers and is unused), so a ruling written before a minutes edit still matches."""
    key = "|".join(sorted(set(cp)))  # O(path log path)
    return "chain-" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:4]  # O(path)


def shape_line(plan: pt.Plan, graph: dict[str, list[str]], rep: dict[str, Any]) -> str:  # O(e*n*(n + e))
    """shape: chain length, peak width, removable edges, predicted build minutes with and without them."""
    rem = removable_edges(plan, graph)  # O(e*q)
    cp = rep["critical_path"]  # O(1)
    line = (f"shape: chain {len(cp)} tasks {rep['critical_path_min']:.1f} min, peak width {rep['peak_width']}, "  # O(1)
            f"removable edges {len(rem)}, predicted build {rep['build_min']:.1f} min")
    if rem:  # O(1)
        sim = pt.simulate(rep["times"], drop(graph, rem), rep["cap"])  # O(n*(n + e))
        line += f" ({sim['build_min']:.1f} min without them)"  # O(1)
    return line  # O(1)


def _rewrite(lines: list[str], removed: set[tuple[str, str]]) -> list[str]:  # O(L)
    """Graph lines without the removed edges: chains and `&` groups are expanded to pair lines, other lines kept."""
    out: list[str] = []  # O(1)
    kept_nodes = set()  # O(1)
    for raw in lines:  # O(L)
        ln = raw.strip()  # O(s)
        if "-->" not in ln or ln.startswith("%%"):  # O(1)
            out.append(raw)  # O(1)
            continue  # O(1)
        tokens = re.split(r"\s*-->\s*(\|[^|]*\|)?\s*", ln)  # [part, label, part, label, ...] | O(s)
        groups = [[(pt._node_token(p), p.strip()) for p in part.split("&") if p.strip()] for part in tokens[::2]]  # O(s)
        labels = tokens[1::2]  # an edge label (`|hard|`) stays on its pair line | O(parts)
        indent = raw[:len(raw) - len(raw.lstrip())]  # O(1)
        emitted = False  # O(1)
        for left, right, label in zip(groups, groups[1:], labels):  # O(parts)
            for a_id, a_raw in left:  # O(left)
                for b_id, b_raw in right:  # O(right)
                    if (a_id, b_id) in removed:  # O(1)
                        continue  # O(1)
                    out.append(f"{indent}{a_raw} -->{label or ''} {b_raw}")  # O(1)
                    kept_nodes.update((a_id, b_id))  # O(1)
                    emitted = True  # O(1)
        if not emitted:  # every edge of the line is gone: keep its nodes so they stay in the graph | O(1)
            for g in groups:  # O(parts)
                for n_id, n_raw in g:  # O(g)
                    if n_id not in kept_nodes:  # O(1)
                        out.append(f"{indent}{n_raw}")  # O(1)
    return out  # O(L)


def prune(plan_path: str, args: argparse.Namespace | None = None, sl_dir: str | Path | None = None) -> list[tuple[str, str]]:  # O(e*n*(n + e))
    """Rewrite the taskgraph without the removable edges whose consumer is not dispatched, then recompute the schedule.
    Returns the pruned edges."""
    plan = pt.Plan.load(plan_path)  # O(L)
    graph = pt.parse_taskgraph(plan)  # O(L*s)
    sl = Path(sl_dir) if sl_dir else pt.stable_root(plan_path) / ".superlite"  # O(1)
    sent = pt.dispatched_tasks(sl)  # tasks already dispatched are frozen: their edges stay | O(c)
    edges = removable_edges(plan, graph, skip=sent)  # O(e*q)
    if edges:  # O(1)
        removed = set(edges)  # O(e)
        blocks = pt.find_taskgraph_blocks(plan)  # O(L)
        for b, j in reversed(blocks):  # last block first so earlier line numbers hold | O(blocks)
            first, last = b.start + 1 + j + 1, b.end  # graph lines after the `%% taskgraph` marker | O(1)
            plan.lines[first:last] = _rewrite(plan.lines[first:last], removed)  # O(L)
        assert plan.path is not None  # Plan.load sets the path | O(1)
        plan.path.write_bytes(plan.to_text().encode("utf-8"))  # O(C)
    args = args or pt.build_parser().parse_args(["schedule", "--plan", plan_path, "--insert"])  # O(1)
    args.insert, args.json = True, False  # O(1)
    fresh = pt.Plan.load(plan_path)  # O(L)
    pt.insert_schedule(fresh, pt.schedule_report(fresh, args))  # O(n*(n + e))
    return edges  # O(e)


def main(argv: list[str] | None = None) -> int:  # O(prune)
    ap = argparse.ArgumentParser(description=__doc__.split(chr(10))[0])  # O(1)
    ap.add_argument("cmd", choices=["prune"])  # O(1)
    ap.add_argument("--plan", required=True)  # O(1)
    ap.add_argument("--dir")  # O(1)
    a = ap.parse_args(argv)  # O(1)
    edges = prune(a.plan, None, a.dir)  # O(prune)
    print("pruned: " + (", ".join(f"{x}->{y}" for x, y in edges) if edges else "no removable edges"))  # O(e)
    return 0  # O(1)


if __name__ == "__main__":  # O(1)
    sys.exit(main())  # O(1)
