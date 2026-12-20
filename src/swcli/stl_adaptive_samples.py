"""Plan bounded STL follow-up samples from measured facet deviations."""

from __future__ import annotations

import math
import random
from collections import defaultdict
from collections.abc import Mapping
from itertools import chain

from .stl_region_samples import _area, _sample_point
from .stl_samples import StlMesh


def _edges(triangle):
    a, b, c = map(tuple, triangle)
    return tuple(tuple(sorted(edge)) for edge in ((a, b), (b, c), (c, a)))


def _prioritize(peaks, triangle_edges, edge_members, budget):
    targets = {}
    for peak in peaks:
        targets.setdefault(peak, ("measured", peak))
        if len(targets) == budget:
            break
        neighbors = {neighbor for edge in triangle_edges[peak] for neighbor in edge_members[edge]}
        for neighbor in sorted(neighbors - {peak}):
            targets.setdefault(neighbor, ("edge-neighbor", peak))
            if len(targets) == budget:
                break
        if len(targets) == budget:
            break
    return list(targets.items())


def refine_stl_regions(
    mesh: StlMesh,
    *,
    triangle_regions: Mapping[int, str],
    deviations_mm: Mapping[int, float],
    samples_per_region: Mapping[str, int],
    seed: int,
) -> dict:
    """Return new probes around measured peaks and same-region edge neighbors."""
    if type(seed) is not int:
        raise ValueError("seed must be an integer")
    if not samples_per_region or any(
        type(region) is not str or not region.strip() or type(count) is not int or count < 1
        for region, count in samples_per_region.items()
    ):
        raise ValueError("each refined region requires a positive integer sample budget")

    triangle_count = len(mesh.triangles_mm)
    for token in chain(triangle_regions, deviations_mm):
        if type(token) is not int or not 0 <= token < triangle_count:
            raise ValueError(f"invalid STL triangle ID {token!r}")

    triangle_edges = {}
    region_edges = {region: defaultdict(list) for region in samples_per_region}
    for index, triangle in enumerate(mesh.triangles_mm):
        region = triangle_regions.get(index)
        if type(region) is not str or not region.strip():
            raise ValueError(f"STL triangle {index} requires a region")
        if region in region_edges:
            area = _area(triangle)
            if not math.isfinite(area) or area <= 0:
                raise ValueError(f"STL triangle {index} has invalid or zero area")
            triangle_edges[index] = _edges(triangle)
            for edge in triangle_edges[index]:
                region_edges[region][edge].append(index)

    measured = {region: [] for region in samples_per_region}
    for index, distance in deviations_mm.items():
        if (type(distance) not in (int, float) or not 0 <= distance < math.inf):
            raise ValueError(f"STL triangle {index} requires a finite deviation in nonnegative millimetres")
        region = triangle_regions[index]
        if region in measured:
            measured[region].append(index)

    results = {}
    for region in sorted(samples_per_region):
        peaks = sorted(measured[region], key=lambda index: (-deviations_mm[index], index))
        if not peaks:
            raise ValueError(f"STL region {region!r} requires a measured deviation")
        count = samples_per_region[region]
        targets = _prioritize(peaks, triangle_edges, region_edges[region], count)
        rng = random.Random(f"refine:{seed}:{region}")
        samples = []
        for index in range(count):
            triangle_id, (reason, anchor) = targets[index % len(targets)]
            samples.append({
                "source_triangle_id": triangle_id,
                "source_mm": _sample_point(mesh.triangles_mm[triangle_id], rng),
                "reason": reason,
                "anchor_triangle_id": anchor,
                "anchor_deviation_mm": deviations_mm[anchor],
            })
        results[region] = {"sample_count": len(samples), "sampled_triangle_count": len(targets), "samples": samples}
    return results
