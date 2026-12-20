"""Replay independent native mixed contour sessions."""
import math
from pathlib import Path
import sys

from check_parametric_diagnostics import records, require
from swcli.result_schemas import validate_operation_result


def verify_solid(folder, source):
    writer, events = records(folder, "mixedsolid01",
        "c7dba2f6d4a38e7d28ae727e752ec819bde150902efbfd3121d3170614506dfd", 0)
    reader, reopened = records(folder, "mixedreopen01",
        "66f6d4ab6d171df56175b1aecdff8f294e0057c96e3b92916d21ec55ea332672", 0)
    key = "6c598d87319674f2e4824a69b2eeb3be6ec41e669ae31b36037515f903bbbcfb"
    require(writer != reader and events[-1] == reopened[-1] == {"complete": True}
            and dict(closed=key, source=source) in events and dict(closed=key, source=key) in reopened,
            "mixed solid lifecycle")
    save, = [e["saved"] for e in events if "saved" in e]
    require(save["api_saved"] and save["save_errors"] == save["save_warnings"] == 0
            and not save["document_after"]["modified"], "solid save")
    mode, = [e["opened"]["open_mode"] for e in reopened if "opened" in e]
    require(mode["actual_read_only"] and mode["actual"] == "resolved" and not mode["view_only"]
            and dict(stamp=269, final=269, dirty=False) in reopened, "solid reader state")
    top, right, boss, front, cut = [e["raw"] for e in events if "raw" in e]
    for result, action in ((boss, "feature.extrude"), (cut, "feature.cut-extrude")):
        validate_operation_result(action, result)
        require(result["ok"] and result["rebuilt"] and result["diagnostics"]["healthy"], "feature health")
    require(cut["sketch_id"] == front["sketch"]["sketch_id"], "wrong cut sketch")
    rows = [e for e in reopened if "plane" in e]
    require(len(rows) == 3, "missing plane")
    for plane, result, row in zip(("top", "right", "front"), (top, right, front), rows):
        require(result["plane"] == row["plane"] == plane and row["name"] == result["sketch"]["name"]
                and result["dimensions"]["segments"][1]["kind"] == "arc3"
                and result["model_to_sketch_transform"] == row["transform"], "sketch frame")
        validate_operation_result("sketch.contour", result)
        validate_operation_result("sketch.contour", dict(result, geometry_verification=row["proof"]))
    before, middle, end = [e["values"] for e in events if "stage" in e]
    require(before == [[6, 180]] and middle[:1] == end[:1] == before and len(middle) == len(end) == 2
            and middle[1][0] == 8 and end[1][0] == 11 and dict(values=end) in reopened
            and abs(middle[1][1] - (4000 - 125*math.pi)) < 1e-4
            and abs(end[1][1] - (4000 - 143*math.pi)) < 1e-4, "invalid solid metrics")


def verify_holes(folder, source):
    writer, events = records(folder, "multiloop01",
        "fc3c0fee9ed53f102e2b8303504cfdfd8f6968e5fc5e8d2de2427af2acfbab38", 0)
    reader, reopened = records(folder, "multiread01",
        "df92dcaef9372eee944c41585909f866198db4791f4c9f3a982f200aa624b9f4", 0)
    key = "f92497aa6a533822907e73e9b715c00af1d2d8337ea5eda8623436e07416e3fa"
    require(writer != reader and events[-1] == reopened[-1] == {"complete": True}
            and dict(closed=key, source=source) in events and dict(closed=key, source=key) in reopened,
            "four-hole lifecycle")
    save, = [e["saved"] for e in events if "saved" in e]
    mode, = [e["opened"]["open_mode"] for e in reopened if "opened" in e]
    require(save["api_saved"] and save["save_errors"] == save["save_warnings"] == 0
            and not save["document_after"]["modified"] and mode["actual_read_only"]
            and mode["actual"] == "resolved" and not mode["view_only"]
            and dict(stamp=267, final=267, dirty=False) in reopened, "save or read-only state")
    sketch, boss = [e["raw"] for e in events if "raw" in e]
    proof, = [e["proof"] for e in reopened if "proof" in e]
    validate_operation_result("sketch.contour", sketch)
    validate_operation_result("sketch.contour", dict(sketch, geometry_verification=proof))
    validate_operation_result("feature.extrude", boss)
    require(sketch["ok"] and len(proof["holes"]) == 4 and boss["ok"] and boss["rebuilt"]
            and boss["diagnostics"]["healthy"] and boss["sketch_id"] == sketch["sketch"]["sketch_id"],
            "four-hole sketch or extrusion")
    for rows in (events, reopened):
        values, = [e["values"] for e in rows if "values" in e]
        cylinders, = [e["cylinders"] for e in rows if "cylinders" in e]
        require(len(values) == 2 and values[0] == [6, 180] and values[1][0] == 12
                and abs(values[1][1] - (4000 - 215 * math.pi)) < 1e-4 and len(cylinders) == 5,
                "four-hole body")
        for x in (34, 46):
            for y in (34, 42):
                require(sum(math.dist((x, y), (p[0]*1000, p[1]*1000)) < 1e-6 and abs(abs(p[5])-1) < 1e-9
                            and abs(p[6]*1000-1.5) < 1e-6 and abs(area-30*math.pi) < 1e-5
                            for p, area in cylinders) == 1, "missing through cylinder")


def verify(folder):
    writer, created = records(folder, "mixedwrite01",
        "8d2f279f0ec96c93a272752283f265ae061e8351d251397d9a188b541cafdaf9", 0)
    reader, read = records(folder, "mixedread01",
        "7917b3342b883af1d1196800f68e1ba2b3a02ab9496beac856909684e67ff593", 0)
    key = "93fc073d8205111fc7d3dcbcadc3398f6cedc38590190079bbee07b1be52b66f"
    require(writer != reader and created[-1] == read[-1] == {"complete": True}, "independent sessions")
    save, = [e["saved"] for e in created if "saved" in e]
    require(save["api_saved"] and save["save_errors"] == save["save_warnings"] == 0
            and not save["document_after"]["modified"], "save failed")
    require(dict(source="c562da6734bdf7c1d61224a31a406dd1af888d09fe1edc9bab46308e128cc1c1",
                 closed=key) in created and dict(source=key, closed=key) in read, "file changed")
    mode, = [e["opened"]["open_mode"] for e in read if "opened" in e]
    require(mode["actual_read_only"] and mode["actual"] == "resolved" and not mode["view_only"]
            and dict(stamp=265, final=265, dirty=False) in read, "not clean read-only")
    results = [e["raw"] for e in created if "raw" in e]
    proofs = [e for e in read if "proof" in e]
    require(len(results) == len(proofs) == 2, "missing sketch")
    for result, row, size, area in zip(results, proofs, (6, 2), (400 - 12.5*math.pi, 12.5*math.pi)):
        validate_operation_result("sketch.contour", result)
        dims = result["dimensions"]
        require(result["ok"] and dims["profile"] == "mixed" and len(dims["segments"]) == size
                and math.isclose(dims["signed_area_mm2"], area)
                and result["sketch"]["name"] == row["name"], "wrong sketch")
        validate_operation_result("sketch.contour", dict(result, geometry_verification=row["proof"]))
    verify_solid(folder, key)
    verify_holes(folder, key)
    print("Mixed contours, standard planes, boss, cut and four holes verified.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
