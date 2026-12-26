"""Read-only evidence for a rejected pierce. Never used to approve a relation."""

import json
import math

from .windows import _com_value as read, _dispatch
from .windows_assembly_target_observation import OfficialInterfaces


def _failure(exc):
    return f"{type(exc).__name__}:{getattr(exc, 'hresult', '?')}"


def _try(call):
    try:
        return call()
    except Exception as exc:
        return _failure(exc)


def _coordinates(point):
    values = tuple(read(point, name) for name in "XYZ")
    if not all(type(v) in (float, int) and math.isfinite(v) for v in values):
        raise ValueError("point coordinates unavailable")
    return values


def observe(profiles, relation, definitions, inputs):
    """Inspect both arrays independently, including unsupported and null entries."""
    app = profiles[0].app
    point, line = inputs
    interfaces = _try(lambda: OfficialInterfaces(app))

    def compare(a, b):
        if a is None or b is None:
            return None
        return [_try(lambda: app.IsSame(a, b)), _try(lambda: app.IsSame(b, a))]

    def item(raw):
        if raw is None:
            return None
        obj = _dispatch(raw)
        row = dict(native=_try(lambda: obj._oleobj_.GetTypeInfo().GetDocumentation(-1)[0]),
                   inputs=[compare(obj, point), compare(obj, line)])
        owner = _try(lambda: read(obj, "GetSketch"))
        row["owners"] = owner if isinstance(owner, str) else [compare(owner, p.sketch) for p in profiles]
        row["id"] = _try(lambda: tuple(read(obj, "GetID")))
        if isinstance(interfaces, str):
            return row
        for name in ("ISketchPoint", "ISketchSegment", "ISketchLine"):
            bound = _try(lambda: interfaces.bind_dispatch(obj, name))
            if isinstance(bound, str):
                row[name] = bound
            elif name == "ISketchPoint":
                row[name] = {"xyz_m": _try(lambda: _coordinates(bound)), "type": _try(lambda: read(bound, "Type"))}
            elif name == "ISketchSegment":
                row[name] = {"kind": _try(lambda: read(bound, "GetType")),
                             "construction": _try(lambda: read(bound, "ConstructionGeometry"))}
            else:
                def endpoints():
                    names = ("GetStartPoint2", "GetEndPoint2")
                    return [[compare(read(bound, k), read(line, ref)) for ref in names] for k in names]
                row[name] = {"ordered_endpoints": _try(endpoints)}
        return row

    def inspect(group):
        if not isinstance(group, (tuple, list)) or len(group) != 2:
            return group if isinstance(group, str) else "not two members"
        return [_try(lambda: item(raw)) for raw in group]

    details = {"GetDefinitionEntities2": inspect(definitions),
               "GetEntities": inspect(_try(lambda: read(relation, "GetEntities")))}
    if isinstance(interfaces, str):
        details["interfaces"] = interfaces
    return json.dumps(details, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
