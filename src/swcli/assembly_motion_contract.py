"""Public contract for sampled overlap on the unmoved X24 fixture."""
import math
import re

from .assembly_motion import _collect, validate_grid
from .entity_contracts import _object
from .sample_comparison import DOC, _array

OP = "assembly.scan-cylinders"
PROFILE = "x24-virtual-x-pivot-0-2-17-mm"
ANGLE = {"type": "number", "minimum": -3600, "maximum": 3600}
STAMP = {"type": "integer", "minimum": 0}
PARAMETERS = {
    "part_document_id": DOC, "part_update_stamp": STAMP,
    "angles_deg": _array(ANGLE, 1, 361),
    "transition_divisions": {"type": "integer", "minimum": 1, "maximum": 32},
}
INDEX = {"type": "integer", "minimum": 0, "maximum": 488}
BRACKET = {**_array(ANGLE, 2, 2), "type": ["array", "null"]}
SAMPLE = _object(dict(angle_deg=ANGLE, overlap_mm3={"type": "number", "minimum": 0},
                      piece_count={"type": "integer", "minimum": 0, "maximum": 256}))
RUN = _object(dict(first_index=INDEX, last_index=INDEX, peak_index=INDEX, entry_deg=BRACKET, exit_deg=BRACKET))
FIELDS = {
    **PARAMETERS, "profile": {"type": "string", "enum": [PROFILE]}, "assembly_update_stamp": STAMP,
    "samples": _array(SAMPLE, 1, 489), "hit_runs": _array(RUN, 0, 245),
    "first_hit_index": {**INDEX, "type": ["integer", "null"]},
    "peak_index": {**INDEX, "type": ["integer", "null"]},
    "added_sample_count": {"type": "integer", "minimum": 0, "maximum": 128},
}


def validate_request(params, document_id, stamp):
    if (not isinstance(document_id, str) or not re.fullmatch(DOC["pattern"], document_id)
            or document_id == params["part_document_id"] or type(stamp) is not int or stamp < 0
            or type(params["part_update_stamp"]) is not int):
        raise ValueError("distinct assembly and part IDs with current stamps required")
    validate_grid(params["angles_deg"], params.get("transition_divisions", 1))


def validate_result(result):
    if not result["ok"]:
        if set(result).intersection(FIELDS):
            raise ValueError("failed scan must not report samples or conclusions")
        return
    doc = result["document"]
    validate_request(result, doc["document_id"], doc["update_stamp"])
    if (doc["type"] != 2 or doc["modified"] or not doc["active"]
            or doc["update_stamp"] != result["assembly_update_stamp"]):
        raise ValueError("inconsistent assembly state")
    by_angle = {}
    for row in result["samples"]:
        volume = row["overlap_mm3"]
        if (not math.isfinite(volume) or volume > 160*math.pi*(1+2e-9)
                or bool(row["piece_count"]) != (volume > 0)):
            raise ValueError("inconsistent cylinder intersection")
        by_angle[row["angle_deg"]] = row
    expected = _collect(result["angles_deg"], result["transition_divisions"], by_angle.__getitem__)
    if any(result[key] != value for key, value in expected.items()):
        raise ValueError("inconsistent motion grid, brackets or peaks")
