"""Offline contact evidence from bound solid scan and gear cycle receipts."""
from __future__ import annotations

from copy import deepcopy
from itertools import groupby
import json
from typing import Any, Callable, Dict, Mapping, Sequence

from jsonschema.exceptions import ValidationError

from ..assembly_motion_contract import SOLIDS, validate_reply
from ..daemon.client import DEFAULT_ENDPOINT
from ..result_schemas import OperationResultInvalid
from .client import Client
from .gear_cycle_csv import _verified

_validate: Callable[[str, Mapping[str, Any], Dict[str, object]], None] = validate_reply
_INVALID = (KeyError, TypeError, IndexError, AttributeError, OverflowError, ValidationError, OperationResultInvalid)


def _report(result: Mapping[str, Any], ids: Sequence[str]) -> Dict[str, Any]:
    rows = result["samples"]
    angles = [row["angle_deg"] for row in rows]
    increasing = angles[-1] > angles[0]
    if any(a == b or (a < b) != increasing for a, b in zip(angles, angles[1:])):
        raise ValueError("contact intervals require strictly monotone travel")
    states = [w["state"] for w in result["distance_observations"]] if "distance_observations" in result else [
        "overlap" if row["piece_count"] else "not_requested" for row in rows]
    # A positive witness is one point pair. It cannot exclude contact elsewhere.
    observed = [s in ("overlap", "zero_witness") for s in states]
    gaps = []
    for i, (a, b) in enumerate(zip(angles, angles[1:])):
        gaps.append(dict(first_index=i, last_index=i+1, travel_deg=[a, b], width_deg=abs(b-a),
                         states=states[i:i+2], unobserved_interior=True,
                         no_contact_observed_at_endpoints=not observed[i] and not observed[i+1]))
    runs = []
    for hit, group in groupby(range(len(rows)), key=observed.__getitem__):
        if not hit:
            continue
        indices = list(group)
        start, end = indices[0], indices[-1]
        runs.append(dict(first_index=start, last_index=end, travel_deg=[angles[start], angles[end]],
                         before_gap_index=start-1 if start else None,
                         after_gap_index=end if end < len(gaps) else None))
    direction = "single" if not gaps else ("increasing" if increasing else "decreasing")
    return dict(request_ids=list(ids), direction=direction, sample_count=len(rows),
                travel_deg=angles, states=states, observed_contact_runs=runs,
                distance_observations=deepcopy(result.get("distance_observations")),
                overlap_runs=deepcopy(result["hit_runs"]), peak_overlap_index=result["peak_index"],
                unknown_distance_indices=[i for i, s in enumerate(states) if s == "unknown"],
                gaps=gaps, max_unsampled_span_deg=max((g["width_deg"] for g in gaps), default=None),
                continuous_clearance_verified=False, continuous_contact_verified=False)


def contact_intervals(
    reply: Mapping[str, Any], *, session_id: str, request_id: str, parameters: Mapping[str, Any],
) -> Dict[str, Any]:
    """Validate one raw scan_solids reply against its original SDK arguments.

    Pass the original document and stamp in parameters. No scan is dispatched.
    Runs join adjacent sampled overlaps or zero-distance witnesses only.
    Neighboring gaps describe sampling uncertainty, not exact contact limits.
    """
    try:
        if not isinstance(session_id, str) or not isinstance(request_id, str):
            raise ValueError("expected original request and session IDs")
        values = dict(parameters)
        document_id = values.pop("document_id")
        stamp = values.pop("expected_update_stamp")
        client = Client(session_id=session_id, endpoint=DEFAULT_ENDPOINT)
        request = client._prepare(SOLIDS, values, request_id=request_id,
                                  document_id=document_id, expected_update_stamp=stamp, lease_id=None)
        json.dumps(reply, ensure_ascii=False, allow_nan=False).encode("utf-8")
        _validate(SOLIDS, reply, request)
        if reply["success"] is not True or reply.get("replayed", False):
            raise ValueError("expected a fresh successful solid scan")
        return _report(reply["result"], [request_id])
    except _INVALID as exc:
        raise ValueError("incomplete or invalid solid scan receipt") from exc


def gear_contact_intervals(
    cycle: Mapping[str, Any], *, replies: Sequence[Mapping[str, Any]],
) -> Dict[str, Any]:
    """Recheck a complete scan_gear_cycle report and all on_reply envelopes.

    Segment seams are deduplicated. The ends of the observed range remain
    separate even when the two orientations repeat after a full cycle.
    """
    try:
        for reply in replies:
            json.dumps(reply, ensure_ascii=False, allow_nan=False).encode("utf-8")
        verified = _verified(cycle, replies)
        return _report(verified, [s["request_id"] for s in verified["segments"]])
    except _INVALID as exc:
        raise ValueError("incomplete or invalid cycle receipts") from exc
