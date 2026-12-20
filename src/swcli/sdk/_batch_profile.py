"""Resolve a sketch-local material point against one complete inspection."""

from __future__ import annotations

from types import MappingProxyType
from typing import Any, Sequence

from jsonschema import Draft202012Validator

from .._plan_geometry import _dimension, _millimetres
from ..material_profile_replies import profile_at_point
from ..operation_schemas import OPERATION_CATALOG
from ._batch_references import _Prepared, _Profile
from .client import BatchStep


def prepare_profile(steps: Sequence[BatchStep], ids: Sequence[str]) -> tuple[_Prepared, ...]:
    if [s.operation for s in steps] != ["sketch.inspect", "feature.extrude-profile"]:
        raise ValueError("expected one material inspection and one profile extrusion")
    read, write = steps
    first, last = dict(read.parameters), dict(write.parameters)
    stamp = read.expected_update_stamp
    if (stamp is not None and (type(stamp) is not int or stamp < 0)
            or write.expected_update_stamp is not None
            or set(first) != {"sketch_id", "material_profiles"} or first["material_profiles"] is not True
            or last.get("sketch_id") != first["sketch_id"]):
        raise ValueError("expected one sketch at the initial stamp with material_profiles=true")
    binding = last.pop("profile_id", None)
    ref = binding.get("$ref") if isinstance(binding, dict) and len(binding) == 1 else None
    if (not isinstance(ref, dict) or set(ref) != {"step", "field", "point_mm"}
            or type(ref["step"]) is not int or ref["step"] != 1 or ref["field"] != "material_profiles"):
        raise ValueError("expected step 1 material_profiles and a local point_mm")
    raw = ref["point_mm"]
    if not isinstance(raw, dict) or set(raw) != {"x", "y"}:
        raise ValueError("expected exactly x and y in point_mm")
    point = (_millimetres(raw["x"], "point_mm.x"), _millimetres(raw["y"], "point_mm.y"))
    _dimension(last.get("depth_mm"), "depth_mm")
    items = (_Prepared(BatchStep(read.operation, MappingProxyType(first), stamp), ids[0], None, point),
             _Prepared(BatchStep(write.operation, MappingProxyType(last)), ids[1], 0))
    for item in items:
        schema = OPERATION_CATALOG[item.step.operation].parameters
        if not Draft202012Validator(schema).is_valid(dict(item.preflight().parameters)):
            raise ValueError("invalid inspect or extrude-profile parameters")
    return items


def select_profile(result: dict[str, Any], sent: BatchStep, point: tuple[float, float]) -> _Profile:
    doc = result["document"]
    sketch = result["sketch"]["sketch_id"]
    if (sketch != sent.parameters["sketch_id"] or doc["update_stamp"] != sent.expected_update_stamp
            or doc.get("active") is not True or "material_profiles" not in result):
        raise ValueError("profile inspection outside the active sketch snapshot")
    return _Profile(profile_at_point(result, point), doc)
