"""Fixed S14 swept cut with sampled outlet and high-accuracy volume checks."""
from __future__ import annotations

import math

OPERATION = "feature.sweep-cut"
FIXTURE = "circle-r3-line20-tangent-arc-r30-q90-box40x60x20"
BASE_VOLUME = 48000.0
PATH_LENGTH = 20.0 + 15.0 * math.pi
REMOVED_VOLUME = 9.0 * math.pi * PATH_LENGTH
AFTER_VOLUME = BASE_VOLUME - REMOVED_VOLUME
MINIMUM = (-10.0, 0.0, -10.0)
MAXIMUM = (30.0, 60.0, 10.0)
DESCRIPTION = (
    "SOLIDWORKS 2025 SP5 x64, hidden owned worker, clean saved part only. Sampled outlet tolerance 0.003 mm. "
    "Explicit R3 mm circle on the Top origin frame; one Front sketch containing a +Y 20 mm line "
    "(0,0,0)->(0,20,0) followed by a tangent R30 mm 90 degree minor arc, center (30,20,0), "
    "end (30,50,0). One exact solid box [-10,0,-10]..[30,60,10] mm, no other bodies. "
    "No arbitrary paths, guides, thin cuts, solid tools or built-in circular profile."
)


class SweepCutRejected(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def require(condition, code, message):
    if not condition:
        raise SweepCutRejected(code, message)


def number(value):
    require(type(value) in (int, float), "SweepCutGeometryConflict", "finite non-boolean number required")
    try:
        result = float(value)
    except (ValueError, OverflowError):
        raise SweepCutRejected("SweepCutGeometryConflict", "number overflow") from None
    require(math.isfinite(result), "SweepCutGeometryConflict", "nonfinite geometry")
    return result


def near(value, expected, tolerance=1e-6):
    return math.isclose(number(value), expected, rel_tol=0, abs_tol=tolerance)


def point(value, expected):
    require(isinstance(value, dict) and set(value) == set("xyz"),
            "SweepCutGeometryConflict", "complete xyz point required")
    return all(near(value[k], e) for k, e in zip("xyz", expected))


def verify_sources(profile, path, lengths):
    """Check complete native sketch observations; segment order is not identity.

    Fixed frames plus exact endpoints, center and native minor-arc length uniquely
    specify directed G1: incoming +Y equals (-Z) cross (-X). No absolute dot-product
    or complementary 270-degree arc is accepted. Native stored endpoints must match
    this first slice; reversing storage is deliberately not normalized by guesswork.
    """
    rotations = ((1, 0, 0, 0, 0, 1, 0, -1, 0), (1, 0, 0, 0, 1, 0, 0, 0, 1))
    for observation, rotation, count in zip((profile, path), rotations, (1, 2)):
        require(observation.get("ok") is True, "SweepCutSourceUnavailable", "source inspection failed")
        segments = observation.get("segments")
        require(isinstance(segments, list) and len(segments) == count,
                "SweepCutGeometryConflict", "complete one-circle/two-segment sketches required")
        transform = observation.get("model_to_sketch_transform")
        expected = (*rotation, 0, 0, 0, 1, 0, 0, 0)
        require(isinstance(transform, (tuple, list)) and len(transform) == 16 and
                all(near(a, b, 1e-12) for a, b in zip(transform, expected)),
                "SweepCutGeometryConflict", "source frame is outside the fixed origin frames")
        require(all(s.get("construction") is False for s in segments),
                "SweepCutGeometryConflict", "construction geometry is not allowed")
    circle = profile["segments"][0].get("geometry") or {}
    require(circle.get("kind") == "arc" and circle.get("complete_circle") is True and
            near(circle.get("radius_mm"), 3) and point(circle.get("center_mm"), (0, 0, 0)),
            "SweepCutGeometryConflict", "profile must be the explicit origin R3 circle")
    require(isinstance(lengths, (tuple, list)) and len(lengths) == 2,
            "SweepCutGeometryConflict", "two native lengths required")
    by_kind = {}
    for segment, length in zip(path["segments"], lengths):
        geometry = segment.get("geometry") or {}
        kind = geometry.get("kind")
        require(kind in ("line", "arc") and kind not in by_kind,
                "SweepCutGeometryConflict", "exactly one line and one arc required")
        by_kind[kind] = (geometry, number(length))
    line, line_length = by_kind["line"]
    arc, arc_length = by_kind["arc"]
    require(point(line.get("start_mm"), (0, 0, 0)) and point(line.get("end_mm"), (0, 20, 0)) and
            near(line_length, 20), "SweepCutGeometryConflict", "line must run origin to +Y20")
    require(arc.get("complete_circle") is False and near(arc.get("radius_mm"), 30) and
            point(arc.get("start_mm"), (0, 20, 0)) and point(arc.get("center_mm"), (30, 20, 0)) and
            point(arc.get("end_mm"), (30, 50, 0)) and near(arc_length, 15 * math.pi),
            "SweepCutGeometryConflict", "arc must be the forward tangent 90 degree minor arc")
    return dict(fixture=FIXTURE, path_length_mm=line_length + arc_length)


def verify_volume(value, expected):
    actual = number(value)
    require(actual > 0 and math.isclose(actual, expected, rel_tol=1e-8, abs_tol=1e-4),
            "SweepCutVolumeMismatch", "native absolute volume differs from the bounded analytic solid")
    return actual


def verify_volumes(before, after):
    verify_volume(before, BASE_VOLUME)
    verify_volume(after, AFTER_VOLUME)
    removed = number(before) - number(after)
    verify_volume(removed, REMOVED_VOLUME)
    return removed


def failure(exc, stage):
    return {"type": getattr(exc, "code", type(exc).__name__), "message": str(exc), "stage": stage}


def preserve_failure(result, exc, *, stage):
    result = dict(result, ok=False)
    result["cleanup_errors"] = [*result["cleanup_errors"], {"stage": stage, "error": str(exc)}]
    result.setdefault("error", failure(exc, stage))
    return result


def verify_engineering(before, after, evidence):
    from .sweep_cut_engineering import DESIGN_RADIAL_MM, FIT_MM, VOLUME_MM3
    verify_volume(before, BASE_VOLUME)
    removed = number(before) - number(after)
    require(near(after, AFTER_VOLUME, VOLUME_MM3) and near(removed, REMOVED_VOLUME, VOLUME_MM3),
            "SweepCutVolumeMismatch", "high-accuracy volume outside budget")
    require(number(evidence["volume_mm3"]) == after
            and near(evidence["volume_delta_mm3"], after - AFTER_VOLUME, 1e-9)
            and 0 <= number(evidence["design_peak_mm"]) <= DESIGN_RADIAL_MM
            and 0 <= number(evidence["residual_peak_mm"]) <= FIT_MM
            and near(evidence["fitted_radius_mm"], 3, FIT_MM),
            "SweepCutReceiptInvalid", "inconsistent sampled geometry")
    return removed


def result_fields():
    """Small independent schema fragment shared by catalog and generated SDK."""
    def obj(properties, required=()):
        return {"type": "object", "additionalProperties": False, "properties": properties,
                "required": list(required)}
    ids = {k: {"type": "string", "pattern": "^s-[a-z0-9]{6}$"} for k in ("sketch_id", "path_sketch_id")}
    mutation = ("attempted", "creation_returned", "may_have_changed")
    definition = {
        "profile_matches": {"const": True}, "path_matches": {"const": True},
        "IsBossFeature": {"const": False}, "CircularProfile": {"const": False},
        "ThinFeature": {"const": False}, "GetCutSweepOption": {"const": 1},
        "guide_count": {"const": 0},
        "Direction": {"const": -1}, "TwistControlType": {"const": 0}, "PathAlignmentType": {"const": 0},
        "FeatureScope": {"const": True}, "AutoSelect": {"const": False},
        "AdvancedSmoothing": {"const": True}, "MaintainTangency": {"const": False},
    }
    engineering = {k: {"type": "number"} for k in (
        "volume_mm3", "volume_delta_mm3", "design_peak_mm", "residual_peak_mm", "fitted_radius_mm")}
    fields = {"engineering": obj(engineering, engineering), **ids, "fixture": {"const": FIXTURE},
        "mutation": obj({k: {"type": "boolean"} for k in mutation}, mutation),
        "cleanup_errors": {"type": "array", "items": obj({"stage": {"type": "string"},
                                                          "error": {"type": "string"}}, ("stage", "error"))},
        "feature": obj({"name": {"type": "string", "minLength": 1}, "type": {"type": "string"},
                        "feature_id": {"type": "string", "pattern": "^f-[a-z0-9]{6}$"}}),
        "definition": obj(definition, definition),
        **{k: {"type": "number", "exclusiveMinimum": 0} for k in
           ("before_volume_mm3", "after_volume_mm3", "removed_volume_mm3", "path_length_mm")},
        "solid_body_count": {"const": 1}, "rebuilt": {"const": True},
    }
    return fields, ("document", *fields)


def constrain_result(schema):
    schema["required"].extend(("sketch_id", "path_sketch_id", "mutation", "cleanup_errors"))
    schema["then"]["properties"] = {
        "cleanup_errors": {"maxItems": 0},
        "feature": {"required": ["name", "type", "feature_id"], "properties": {"type": {"const": "SweepCut"}}},
        "mutation": {"properties": {k: {"const": True} for k in ("attempted", "creation_returned", "may_have_changed")}},
    }


def validate_result(result):
    mutation = result["mutation"]
    require(not mutation["creation_returned"] or mutation["attempted"],
            "SweepCutReceiptInvalid", "returned feature without an attempted creation")
    require(not mutation["attempted"] or mutation["may_have_changed"],
            "SweepCutReceiptInvalid", "native attempt cannot claim zero possible mutation")
    if result["ok"]:
        removed = verify_engineering(result["before_volume_mm3"], result["after_volume_mm3"], result["engineering"])
        require(near(result["removed_volume_mm3"], removed, 1e-4) and
                near(result["path_length_mm"], PATH_LENGTH),
                "SweepCutReceiptInvalid", "inconsistent removed volume or path length")
