"""Segment a full external-gear cycle into existing read-only SDK calls."""
from __future__ import annotations

from copy import deepcopy
import math
from typing import Any, Callable, Dict, List, Mapping, Optional, TypedDict, cast

from ..assembly_motion import _summarize
from ..cylinder_gap import TOL_MM
from .client import Client
from .models import AssemblyScanSolidsParametersDriverGear as Gear
from .runtime import JSONValue, UNSET


class _PeerOption(TypedDict, total=False):
    peer_component: str


def _check_repeat(left: Dict[str, Any], right: Dict[str, Any]) -> None:
    if (left["piece_count"] != right["piece_count"] or
            not math.isclose(left["overlap_mm3"], right["overlap_mm3"], rel_tol=1e-9, abs_tol=1e-8)):
        raise ValueError("repeated pose has inconsistent intersection pieces or volume")


def _check_distance_repeat(left: Dict[str, Any], right: Dict[str, Any]) -> None:
    # Equidistant points need not be unique, even at the very same pose.
    if left["state"] != right["state"] or (
        left["state"] == "positive_witness" and
        abs(left["distance_mm"] - right["distance_mm"]) > TOL_MM
    ):
        raise ValueError("repeated pose has inconsistent distance observations")


def scan_gear_cycle(
    client: Client, *, document_id: str, expected_update_stamp: int,
    part_document_id: str, part_update_stamp: int,
    moving_part_document_id: str, moving_part_update_stamp: int,
    fixed_component: str, moving_component: str, driver_gear: Gear, follower_gear: Gear,
    follower_offset_mm: float = 0., samples_per_pitch: int = 2,
    adaptive_depth: int = 0, observe_distance: bool = False, peer_component: Optional[str] = None,
    on_progress: Optional[Callable[[Mapping[str, Any]], None]] = None,
    on_reply: Optional[Callable[[Mapping[str, JSONValue]], None]] = None,
) -> Dict[str, Any]:
    """Sample both gears until both return to their initial orientations.

    Use up to 60 intervals per request, repeating one endpoint at each
    boundary. Fail without retry on a refusal, replay or inconsistent state.
    on_progress receives a pending range before dispatch and a verified
    segment after validation, excluding the repeated seam. A failure leaves
    the pending range unverified. No progress event authorizes a retry.
    peer_component binds the other instance of the moving part. It is
    checked throughout the cycle but excluded from all measurements.
    observe_distance adds aligned distance_observations and the first
    minimum_positive_witness (None if none was observed). This is a
    point-pair measurement, never a global minimum or clearance bound.
    Results cover discrete poses only. The caller owns file integrity checks.
    """
    if type(observe_distance) is not bool:
        raise ValueError("observe_distance must be a boolean")
    peer: _PeerOption = {} if peer_component is None else {"peer_component": peer_component}
    driver, follower = deepcopy(driver_gear), deepcopy(follower_gear)
    a, b = driver["teeth"], follower["teeth"]
    if any(type(n) is not int or not 1 <= n <= 1000 for n in (a, b)):
        raise ValueError("invalid tooth counts")
    if type(samples_per_pitch) is not int or not 2 <= samples_per_pitch <= 36:
        raise ValueError("expected 2 to 36 samples per pitch")
    if type(adaptive_depth) is not int or not 0 <= adaptive_depth <= 12:
        raise ValueError("expected adaptive depth 0 to 12")
    # A clear pair can hide a midpoint hit, then two transitions.
    worst_extra = 1 + 2 * adaptive_depth if adaptive_depth else 0
    stride = min(60, 128 // worst_extra) if worst_extra else 60
    turns = b // math.gcd(a, b)
    intervals = turns * a * samples_per_pitch
    if turns > 10 or intervals * (1 + worst_extra) > 7200:
        raise ValueError("cycle exceeds 3600 degrees or 7200 potential intervals")

    samples: List[Dict[str, Any]] = []
    distances: List[Dict[str, Any]] = []
    driver_angles: List[float] = []
    follower_angles: List[float] = []
    segments = []
    seen = set()
    baseline = None
    probes = 0
    for start in range(0, intervals, stride):
        stop = min(start + stride, intervals)
        angles = [i * 360 * turns / intervals for i in range(start, stop + 1)]
        if on_progress is not None:
            on_progress(dict(stage="pending", first_deg=angles[0], last_deg=angles[-1],
                             remaining_to_deg=360*turns, verified_count=len(samples),
                             requested_deg=list(angles), continuous_clearance_verified=False))
        reply = client.assembly.scan_solids(
            document_id=document_id, expected_update_stamp=expected_update_stamp,
            part_document_id=part_document_id, part_update_stamp=part_update_stamp,
            moving_part_document_id=moving_part_document_id, moving_part_update_stamp=moving_part_update_stamp,
            fixed_component=fixed_component, moving_component=moving_component,
            driver_gear=driver, follower_gear=follower, follower_offset_mm=follower_offset_mm,
            observe_distance=True if observe_distance else UNSET,
            angles_deg=angles, adaptive_depth=adaptive_depth if adaptive_depth else UNSET, **peer,
        )
        if on_reply is not None:
            on_reply(deepcopy(reply.raw))
        result = reply.require_result()
        if reply.replayed or reply.request_id in seen:
            raise ValueError("cycle requires fresh segment receipts")
        seen.add(reply.request_id)
        # The bound scan validates the two measured placements and, if
        # requested, the distinct third instance of the same moving part.
        state = (result["session_id"], result["document"], result["placements"], result.get("peer_placement"))
        volumes = result["source_volumes_mm3"]
        if baseline is None:
            baseline = deepcopy((state, volumes))
        elif (state != baseline[0] or any(not math.isclose(x, y, rel_tol=1e-9)
                                           for x, y in zip(volumes, baseline[1]))):
            raise ValueError("source or assembly state changed between segments")

        rows = cast(List[Dict[str, Any]], result["samples"])
        # The SDK checks every witness against its sample and request before
        # joining segments. Check their shared endpoints before deduplication.
        observed = cast(List[Dict[str, Any]], result["distance_observations"]) if observe_distance else []
        if start:
            if (samples[-1]["angle_deg"] != rows[0]["angle_deg"]
                    or driver_angles[-1] != result["driver_angles_deg"][0]
                    or follower_angles[-1] != result["follower_angles_deg"][0]):
                raise ValueError("inconsistent segment endpoint angles")
            _check_repeat(samples[-1], rows[0])
            if observe_distance:
                _check_distance_repeat(distances[-1], observed[0])
        if stop == intervals:
            _check_repeat(samples[0] if samples else rows[0], rows[-1])
            if observe_distance:
                _check_distance_repeat(distances[0] if distances else observed[0], observed[-1])
        skip = int(start != 0)
        first_index = len(samples) - skip
        if adaptive_depth:
            probes += result["midpoint_probe_count"]
        samples.extend(rows[skip:])
        distances.extend(observed[skip:])
        driver_angles.extend(result["driver_angles_deg"][skip:])
        follower_angles.extend(result["follower_angles_deg"][skip:])
        segments.append(dict(request_id=reply.request_id, first_index=first_index, last_index=len(samples)-1,
                             duration_ms=reply.duration_ms))

        if on_progress is not None:
            on_progress(deepcopy(dict(stage="verified", request_id=reply.request_id,
                                      first_deg=angles[0], last_deg=angles[-1],
                                      verified_count=len(samples), final=stop == intervals,
                                      samples=rows[skip:], driver_angles_deg=result["driver_angles_deg"][skip:],
                                      follower_angles_deg=result["follower_angles_deg"][skip:],
                                      continuous_clearance_verified=False,
                                      **({"distance_observations": observed[skip:]} if observe_distance else {}))))

    summarize = cast(Callable[[List[Dict[str, Any]], int], Dict[str, Any]], _summarize)
    extra: Dict[str, Any] = dict(adaptive_depth=adaptive_depth, midpoint_probe_count=probes) if adaptive_depth else {}
    if peer_component is not None:
        extra.update(fixed_component=fixed_component, moving_component=moving_component,
                     peer_component=peer_component, placements=result["placements"],
                     peer_placement=result["peer_placement"])
    if observe_distance:
        positive = (i for i, row in enumerate(distances) if row["state"] == "positive_witness")
        index = min(positive, key=lambda i: distances[i]["distance_mm"], default=None)
        extra["distance_observations"] = distances
        extra["minimum_positive_witness"] = None if index is None else dict(
            sample_index=index, travel_deg=samples[index]["angle_deg"], driver_deg=driver_angles[index],
            follower_deg=follower_angles[index], distance_mm=distances[index]["distance_mm"],
            points_mm=deepcopy(distances[index]["points_mm"]))
    return dict(summarize(samples, len(samples) - intervals - 1), **extra, segments=segments, driver_angles_deg=driver_angles,
                follower_angles_deg=follower_angles, samples_per_pitch=samples_per_pitch,
                step_deg=360 * turns / intervals, continuous_clearance_verified=False)
