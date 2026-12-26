"""Sketch-local 2D segment snapshots, including open and construction geometry."""
from .windows import _com_value as read
from .windows_sketch_references import _digest, _key, SketchElementStale


def signature(row):
    return row["geometry"], row["construction"], row.get("rotation"), row.get("length_mm")


def attach_segment_references(app, sketch, segments, result, scope, requested=None):
    rows = result["segments"]
    if (result["editing"] or read(sketch, "Is3D") is not False or not result["geometry_complete"]
            or len(segments) != len(rows) or not 1 <= len(rows) <= 256):
        raise ValueError("expected 1-256 planar lines, arcs or circles outside sketch edit")
    indexed = {}
    for obj, row in zip(segments, rows):
        key = _key(app, sketch, obj)
        if key in indexed or type(key[0]) is not int or key[0] != row["type_code"]:
            raise ValueError("missing or duplicate native segment key")
        indexed[key] = row
    snapshot = _digest(["segments", scope, result["model_to_sketch_transform"],
                        sorted((k, signature(row)) for k, row in indexed.items())])
    issued = set()
    for key, row in indexed.items():
        refs = {role: "se-" + _digest([snapshot, role, key])
                for role in ("segment", "start", "end", "center")
                if role == "segment" or role + "_mm" in row["geometry"]}
        if issued.intersection(refs.values()) or len(set(refs.values())) != len(refs):
            raise ValueError("ambiguous segment reference")
        issued.update(refs.values())
        row["references"] = refs
    if requested is not None:
        if requested not in issued:
            raise SketchElementStale("element is absent from this segment snapshot; inspect again")
        result["matched_element_id"] = requested
    result["segment_references"] = True
    return indexed
