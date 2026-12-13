"""Run and independently replay a refusal before one private generated scale edit."""
import argparse
import importlib.metadata as metadata
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import sysconfig

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from gate_support import drawing_view_scale_contract as contract
from gate_support.drawing_template import drawing_template
from gate_support.unit_owned_native import EXPECTED_CI_IMAGE, require


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--wheel", required=True, type=Path)
    args = parser.parse_args()
    root = contract.hosted_root()
    require(args.root == root and root.resolve() == root and not root.exists(),
            "expected fresh scale output root")
    require(sys.platform == "win32" and sys.version_info[:2] == (3, 14) and sys.flags.isolated
            and sysconfig.get_platform() == "win-amd64", "requires isolated CPython 3.14 on Windows AMD64")
    head = os.environ["GITHUB_SHA"]
    require(head == subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
            "checkout changed")
    require(not subprocess.check_output(["git", "status", "--porcelain", "--", "scripts/ci", "src/swcli"],
                                        cwd=HERE.parents[1]), "changed source or verifier")
    spec = importlib.util.spec_from_file_location("plate", HERE / "hosted-drawing-view.py")
    plate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plate)
    import swcli
    import pythoncom
    import win32process
    import win32event
    import win32com.client
    import jsonschema

    image = Path(EXPECTED_CI_IMAGE)
    template = drawing_template(None, installation=image.parent)
    wheel = args.wheel.resolve()
    site = Path(sysconfig.get_path("purelib")).resolve()
    require(site.is_relative_to(Path(sys.prefix).resolve())
            and all(Path(module.__file__).resolve().is_relative_to(site)
                    for module in (swcli, pythoncom, win32process, win32event, win32com.client, jsonschema)),
            "dependency outside installed environment")
    source = HERE.parents[1] / "src"
    files = subprocess.check_output(["git", "ls-files", "src/swcli"], text=True,
                                    cwd=HERE.parents[1]).splitlines()
    installed = {p.relative_to(site).as_posix() for p in (site / "swcli").rglob("*")
                 if p.is_file() and "__pycache__" not in p.parts}
    require(installed == {name[4:] for name in files}
            and all((source / f).read_bytes() == (site / f).read_bytes() for f in installed),
            "installed source differs from checkout")
    packages = {pkg: metadata.version(pkg) for pkg in ("pywin32", "jsonschema", "swcli")}
    require(int(packages["pywin32"].split(".")[0]) >= 312
            and tuple(map(int, packages["jsonschema"].split(".")[:2])) >= (4, 18), "dependencies")
    report = dict(source_commit=head, run_id=os.environ["GITHUB_RUN_ID"], ref=os.environ["GITHUB_REF"],
                  run_attempt=os.environ["GITHUB_RUN_ATTEMPT"], workflow_ref=os.environ["GITHUB_WORKFLOW_REF"],
                  workflow_sha=os.environ["GITHUB_WORKFLOW_SHA"], installed_files=plate.installed_files(wheel, site),
                  packages=packages, executable=sys.executable, python=sys.version, abi=sysconfig.get_platform(),
                  template=str(template), drawing_template_sha256=plate.digest(template), image_sha256=plate.digest(image),
                  wheel_sha256=plate.digest(wheel), wheel=wheel.name)
    require(report["installed_files"] == len(installed), "wheel inventory")
    require(report["image_sha256"] == contract.IMAGE and report["drawing_template_sha256"] == contract.TEMPLATE,
            "unexpected installation")
    root.mkdir()
    for control in ("refusal", "single"):
        folder = root / control
        folder.mkdir()
        path = folder / "runtime.json"
        report.update(control=control, status=None)
        path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        status = subprocess.call([
            sys.executable, "-I", "-B", str(HERE / "diagnose-drawing-exit-x64.py"), "--scale-control", control,
            "--expected-image", str(image), "--drawing-template", str(template),
            "--fixtures", str(folder / "fixtures"), "--output", str(folder / "evidence")])
        (folder / "status.txt").write_text(str(status), encoding="ascii")
        report["status"] = status
        path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        require(status == int(control == "refusal"), "unexpected diagnostic exit")
        require(plate.digest(wheel) == report["wheel_sha256"]
                and plate.installed_files(wheel, site) == report["installed_files"], "wheel drift")
        with (folder / "audit.json").open("xb") as output:
            subprocess.run([sys.executable, "-I", "-B", str(HERE / "audit-drawing-view-scale.py"),
                            str(folder), "--control", control, "--head", head, "--wheel", str(wheel),
                            "--ref", report["ref"], "--run-id", report["run_id"]], stdout=output, check=True)


if __name__ == "__main__":
    main()
