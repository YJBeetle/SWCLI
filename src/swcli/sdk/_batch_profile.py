"""Resolve a sketch-local material point against one complete inspection."""

from __future__ import annotations

import math
from types import MappingProxyType
from typing import Any, Optional, Sequence

from jsonschema import Draft202012Validator

from .._plan_geometry import _dimension, _millimetres
from ..material_profile_replies import check_profile_change, diameter_group, profile_at_point
from ..polygon_geometry import TOLERANCE_MM
from ..operation_schemas import OPERATION_CATALOG
from ._batch_references import _Edited, _Prepared, _Profile
from .client import BatchStep


def _binding(value: object, step: int, field: str, extra: str) -> Any:
    ref = value.get("$ref") if isinstance(value, dict) and len(value) == 1 else None
    if (not isinstance(ref, dict) or set(ref) != {"step", "field", extra}
            or type(ref["step"]) is not int or ref["step"] != step or ref["field"] != field):
        raise ValueError(f"expected step {step} {field} and {extra}")
    return ref[extra]


def _point(value: object, step: int) -> tuple[float, float]:
    raw = _binding(value, step, "material_profiles", "point_mm")
    if not isinstance(raw, dict) or set(raw) != {"x", "y"}:
        raise ValueError("expected exactly x and y in point_mm")
    return (_millimetres(raw["x"], "point_mm.x"), _millimetres(raw["y"], "point_mm.y"))


def prepare_profile(steps: Sequence[BatchStep], ids: Sequence[str]) -> tuple[_Prepared, ...]:
    operations = [s.operation for s in steps]
    if operations[-1:] == ["document.save"]:
        save = steps[-1]
        if save.parameters or save.expected_update_stamp is not None or operations[-2:-1] != ["feature.extrude-profile"]:
            raise ValueError("expected a parameterless final save after profile extrusion")
        prefix = prepare_profile(steps[:-1], ids[:-1])
        return (*prefix, _Prepared(BatchStep("document.save", MappingProxyType({})), ids[-1], None))
    pair = ["sketch.inspect", "feature.extrude-profile"]
    editing = operations == ["sketch.inspect", "sketch.link-diameter", *pair]
    if not editing and operations != pair:
        raise ValueError("expected inspection, optional diameter edit and reinspection, then extrusion")
    first, last = dict(steps[0].parameters), dict(steps[-1].parameters)
    stamp = steps[0].expected_update_stamp
    expected = {"sketch_id", "material_profiles"}
    if editing:
        expected.add("circle_relations")
    if (stamp is not None and (type(stamp) is not int or stamp < 0)
            or any(s.expected_update_stamp is not None for s in steps[1:])
            or set(first) != expected or first["material_profiles"] is not True
            or (editing and (first["circle_relations"] is not True or steps[2].parameters != first))
            or any(s.parameters.get("sketch_id") != first["sketch_id"] for s in steps)):
        raise ValueError("expected the same sketch inspection at each current stamp")
    point = _point(last.pop("profile_id", None), len(steps) - 1)
    depth = _dimension(last.get("depth_mm"), "depth_mm")
    if "support_distance_mm" in last:
        gap = last["support_distance_mm"]
        if ("material" not in last or not isinstance(gap, (int, float)) or isinstance(gap, bool)
                or not 0 <= gap < depth - 2*TOLERANCE_MM):
            raise ValueError("invalid support distance for blind extrusion")
    items = [_Prepared(BatchStep(operations[0], MappingProxyType(first), stamp), ids[0], None, point)]
    if editing:
        edit: dict[str, Any] = dict(steps[1].parameters)
        count = _binding(edit.pop("segment_ids", None), 1, "profile.holes", "count")
        if (type(count) is not int or not 2 <= count <= 16 or edit.get("mode") != "set"
                or _point(edit.pop("profile_id", None), 1) != point):
            raise ValueError("expected the same profile and 2-16 linked holes in set mode")
        # Validate the supplied reinspection too. Mapping equality treats 1 as True.
        refresh = MappingProxyType(dict(steps[2].parameters))
        items.extend([_Prepared(BatchStep(operations[1], MappingProxyType(edit)), ids[1], 0, point, count),
                      _Prepared(BatchStep(operations[2], refresh), ids[2], None, point)])
    items.append(_Prepared(BatchStep(operations[-1], MappingProxyType(last)), ids[-1], len(steps) - 2))
    for item in items:
        schema = OPERATION_CATALOG[item.step.operation].parameters
        if not Draft202012Validator(schema).is_valid(dict(item.preflight().parameters)):
            raise ValueError("invalid profile plan parameters")
    if editing and abs(float(edit["from_mm"]) - float(edit["diameter_mm"])) <= TOLERANCE_MM:
        raise ValueError("expected a diameter change")
    return tuple(items)


def diameter_parameters(source: _Profile, params: dict[str, Any], point: tuple[float, float],
                        count: Optional[int]) -> dict[str, Any]:
    from ..material_profile_replies import check_diameter_selection

    ids, _, _ = diameter_group(source.inspection, source.row, params["from_mm"])
    if len(ids) != count:
        raise ValueError("unexpected profile hole count")
    selected = dict(profile_id=source.row["profile_id"], segment_ids=ids)
    check_diameter_selection(source.inspection, {**params, **selected}, point)
    return selected


def read_diameter(source: _Profile, sent: BatchStep, result: dict[str, Any]) -> _Edited:
    args = sent.parameters
    inspection = source.inspection
    ids, driver, config = diameter_group(inspection, source.row, result["from_mm"])
    circles = {r["references"]["segment"]: r["geometry"]["center_mm"]
               for r in inspection["segments"] if r["geometry"].get("complete_circle")}
    if (any(result[k] != v for k, v in args.items()) or result["before_update_stamp"] != source.document["update_stamp"]
            or any(result["document"][k] != source.document[k] for k in ("path", "title"))
            or result["verified_profile_count"] != len(inspection["material_profiles"])
            or result["other_circle_count"] != len(circles) - len(ids)
            or result["native_name"] != driver or result["configuration"] != config
            or any(math.dist((circles[i]["x"], circles[i]["y"]), actual) > TOLERANCE_MM
                   for i, actual in zip(ids, result["centers_mm"]))):
        raise ValueError("diameter edit differs from the selected group")
    return _Edited(source, result)


def select_profile(result: dict[str, Any], sent: BatchStep, point: tuple[float, float],
                   edited: Optional[_Edited]) -> _Profile:
    doc = result["document"]
    sketch = result["sketch"]["sketch_id"]
    if (sketch != sent.parameters["sketch_id"] or doc.get("active") is not True
            or "material_profiles" not in result or result["sketch"]["absorbed"]
            or (edited is None and doc["update_stamp"] != sent.expected_update_stamp)):
        raise ValueError("profile inspection outside the active sketch snapshot")
    row = profile_at_point(result, point)
    if edited is not None:
        change, before = edited.result, edited.before
        if doc != change["document"] or row["profile_id"] == before.row["profile_id"]:
            raise ValueError("inspection did not refresh the edited document")
        ids, driver, config = diameter_group(result, row, change["diameter_mm"])
        center = next(r["geometry"]["center_mm"] for r in result["segments"]
                      if r["references"]["segment"] == ids[0])
        if (math.dist([center["x"], center["y"]], change["centers_mm"][0]) > TOLERANCE_MM
                or driver != change["native_name"] or config != change["configuration"]
                or len(ids) != len(change["segment_ids"]) or set(ids).intersection(change["segment_ids"])):
            raise ValueError("unexpected diameter driver or stale circles after editing")
        check_profile_change(before.inspection, result, before.row, change["diameter_mm"])
    return _Profile(row, result)
