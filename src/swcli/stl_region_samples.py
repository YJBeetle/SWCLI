"""Reproducible area-stratified samples from explicitly labelled STL facets."""

from __future__ import annotations

import math
import random
from bisect import bisect_right
from collections.abc import Mapping

from .stl_samples import StlMesh, _normal, _query_point, _sub


def _area(triangle):
    a, b, c = map(_query_point, triangle)
    return math.hypot(*_normal(_sub(b, a), _sub(c, a))) / 2


def _sample_point(triangle, rng):
    u, v = rng.random(), rng.random()
    if u + v > 1:
        u, v = 1 - u, 1 - v
    return [math.fsum((a * (1 - u - v), b * u, c * v)) for a, b, c in zip(*triangle)]


def _sample_region(mesh, weighted_facets, count, rng):
    # Accumulate the smallest facets first to preserve small area contributions.
    weighted_facets.sort()
    cumulative = []
    total = 0.0
    for area, triangle_id in weighted_facets:
        next_total = total + area
        if next_total <= total or not math.isfinite(next_total):
            raise ValueError(f"cannot represent STL triangle {triangle_id} in cumulative area")
        total = next_total
        cumulative.append(total)

    samples = []
    sampled = {}
    for index in range(count):
        position = min((index + rng.random()) / count * total, math.nextafter(total, 0.0))
        area, triangle_id = weighted_facets[bisect_right(cumulative, position)]
        sampled[triangle_id] = area
        samples.append({
            "source_triangle_id": triangle_id,
            "source_mm": _sample_point(mesh.triangles_mm[triangle_id], rng),
        })
    covered_area = math.fsum(sampled.values())
    region_area = math.fsum(area for area, _ in weighted_facets)
    return {
        "samples": samples,
        "sample_count": len(samples),
        "triangle_count": len(weighted_facets),
        "covered_triangle_count": len(sampled),
        "uncovered_triangle_count": len(weighted_facets) - len(sampled),
        "total_area_mm2": region_area,
        "covered_triangle_area_mm2": covered_area,
        "covered_triangle_area_fraction": covered_area / region_area,
    }


def sample_stl_regions(
    mesh: StlMesh,
    *,
    triangle_regions: Mapping[int, str],
    samples_per_region: Mapping[str, int],
    seed: int,
) -> dict:
    """Sample every declared region under its exact budget, weighted by facet area."""
    if type(seed) is not int:
        raise ValueError("seed must be an integer")
    if not samples_per_region or any(
        type(region) is not str or not region.strip() or type(count) is not int or count < 1
        for region, count in samples_per_region.items()
    ):
        raise ValueError("each declared region requires a positive integer sample budget")

    triangle_count = len(mesh.triangles_mm)
    for token in triangle_regions:
        if type(token) is not int or not 0 <= token < triangle_count:
            raise ValueError(f"invalid STL triangle ID {token!r}")

    groups = {region: [] for region in samples_per_region}
    for index, triangle in enumerate(mesh.triangles_mm):
        region = triangle_regions.get(index)
        if not isinstance(region, str) or region not in groups:
            raise ValueError(f"STL triangle {index} requires a declared region")
        area = _area(triangle)
        if not math.isfinite(area) or area <= 0:
            raise ValueError(f"STL triangle {index} has invalid or zero area")
        groups[region].append((area, index))
    for region, facets in groups.items():
        if not facets:
            raise ValueError(f"STL region {region!r} contains no triangles")

    return {
        region: _sample_region(mesh, groups[region], samples_per_region[region], random.Random(f"{seed}:{region}"))
        for region in sorted(groups)
    }
