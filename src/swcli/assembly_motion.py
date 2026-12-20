"""Discrete overlap observations for virtual assembly motion."""
import math
import sys
from typing import Sequence, Tuple


def _positive(value):
    return type(value) in (int, float) and 0 < value <= sys.float_info.max


def scan(angles_deg, measure, *, volume_limit_mm3, transition_divisions=1, adaptive_depth=0, indexed=False):
    """Measure each requested pose independently. Indices follow traversal order.

    Sample the full input first, then subdivide each observed hit/no-hit
    transition once. Report adjacent brackets, never extrapolated boundaries.
    Alternatively probe empty endpoint pairs at their midpoint once, then
    bisect unlike pairs for adaptive_depth rounds. Neither scheme can detect
    every transition. Empty intersections imply zero reported volume, with no claim
    about clearance, contact or the intervals between samples.
    """
    if not _positive(volume_limit_mm3):
        raise ValueError("expected a positive finite overlap volume limit")

    def observe(angle, index=None):
        pieces = measure(angle, index) if indexed else measure(angle)
        if not isinstance(pieces, list) or not all(_positive(v) for v in pieces):
            raise ValueError("invalid intersection volumes")
        try:
            total = math.fsum(pieces)
        except OverflowError as exc:
            raise ValueError("intersection volume overflow") from exc
        if total > volume_limit_mm3 and not math.isclose(total, volume_limit_mm3, rel_tol=1e-9):
            raise ValueError("overlap exceeds the smaller solid volume")
        row = dict(angle_deg=angle, overlap_mm3=total, piece_count=len(pieces))
        if indexed:
            row["sample_index"] = index
        return row

    return _collect(angles_deg, transition_divisions, observe, adaptive_depth=adaptive_depth, indexed=indexed)


def _collect(angles_deg, transition_divisions, observe, *, adaptive_depth=0, indexed=False):
    angles, ascending = validate_grid(angles_deg, transition_divisions, indexed=indexed)
    if type(adaptive_depth) is not int or not 0 <= adaptive_depth <= 12:
        raise ValueError("expected adaptive depth 0 to 12")
    if indexed:
        if adaptive_depth or transition_divisions != 1:
            raise ValueError("explicit poses cannot be refined")
        # A single angle may describe multiple distinct translations or follower poses.
        return _summarize([observe(angle, i) for i, angle in enumerate(angles)], 0)
    if adaptive_depth:
        if transition_divisions != 1:
            raise ValueError("choose either adaptive or uniform transition refinement")
        return _adaptive(angles, ascending, observe, adaptive_depth)
    return _uniform(angles, ascending, transition_divisions, observe)


def validate_grid(angles_deg: Sequence[float], transition_divisions: int, *, indexed=False) -> Tuple[Tuple[float, ...], bool]:
    if type(transition_divisions) is not int or not 1 <= transition_divisions <= 32:
        raise ValueError("expected 1 to 32 divisions per transition")
    if not isinstance(angles_deg, (list, tuple)) or not 1 <= len(angles_deg) <= 361:
        raise ValueError("expected 1 to 361 angles")
    angles = tuple(angles_deg)
    if any(type(a) not in (float, int) or not -3600 <= a <= 3600 for a in angles):
        raise ValueError("angle outside the supported range")
    ascending = angles[-1] > angles[0]
    if not indexed and any(a == b or (a < b) != ascending for a, b in zip(angles, angles[1:])):
        raise ValueError("expected strictly monotonic angles")

    return angles, ascending


def _uniform(angles, ascending, transition_divisions, observe):
    base = [observe(angle) for angle in angles]
    extra = []
    if transition_divisions > 1:
        for left, right in zip(base, base[1:]):
            if bool(left["piece_count"]) == bool(right["piece_count"]):
                continue
            if len(extra) + transition_divisions - 1 > 128:
                raise ValueError("transition refinement exceeds 128 additional samples")
            # Compute the same grid in either traversal direction.
            lo, hi = sorted((left["angle_deg"], right["angle_deg"]))
            grid = [lo + (hi-lo)*i/transition_divisions for i in range(1, transition_divisions)]
            if any(a >= b for a, b in zip([lo, *grid], [*grid, hi])):
                raise ValueError("transition angles not representable at this precision")
            extra.extend(grid if ascending else reversed(grid))

    samples = base + [observe(angle) for angle in extra]
    samples.sort(key=lambda row: row["angle_deg"], reverse=not ascending)
    return _summarize(samples, len(extra))


def _adaptive(angles, ascending, observe, depth):
    # Each round splits disjoint intervals strictly inside the existing grid.
    # Keep prior rows (including endpoints) so no angle is measured twice.
    samples = [observe(angle) for angle in angles]
    probes = 0
    for level in range(depth + 1):
        pending = []
        for left, right in zip(samples, samples[1:]):
            a, b = bool(left["piece_count"]), bool(right["piece_count"])
            if (level == 0 and (a or b)) or (level > 0 and a == b):
                continue
            lo, hi = sorted((left["angle_deg"], right["angle_deg"]))
            mid = (lo + hi) / 2
            if not lo < mid < hi:
                raise ValueError("adaptive midpoint not representable at this precision")
            pending.append(mid)
        if len(samples) + len(pending) - len(angles) > 128:
            raise ValueError("adaptive refinement exceeds 128 additional samples")
        if level == 0:
            probes = len(pending)
        elif not pending:
            break
        samples.extend(observe(mid) for mid in pending)
        samples.sort(key=lambda row: row["angle_deg"], reverse=not ascending)
    return dict(_summarize(samples, len(samples) - len(angles)), adaptive_depth=depth,
                midpoint_probe_count=probes, continuous_clearance_verified=False)


def _summarize(samples, added):
    runs = []
    peak = None
    for index, row in enumerate(samples):
        if not row["piece_count"]:
            continue
        if peak is None or row["overlap_mm3"] > samples[peak]["overlap_mm3"]:
            peak = index
        if not index or not samples[index-1]["piece_count"]:
            runs.append(dict(first_index=index, peak_index=index,
                             entry_deg=_bracket(samples, index)))
        run = runs[-1]
        run["last_index"] = index
        if row["overlap_mm3"] > samples[run["peak_index"]]["overlap_mm3"]:
            run["peak_index"] = index
    for run in runs:
        run["exit_deg"] = _bracket(samples, run["last_index"] + 1)
    return dict(samples=samples, first_hit_index=runs[0]["first_index"] if runs else None,
                peak_index=peak, hit_runs=runs, added_sample_count=added)


def _bracket(samples, index):
    """Adjacent observations in scan order. Never extrapolate past an end."""
    if 0 < index < len(samples):
        return [samples[index-1]["angle_deg"], samples[index]["angle_deg"]]
    return None
