"""Bidirectional point-to-face checks on explicitly selected part regions."""
import math
import re

from .entity_contracts import _object

OP = "entity.compare-samples"
OPERATIONS = (OP,)
FACE = {"type": "string", "pattern": "^e-[a-z0-9]{6}$", "maxLength": 8}
DOC = {"type": "string", "pattern": "^d-[a-z0-9]{6}$", "maxLength": 8}
MM = {"type": "number", "minimum": 0}
COUNT = {"type": "integer", "minimum": 1, "maximum": 32}


def _array(items, minimum=1, maximum=32):
    return {"type": "array", "items": items, "minItems": minimum, "maxItems": maximum}


XYZ = _array({"type": "number"}, 3, 3)
POINTS = _array(_array({"type": "number", "minimum": -1e6, "maximum": 1e6}, 3, 3))
IDS = {**_array(FACE), "uniqueItems": True}
LIMIT = {"type": "number", "minimum": 1e-6, "maximum": 1e6}
PARAMETERS = {
    "other_document_id": DOC, "other_update_stamp": {"type": "integer", "minimum": 0},
    "face_ids": IDS, "other_face_ids": IDS, "points_mm": POINTS, "other_points_mm": POINTS,
    "tolerance_mm": LIMIT, "match_limit_mm": LIMIT,
}


PAIRING = {"pair_by_index": {"type": "boolean"}, "report_pairs": {"type": "boolean"}}
COVERAGE_OPTION = {"analyze_coverage": {"type": "boolean"}}
LINKS = _array(_object({
    "face_id": FACE, "matched_face_ids": _array(FACE, 0),
    "status": {"enum": ["one-to-one", "one-to-many", "many-to-one", "unmatched", "unknown"]},
}))
COVERAGE = {"coverage": _object({"forward": LINKS, "reverse": LINKS})}


def validate_request(params, document_id, stamp):
    if params.get("report_pairs") and not params.get("pair_by_index"):
        raise ValueError("report_pairs requires pair_by_index")
    if params.get("pair_by_index"):
        if params.get("analyze_coverage"):
            raise ValueError("coverage requires unrestricted target search")
        if len(params["face_ids"]) != len(params["other_face_ids"]):
            raise ValueError("paired comparison requires equal face counts")
    if (type(document_id) is not str or not re.fullmatch(DOC["pattern"], document_id)
            or type(stamp) is not int or stamp < 0 or document_id == params["other_document_id"]):
        raise ValueError("two distinct live document IDs and current update stamps are required")
    ids = params["face_ids"] + params["other_face_ids"]
    if len(ids) != len(set(ids)):
        raise ValueError("each selected face ID must be distinct")
    if params["match_limit_mm"] < params["tolerance_mm"]:
        raise ValueError("match limit must cover the tolerance")


ROW = _object({
    "input_mm": XYZ, "source_mm": XYZ, "target_mm": XYZ, "source_face_id": FACE, "target_face_id": FACE,
    "source_ties": COUNT, "target_ties": COUNT, "distance_mm": MM,
    "status": {"enum": ["off-source", "ambiguous", "outside-limit", "exceeded", "within"]},
})
DIRECTION = _object({
    "samples": _array(ROW), "uncovered_face_ids": _array(FACE, 0),
    "status": {"enum": ["unknown", "exceeded", "within"]},
})
DIRECTION["properties"].update(max_mm=MM, rms_mm=MM, peak_index={"type": "integer", "minimum": 0, "maximum": 31})
FIELDS = {
    "other_document_id": DOC, "other_update_stamp": PARAMETERS["other_update_stamp"],
    "configuration": {"type": "string", "minLength": 1},
    "other_configuration": {"type": "string", "minLength": 1},
    "face_ids": IDS, "other_face_ids": IDS, "tolerance_mm": LIMIT, "match_limit_mm": LIMIT,
    "coordinate_system": {"const": "part-model"}, "forward": DIRECTION, "reverse": DIRECTION,
    "status": {"enum": ["unknown", "exceeded", "within"]},
}


PAIR_DIRECTION = _object({
    "sample_count": {"type": "integer", "minimum": 0, "maximum": 32},
    "status": DIRECTION["properties"]["status"],
})
for key in ("max_mm", "rms_mm", "peak_index"):
    PAIR_DIRECTION["properties"][key] = DIRECTION["properties"][key]
PAIR_REPORT = {"pairs": _array(_object({
    "face_id": FACE, "other_face_id": FACE, "status": DIRECTION["properties"]["status"],
    "forward": PAIR_DIRECTION, "reverse": PAIR_DIRECTION,
}))}


def classify(row, tolerance, limit):
    if math.dist(row["input_mm"], row["source_mm"]) > 1e-6:
        return "off-source"
    if row["source_ties"] != 1 or row["target_ties"] != 1:
        return "ambiguous"
    if row["distance_mm"] > limit:
        return "outside-limit"
    return "exceeded" if row["distance_mm"] > tolerance else "within"


def summarize(rows, ids):
    covered = {r["source_face_id"] for r in rows if r["status"] in ("within", "exceeded")}
    missing = [token for token in ids if token not in covered]
    if missing or any(r["status"] not in ("within", "exceeded") for r in rows):
        return dict(status="unknown", uncovered_face_ids=missing)
    distances = [r["distance_mm"] for r in rows]
    peak = max(distances)
    return dict(status="exceeded" if any(r["status"] == "exceeded" for r in rows) else "within",
                uncovered_face_ids=[], max_mm=peak, peak_index=distances.index(peak),
                rms_mm=math.hypot(*distances) / math.sqrt(len(rows)))


def verdict(forward, reverse):
    states = {forward["status"], reverse["status"]}
    return "unknown" if "unknown" in states else "exceeded" if "exceeded" in states else "within"


def pair_report(forward, reverse, left, right):
    """Group existing samples by source. Keep peak indices in the original direction array."""
    def group(section, ids):
        groups = {token: [] for token in ids}
        for index, row in enumerate(section["samples"]):
            groups[row["source_face_id"]].append((index, row))
        for token, items in groups.items():
            summary = summarize([row for _, row in items], [token])
            del summary["uncovered_face_ids"]
            if "peak_index" in summary:
                summary["peak_index"] = items[summary["peak_index"]][0]
            yield dict(sample_count=len(items), **summary)

    return [dict(face_id=a, other_face_id=b, forward=f, reverse=r, status=verdict(f, r))
            for a, b, f, r in zip(left, right, group(forward, left), group(reverse, right))]


def coverage(forward, reverse, left, right):
    """Report reciprocal sampled links only. These are not persistent identities."""
    def observations(section, ids):
        groups = {token: [] for token in ids}
        for row in section["samples"]:
            groups[row["source_face_id"]].append(row)
        links, outside, incomplete = {}, set(), set()
        for token, rows in groups.items():
            links[token] = {r["target_face_id"] for r in rows if r["status"] in ("within", "exceeded")}
            if rows and all(r["status"] == "outside-limit" for r in rows):
                outside.add(token)
            elif not rows or any(r["status"] not in ("within", "exceeded") for r in rows):
                incomplete.add(token)
        return links, outside, incomplete

    a, a_out, a_partial = observations(forward, left)
    b, b_out, b_partial = observations(reverse, right)
    links = {**a, **b}  # The request requires globally distinct IDs.
    incoming = {token: set() for token in links}
    for source, targets in links.items():
        for target in targets:
            incoming[target].add(source)

    # Only classify complete reciprocal stars. A partial or conflicting
    # spoke makes the entire proposed split/merge uncertain.
    partial = a_partial | b_partial
    outside = a_out | b_out
    statuses = {t: "unmatched" if t in outside and not incoming[t] else "unknown" for t in links}
    for center, spokes in links.items():
        if not spokes or center in partial or incoming[center] != spokes:
            continue
        if any(t in partial or links[t] != {center} or incoming[t] != {center} for t in spokes):
            continue
        statuses[center] = "one-to-many" if len(spokes) > 1 else "one-to-one"
        for t in spokes:
            statuses[t] = "many-to-one" if len(spokes) > 1 else "one-to-one"

    def describe(source, target):
        return [dict(face_id=t, matched_face_ids=[x for x in target if x in links[t]], status=statuses[t])
                for t in source]

    return dict(forward=describe(left, right), reverse=describe(right, left))


def _check_summary(actual, expected):
    if actual.keys() != expected.keys():
        raise ValueError("incomplete comparison metrics")
    for field, value in expected.items():
        if field in ("max_mm", "rms_mm"):
            if not math.isclose(value, actual[field], abs_tol=1e-10, rel_tol=1e-12):
                raise ValueError("inconsistent comparison distance")
        elif actual[field] != value:
            raise ValueError("inconsistent comparison summary")


def validate_result(result):
    if not result["ok"]:
        if (FIELDS.keys() | PAIRING.keys() | PAIR_REPORT.keys() | COVERAGE.keys() | COVERAGE_OPTION.keys()) & result.keys():
            raise ValueError("partial comparison published")
        return
    doc = result["document"]
    validate_request(result, doc["document_id"], doc["update_stamp"])
    if doc["type"] != 1:
        raise ValueError("expected a part")
    left, right = result["face_ids"], result["other_face_ids"]
    for key, source, target in (("forward", left, right), ("reverse", right, left)):
        pairs = dict(zip(source, target)) if result.get("pair_by_index") else None
        section = result[key]
        for row in section["samples"]:
            if (row["source_face_id"] not in source or row["target_face_id"] not in target
                    or (pairs and (pairs[row["source_face_id"]] != row["target_face_id"]
                                   or row["target_ties"] != 1))
                    or row["source_ties"] > len(source) or row["target_ties"] > len(target)
                    or not math.isclose(row["distance_mm"], math.dist(row["source_mm"], row["target_mm"]),
                                        abs_tol=1e-10, rel_tol=1e-12)
                    or row["status"] != classify(row, result["tolerance_mm"], result["match_limit_mm"])):
                raise ValueError("invalid correspondence")
        _check_summary({k: v for k, v in section.items() if k != "samples"}, summarize(section["samples"], source))
    if result.get("report_pairs"):
        expected = pair_report(result["forward"], result["reverse"], left, right)
        actual = result.get("pairs", [])
        if len(actual) != len(expected):
            raise ValueError("incomplete paired face report")
        for row, reference in zip(actual, expected):
            if any(row[k] != reference[k] for k in ("face_id", "other_face_id", "status")):
                raise ValueError("inconsistent paired face report")
            for direction in ("forward", "reverse"):
                _check_summary(row[direction], reference[direction])
    elif "pairs" in result:
        raise ValueError("unexpected paired face report")
    if result.get("analyze_coverage"):
        if result.get("coverage") != coverage(result["forward"], result["reverse"], left, right):
            raise ValueError("inconsistent sampled face coverage")
    elif "coverage" in result:
        raise ValueError("unexpected coverage")
    if result["status"] != verdict(result["forward"], result["reverse"]):
        raise ValueError("inconsistent comparison verdict")


def validate_reply(name, response, request):
    """Bind both ordered sample populations, regions and thresholds to this request."""
    from jsonschema import Draft202012Validator
    from .protocol import load_schema
    from .result_schemas import validate_operation_result

    Draft202012Validator(load_schema("response")).validate(response)
    if response["request_id"] != request["request_id"]:
        raise ValueError("sample comparison request ID mismatch")
    if "result" not in response:
        return
    result = response["result"]
    validate_operation_result(name, result)
    if result["ok"] is not response["success"] or result.get("session_id") != request["session_id"]:
        raise ValueError("sample comparison status or session mismatch")
    if not result["ok"]:
        return
    params = request["parameters"]
    doc = result["document"]
    if (doc["document_id"] != request["document_id"]
            or doc["update_stamp"] != request["expected_update_stamp"]
            or any(result[k] != params[k] for k in PARAMETERS if k not in ("points_mm", "other_points_mm"))
            or any(result.get(k, False) != params.get(k, False) for k in (*PAIRING, *COVERAGE_OPTION))):
        raise ValueError("sample comparison context or options differ from request")
    for direction, key in (("forward", "points_mm"), ("reverse", "other_points_mm")):
        if [row["input_mm"] for row in result[direction]["samples"]] != params[key]:
            raise ValueError(f"{direction} sample inputs differ from request")
