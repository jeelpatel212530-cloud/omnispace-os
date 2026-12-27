"""
What probably comes next in a row of numbers, how sure that is, and whether the method is any better than the simplest guess.

Every method is tried on the past: forecast from what was known then, compare with what happened. The simplest guess ("as last time", or
"as at the same point of the last week") is only replaced when another one was clearly closer. The range comes from the errors that
were really made, not from a formula that assumes a bell curve. With too little past there is no forecast, and it says so.
"""

from __future__ import annotations

from math import ceil
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

VERSION = 2  # of the methods below, and of how they are used. Goes with every forecast, so that an old one can be told from a new one
FEWEST = 8  # numbers
TRIED = 16  # points in the past from which a forecast is tried
BETTER = 0.95  # of the error of the simplest guess, or it stays
SURE = 0.8  # how often what happens should lie in the range

Method = Callable[[Sequence[float], int, int], float]  # (past, steps ahead, season)


def _smoothed(past: Sequence[float], ahead: int, _season: int) -> float:
    level = past[0]
    for value in past[1:]:
        level += 0.35 * (value - level)
    return level


def _trend(past: Sequence[float], ahead: int, _season: int) -> float:
    """Holt with a trend that fades out, because nothing goes up for ever."""
    level, slope = past[0], 0.0
    for value in past[1:]:
        before = level
        level = 0.5 * value + 0.5 * (level + 0.85 * slope)
        slope = 0.3 * (level - before) + 0.7 * 0.85 * slope
    return level + slope * sum(0.85 ** n for n in range(1, ahead + 1))


def _usual_at_this_point(past: Sequence[float], ahead: int, season: int) -> float:
    """The last four of the same weekday, say, moved by how the last season differs from those before."""
    same = past[len(past) + (ahead - 1) % season - season::-season][:4]
    return sum(same) / len(same)


METHODS: Dict[str, Tuple[str, Method]] = {
    "last": ("as last time", lambda past, _ahead, _season: past[-1]),
    "last_season": ("as at the same point last time", lambda past, ahead, season: past[len(past) + (ahead - 1) % season - season]),
    "mean": ("the average of the last four", lambda past, _ahead, _season: sum(past[-4:]) / len(past[-4:])),
    "smoothed": ("an average in which recent numbers count more", _smoothed),
    "trend": ("the direction of the last numbers, fading out", _trend),
    "season": ("the average of the last four at the same point", _usual_at_this_point),
}


def _errors(values: Sequence[float], method: Method, ahead: int, season: int, first: int) -> List[List[float]]:
    """For each number of steps ahead: how far off it would have been, forecast from the points in the past."""
    found: List[List[float]] = [[] for _ in range(ahead)]
    for known in range(first, len(values)):
        for step in range(1, min(ahead, len(values) - known) + 1):
            found[step - 1].append(abs(method(values[:known], step, season) - values[known + step - 1]))
    return found


def _range(errors: Sequence[float]) -> float:
    """So wide that a new error is inside with the chance `SURE`, as long as the future is like the past (split conformal)."""
    ordered = sorted(errors)
    place = ceil((len(ordered) + 1) * SURE)
    return ordered[place - 1] if place <= len(ordered) else ordered[-1] * 1.5  # too few to know: wider


def forecast(values: Sequence[float], ahead: int, season: int = 0, least: Optional[float] = None, most: Optional[float] = None) -> Dict[str, Any]:
    """
    `values` in equal steps, oldest first. `season`: after how many steps things repeat, 7 for days of a week; 0: they do not.
    """
    seasonal = season > 1 and len(values) >= 3 * season
    shown: Dict[str, Any] = {"version": VERSION, "enough": False, "points": [], "numbers": len(values), "sure": round(100 * SURE)}
    if len(values) < FEWEST:
        return {**shown, "why": f"A forecast needs at least {FEWEST} numbers. There are {len(values)}."}
    names = [n for n in METHODS if seasonal or n not in ("last_season", "season")]
    simplest = "last_season" if seasonal else "last"
    first = max(2 * season if seasonal else 4, len(values) - TRIED)
    tried = {name: _errors(values, METHODS[name][1], ahead, season, first) for name in names}

    def off(name: str) -> float:
        every = [e for errors in tried[name] for e in errors]
        return sum(every) / len(every)

    best = min(names, key=off)
    chosen = best if off(best) < BETTER * off(simplest) else simplest
    points, wide = [], 0.0
    for step in range(1, ahead + 1):
        value = METHODS[chosen][1](values, step, season)
        near = [e for errors in tried[chosen][max(0, step - 2):step + 1] for e in errors]  # neighbours too: far ahead there are few
        wide = max(wide, _range(near) if near else 1.25 * wide)
        edges = [value - wide, value, value + wide]
        points.append(dict(zip(("low", "value", "high"), (round(min(max(v, least if least is not None else v), most if most is not None else max(v, least if least is not None else v)), 2) for v in edges), strict=True)))
    return {**shown, "enough": True, "points": points, "method": chosen, "in_words": METHODS[chosen][0], "off": round(off(chosen), 2),
            "simplest": simplest, "simplest_off": round(off(simplest), 2), "tried": sum(map(len, tried[chosen]))}


def chance_of_reaching(there: int, of: int, left: int, enough: float, recent: Tuple[int, int] = (0, 0)) -> Dict[str, Any]:
    """
    Of `of` classes somebody came to `there`; `left` are still to come. Where will the percentage be in the end, from ... to, if they go on
    as they did? Recent classes count twice. Beta-binomial: it knows that few classes say little about somebody.
    """
    came, missed = there + recent[0] + 1.0, of - there + recent[1] - recent[0] + 1.0
    weight, weights = 1.0, []
    for k in range(left + 1):  # how likely it is that they come to k of the classes left
        weights.append(weight)
        weight *= (left - k) / (k + 1) * (came + k) / (missed + left - k - 1) if k < left else 0
    total, below, low, high, reach = sum(weights), 0.0, 0, left, 0.0
    tail, found_low = (1 - SURE) / 2, False
    for k, w in enumerate(weights):
        below += w / total
        if not found_low and below >= tail:
            low, found_low = k, True
        if below >= 1 - tail - 1e-12:
            high = k
            break
    reach = sum(w for k, w in enumerate(weights) if round(100 * (there + k) / (of + left)) >= enough) / total
    return {"low": round(100 * (there + low) / (of + left)), "high": round(100 * (there + high) / (of + left)), "chance": round(100 * reach)}
