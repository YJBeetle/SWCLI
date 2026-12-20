"""Export a complete gear cycle and the IDs of its verified segment receipts."""
from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Sequence, Union
from uuid import UUID

from jsonschema.exceptions import ValidationError

from ..assembly_motion_contract import SOLIDS, validate_reply
from ..daemon.client import DEFAULT_ENDPOINT
from ..result_schemas import OperationResultInvalid
from .client import Client
from .gear_cycle import scan_gear_cycle
from .runtime import JSONValue, Response


_validate: Callable[[str, Mapping[str, Any], Dict[str, object]], None] = validate_reply


class _RecordedCycle(Client):
    """Feed saved envelopes through the real cycle planner without any I/O."""

    def __init__(self, session: str, request_ids: Sequence[str], replies: Sequence[Mapping[str, Any]]):
        super().__init__(session_id=session, endpoint=DEFAULT_ENDPOINT)
        self.ids = request_ids
        self.replies = replies
        self.cursor = 0

    def _dispatch(self, envelope: Dict[str, object], transport: object = None) -> Response[JSONValue]:
        if envelope["operation"] != SOLIDS or self.cursor >= len(self.replies):
            raise ValueError("missing cycle segment")
        reply = self.replies[self.cursor]
        request_id = self.ids[self.cursor]
        self.cursor += 1
        # scan_gear_cycle always gets fresh UUIDs from Client. No arbitrary
        # spreadsheet expressions or control characters in the CSV ID fields.
        if type(request_id) is not str or str(UUID(request_id)) != request_id:
            raise ValueError("invalid cycle request ID")
        if reply.get("success") is not True or reply.get("replayed", False):
            raise ValueError("expected a fresh successful scan")
        _validate(SOLIDS, reply, dict(envelope, request_id=request_id))
        return Response(dict(reply))


def _canonical(value: object) -> str:
    return json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":"))


def _verified(report: Mapping[str, Any], replies: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    ids = [s["request_id"] for s in report["segments"]]
    if not replies or len(ids) != len(replies):
        raise ValueError("expected one receipt per segment")
    first = replies[0]["result"]
    client = _RecordedCycle(first["session_id"], ids, replies)
    expected = scan_gear_cycle(
        client, document_id=first["document"]["document_id"], expected_update_stamp=first["assembly_update_stamp"],
        part_document_id=first["part_document_id"], part_update_stamp=first["part_update_stamp"],
        moving_part_document_id=first["moving_part_document_id"],
        moving_part_update_stamp=first["moving_part_update_stamp"],
        fixed_component=first["fixed_component"], moving_component=first["moving_component"],
        peer_component=first.get("peer_component"),
        driver_gear=first["driver_gear"], follower_gear=first["follower_gear"],
        follower_offset_mm=first["follower_offset_mm"], samples_per_pitch=report["samples_per_pitch"],
        adaptive_depth=first.get("adaptive_depth", 0), observe_distance=first.get("observe_distance", False),
    )
    if client.cursor != len(ids) or _canonical(report) != _canonical(expected):
        raise ValueError("cycle report differs from segment receipts")
    return expected


def _component_cell(name: str) -> str:
    # Quoting CSV alone does not protect spreadsheet readers from formulas.
    # Escape the escape prefix too so that exact names can be recovered.
    return "'" + name if name.startswith(("=", "+", "-", "@", "'", "＝", "＋", "－", "＠")) else name


def export_gear_cycle_csv(
    report: Mapping[str, Any], path: Union[str, Path], *, replies: Sequence[Mapping[str, Any]],
) -> int:
    """Write one UTF-8 row per sampled angle, never replacing an existing file.

    Pass the complete report and all raw envelopes collected by on_reply.
    Indexes are zero-based. The first measurement owns a shared endpoint;
    the next segment's independent repeat is identified separately.
    """
    try:
        cycle = _verified(report, replies)
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError, ValidationError, OperationResultInvalid) as exc:
        raise ValueError("incomplete or invalid cycle receipts") from exc

    with Path(path).open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        distances = cycle.get("distance_observations")
        minimum = cycle.get("minimum_positive_witness")
        columns = ("distance_state", "distance_mm", "fixed_x_mm", "fixed_y_mm", "fixed_z_mm",
                   "moving_x_mm", "moving_y_mm", "moving_z_mm", "distance_stage", "minimum_positive_witness")
        roles = ("fixed_component", "moving_component", "peer_component") if "peer_component" in cycle else ()
        components = [_component_cell(cycle[key]) for key in roles]
        writer.writerow(("sample_index", "travel_deg", "driver_deg", "follower_deg", "overlap_mm3",
                         "piece_count", "segment_index", "request_id", "repeat_request_id",
                         "continuous_clearance_verified", *(columns if distances is not None else ()), *roles))
        segments = cycle["segments"]
        segment = 0
        for i, sample in enumerate(cycle["samples"]):
            if i > segments[segment]["last_index"]:
                segment += 1
            source = segments[segment]
            repeated = i == source["last_index"] and segment + 1 < len(segments)
            fields = []
            if distances is not None:
                row = distances[i]
                coordinates = [x for point in row["points_mm"] for x in point]
                fields = [row["state"], row["distance_mm"], *(coordinates or [None] * 6),
                          row.get("stage"), "true" if minimum and minimum["sample_index"] == i else "false"]
            writer.writerow((i, sample["angle_deg"], cycle["driver_angles_deg"][i],
                             cycle["follower_angles_deg"][i], sample["overlap_mm3"], sample["piece_count"],
                             segment, source["request_id"], segments[segment+1]["request_id"] if repeated else "",
                             "false", *fields, *components))
    return len(cycle["samples"])
