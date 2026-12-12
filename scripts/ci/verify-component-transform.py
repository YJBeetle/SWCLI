"""Opt-in private component preview. Only generated fixtures are saved."""
import argparse
import importlib.util
from pathlib import Path
import sys

from swcli.hosts.windows_assembly_target_observation import (
    AssemblyTargetObservationError, configuration, require,
)


def check(app, asm, part, label, args, row, previous):
    from gate_support.component_transform import observe

    fixed, floating = args["component_names"]
    options = dict(args, source_document=part, source_configuration=configuration(part),
                   target=floating, translation_mm=[5., -2., 1.], rotation_z_deg=90.)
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


def probe(app, output, constants, plane, reverse, call, case, report, live, **kwargs):
    from gate_support.concentric_fixture import run_pairs

    free, mated = run_pairs(app, output, call, case, live,
                            fixtures=(("free", None), ("mated", 0)), check=check)
    require(free["prior_references_checked"] and mated["refused"], "incomplete preview controls")
    case["success"] = True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--generate", action="store_true", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    spec = importlib.util.spec_from_file_location("owned_runner", Path(__file__).with_name("verify-circle-position.py"))
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    image = Path(runner.owned.EXPECTED_CI_IMAGE)
    args.output.mkdir()
    raise SystemExit(runner.run(args.output.resolve(), image.with_name("swconst.tlb"), image,
                                scenario=probe, label="component-transform"))
