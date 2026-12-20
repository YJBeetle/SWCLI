"""Finite reference routes, not JSONPath or string-shaped handle coercion."""

from typing import Literal

ReferenceType = Literal["text", "sketch-handle", "feature-handle", "profile-handle"]


def reference_type(field: str, operation: str, parameter: str) -> ReferenceType:
    if (field == "property.evaluated_value" and parameter == "value"
            and operation in ("document.property-add", "document.property-set")):
        return "text"
    if (field, operation, parameter) == ("sketch.sketch_id", "feature.extrude", "sketch_id"):
        return "sketch-handle"
    if (field, operation, parameter) == ("feature.feature_id", "feature.inspect", "feature_id"):
        return "feature-handle"
    if (field, operation, parameter) == ("material_profiles", "feature.extrude-profile", "profile_id"):
        return "profile-handle"
    raise ValueError("unsupported batch reference type or destination")
