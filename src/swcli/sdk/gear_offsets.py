"""Compare axial offsets on the same discrete pair of virtual gear poses."""
from __future__ import annotations

from copy import deepcopy
import math
from typing import Any, Callable, Dict, List, Mapping, Optional

from ..assembly_motion import validate_grid
from .client import Client
from .models import AssemblyScanSolidsParametersDriverGear as Gear
from .runtime import JSONValue


def scan_gear_offsets(
    client: Client, *, document_id: str, expected_update_stamp: int,
    part_document_id: str, part_update_stamp: int,
    moving_part_document_id: str, moving_part_update_stamp: int,
    fixed_component: str, moving_component: str, driver_gear: Gear, follower_gear: Gear,
    angles_deg: List[float], offsets_mm: List[float],
    on_reply: Optional[Callable[[Mapping[str, JSONValue]], None]] = None,
) -> Dict[str, Any]:
    """Compare each requested offset against the first, without changing the assembly.

    Use one fixed grid per offset. Reject drift and replay. Missing intersections
    give no bound on minimum clearance or the motion between sampled angles.
    """
    angles = list(validate_grid(angles_deg, 1)[0])
    if (not isinstance(offsets_mm, list) or not 2 <= len(offsets_mm) <= 32
            or any(type(x) not in (int, float) or not -1000 <= x <= 1000 for x in offsets_mm)
            or len(set(offsets_mm)) != len(offsets_mm) or len(angles)*len(offsets_mm) > 7200):
        raise ValueError("expected 2 to 32 distinct offsets within ±1000 mm and at most 7200 poses")
    offsets = list(offsets_mm)
    driver, follower = deepcopy(driver_gear), deepcopy(follower_gear)
    seen = set()
    reference = None
    baseline: List[float] = []
    comparisons = []
    for offset in offsets:
        reply = client.assembly.scan_solids(
            document_id=document_id, expected_update_stamp=expected_update_stamp,
            part_document_id=part_document_id, part_update_stamp=part_update_stamp,
            moving_part_document_id=moving_part_document_id, moving_part_update_stamp=moving_part_update_stamp,
            fixed_component=fixed_component, moving_component=moving_component,
            driver_gear=driver, follower_gear=follower, follower_offset_mm=offset, angles_deg=angles)
        if on_reply is not None:
            on_reply(deepcopy(reply.raw))
        result = reply.require_result()
        if reply.replayed or reply.request_id in seen:
            raise ValueError("offset comparison requires fresh receipts")
        seen.add(reply.request_id)
        state = (result["session_id"], result["document"], result["placements"],
                 result["driver_angles_deg"], result["follower_angles_deg"])
        volumes = result["source_volumes_mm3"]
        values = [row["overlap_mm3"] for row in result["samples"]]
        if reference is None:
            reference = (state, volumes)
            baseline = values
        elif state != reference[0] or any(not math.isclose(a, b, rel_tol=1e-9)
                                          for a, b in zip(volumes, reference[1])):
            raise ValueError("offset comparison inputs changed")
        comparisons.append(dict(
            offset_mm=offset, request_id=reply.request_id, overlap_mm3=values,
            delta_mm3=[v-b for v, b in zip(values, baseline)],
            new_hits_deg=[a for a, b, v in zip(angles, baseline, values) if not b and v],
            cleared_hits_deg=[a for a, b, v in zip(angles, baseline, values) if b and not v],
            peak_mm3=max(values), peak_index=result["peak_index"], hit_runs=result["hit_runs"]))
    return dict(baseline_offset_mm=offsets[0], angles_deg=angles, driver_angles_deg=state[3],
                follower_angles_deg=state[4], comparisons=comparisons, continuous_clearance_verified=False)
