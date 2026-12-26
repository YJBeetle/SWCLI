"""Bounded deselection proof for local segment wrappers returned by AddRelation."""

from ..sketch_constraints import require
from .windows import _com_value as read
from .windows_segment_edit import _canonical, _live


def _identity(app, first, second):
    require(first is not None and second is not None, "missing native selection object")
    a, b = app.IsSame(first, second), app.IsSame(second, first)
    require(type(a) is type(b) is int and a == b and a in (0, 1),
            f"unsupported or asymmetric IsSame=({a!r},{b!r})")
    return a


def bind_inputs(app, doc, profile, selected):
    """Capture input references while the sketch is idle inside the owned edit."""
    ext = read(doc, "Extension")
    refs = {}
    for (owner, code, key), obj in selected.items():
        require(owner == 0, "unexpected external constraint input")
        if code != 2:
            refs[key], _ = _canonical(app, ext, profile.sketch, obj, key, profile.rows[key])
    return refs


def verify_selected(app, doc, profile, identity, selected, original, refs):
    """Direct identity or a strict round trip for a verified same-sketch relation."""
    if _identity(app, selected, original):
        return
    owner, code, key = identity
    require(owner == 0 and code in (3, 4) and refs and key in refs,
            "IsSame=(0,0) without a verified local segment binding")
    ext = read(doc, "Extension")
    row = profile.rows[key]
    # Validate the entire census, including unique local keys, sketch ownership,
    # trim and construction flags. All input references must still resolve to
    # their original role in this census, irrespective of enumeration order.
    live = _live(app, ext, profile.sketch, profile.rows, dict(refs))
    for label, obj in (("input", original), ("selection", selected)):
        _, resolved = _canonical(app, ext, profile.sketch, obj, key, row)
        for other, current in live.items():
            require(_identity(app, resolved, current) == int(other == key),
                    f"{label} reference did not resolve uniquely to the bound segment")
    getters = [name for role, name in (("start_mm", "GetStartPoint2"), ("end_mm", "GetEndPoint2"),
                                      ("center_mm", "GetCenterPoint2")) if role in row["geometry"]]
    require(bool(getters), "missing segment points")
    for first in getters:
        for second in getters:
            require(_identity(app, read(selected, first), read(original, second)) == int(first == second),
                    "input and selection point identities disagree")
