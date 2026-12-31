"""Request and receipt checks for a downstream cylindrical through cut."""
import math

from .loft_downstream import INDEX, NAME, PHASES, POINT, _object

TOL = 1e-6  # mm
CUT = "expected_downstream_through_cut"
CHECKS = "downstream_through_cut_checks"
RAW_TYPES = ("Cut", "ICE")
OPENINGS = dict(type="array", minItems=2, maxItems=2, uniqueItems=True, items=POINT)
POSITIVE = dict(type="number", exclusiveMinimum=0)
MOUTH_TYPES = ("chamfer", "fillet")
MOUTH_INPUT = _object(feature_name=NAME, feature_index=INDEX,
                      kind=dict(type="string", enum=list(MOUTH_TYPES)),
                      opening_index=dict(type="integer", enum=[0, 1]), size_mm=POSITIVE)
MOUTH_OUTPUT = _object(**MOUTH_INPUT["properties"],
                       raw_type=dict(type="string", enum=["ICE", "Chamfer", "Fillet"]),
                       native_type=dict(type="string", enum=["Chamfer", "Fillet"]),
                       inner_center_mm=POINT, outer_center_mm=POINT,
                       outer_radius_mm=POSITIVE, area_mm2=POSITIVE)
INPUT = _object(feature_name=NAME, feature_index=INDEX, diameter_mm=POSITIVE, opening_centers_mm=OPENINGS)
INPUT["properties"]["mouth"] = MOUTH_INPUT
OUTPUT = dict(type="array", maxItems=4, items=_object(
    **{k: INPUT["properties"][k] for k in INPUT["required"]},
    phase=dict(type="string", enum=list(PHASES)), configuration=NAME,
    raw_type=dict(type="string", enum=list(RAW_TYPES)), native_type=dict(type="string", const="Cut"),
    wall_area_mm2=POSITIVE, stamp=INDEX,
))
OUTPUT["items"]["properties"]["mouth"] = MOUTH_OUTPUT


def validate(plan, names):
    cut = plan[CUT]
    name = cut["feature_name"]
    pattern = plan.get("expected_downstream_pattern")
    if ("all_configurations" not in plan or not name.strip() or name.strip() != name or "\x00" in name
            or name.casefold() in {n.casefold() for n in names} or cut["feature_index"] <= plan["feature_index"]
            or pattern and (cut["feature_index"] == pattern["feature_index"]
                            or name.casefold() == pattern["feature_name"].casefold())):
        raise ValueError("require a distinct named through cut downstream of the dual-configuration loft")
    span = math.dist(*cut["opening_centers_mm"])
    if not math.isfinite(span) or span <= TOL or not math.isfinite(cut["diameter_mm"]):
        raise ValueError("invalid downstream through-cut dimensions")
    if "mouth" in cut:
        mouth = cut["mouth"]
        owner = mouth["feature_name"]
        if (owner.strip() != owner or "\x00" in owner or owner.casefold() in {n.casefold() for n in [*names, name]}
                or mouth["feature_index"] <= cut["feature_index"]
                or pattern and (mouth["feature_index"] == pattern["feature_index"]
                                or owner.casefold() == pattern["feature_name"].casefold())):
            raise ValueError("require a distinct mouth finish after the downstream through cut")
        if not TOL < mouth["size_mm"] < span-TOL:
            raise ValueError("invalid downstream mouth finish size")


def inner_center(openings, index, size):
    near, far = openings[index], openings[1-index]
    scale = size/math.dist(near, far)
    return [a+(b-a)*scale for a, b in zip(near, far)]


def _check_mouth_geometry(mouth, openings, radius):
    size = mouth["size_mm"]
    index = mouth["opening_index"]
    length = math.dist(*openings)
    native = mouth["kind"].capitalize()
    if (not TOL < size < length-TOL or mouth["native_type"] != native or mouth["raw_type"] not in ("ICE", native)
            or not all(math.isfinite(v) for v in (*mouth["inner_center_mm"], *mouth["outer_center_mm"],
                                                   mouth["outer_radius_mm"], mouth["area_mm2"]))):
        raise ValueError("invalid downstream mouth finish geometry")
    area = (math.tau*size*((radius+size)*math.pi/2-size) if mouth["kind"] == "fillet"
            else math.pi*(2*radius+size)*size*math.sqrt(2))
    if (math.dist(mouth["inner_center_mm"], inner_center(openings, index, size)) > TOL
            or math.dist(mouth["outer_center_mm"], openings[index]) > TOL
            or abs(mouth["outer_radius_mm"]-radius-size) > TOL
            or not math.isclose(mouth["area_mm2"], area, rel_tol=1e-8, abs_tol=1e-5)):
        raise ValueError("downstream mouth finish geometry differs")


def check_geometry(row):
    diameter, span = row["diameter_mm"], math.dist(*row["opening_centers_mm"])
    mouth = row.get("mouth")
    if mouth is not None:
        _check_mouth_geometry(mouth, row["opening_centers_mm"], diameter/2)
        span -= mouth["size_mm"]
    area = math.pi*diameter*span
    if (not all(math.isfinite(v) and v > 0 for v in (diameter, span, area, row["wall_area_mm2"]))
            or span <= TOL or not math.isclose(row["wall_area_mm2"], area, rel_tol=1e-8, abs_tol=1e-5)):
        raise ValueError("invalid downstream through-cut wall geometry")


def check_rows(rows, primary, peer, first, checks):
    if ([row["phase"] for row in rows] != list(PHASES)
            or [row["configuration"] for row in rows] != [peer, primary, peer, primary]
            or [row["stamp"] for row in rows] != [checks[0]["stamp_after"], first["stamp_before"],
                                                 checks[1]["stamp_after"], checks[2]["stamp_after"]]):
        raise ValueError("incomplete downstream through-cut configuration proof")
    for row in rows:
        check_geometry(row)
        if (any(row[key] != rows[0][key] for key in ("feature_name", "feature_index"))
                or abs(row["diameter_mm"]-rows[0]["diameter_mm"]) > TOL
                or any(math.dist(a, b) > TOL for a, b in zip(row["opening_centers_mm"], rows[0]["opening_centers_mm"]))):
            raise ValueError("downstream through-cut feature or geometry changed")
        mouth, initial = row.get("mouth"), rows[0].get("mouth")
        if (mouth is None) != (initial is None) or initial is not None and (
                any(mouth[k] != initial[k] for k in ("feature_name", "feature_index", "kind", "opening_index"))
                or abs(mouth["size_mm"]-initial["size_mm"]) > TOL):
            raise ValueError("downstream mouth finish changed between configuration phases")


def check_reply(plan, rows, frame):
    if bool(plan) != bool(rows):
        raise ValueError("wrong downstream through-cut proof scope")
    if plan is None:
        return
    _check_frame(frame, rows[-1], "Cut")
    finish = plan.get("mouth")
    if finish is not None and "mouth" in rows[-1]:
        _check_frame(frame, rows[-1]["mouth"], "mouth finish")
    for row in rows:
        if row["raw_type"] not in RAW_TYPES or row["native_type"] != "Cut":
            raise ValueError("wrong downstream Cut native type proof")
        if (any(row[k] != plan[k] for k in ("feature_name", "feature_index"))
                or abs(row["diameter_mm"]-plan["diameter_mm"]) > TOL
                or any(math.dist(a, b) > TOL for a, b in zip(row["opening_centers_mm"], plan["opening_centers_mm"]))):
            raise ValueError("downstream through-cut geometry differs from plan")
        mouth = row.get("mouth")
        if (mouth is None) != (finish is None) or finish is not None and (
                any(mouth[k] != finish[k] for k in ("feature_name", "feature_index", "kind", "opening_index"))
                or abs(mouth["size_mm"]-finish["size_mm"]) > TOL):
            raise ValueError("wrong downstream mouth finish proof")


def _check_frame(frame, row, label):
    matches = [feature for feature in frame["features"] if feature["name"] == row["feature_name"]]
    if (len(matches) != 1 or matches[0]["index"] != row["feature_index"]
            or matches[0]["kind"] != row["raw_type"] or matches[0]["suppressed"] or matches[0]["rolled_back"]):
        raise ValueError("wrong downstream " + label + " in restored configuration")
