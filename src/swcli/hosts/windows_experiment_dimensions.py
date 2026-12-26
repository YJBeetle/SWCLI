"""Read and write one existing feature-owned length, with no UI or configuration switch."""
import math

from .native_trace import native_call
from .windows import _com_value as read
from .windows_dimensions import (
    _CURRENT_CONFIGURATION, _TOLERANCE_MM, _TRAVERSAL_LIMIT, _boolean, _configured_length_mm, _length_facts,
    _equation_control, _integer, _require_writable, _same, _same_dimension, _variant,
)
from .windows_parametric_edits import require
from .windows_volume_diff import _copies, _intersections, _mass, _source, _verify


def _confirm_display(app, feature, dimension, name):
    display = read(feature, "GetFirstDisplayDimension")
    found = False
    for _ in range(_TRAVERSAL_LIMIT):
        if display is None:
            require(found, "target not listed on its owning feature")
            return
        candidate = display.GetDimension2(0)
        require(candidate is not None, "unreadable feature dimension")
        if read(candidate, "FullName") == name:
            require(not found and _same_dimension(app, dimension, candidate)
                    and _same_dimension(app, candidate, dimension), "ambiguous feature dimension")
            found = True
        display = feature.GetNextDisplayDimension(display)
    raise ValueError("feature dimension traversal exceeded its bound")


def observe(app, doc, feature, plan, *, after=False, bound=None):
    spec = plan["dimension"]
    key = spec["parameter"] + "@" + spec["name"]
    dimension = native_call("experiment", "Parameter", lambda: doc.Parameter(key))
    require(dimension is not None and _integer(dimension, "GetType") == 0
            and read(dimension, "Name") == spec["parameter"], "missing or non-linear dimension")
    if bound is not None:
        require(_same_dimension(app, bound, dimension) and _same_dimension(app, dimension, bound),
                "dimension identity changed")
    owner = read(dimension, "GetFeatureOwner")
    require(owner is not None and _same(app, feature, owner) and _same(app, owner, feature),
            "dimension owner mismatch")
    facts = _length_facts(doc, dimension, kind="length")
    full_name = facts["native_name"]
    _confirm_display(app, feature, dimension, full_name)
    active = plan["configuration"]
    require(full_name.split("@")[:2] == [spec["parameter"], spec["name"]]
            and facts["configuration"] == active
            and abs(facts["value"] - spec["value_mm" if after else "expected_mm"]) <= _TOLERANCE_MM,
            "unexpected dimension name, configuration or length")
    _require_writable(facts, _equation_control(doc, full_name), _boolean(dimension, "IsDesignTableDimension"),
                      post_mutation=after)
    values = [facts["value"] if name == active else _configured_length_mm(dimension, name)
              for name in plan["configurations"]]
    return dimension, values


def change(dimension, length, guard, result, trial):
    empty = _variant("empty", None)
    dimension._FlagAsMethod("SetSystemValue3")
    guard()
    if trial:
        result["copy_attempted"] = True
    else:
        result.update(attempted=True, may_have_changed=True)
    status = native_call("experiment", "SetSystemValue3",
                         lambda: dimension.SetSystemValue3(length/1000, _CURRENT_CONFIGURATION, empty))
    require(type(status) is int, "unreadable dimension setter status")
    result["native_status"] = status
    require(status == 0, "native driving length rejected")
    result["completed"].append("SetSystemValue3")


def check_scope(plan, before, after):
    active = plan["configurations"].index(plan["configuration"])
    for i, original in enumerate(before):
        require(i == active or after[i] == original, "non-target configuration dimension changed")


def solid(app, doc, stamp):
    """Retain a detached kernel copy, never the trial document or its live body."""
    _, census, masses, check = _source(app, doc, stamp)
    require(len(census) == 1, "driving length trial requires a single solid")
    copies, measured = _copies(census, masses, None, None)
    check()
    return copies[0], measured[0]


def confirm_temporary(shape):
    body, mass = shape
    _verify(_mass(body, True), mass)


def compare_solid(app, doc, stamp, shape):
    """Check both differences against the actual trial geometry in the same frame."""
    trial, expected = shape
    actual, observed = solid(app, doc, stamp)
    confirm_temporary(shape)
    _verify(observed, expected)
    modeler = read(app, "GetModeler")
    modeler._FlagAsMethod("CheckInterferenceBetweenTwoBodies")
    pieces = _intersections(modeler, trial, actual)
    shared = math.fsum(piece["volume_mm3"] for piece in pieces)
    require(pieces and math.isfinite(shared), "missing trial intersection")
    difference = max(abs(row["volume_mm3"] - shared) for row in (expected, observed))
    require(difference <= 1e-6, "applied geometry differs from trial")
    confirm_temporary(shape)
    _verify(_mass(actual, True), observed)
    return difference
