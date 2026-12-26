"""Offline regional statistics for mesh/B-rep sample correspondences."""

from __future__ import annotations


import math
from collections.abc import Iterable, Mapping
from typing import Any


_MATCHED = ("within", "exceeded")
_REGIONAL_MISMATCH = ("cross-region", "target-region-unmapped")
_UNMATCHED = ("off-source", "ambiguous", "outside-limit", "no-match")


def _point(value: Any) -> tuple[float, float, float]:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ValueError("expected a three-coordinate point in millimetres")
    if any(type(component) not in (int, float) or not math.isfinite(component) for component in value):
        raise ValueError("expected finite coordinates in millimetres")
    return value[0], value[1], value[2]


def _valid_id(value: Any, kind: str) -> bool:
    if kind == "triangle" and type(value) is int:
        return value >= 0
    return type(value) is str and bool(value.strip())


def _regional_rejection(row, index, source_region, target_region):
    tied = False
    for key in ("source_ties", "target_ties"):
        if key in row:
            count = row[key]
            if type(count) is not int or count < 1:
                raise ValueError(f"sample {index} has invalid {key}")
            tied |= count > 1
    if tied:
        return "ambiguous"
    if target_region is None:
        return "target-region-unmapped"
    if target_region != source_region:
        return "cross-region"
    return None


def _count_unmatched(summary, status):
    summary["unmatched_count"] += 1
    counts = summary["unmatched_by_status"]
    counts[status] = counts.get(status, 0) + 1


def _direction(rows, source_kind, target_kind, regions, source_regions, target_regions, require_same_region):
    source_key = f"source_{source_kind}_id"
    target_key = f"target_{target_kind}_id"
    summaries = {
        region: {"sample_count": 0, "matched_count": 0, "unmatched_count": 0, "unmatched_by_status": {}}
        for region in regions
    }
    distances = {region: [] for region in regions}
    for index, row in enumerate(rows):
        source_id = row.get(source_key)
        if not _valid_id(source_id, source_kind) or source_id not in source_regions:
            raise ValueError(f"sample {index} requires a mapped {source_key}")
        region = source_regions[source_id]
        summary = summaries[region]
        summary["sample_count"] += 1
        status = row.get("status")
        if status in _UNMATCHED:
            _count_unmatched(summary, status)
            continue
        regional = status in _REGIONAL_MISMATCH
        if not regional and status not in _MATCHED:
            raise ValueError(f"sample {index} has an unsupported correspondence status")
        target_id = row.get(target_key)
        if not _valid_id(target_id, target_kind):
            raise ValueError(f"sample {index} requires {target_key}")
        source_mm, target_mm = _point(row.get("source_mm")), _point(row.get("target_mm"))
        distance = math.dist(source_mm, target_mm)
        reported = row.get("distance_mm")
        if (type(reported) not in (int, float) or reported < 0 or not math.isfinite(distance)
                or not math.isclose(distance, reported, abs_tol=1e-10, rel_tol=1e-12)):
            raise ValueError(f"sample {index} has inconsistent distance_mm")
        # SDK rows retain the rejected pair. Verify its original reason even
        # when ordinary matches are being grouped by source alone.
        if require_same_region or regional:
            target_region = target_regions.get(target_id)
            rejection = _regional_rejection(row, index, region, target_region)
            if regional and rejection != status:
                raise ValueError(f"sample {index} has inconsistent regional status")
            if rejection is not None:
                _count_unmatched(summary, rejection)
                if rejection != "ambiguous":
                    summary.setdefault("region_mismatches", []).append({
                        "sample_index": index, source_key: source_id, target_key: target_id,
                        "target_region": target_region, "status": rejection,
                    })
                continue
        summary["matched_count"] += 1
        distances[region].append(distance)
        if "peak" not in summary or distance > summary["peak"]["distance_mm"]:
            summary["peak"] = {
                "sample_index": index, source_key: source_id, target_key: target_id,
                "source_mm": list(source_mm), "target_mm": list(target_mm), "distance_mm": distance,
            }

    for region, summary in summaries.items():
        values = sorted(distances[region])
        if values:
            peak = values[-1]
            rms = peak * math.sqrt(math.fsum((value / peak) ** 2 for value in values) / len(values)) if peak else 0.0
            summary.update(max_mm=peak, rms_mm=rms, p95_mm=values[(95 * len(values) + 99) // 100 - 1])
    return summaries


def summarize_mesh_sample_errors(
    *,
    mesh_to_brep: Iterable[Mapping[str, Any]],
    brep_to_mesh: Iterable[Mapping[str, Any]],
    triangle_regions: Mapping[int | str, str],
    face_regions: Mapping[str, str],
    coordinate_system: str,
    require_same_region: bool = False,
) -> dict[str, Any]:
    """Group precomputed correspondences by source region in a common mm frame."""
    if type(require_same_region) is not bool:
        raise ValueError("require_same_region must be a boolean")
    if not isinstance(coordinate_system, str) or not coordinate_system.strip():
        raise ValueError("coordinate_system must name the common model frame")
    regions = set()
    for kind, assignments in (("triangle", triangle_regions), ("face", face_regions)):
        for token, region in assignments.items():
            if not _valid_id(token, kind) or not isinstance(region, str) or not region.strip():
                raise ValueError(f"invalid {kind} region assignment")
            regions.add(region)
    if not regions:
        raise ValueError("at least one source region must be defined")
    ordered_regions = sorted(regions)
    return {
        "units": "mm",
        "coordinate_system": coordinate_system,
        "mesh_to_brep": _direction(mesh_to_brep, "triangle", "face", ordered_regions, triangle_regions,
                                   face_regions, require_same_region),
        "brep_to_mesh": _direction(brep_to_mesh, "face", "triangle", ordered_regions, face_regions,
                                   triangle_regions, require_same_region),
    }
