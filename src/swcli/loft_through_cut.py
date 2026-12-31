"""Request and receipt checks for a downstream cylindrical through cut."""
import math

from .loft_downstream import INDEX, NAME, PHASES, POINT, _object

TOL = 1e-6  # mm
CUT = "expected_downstream_through_cut"
CHECKS = "downstream_through_cut_checks"
RAW_TYPES = ("Cut", "ICE")
OPENINGS = dict(type="array", minItems=2, maxItems=2, uniqueItems=True, items=POINT)
POSITIVE = dict(type="number", exclusiveMinimum=0)
INPUT = _object(feature_name=NAME, feature_index=INDEX, diameter_mm=POSITIVE, opening_centers_mm=OPENINGS)
OUTPUT = dict(type="array", maxItems=4, items=_object(
    **INPUT["properties"], phase=dict(type="string", enum=list(PHASES)), configuration=NAME,
    raw_type=dict(type="string", enum=list(RAW_TYPES)), native_type=dict(type="string", const="Cut"),
    wall_area_mm2=POSITIVE, stamp=INDEX,
))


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


def check_geometry(row):
    diameter, span = row["diameter_mm"], math.dist(*row["opening_centers_mm"])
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


def check_reply(plan, rows, frame):
    if bool(plan) != bool(rows):
        raise ValueError("wrong downstream through-cut proof scope")
    if plan is None:
        return
    matches = [f for f in frame["features"] if f["name"] == plan["feature_name"]]
    if (len(matches) != 1 or matches[0]["index"] != plan["feature_index"]
            or matches[0]["kind"] != rows[-1]["raw_type"]
            or matches[0]["suppressed"] or matches[0]["rolled_back"]):
        raise ValueError("wrong downstream Cut in restored configuration")
    for row in rows:
        if row["raw_type"] not in RAW_TYPES or row["native_type"] != "Cut":
            raise ValueError("wrong downstream Cut native type proof")
        if (any(row[k] != plan[k] for k in ("feature_name", "feature_index"))
                or abs(row["diameter_mm"]-plan["diameter_mm"]) > TOL
                or any(math.dist(a, b) > TOL for a, b in zip(row["opening_centers_mm"], plan["opening_centers_mm"]))):
            raise ValueError("downstream through-cut geometry differs from plan")
