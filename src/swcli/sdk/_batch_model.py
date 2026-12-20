"""Typed front-profile references and blind boss readback."""

from __future__ import annotations

import math
from re import fullmatch
from types import MappingProxyType
from typing import Any, Mapping, Sequence

from jsonschema import Draft202012Validator

from ..batch_preflight import validate_model_geometry
from ..operation_schemas import OPERATION_CATALOG
from ..polygon_geometry import validate_polygon
from ._batch_references import _Boss, _Plan, _Prepared, _Value
from .client import BatchStep


def _size(value: object) -> float:
    if not isinstance(value, (int, float)) or type(value) not in (int, float):
        raise ValueError("expected a positive numeric dimension")
    try:
        number = float(value)
    except OverflowError as exc:
        raise ValueError("dimension too large") from exc
    if not math.isfinite(number) or number / 2000 <= 0 or number != value:
        raise ValueError("dimension cannot be represented in native units")
    return number


def prepare_model(steps: Sequence[BatchStep], request_ids: Sequence[str],
                  document_id: str, session_id: str) -> _Plan:
    return _Plan(document_id, session_id, prepare_model_steps(steps, request_ids))


def prepare_model_steps(steps: Sequence[BatchStep], request_ids: Sequence[str]) -> tuple[_Prepared, ...]:
    operations = [s.operation for s in steps]
    pair = ["sketch.rectangle", "feature.extrude"]
    if operations[-1:] == ["document.save"]:
        operations.pop()
    if operations not in (pair, pair + ["feature.inspect"],
                          ["sketch.polygon", "feature.extrude"], ["sketch.contour", "feature.extrude"]):
        raise ValueError("expected a front rectangle, polygon, capsule or mixed contour and its referenced extrusion")
    items = []
    for i, step in enumerate(steps):
        if type(step.operation) is not str or not isinstance(step.parameters, Mapping):
            raise ValueError("invalid modeling step")
        stamp = step.expected_update_stamp
        if stamp is not None and (i or type(stamp) is not int or stamp < 0):
            raise ValueError("only the first modeling step may specify a stamp")
        params = dict(step.parameters)
        source = None
        if step.operation == "sketch.polygon":
            if params.get("plane") != "front" or set(params) != {"plane", "vertices_mm"}:
                raise ValueError("expected a single front polygon")
            validate_polygon(params["vertices_mm"])
        elif step.operation == "sketch.contour":
            # Check the exact variant before schema and analytic preflight.
            # A standalone contour can use other planes, a plan assumes Front.
            base = {"plane", "start_mm", "segments"}
            if (params.get("plane") != "front"
                    or (set(params) != base and not (
                        params.get("profile") == "mixed"
                        and set(params) in (base | {"profile"}, base | {"profile", "holes"})))):
                raise ValueError("expected a front capsule or explicit mixed contour")
        elif i == 0:
            if params.get("plane") != "front" or set(params) != {"plane", "width_mm", "height_mm"}:
                raise ValueError("expected a centered front rectangle")
            _size(params["width_mm"])
            _size(params["height_mm"])
        elif i == 1:
            binding = params.pop("sketch_id", None)
            ref = binding.get("$ref") if isinstance(binding, dict) else None
            if (not isinstance(binding, dict) or not isinstance(ref, dict) or len(binding) != 1 or type(ref.get("step")) is not int
                    or ref != {"step": 1, "field": "sketch.sketch_id"} or set(params) != {"depth_mm"}):
                raise ValueError("expected depth_mm and an exact step 1 sketch.sketch_id binding")
            _size(params["depth_mm"])
            source = 0
        elif step.operation == "feature.inspect":
            binding = params.pop("feature_id", None)
            ref = binding.get("$ref") if isinstance(binding, dict) else None
            if (params or not isinstance(binding, dict) or len(binding) != 1 or not isinstance(ref, dict)
                    or type(ref.get("step")) is not int or ref != {"step": 2, "field": "feature.feature_id"}):
                raise ValueError("expected only an exact step 2 feature.feature_id binding")
            source = 1
        elif params:
            raise ValueError("final save takes no parameters")
        item = _Prepared(BatchStep(step.operation, MappingProxyType(params), stamp), request_ids[i], source)
        if not Draft202012Validator(OPERATION_CATALOG[step.operation].parameters).is_valid(dict(item.preflight().parameters)):
            raise ValueError("invalid modeling parameters")
        items.append(item)
    validate_model_geometry(steps[0].operation, dict(steps[0].parameters), steps[1].parameters["depth_mm"])
    return tuple(items)


def _near(actual: float, expected: float, *, abs_tol: float = 1e-6) -> bool:
    try:
        return math.isclose(actual, expected, rel_tol=0, abs_tol=abs_tol)
    except OverflowError:
        return False


def read_model(sent: BatchStep, result: dict[str, Any], session_id: str) -> _Value:
    doc = result["document"]
    if (result.get("session_id") != session_id or doc["type"] != 1 or not doc["modified"]
            or result.get("warnings")):
        raise ValueError("expected an edited part in the batch session")
    params, geometry = sent.parameters, result["geometry_verification"]
    if sent.operation == "sketch.polygon":
        # The result schema has independently verified the native edge cycle
        # against the echoed vertices. Bind that exact ordered cycle to our input.
        sketch = result["sketch"]
        if (result["plane"] != "front" or not sketch["name"].strip()
                or sketch["type"] != "ProfileFeature" or not fullmatch(r"s-[a-z0-9]{6}", sketch["sketch_id"])
                or result["dimensions"]["vertices_mm"] != params["vertices_mm"]):
            raise ValueError("polygon receipt differs from the requested sketch")
        return str(sketch["sketch_id"])
    if sent.operation == "sketch.contour":
        # _verified already checks native closure and matches each solved edge,
        # arc rotation, area and perimeter to the echoed geometry. Bind that
        # geometry to this exact request before forwarding the handle.
        sketch = result["sketch"]
        dimensions = result["dimensions"]
        echoed = {k: v for k, v in dimensions.items() if k not in ("unit", "signed_area_mm2", "perimeter_mm")}
        if (result["plane"] != params["plane"] or echoed != {k: v for k, v in params.items() if k != "plane"}
                or not sketch["name"].strip()
                or sketch["type"] != "ProfileFeature" or sketch["dimensions_created"]
                or not fullmatch(r"s-[a-z0-9]{6}", sketch["sketch_id"])):
            raise ValueError("contour receipt differs from the requested profile")
        if params.get("profile") == "mixed":
            frame = result["model_to_sketch_transform"]
            front = (1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0)
            if (sketch["constraint_status"] not in (2, 3) or len(frame) != len(front)
                    or not all(_near(a, b, abs_tol=1e-9) for a, b in zip(frame, front))):
                raise ValueError("mixed contour requires a solvable sketch in the standard Front frame")
        return str(sketch["sketch_id"])
    if sent.operation == "sketch.rectangle":
        width, height = _size(params["width_mm"]), _size(params["height_mm"])
        bounds = geometry["actual_bounds_mm"]
        expected = dict(min_x=-width/2, max_x=width/2, min_y=-height/2, max_y=height/2)
        sketch = result["sketch"]
        if (result["plane"] != "front" or not sketch["name"].strip()
                or not fullmatch(r"s-[a-z0-9]{6}", sketch["sketch_id"])
                or result["dimensions"] != dict(unit="millimeter", width=width, height=height, center_x=0, center_y=0)
                or geometry["profile_segment_count"] != 4 or geometry["segment_count"] < 4
                or not bounds or any(not _near(bounds[k], v) for k, v in expected.items())):
            raise ValueError("rectangle receipt differs from the requested sketch")
        return str(sketch["sketch_id"])
    feature, depth = result["feature"], _size(params["depth_mm"])
    bodies = result["bodies"]
    diagnostics = result["diagnostics"]
    solid_count = 0
    for item in bodies["items"]:
        body_type = item["type"]
        is_solid = body_type["code"] == 0
        if is_solid != (body_type["name"] == "solid"):
            raise ValueError("extrusion body type code and solid classification disagree")
        solid_count += int(is_solid)
    if (result["sketch_id"] != params["sketch_id"] or not feature["name"].strip()
            or not fullmatch(r"f-[a-z0-9]{6}", feature["feature_id"])
            or feature["type"] not in ("Boss", "Extrusion", "BaseBody")
            or result["depth_mm"] != depth or result["reverse"] or not result["merge"]
            or not _near(geometry["actual_depth_mm"], depth)
            or geometry["actual_reverse"] or not geometry["actual_merge"]
            or geometry["both_directions"] or geometry["end_condition"] != 0
            or not bodies["applicable"] or bodies["count"] != len(bodies["items"])
            or geometry["solid_body_count"] != solid_count or solid_count < 1
            or diagnostics["truncated"] or diagnostics["issue_count"] != 0 or diagnostics["issues"]):
        raise ValueError("extrusion receipt differs from the referenced sketch or boss")
    return _Boss(feature["feature_id"], feature["name"], feature["type"], depth,
                 doc["update_stamp"], doc["path"], doc["title"])


def read_boss(sent: BatchStep, result: dict[str, Any], session_id: str, boss: _Boss) -> str:
    """Bind the native observation to the just-created feature, not merely a valid handle."""
    doc, feature, definition = result["document"], result["feature"], result["definition"]
    observation = result["observation"]
    if (result.get("session_id") != session_id or result.get("warnings")
            or doc["type"] != 1 or not doc["modified"] or doc["update_stamp"] != boss.stamp
            or doc["path"] != boss.path or doc["title"] != boss.title
            or sent.parameters["feature_id"] != boss.feature_id or feature["feature_id"] != boss.feature_id
            or feature["name"] != boss.name or feature["type"] not in ("ICE", boss.native_type)
            or feature["native_type"] != boss.native_type or feature["kind"] != "boss-extrude"
            or not observation["unchanged"] or observation["before"] != observation["after"]
            or observation["before"]["editing"] or observation["before"]["update_stamp"] != boss.stamp
            or not _near(definition["depth_mm"], boss.depth_mm) or not definition.get("merge")
            or definition["reverse_direction"] or definition["both_directions"] or definition["thin"]
            or definition["from_type"] != 0 or definition["end_condition"] != 0
            or definition["forward_draft"] or definition["reverse_draft"]):
        raise ValueError("native inspection differs from the referenced blind boss or document state")
    return boss.feature_id
