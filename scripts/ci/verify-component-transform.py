"""Opt-in private component preview or one generated move. Only generated fixtures are saved."""
import argparse
import importlib.util
from pathlib import Path
import sys

from swcli.hosts.windows_assembly_target_observation import (
    AssemblyTargetObservationError, configuration, require,
)


def check(app, asm, part, label, args, row, previous, *, asymmetric=False):
    from gate_support.component_transform import observe

    fixed, floating = args["component_names"]
    options = dict(args, source_document=part, source_configuration=configuration(part),
                   target=floating, translation_mm=[0., 0., 0.] if asymmetric else [5., -2., 1.], rotation_z_deg=90.)
    if label == "mated":
        controls = [("mated", {}, "mated assembly")]
    else:
        controls = [
            ("stale", dict(expected_stamp=args["expected_stamp"] + 1), "stale update stamp"),
            ("fixed", dict(target=fixed), "fixed target"),
            ("swapped", dict(component_names=[floating, fixed]), "expected fixed and floating instances in that order"),
        ]
    for name, changes, expected in controls:
        try:
            observe(app, asm, **{**options, **changes})
        except AssemblyTargetObservationError as exc:
            require(str(exc) == expected, "unexpected refusal: " + str(exc))
            row[name] = str(exc)
        else:
            raise RuntimeError("invalid preview accepted: " + name)
    if label == "mated":
        return dict(refused=True, reason=row["mated"]), None
    return observe(app, asm, **options, previous=previous)


def _generate(app, output, call, case, live, *, asymmetric=False):
    from gate_support.concentric_fixture import run_pairs

    part_name = "plate.SLDPRT" if asymmetric else "cylinder.SLDPRT"
    for name in ("free.SLDASM", "mated.SLDASM", part_name, "moved.SLDASM"):
        require(not (output / name).exists() and not (output / name).is_symlink(), "existing fixture path")
    baseline = None

    def capture(app, asm, part, label, args, row, previous):
        nonlocal baseline
        result, current = check(app, asm, part, label, args, row, previous, asymmetric=asymmetric)
        if label == "free" and previous is not None:
            baseline = current
        return result, current

    free, mated = run_pairs(app, output, call, case, live,
                            fixtures=(("free", None), ("mated", 0)), check=capture, asymmetric=asymmetric)
    require(free["prior_references_checked"] and mated["refused"], "incomplete preview controls")
    return baseline


def probe(app, output, constants, plane, reverse, call, case, report, live, **kwargs):
    _generate(app, output, call, case, live)
    case["success"] = True


def move_probe(app, output, constants, plane, reverse, call, case, report, live, **kwargs):
    from gate_support.component_move import move_once

    baseline = _generate(app, output, call, case, live)
    move_once(app, output, call, case, live, baseline)
    case["success"] = True


def asymmetric_probe(app, output, constants, plane, reverse, call, case, report, live, **kwargs):
    from gate_support.component_move import move_once

    baseline = _generate(app, output, call, case, live, asymmetric=True)
    move_once(app, output, call, case, live, baseline, asymmetric=True)
    case["success"] = True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--generate", action="store_true", required=True)
    parser.add_argument("--move-generated", action="store_true")
    parser.add_argument("--asymmetric", action="store_true", help="rotate only the floating eccentric plate +90 degrees")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.asymmetric and not args.move_generated:
        parser.error("--asymmetric requires --move-generated")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    spec = importlib.util.spec_from_file_location("owned_runner", Path(__file__).with_name("verify-circle-position.py"))
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    image = Path(runner.owned.EXPECTED_CI_IMAGE)
    args.output.mkdir()
    raise SystemExit(runner.run(args.output.resolve(), image.with_name("swconst.tlb"), image,
                                scenario=asymmetric_probe if args.asymmetric else move_probe if args.move_generated else probe,
                                label="asymmetric-move" if args.asymmetric else "component-transform"))
