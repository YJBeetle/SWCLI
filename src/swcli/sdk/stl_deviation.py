"""Read-only, region-aware STL vs part sampling over public surface pages."""

from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import math
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Mapping, Optional, Sequence, cast

from .client import Client
from .models import EntitySurfacePageResultFacesItem as Face, EntitySurfacePageResultPageSamplesItem as Hit

from ..mesh_sample_errors import summarize_mesh_sample_errors
from ..multibody_reference_contracts import TIE_MM
from ..stl_region_samples import sample_stl_regions
from ..stl_registration import StlRegistration
from ..stl_samples import StlMesh, decode_stl


def _key(row: Mapping[str, Any]) -> str:
    # Only a label within this observation, never an entity or persistent ID.
    return f"{row['body_index']}:{row['face_index']}"


def _probes(probes: Iterable[Sequence[float]]) -> list[list[float]]:
    result = [list(point) for point in probes]
    if not result or any(len(point) != 3 or any(type(x) not in (int, float) or not -1e6 <= x <= 1e6
                                                for x in point) for point in result):
        raise ValueError("each face needs independent probes within ±1e6 mm")
    return result


def display_probes(face: Mapping[str, Any], *, count: int, seed: int) -> list[list[float]]:
    """Stratify one model-display mesh face. Always reproject these seeds natively."""
    triangles = face["triangles_mm"]
    if face.get("status") != "complete" or not triangles or len(triangles) != face["native_triangle_count"]:
        raise ValueError("incomplete face tessellation")
    key = _key(face)
    sampled = sample_stl_regions(StlMesh(tuple(triangles), "mm"),
                                 triangle_regions=dict.fromkeys(range(len(triangles)), key),
                                 samples_per_region={key: count}, seed=seed)
    return [sample["source_mm"] for sample in sampled[key]["samples"]]


class _Pages:
    def __init__(self, client: Client, document_id: str, stamp: int, page_size: int) -> None:
        self.client = client
        self.session = client.session_id
        self.context: dict[str, Any] = dict(document_id=document_id, expected_update_stamp=stamp, page_size=page_size)
        self.baseline: Optional[tuple[Any, ...]] = None
        self.faces: Optional[list[Face]] = None
        self.pages = 0

    def query(self, points: list[list[float]]) -> Iterator[tuple[Hit, bool]]:
        for start in range(0, len(points), 32):
            yield from self._batch(points[start:start + 32])

    def _batch(self, points: list[list[float]]) -> list[tuple[Hit, bool]]:
        params = dict(self.context, points_mm=points)
        seen: set[str] = set()
        faces: list[Face] = []
        best: list[Optional[tuple[Hit, bool]]] = [None] * len(points)
        while True:
            if self.client.session_id != self.session:
                raise ValueError("session changed during STL comparison")
            reply = self.client.entity.surface_page(**params)
            page = reply.require_result()
            self.pages += 1
            state = (page["document"], page["observation"], page["body_face_counts"])
            if self.baseline is None:
                self.baseline = deepcopy(state)
            if (reply.replayed or state != self.baseline or page["session_id"] != self.session
                    or page["offset"] != len(faces) or len(page["page_samples"]) != len(points)):
                raise ValueError("replay or changed part, traversal or sample count")
            faces.extend(page["faces"])
            for i, hit in enumerate(page["page_samples"]):
                old = best[i]
                distance = hit["distance_mm"]
                # Only a unique winner is usable. Per-page tie counts cannot
                # determine an exact global count near the tie tolerance.
                tied = hit["tied_faces"] > 1
                if old is None or distance < old[0]["distance_mm"]:
                    best[i] = (hit, tied or (old is not None and old[0]["distance_mm"] - distance <= TIE_MM))
                elif distance - old[0]["distance_mm"] <= TIE_MM:
                    best[i] = (old[0], True)
            if not page["has_more"]:
                break
            cursor = page["next_cursor"]
            if cursor in seen:
                raise ValueError("repeated surface cursor")
            seen.add(cursor)
            params["cursor"] = cursor
        if self.faces is None:
            self.faces = deepcopy(faces)
        if len(faces) != sum(state[2]) or faces != self.faces:
            raise ValueError("incomplete or changed ordered face descriptors")
        if None in best:
            raise ValueError("missing page winner")
        return cast(list[tuple[Hit, bool]], best)


def compare_stl(
    client: Client, path: str | Path, *, document_id: str, expected_update_stamp: int, unit: str,
    registration: StlRegistration, triangle_regions: Mapping[int, str], samples_per_region: Mapping[str, int],
    seed: int, face_plan: Callable[[Face], tuple[str, Iterable[Sequence[float]]]], probe_limit_mm: float,
    tolerance_mm: float, match_limit_mm: float, page_size: int = 32,
) -> dict[str, Any]:
    """Return two finite sample sets, their regional statistics and coverage.

    face_plan(row) receives an unfiltered surface-page face descriptor with
    zero-based body_index and face_index. Return (region_name, probes_mm) for
    every face. Independent probe seeds must project onto the declared face.
    Distances are unsigned, in model mm. No file or document is opened in CAD.
    """
    if (not isinstance(registration, StlRegistration)
            or any(type(v) not in (int, float) or not math.isfinite(v)
                   for v in (tolerance_mm, match_limit_mm, probe_limit_mm))
            or not 0 <= tolerance_mm <= match_limit_mm or probe_limit_mm < 0):
        raise ValueError("expected rigid registration and finite nonnegative distance limits")
    path = Path(path)
    data = path.read_bytes()
    digest = sha256(data).hexdigest()
    mesh = registration.transform_mesh(decode_stl(data, unit=unit))
    del data
    triangle_regions, samples_per_region = dict(triangle_regions), dict(samples_per_region)
    coverage = sample_stl_regions(mesh, triangle_regions=triangle_regions,
                                  samples_per_region=samples_per_region, seed=seed)
    forward: list[dict[str, Any]] = []
    for region in coverage.values():
        forward.extend(region.pop("samples"))
        region["samples_per_mm2"] = region["sample_count"] / region["total_area_mm2"]
    pages = _Pages(client, document_id, expected_update_stamp, page_size)
    hits = pages.query(_probes(s["source_mm"] for s in forward))
    for sample, (hit, ambiguous) in zip(forward, hits):
        distance = hit["distance_mm"]
        status = "within" if distance <= tolerance_mm else "exceeded"
        if distance > match_limit_mm:
            status = "outside-limit"
        sample.update(target_face_id=_key(hit), target_mm=hit["point_mm"], distance_mm=distance,
                      status="ambiguous" if ambiguous else status)

    if pages.faces is None or pages.baseline is None:
        raise ValueError("no native face observations")
    regions: dict[str, str] = {}
    reverse: list[dict[str, Any]] = []
    face_coverage: dict[str, Any] = {}
    for row in pages.faces:
        key = _key(row)
        name, probes = face_plan(deepcopy(row))
        if key in regions or name not in coverage:
            raise ValueError("duplicate face or undeclared model region")
        regions[key] = name
        probes = _probes(probes)
        area = row["face"]["area_mm2"]
        face_coverage[key] = dict(region=name, approximate_area_mm2=area, probe_count=len(probes),
                                  probes_per_approx_mm2=len(probes) / area)
        reverse.extend(dict(source_face_id=key, probe_mm=probe) for probe in probes)
    if set(regions.values()) != set(coverage):
        raise ValueError("every mesh region requires model probes")

    hits = pages.query([s["probe_mm"] for s in reverse])
    for sample, (hit, ambiguous) in zip(reverse, hits):
        source = sample["source_face_id"]
        sample.update(projected_face_id=_key(hit), projection_mm=hit["point_mm"],
                      projection_distance_mm=hit["distance_mm"])
        if ambiguous:
            sample.update(status="ambiguous")
        elif source != _key(hit) or hit["distance_mm"] > probe_limit_mm:
            sample.update(status="off-source")
        else:
            x, y, z = hit["point_mm"]
            sample.update(mesh.brep_sample(source, (x, y, z), tolerance_mm=tolerance_mm,
                                           match_limit_mm=match_limit_mm))

    for item in forward:
        item["region"] = triangle_regions[item["source_triangle_id"]]
    for item in reverse:
        item["region"] = regions[item["source_face_id"]]
    summary = summarize_mesh_sample_errors(mesh_to_brep=forward, brep_to_mesh=reverse,
                                           triangle_regions=dict(triangle_regions.items()), face_regions=regions,
                                           coordinate_system="part-model", require_same_region=True)
    for direction, rows in (("mesh_to_brep", forward), ("brep_to_mesh", reverse)):
        for stats in summary[direction].values():
            for mismatch in stats.get("region_mismatches", []):
                rows[mismatch["sample_index"]]["status"] = mismatch["status"]
            stats["all_samples_within"] = (stats["unmatched_count"] == 0 and
                                           stats.get("max_mm", math.inf) <= tolerance_mm)
    if sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError("STL changed during comparison")
    return dict(summary=summary, mesh_to_brep=forward, brep_to_mesh=reverse, mesh_coverage=coverage,
                model_coverage=face_coverage, document=pages.baseline[0], observation=pages.baseline[1],
                session_id=pages.session, page_count=pages.pages, stl_sha256=digest, input_unit=unit,
                rotation=registration.rotation, translation_mm=registration.translation_mm, seed=seed,
                tolerance_mm=tolerance_mm, match_limit_mm=match_limit_mm, probe_limit_mm=probe_limit_mm)
