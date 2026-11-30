"""Start one supervised, private Windows drawing-default observation."""

import argparse
import importlib.util
from pathlib import Path
import sys


def load(filename):
    spec = importlib.util.spec_from_file_location(Path(filename).stem, Path(__file__).with_name(filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def dispatch(argv, *, description, worker_script, evidence_name, execute_flag, select_feature=False):
    parser = argparse.ArgumentParser(description=description)
    for name in ("output-dir", "swconst", "drawing-template", "wheel"):
        parser.add_argument("--" + name, required=True, type=Path)
    for name in ("source-head", "wheel-sha256", "drawing-template-sha256"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument(execute_flag, required=True, action="store_true")
    worker = load(worker_script) if select_feature else None
    if select_feature:
        worker.feature_argument(parser)
    args = parser.parse_args(argv)
    if sys.platform != "win32" or not sys.flags.isolated:
        parser.error("requires native Windows and isolated Python (-I)")
    args.supervision_probe = False

    if worker is None:
        worker = load(worker_script)
    profile = worker.PROFILES[args.feature].profile if select_feature else worker.PROFILE
    worker_args = ("--wheel-sha256", args.wheel_sha256, "--drawing-template-sha256", args.drawing_template_sha256)
    if select_feature:
        worker_args += ("--feature", args.feature)
    worker.check_inputs(args)
    supervisor = load("run-detailing-lines-calibration.py")
    return supervisor.run_supervised(
        args, script=worker_script, evidence_name=evidence_name, profile=profile, worker_args=worker_args,
        validate_report=lambda output, watchdog: worker.verify_report(output, watchdog, args),
    )


def main(argv=None):
    return dispatch(argv, description=__doc__, worker_script="verify-detailing-slot-probe.py",
                    evidence_name="readonly", execute_flag="--execute-owned-native")


if __name__ == "__main__":
    raise SystemExit(main())
