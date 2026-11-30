"""Run the supervised installed public assembly center-mark gate on Windows."""

import importlib.util
from pathlib import Path


def main(argv=None):
    path = Path(__file__).with_name("run-detailing-slot-probe.py")
    spec = importlib.util.spec_from_file_location(path.stem, path)
    launcher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(launcher)
    return launcher.dispatch(
        argv, description=__doc__, worker_script="verify-detailing-assembly-public.py",
        evidence_name="public", execute_flag="--execute-owned-assembly-public",
    )


if __name__ == "__main__":
    raise SystemExit(main())
