"""Additional native guards for the generated 1 -> 5 or 10 mm three-loop boss."""

import math

from ..polygon_geometry import TOLERANCE_MM
from ..two_hole_plate import validate
from .windows import _com_value
from .windows_document_detailing import _native_windows
from .windows_feature_inspection import _FeatureError
from .windows_sketch_inspection import _feature_id
from .windows_sketches import _standard_plane


def source_plate():
    return dict(plane="front", lower_left_mm=dict(x=-20, y=-10), upper_right_mm=dict(x=20, y=10),
                holes=[dict(center_mm=dict(x=x, y=0), radius_mm=3) for x in (12, -12)], depth_mm=1)


def plate_geometry(app, document, feature, profile, parents, sketch, transform):
    from .windows_two_hole_plate import observe_sketch

    front = _standard_plane(document, "front", primary_only=True)
    identity = (1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0)
    if (not _native_windows() or _com_value(app, "RevisionNumber") != "33.5.0"
            or front is None or parents != sorted((_feature_id(profile), _feature_id(front)))
            or any(abs(a - b) > 1e-9 for a, b in zip(transform, identity))
            or _com_value(feature, "GetNextFeature") is not None):
        raise _FeatureError("UnsupportedDepthProfile", "expected a final native front-plane plate boss")
    expected = validate(**source_plate())
    try:
        observed = observe_sketch(sketch, expected)
    except (RuntimeError, ValueError) as exc:
        raise _FeatureError("UnsupportedDepthProfile", str(exc)) from exc
    return dict(kind="two-hole-plate", area_mm2=expected.area_mm2, boss_id=_feature_id(feature),
                segments=observed["segments"], closed_contours=observed["closed_contours"])


def is_plate(snapshot):
    return snapshot["profile"].get("geometry", {}).get("kind") == "two-hole-plate"


def check_plate(app, document, snapshot, metrics, depth):
    from .windows_two_hole_plate import observe_solid

    definition = snapshot["definition"]
    if (snapshot["feature"]["native_type"] != "Extrusion" or definition["reverse_direction"]
            or not definition["merge"]
            or not math.isclose(definition["depth_mm"], depth, rel_tol=0, abs_tol=TOLERANCE_MM)):
        raise _FeatureError("UnsupportedDepthProfile", "expected a forward merged plate at %g mm" % depth)
    try:
        observe_solid(app, document, metrics, validate(**source_plate()), depth)
    except (RuntimeError, ValueError) as exc:
        raise _FeatureError("FeatureDepthVerificationFailed", str(exc)) from exc
