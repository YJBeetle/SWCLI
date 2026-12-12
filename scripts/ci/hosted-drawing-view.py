"""Offline-install identity checks and hosted execution for the generated view study."""
import argparse
import hashlib
import importlib.metadata as metadata
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import sysconfig
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from gate_support.drawing_template import drawing_template
from gate_support.unit_owned_native import EXPECTED_CI_IMAGE, require


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def installed_files(wheel, installed_root):
    with ZipFile(wheel) as archive:
        names = [n for n in archive.namelist() if n.startswith("swcli/")]
        require(names and len(names) == len(set(names)), "invalid wheel inventory")
        for name in names:
            require("\\" not in name and ".." not in name.split("/")
                    and (installed_root / name).read_bytes() == archive.read(name), f"installed file differs: {name}")
    return len(names)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--wheel", required=True, type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    require(root == (Path(os.environ["RUNNER_TEMP"]) / "v03-view").resolve(), "unexpected artifact root")
    require(sys.platform == "win32" and sys.version_info[:2] == (3, 14) and sys.flags.isolated
            and sysconfig.get_platform() == "win-amd64" and os.environ["RUNNER_ARCH"] == "X64",
            "requires isolated CPython 3.14 on Windows AMD64")
    head = os.environ["GITHUB_SHA"]
    require(re.fullmatch("[0-9a-f]{40}", head) and head == subprocess.check_output(
        ["git", "rev-parse", "HEAD"], text=True).strip(), "checkout changed")
    require(os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch"
            and os.environ["GITHUB_REPOSITORY"] == "YJBeetle/SWCLI"
            and os.environ["GITHUB_REF"] == "refs/heads/codex/v03-native-x64"
            and os.environ["SWCLI_NATIVE_PROFILE"] == "full", "unexpected hosted profile")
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
    require(Path(sys.prefix).resolve() == (root.parent / "v03-view-venv").resolve()
            and site.is_relative_to(Path(sys.prefix).resolve())
            and all(Path(module.__file__).resolve().is_relative_to(site)
                    for module in (swcli, pythoncom, win32process, win32event, win32com.client, jsonschema)),
            "view dependency was loaded outside the fresh environment")
    files = installed_files(wheel, site)
    packages = {pkg: metadata.version(pkg) for pkg in ("pywin32", "jsonschema", "swcli")}
    require(int(packages["pywin32"].split(".")[0]) >= 312
            and tuple(map(int, packages["jsonschema"].split(".")[:2])) >= (4, 18),
            "installed dependency below project minimum")
    report = dict(source_commit=head, run_id=os.environ["GITHUB_RUN_ID"], installed_files=files,
                  packages=packages, executable=sys.executable, python=sys.version, abi=sysconfig.get_platform(),
                  template=str(template), drawing_template_sha256=digest(template), image_sha256=digest(image),
                  wheel_sha256=digest(wheel), wheel=wheel.name, status=None)
    path = root / "runtime.json"
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    report["status"] = subprocess.call([
        sys.executable, "-I", "-B", str(HERE / "diagnose-drawing-exit-x64.py"), "--view-preflight",
        "--expected-image", str(image), "--drawing-template", str(template),
        "--fixtures", str(root / "fixtures"), "--output", str(root / "evidence")])
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report["status"]


if __name__ == "__main__":
    raise SystemExit(main())
