"""Private Windows comparison of assembly hole or fillet center mark defaults."""

from functools import partial
from math import dist, isclose, pi, sqrt
from pathlib import Path
import importlib.util

from swcli.hosts.windows import _com_value, _dispatch
from swcli.hosts.windows_edge_geometry import observe_edge_geometry
from swcli.hosts.windows_feature_inspection import _types
from swcli.hosts.windows_measurements import measure_part_windows
from swcli.hosts.windows_sketches import create_circle_sketch_windows_with_handle


_path = Path(__file__).with_name("verify-detailing-assembly-slot-autoinsert.py")
_spec = importlib.util.spec_from_file_location(_path.stem, _path)
assembly = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(assembly)
part = assembly.part_probe
cut = part.cut_harness
fillet = assembly.load("verify-fillet-calibration.py")
require, call = part.require, part.call


def prepare_hole(app, document, constants, record, engine, handle_step, step):
    sketch = handle_step("create_native_hole_sketch", lambda: create_circle_sketch_windows_with_handle(
        app=app, document=document, plane="front", radius_mm=3))

    def make_hole():
        feature = cut.create_cut(document, sketch, constants, False, call, engine.report)
        displayed, underlying = _types(feature)
        record["cut_types"] = dict(displayed=displayed, underlying=underlying)
        require(underlying == "Cut", "native hole fixture is not a cut")
        require(call("IModelDoc2.EditRebuild3.hole", lambda: _com_value(document, "EditRebuild3")) is True,
                "native hole fixture failed rebuild")
        cut.observe(document, feature, constants, False, call, record.setdefault("cut_definition", {}))
        measured = part.check_ok(measure_part_windows(document=document), "measure native through hole")
        record["geometry"] = cut.verify_geometry(measured["metrics"], 10, cut=True)
        return True

    step("create_and_verify_hole", make_hole)


def prepare_fillet(app, document, constants, record, engine, handle_step, step):
    import pythoncom
    import win32com.client as client

    def make_fillet():
        evidence = record["fillet"] = {"cleanup_errors": []}
        # Keep harness boundaries distinct from the nested COM member trace.
        fillet.calibrate(app, document, constants, client, pythoncom,
                         lambda api, function: call("fillet-fixture." + api, function), evidence)
        return True

    step("create_and_verify_fillet", make_fillet)


def close_to(actual, expected):
    return type(actual) in (int, float) and isclose(actual, expected, rel_tol=0, abs_tol=1e-5)


def rim_identity(kind, geometry, native_length_m):
    circle = geometry["curve_geometry"]["circle"]
    x, y, z = circle["center_mm"]
    ax, ay, az = circle["axis_direction"]
    radius = 3 if kind == "hole" else 2
    target_xy = (0, 0) if kind == "hole" else (18, 13)
    parameters = geometry["parameter_data"]
    a, b = parameters["start_point_mm"], parameters["end_point_mm"]
    sweep = 2 * pi if kind == "hole" else pi / 2
    chord = 0 if kind == "hole" else radius * sqrt(2)
    level = next((label for label, mm in (("base", 0), ("top", 10), ("bottom", -10))
                  if close_to(z, mm)), None)
    if (level is not None and close_to(abs(x), target_xy[0]) and close_to(abs(y), target_xy[1])
            and close_to(ax, 0) and close_to(ay, 0) and close_to(abs(az), 1)
            and close_to(circle["radius_mm"], radius)
            and close_to(parameters["u_max_native"] - parameters["u_min_native"], sweep)
            and close_to(native_length_m * 1000, radius * sweep)
            and all(close_to(point[2], z) and close_to(dist(point, (x, y, z)), radius) for point in (a, b))
            and close_to(dist(a, b), chord)):
        return kind + "-" + level
    return None


def check_rims(kind, rims):
    require(set(rims) in ({kind + "-base", kind + "-top"}, {kind + "-base", kind + "-bottom"}),
            "expected a native feature rim on each side of the box")
    for label, raw in rims.items():
        require(rim_identity(kind, raw["geometry"], raw["native_edge_length_m"]) == label,
                "native trimmed edge geometry differs for " + label)
    centers = [raw["geometry"]["curve_geometry"]["circle"]["center_mm"] for raw in rims.values()]
    first, second = centers
    require(all(close_to(x, y) for x, y in zip(first[:2], second[:2])),
            "native feature rims do not share an axis")


def read_rims(document, *, kind):
    bodies = document.GetBodies2(0, False) or ()
    require(len(bodies) == 1, "fixture requires one native solid")
    edges = {}
    for edge in map(_dispatch, _com_value(_dispatch(bodies[0]), "GetEdges")):
        curve = _com_value(edge, "GetCurve")
        if curve is None or _com_value(curve, "IsCircle") is not True:
            continue
        geometry = observe_edge_geometry(edge)
        parameters = geometry["parameter_data"]
        length = call("ICurve.GetLength3", lambda: curve.GetLength3(
            parameters["u_min_native"], parameters["u_max_native"]))
        label = rim_identity(kind, geometry, length)
        raw = {"geometry": geometry, "native_edge_length_m": length}
        require(label is not None and label not in edges, "unrecognized or repeated native feature rim: " + str(raw))
        edges[label] = edge, raw
    check_rims(kind, {key: raw for key, (_, raw) in edges.items()})
    return edges


def check_hole(record):
    require(record["cut_types"]["underlying"] == "Cut" and record["cut_definition"]["end_condition"] == 1,
            "evidence does not contain a native through-all cut")
    require(cut.verify_geometry(record["geometry"]["metrics"], 10, cut=True) == record["geometry"],
            "retained hole geometry proof changed")
    check_rims("hole", record["rim_arcs"])


def check_fillet(record):
    evidence = record["fillet"]
    geometry = evidence["geometry"]
    require(evidence["feature"]["kind"] == "Fillet" and not evidence["cleanup_errors"]
            and evidence["readback"] == dict(edge_count=1, radius_m=0.002, profile=0, tangent_propagation=False)
            and evidence["target"]["length_mm"] == 10 and bool(evidence["target"]["persistent_reference"]),
            "evidence does not contain the native fillet definition and target")
    start, end = (evidence["target"][key] for key in ("start_m", "end_m"))
    require(all(close_to(abs(point[0]) * 1000, 20) and close_to(abs(point[1]) * 1000, 15)
                for point in (start, end))
            and all(close_to(a * 1000, b * 1000) for a, b in zip(start[:2], end[:2]))
            and close_to(abs(start[2] - end[2]) * 1000, 10),
            "fillet target does not follow a real thickness edge in the front frame")
    require(fillet.verify_geometry(geometry["before_mm3"], geometry["after_mm3"], geometry["body_count"], 10)
            == geometry, "retained fillet geometry proof changed")
    check_rims("fillet", record["rim_arcs"])


HOLE = assembly.AssemblyProbe(
    "hole", "auto_center_marks.assembly_holes", 447, "through-hole", assembly.REFERENCES,
    prepare_hole, partial(read_rims, kind="hole"), check_hole,
    {"ISketchManager.CreateSketchSlot": 0, "IModelDoc2.EditRebuild3.hole": 1},
)
FILLET = assembly.AssemblyProbe(
    "fillet", "auto_center_marks.assembly_fillets", 448, "corner-edge-fillet",
    {**assembly.REFERENCES, "swFmFillet": 1, "swConstRadiusFillet": 0, "swFeatureFilletCircular": 0},
    prepare_fillet, partial(read_rims, kind="fillet"), check_fillet,
    {"ISketchManager.CreateSketchSlot": 0, "FeatureManager.FeatureCut4.through-all": 0,
     "fillet-fixture.Edge.Select4.mark1": 1, "fillet-fixture.CreateDefinition": 1,
     "fillet-fixture.CreateFeature": 1, "fillet-fixture.AccessSelections": 1,
     "fillet-fixture.ReleaseSelectionAccess": 1, "ReleaseSelectionAccess": 1},
)
PROFILES = {profile.kind: profile for profile in (HOLE, FILLET)}
check_inputs = assembly.check_inputs


def feature_argument(parser):
    parser.add_argument("--feature", required=True, choices=sorted(PROFILES))


def verify_report(output, watchdog, args):
    return assembly.verify_report(output, watchdog, args, profile=PROFILES[args.feature])


def main(argv=None):
    def configure(parser):
        assembly.base.bound_inputs(parser)
        feature_argument(parser)

    args, output, supervision = assembly.base.shared.supervised_worker(
        __doc__, argv, require_wheel=True, configure_parser=configure)
    return assembly.run_owned(args, output, supervision, PROFILES[args.feature])


if __name__ == "__main__":
    raise SystemExit(main())
