"""Dependency graph topological sorting and cycle detection."""

from __future__ import annotations

from src.agent.models import SubTask


def resolve_execution_order(sub_tasks: tuple[SubTask, ...]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Compute a deterministic dependency order and report any dependency cycles."""
    task_ids = [task.id for task in sub_tasks]
    valid_ids = set(task_ids)
    deps_map: dict[str, list[str]] = {
        task.id: [dep for dep in task.dependencies if dep in valid_ids and dep != task.id]
        for task in sub_tasks
    }
    cycles = _find_cycles(sub_tasks, valid_ids)

    ordered: list[str] = []
    visited: set[str] = set()

    while len(ordered) < len(task_ids):
        progressed = False
        for tid in task_ids:
            if tid in visited:
                continue
            if all(dep in visited for dep in deps_map[tid]):
                ordered.append(tid)
                visited.add(tid)
                progressed = True
        if not progressed:
            # Break remaining cycle deterministically in declaration order.
            for tid in task_ids:
                if tid not in visited:
                    ordered.append(tid)
                    visited.add(tid)
                    break

    return tuple(ordered), tuple(cycles)


def _find_cycles(sub_tasks: tuple[SubTask, ...], valid_ids: set[str]) -> list[str]:
    """Detect self-loops and multi-node cycles in task dependencies."""
    cycles: list[str] = []
    adj: dict[str, list[str]] = {}
    for task in sub_tasks:
        if task.id in task.dependencies:
            cycles.append(f"Self-dependency cycle on {task.id}")
        adj[task.id] = [d for d in task.dependencies if d in valid_ids and d != task.id]

    state: dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=done

    def dfs(node: str, path: list[str]) -> None:
        state[node] = 1
        for nxt in adj.get(node, []):
            nxt_state = state.get(nxt, 0)
            if nxt_state == 1:
                cycle_slice = path[path.index(nxt) :] + [nxt] if nxt in path else [node, nxt]
                cycles.append("Cycle detected: " + " -> ".join(cycle_slice))
            elif nxt_state == 0:
                dfs(nxt, path + [nxt])
        state[node] = 2

    for task in sub_tasks:
        if state.get(task.id, 0) == 0:
            dfs(task.id, [task.id])
    return cycles
