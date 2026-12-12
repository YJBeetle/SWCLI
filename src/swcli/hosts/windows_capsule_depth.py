"""Native-only eligibility for the single verified capsule depth transition."""

import math

from ..contour_geometry import TOLERANCE_MM, validate_public_contour
from .windows import _com_value
from .windows_contours import observe_contour
from .windows_feature_inspection import _FeatureError
from .windows_sketch_inspection import _feature_id
from .windows_sketches import _standard_plane


_FRONT = (1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0)


def capsule_geometry(document, feature, profile, parents, sketch, transform):
    """Require the verified front fixture independently of any creation request."""
    front = _standard_plane(document, "front", primary_only=True)
    if (front is None or parents != sorted((_feature_id(profile), _feature_id(front)))
            or any(abs(a - b) > 1e-9 for a, b in zip(transform, _FRONT))
            or _com_value(feature, "GetNextFeature") is not None):
        raise _FeatureError("UnsupportedDepthProfile", "expected a final front-plane capsule boss")
    expected = validate_public_contour("front", dict(x=-10, y=-5), [
        dict(kind="line", end_mm=dict(x=10, y=-5)),
        dict(kind="arc", center_mm=dict(x=10, y=0), end_mm=dict(x=10, y=5), direction="ccw"),
        dict(kind="line", end_mm=dict(x=-10, y=5)),
        dict(kind="arc", center_mm=dict(x=-10, y=0), end_mm=dict(x=-10, y=-5), direction="ccw"),
    ])
    try:
        contour = observe_contour(sketch, expected)
    except ValueError as exc:
        raise _FeatureError("UnsupportedDepthProfile", str(exc)) from exc
    return dict(kind="capsule", area_mm2=expected.signed_area_mm2, perimeter_mm=expected.perimeter_mm,
                segments=contour["segments"], boss_id=_feature_id(feature))


def is_capsule(snapshot):
    return snapshot["profile"].get("geometry", {}).get("kind") == "capsule"


def check_capsule(snapshot, metrics, depth):
    definition = snapshot["definition"]
    if (snapshot["feature"]["native_type"] != "Extrusion" or definition["reverse_direction"]
            or not definition["merge"] or abs(definition["depth_mm"] - depth) > TOLERANCE_MM):
        raise _FeatureError("UnsupportedDepthProfile", "expected a forward merged capsule boss at %g mm" % depth)
    shape = snapshot["profile"]["geometry"]
    area = shape["area_mm2"]
    expected = (
        (metrics["volume_mm3"], area * depth),
        (metrics["surface_area_mm2"], 2 * area + shape["perimeter_mm"] * depth),
        *((metrics["centroid_mm"][axis], value) for axis, value in zip("xyz", (0, 0, depth / 2))),
    )
    if metrics["solid_body_count"] != 1 or not all(
        math.isclose(actual, target, rel_tol=0, abs_tol=1e-5) for actual, target in expected
    ):
        raise _FeatureError("FeatureDepthVerificationFailed", "solid differs from the expected capsule")
