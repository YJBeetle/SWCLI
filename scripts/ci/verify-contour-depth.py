"""Explicit hosted diagnostic on a fresh capsule. Never take a model path."""

import argparse
import csv
from functools import partial
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import sysconfig

import swcli


HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("depth_runner", HERE / "verify-circle-position.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)
sys.path.insert(0, str(HERE))
try:
    from gate_support.contour_depth_trial import reader, writer
finally:
    sys.path.pop(0)


def require_idle():
    # Full inventory must include our worker. Never infer idle from an empty query.
    tool = Path(os.environ["SystemRoot"]) / "System32" / "tasklist.exe"
    raw = subprocess.check_output([str(tool), "/FO", "CSV", "/NH"], timeout=15,
                                  text=True, errors="replace")
    rows = [row for row in csv.reader(raw.splitlines()) if row]
    runner.checked(rows and all(len(row) == 5 and row[1].isdigit() for row in rows)
                   and any(int(row[1]) == os.getpid() for row in rows)
                   and not any(row[0].casefold() == "sldworks.exe" for row in rows),
                   "host occupied or tasklist incomplete")


def run(root):
    root.mkdir()
    image = Path(runner.owned.EXPECTED_CI_IMAGE)
    written = {}

    for name, scenario in (("writer", writer), ("reader", reader)):
        require_idle()
        output = root / name
        output.mkdir()
        rc = runner.run(output, image.with_name("swconst.tlb"), image,
                        scenario=partial(scenario, written=written), label="contour-depth-" + name)
        if rc != 0:
            return 1
        require_idle()
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write-generated-part", action="store_true", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    installed = Path(swcli.__file__).resolve().parent
    source = HERE.parents[1] / "src" / "swcli"
    runner.checked(sys.platform == "win32" and sys.flags.isolated
                   and installed == Path(sysconfig.get_path("purelib")).resolve() / "swcli",
                   "use isolated Windows Python with installed wheel")
    files = sorted(p.relative_to(source) for p in source.rglob("*.py"))
    runner.checked(files and all((source / p).read_bytes() == (installed / p).read_bytes() for p in files),
                   "installed wheel Python sources differ")
    return run(args.output.resolve())


if __name__ == "__main__":
    raise SystemExit(main())
