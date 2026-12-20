"""Compare protected STL sample locations across two independent measurements."""

from __future__ import annotations

from sys import float_info

from .mesh_sample_errors import _MATCHED, _UNMATCHED, _point, _valid_id

_UNKNOWN = (*_UNMATCHED, "cross-region", "target-region-unmapped")


def _nonnegative_number(value):
    return type(value) in (int, float) and 0 <= value <= float_info.max


def _index(rows, triangle_regions, protected):
    by_region = {region: {} for region in protected}
    seen = set()
    for row in rows:
        triangle_id = row.get("source_triangle_id")
        if not _valid_id(triangle_id, "triangle") or triangle_id not in triangle_regions:
            raise ValueError("measurement requires a mapped source_triangle_id")
        position = _point(row.get("source_mm"))
        key = (triangle_id, position)
        if key in seen:
            raise ValueError("duplicate source_triangle_id and source_mm in one round")
        seen.add(key)
        status = row.get("status")
        if status in _MATCHED:
            distance = row.get("distance_mm")
            if not _nonnegative_number(distance):
                raise ValueError("matched measurement requires a finite nonnegative distance_mm")
        elif status in _UNKNOWN:
            distance = None
        else:
            raise ValueError("unknown measurement status")
        region = triangle_regions[triangle_id]
        if region in by_region:
            by_region[region][key] = (status, distance)
    return by_region


def _location(key):
    triangle_id, position = key
    return {"source_triangle_id": triangle_id, "source_mm": list(position)}


def _compare_region(baseline, current, tolerance, deterioration):
    def ordered(keys):
        # STL IDs can be integers or imported string identifiers.
        return sorted(keys, key=lambda key: (type(key[0]) is str, key[0], key[1]))

    disappeared = [_location(key) for key in ordered(baseline.keys() - current.keys())]
    added = [_location(key) for key in ordered(current.keys() - baseline.keys())]
    newly_exceeded, deteriorated, unmatched, comparable = [], [], [], []
    for key in ordered(current):
        current_status, after = current[key]
        baseline_status, before = baseline.get(key, (None, None))
        if after is None or (key in baseline and before is None):
            unmatched.append(dict(_location(key), baseline_status=baseline_status, current_status=current_status))
            continue
        if before is None:
            continue
        delta = after - before
        row = dict(_location(key), baseline_distance_mm=before, current_distance_mm=after, delta_mm=delta)
        comparable.append(row)
        if before <= tolerance < after:
            newly_exceeded.append(row)
        if delta > deterioration:
            deteriorated.append(row)

    report = {
        "tolerance_mm": tolerance,
        "baseline_sample_count": len(baseline),
        "current_sample_count": len(current),
        "comparable_count": len(comparable),
        "newly_exceeded": newly_exceeded,
        "deteriorated": deteriorated,
        "disappeared": disappeared,
        "added": added,
        "unmatched": unmatched,
    }
    if comparable:
        report["current_peak"] = max(comparable, key=lambda row: row["current_distance_mm"])
        report["delta_peak"] = max(comparable, key=lambda row: row["delta_mm"])
    if newly_exceeded or deteriorated or disappeared or any(row["current_status"] in _UNKNOWN for row in unmatched):
        report["status"] = "failed"
    elif not comparable or added or unmatched:
        report["status"] = "incomplete"
    else:
        report["status"] = "passed"
    return report


def compare_mesh_sample_rounds(
    *, baseline, current, triangle_regions, protected_tolerances_mm, deterioration_mm=0.0,
):
    """Pair only identical triangle IDs and model-frame millimetre coordinates."""
    if not _nonnegative_number(deterioration_mm):
        raise ValueError("deterioration_mm must be finite and nonnegative")
    if not protected_tolerances_mm or any(
        type(region) is not str or not region.strip() or not _nonnegative_number(limit)
        for region, limit in protected_tolerances_mm.items()
    ):
        raise ValueError("protected regions require finite nonnegative tolerances")
    if any(not _valid_id(token, "triangle") or type(region) is not str or not region.strip()
           for token, region in triangle_regions.items()):
        raise ValueError("invalid triangle region mapping")
    before = _index(baseline, triangle_regions, protected_tolerances_mm)
    after = _index(current, triangle_regions, protected_tolerances_mm)
    return {
        region: _compare_region(before[region], after[region], protected_tolerances_mm[region], deterioration_mm)
        for region in sorted(protected_tolerances_mm)
    }
