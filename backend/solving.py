"""
Solving a model of OR-Tools: on a computer of the institution if one is connected and it is worth the way, otherwise on this server.

The model says only numbers: which class is which is not in it. The answer is a number for each of its variables. It is held against every rule
of the model before it is used, and whoever asked checks the finished plan once more (RoomPlanner.problems, ExamPlanner). After a wrong answer,
or one that says "impossible", this server works it out itself, if the plan is not too large for it.
"""

from __future__ import annotations

import base64
import gzip
import json
import math
import os
import zlib
from typing import Any, Dict, List, Optional

from backend.campus_computers import ComputerProblem, computers
from backend.core import ConflictError

SMALL = 3_000  # variables. Below that the way there takes longer than doing it
ON_THE_WAY = 15.0  # seconds for sending, starting and coming back
WORKERS, SEED = 4, 7


class Solved:
    """What came out. `value` is a number for each variable."""

    def __init__(self, status: Any, objective_value: float, solution: List[int]) -> None:
        self.status, self.objective_value, self._solution, self.good = status, objective_value, solution, bool(solution)

    def value(self, variable: Any) -> int:
        return self._solution[variable.index]


def here_up_to() -> int:
    """How many variables this server takes on itself. 0: all. A small server, like the free one of Render, runs out of memory with more."""
    return int(os.getenv("SOLVE_HERE_UP_TO") or 0)


def solve(model: Any, seconds: float, tenant_id: str = "") -> Solved:
    size = len(model.proto.variables)
    if tenant_id and size >= SMALL and computers.there(tenant_id, "solve"):
        found = _in_the_campus(model, seconds, tenant_id, size)
        if found and (found.good or 0 < here_up_to() < size):
            return found
    if tenant_id and 0 < here_up_to() < size:
        raise ConflictError("This plan is too large for this server. It can be worked out on a computer of your institution: connect one under Our institution, or split the plan.")
    return _here(model, seconds)


def _here(model: Any, seconds: float) -> Solved:
    from ortools.sat.python import cp_model  # takes a second to load, and most workers never need it

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = seconds
    solver.parameters.num_workers, solver.parameters.random_seed = WORKERS, SEED
    status = solver.solve(model)
    good = status in (cp_model.OPTIMAL, cp_model.FEASIBLE)
    return Solved(status, solver.objective_value if good else 0.0, list(solver.response_proto.solution) if good else [])


def _in_the_campus(model: Any, seconds: float, tenant_id: str, size: int) -> Optional[Solved]:
    """None: it did not work out, or the answer is none."""
    from ortools.sat.python import cp_model

    packed = base64.b64encode(gzip.compress(str(model.proto).encode(), 3)).decode()
    try:
        answer = computers.do(tenant_id, "solve", {"model": packed, "seconds": seconds, "seed": SEED}, seconds + ON_THE_WAY)
    except ComputerProblem:
        return None
    return _checked(answer, cp_model, model.proto)


def _checked(answer: Dict[str, Any], cp_model: Any, proto: Any) -> Optional[Solved]:
    size = len(proto.variables)
    try:
        status = cp_model.CpSolverStatus(int(answer["status"]))
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return Solved(status, 0.0, []) if status == cp_model.INFEASIBLE else None
        objective = float(answer["objective"])
        unpack = zlib.decompressobj(31)
        text = unpack.decompress(base64.b64decode(answer["solution"], validate=True), 25 * size + 100)
        solution = json.loads(text)
        if math.isfinite(objective) and isinstance(solution, list) and len(solution) == size and all(type(v) is int for v in solution) and keeps_every_rule(proto, solution, objective):
            return Solved(status, objective, solution)
    except (KeyError, TypeError, ValueError, zlib.error):
        pass
    return None


def keeps_every_rule(proto: Any, values: List[int], objective: float) -> bool:
    """Whether these numbers are a solution of the model with this value. A kind of rule that is not known here counts as broken: add it below."""
    def true(literal: int) -> bool:
        return bool(values[literal] if literal >= 0 else 1 - values[-literal - 1])

    def total(line: Any) -> int:
        return sum(c * values[v] for v, c in zip(line.vars, line.coeffs, strict=True))

    def inside(value: int, domain: Any) -> bool:
        ends = list(domain)
        return any(low <= value <= high for low, high in zip(ends[::2], ends[1::2], strict=True))

    if not all(inside(value, variable.domain) for value, variable in zip(values, proto.variables, strict=True)):
        return False
    for rule in proto.constraints:
        if not all(true(literal) for literal in rule.enforcement_literal):
            continue
        if rule.has_linear():
            good = inside(total(rule.linear), rule.linear.domain)
        elif rule.has_exactly_one():
            good = sum(map(true, rule.exactly_one.literals)) == 1
        elif rule.has_at_most_one():
            good = sum(map(true, rule.at_most_one.literals)) <= 1
        elif rule.has_lin_max():
            good = total(rule.lin_max.target) + rule.lin_max.target.offset == max(total(e) + e.offset for e in rule.lin_max.exprs)
        else:
            return False
        if not good:
            return False
    goal = proto.objective
    return not goal.vars or abs((goal.scaling_factor or 1) * (total(goal) + goal.offset) - objective) < 1e-3 * max(1.0, abs(objective))
