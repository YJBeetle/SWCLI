"""Export fixed-grid gear offset comparisons with their source placements."""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Any, Dict, Mapping, Sequence, Union

from jsonschema.exceptions import ValidationError

from ..result_schemas import OperationResultInvalid
from .gear_cycle_csv import _RecordedCycle, _canonical
from .gear_offsets import scan_gear_offsets


def _verify(report: Mapping[str, Any], replies: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    comparisons = report["comparisons"]
    if not 2 <= len(replies) <= 32 or len(comparisons) != len(replies) or "transition_bracket" in report:
        raise ValueError("expected one receipt per fixed offset")
    first = replies[0]["result"]
    client = _RecordedCycle(first["session_id"], [row["request_id"] for row in comparisons], replies)
    expected = scan_gear_offsets(
        client, document_id=first["document"]["document_id"], expected_update_stamp=first["assembly_update_stamp"],
        part_document_id=first["part_document_id"], part_update_stamp=first["part_update_stamp"],
        moving_part_document_id=first["moving_part_document_id"],
        moving_part_update_stamp=first["moving_part_update_stamp"],
        fixed_component=first["fixed_component"], moving_component=first["moving_component"],
        driver_gear=first["driver_gear"], follower_gear=first["follower_gear"],
        angles_deg=report["angles_deg"], offsets_mm=[row["offset_mm"] for row in comparisons],
    )
    if client.cursor != len(replies) or _canonical(expected) != _canonical(report):
        raise ValueError("offset report differs from scan receipts")
    return expected


def _inputs(result: Mapping[str, Any]) -> str:
    # Retain the local gears and resolved assembly axes without leaking paths.
    keys = (
        "session_id", "assembly_update_stamp", "part_document_id", "part_update_stamp",
        "moving_part_document_id", "moving_part_update_stamp", "fixed_component", "moving_component",
        "driver_gear", "follower_gear", "rotation_axis", "pivot_mm", "phase_deg",
        "follower_axis", "follower_pivot_mm", "follower_phase_deg", "follower_ratio",
        "follower_offset_mm", "source_volumes_mm3",
    )
    return _canonical(dict({k: result[k] for k in keys}, document_id=result["document"]["document_id"]))


def export_gear_offsets_csv(
    report: Mapping[str, Any], path: Union[str, Path], *, replies: Sequence[Mapping[str, Any]],
) -> int:
    """Export one row per offset and travel angle, exclusively creating a UTF-8 file.

    Supply the fixed comparison and unmodified on_reply envelopes in call order.
    Placements are the original assembly transforms. No continuous clearance
    or contact boundary is inferred from zero sampled overlap.
    """
    try:
        verified = _verify(report, replies)
        evidence = [(_inputs(r["result"]), _canonical(r["result"]["placements"])) for r in replies]
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError, ValidationError, OperationResultInvalid) as exc:
        raise ValueError("incomplete or invalid offset receipts") from exc

    baseline = verified["comparisons"][0]
    with Path(path).open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("offset_index", "sample_index", "request_id", "baseline_request_id",
                         "offset_mm", "baseline_offset_mm", "travel_deg", "driver_deg", "follower_deg",
                         "overlap_mm3", "piece_count", "baseline_overlap_mm3", "delta_mm3",
                         "new_hit", "cleared_hit", "continuous_clearance_verified", "inputs_json", "placements_json"))
        for index, row in enumerate(verified["comparisons"]):
            for i, sample in enumerate(replies[index]["result"]["samples"]):
                original = baseline["overlap_mm3"][i]
                volume = row["overlap_mm3"][i]
                writer.writerow((index, i, row["request_id"], baseline["request_id"],
                                 row["offset_mm"], baseline["offset_mm"], sample["angle_deg"],
                                 verified["driver_angles_deg"][i], verified["follower_angles_deg"][i],
                                 volume, sample["piece_count"], original, row["delta_mm3"][i],
                                 str(original == 0 < volume).lower(), str(volume == 0 < original).lower(),
                                 "false", *evidence[index]))
    return len(verified["angles_deg"]) * len(replies)
