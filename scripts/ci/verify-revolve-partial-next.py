"""Verify the fixed 90-degree direction case from a CI or local Windows checkout."""
import argparse
import hashlib
import importlib.util
from importlib.metadata import distribution
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from zipfile import ZipFile

CI = Path(__file__).resolve().parent
sys.path.insert(0,str(CI))
from gate_support.revolve_direction import PLANES, Evidence, durable, plane_plan, require, run_direction

NEXT_REF = "refs/heads/codex/swcli-revolve-feature-next"
PLANE_OBSERVATION_REF = "refs/heads/codex/revolve-120-three-planes-20261130"
OFFSET_RECTANGLE_REF = "refs/heads/codex/revolve-offset-main-20261201"


def require_ci_route(expected_head):
    spec=importlib.util.spec_from_file_location("_direction_route",CI/"validate-native-profile.py")
    route=importlib.util.module_from_spec(spec);spec.loader.exec_module(route)
    if "native_revolve_direction" not in route.FEATURE_REFS:
        raise ValueError("hosted revolve direction is unavailable on this checkout; use --local-windows")
    profile=route.resolve(os.environ.get("GITHUB_EVENT_NAME"),os.environ.get("GITHUB_REF"),
        dict(native_revolve_direction=True,revolve_direction_head=expected_head),head=os.environ.get("GITHUB_SHA"))
    require(profile=="native_revolve_direction","wrong direction route")


def require_local_route():
    require(sys.platform == "win32", "local direction verification requires Windows")
    require(sys.flags.isolated, "invoke local direction verification with python -I")
    require(not any(key in os.environ for key in
                    ("GITHUB_ACTIONS", "GITHUB_EVENT_NAME", "GITHUB_REF", "GITHUB_SHA")),
            "local direction verification requires a local shell without GitHub routing variables")


def verify_local_wheel(root, head, installed, wheel_path, wheel_sha256):
    require(wheel_path.suffix.lower() == ".whl" and wheel_path.is_file(),
            "local direction verification requires the original wheel file")
    actual_sha256 = hashlib.sha256(wheel_path.read_bytes()).hexdigest()
    require(actual_sha256 == wheel_sha256, "wheel archive SHA256 differs from the declared digest")
    dist = distribution("swcli")
    require(Path(dist.locate_file("swcli")).resolve() == installed,
            "imported swcli is outside the installed distribution")
    provenance = json.loads(dist.read_text("direct_url.json") or "{}")
    archive = provenance.get("archive_info", {})
    require(not provenance.get("dir_info") and archive.get("hashes", {}).get("sha256") == actual_sha256,
            "install SWCLI from the declared wheel file with pip before verification")
    tracked = subprocess.check_output(
        ["git", "ls-tree", "-r", "-z", "--name-only", head, "--", "src/swcli"], cwd=root,
    ).decode("utf-8").rstrip("\0").split("\0")
    members = {name.removeprefix("src/") for name in tracked if name}
    require(bool(members), "declared commit has no tracked SWCLI package files")
    installed_members = {"swcli/" + path.relative_to(installed).as_posix()
                         for path in installed.rglob("*")
                         if path.is_file() and "__pycache__" not in path.relative_to(installed).parts}
    require(installed_members == members, "installed package file set differs from the declared commit")
    with ZipFile(wheel_path) as wheel:
        package_entries = [item.filename for item in wheel.infolist()
                           if item.filename.startswith("swcli/") and not item.is_dir()]
        require(len(package_entries) == len(members) and set(package_entries) == members,
                "wheel package file set differs from the declared commit")
        for name in sorted(members):
            expected = (root / "src" / name).read_bytes()
            actual = (installed / name.removeprefix("swcli/")).read_bytes()
            require(wheel.read(name) == expected == actual,
                    "source, wheel and installed package differ: " + name)
    return dict(wheel_sha256=actual_sha256, wheel_filename=wheel_path.name,
                package_files_verified=len(members), installed_version=dist.version)


def exact_source(expected_head, *, local_wheel=None, wheel_sha256=None, local_ref=NEXT_REF):
    if local_wheel is None:
        require_ci_route(expected_head)
    else:
        require_local_route()
    root=CI.parents[1]
    checked=subprocess.check_output(["git","rev-parse","HEAD"],cwd=root,text=True).strip()
    require(checked==expected_head,"checkout head differs from declared source")
    if local_wheel is not None:
        branch_head = subprocess.check_output(["git", "rev-parse", "--verify", local_ref], cwd=root, text=True).strip()
        require(branch_head == expected_head, "local next branch differs from the declared source")
    dirty=subprocess.check_output(["git","status","--porcelain","--untracked-files=all","--","src","scripts",".github/workflows"],cwd=root,text=True)
    require(not dirty.strip(),"native source/harness worktree is not clean")
    import swcli
    installed=Path(swcli.__file__).resolve().parent
    source_package=root/"src/swcli"
    files=sorted(str(path.relative_to(source_package)) for path in source_package.rglob("*.py"))
    installed_files=sorted(str(path.relative_to(installed)) for path in installed.rglob("*.py"))
    require(files==installed_files,"installed Python module set differs from declared source")
    hashes={}
    for relative in files:
        actual=hashlib.sha256((installed/relative).read_bytes()).hexdigest()
        expected=hashlib.sha256((root/"src/swcli"/relative).read_bytes()).hexdigest()
        require(actual==expected,"installed wheel differs from declared source: "+relative)
        hashes[relative]=actual
    proof = dict(source_commit=checked, installed_files_sha256=hashes,
                 entrypoint="local-windows" if local_wheel is not None else "github-workflow-dispatch")
    if local_wheel is not None:
        proof.update(verify_local_wheel(root, checked, installed, local_wheel, wheel_sha256))
    return proof


def registered_local_executable():
    import winreg
    from swcli.hosts.windows import PROG_ID, _command_executable

    root = winreg.HKEY_CLASSES_ROOT
    # Use the registry view of the interpreter that will activate this ProgID.
    with winreg.OpenKey(root, PROG_ID + r"\CLSID") as key:
        clsid, _ = winreg.QueryValueEx(key, "")
    require(isinstance(clsid, str) and re.fullmatch(
        r"\{[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}\}", clsid),
        "SldWorks.Application has no valid registered CLSID")
    class_key = "CLSID\\" + clsid
    with winreg.OpenKey(root, class_key) as key:
        try:
            winreg.QueryValueEx(key, "LocalService")
        except FileNotFoundError:
            pass
        else:
            raise RuntimeError("SldWorks.Application must register a local executable, not LocalService")
    with winreg.OpenKey(root, class_key + r"\LocalServer32") as key:
        command, kind = winreg.QueryValueEx(key, "")
        if kind == winreg.REG_EXPAND_SZ and isinstance(command, str):
            command = winreg.ExpandEnvironmentStrings(command)
        try:
            server_executable, executable_kind = winreg.QueryValueEx(key, "ServerExecutable")
        except FileNotFoundError:
            server_executable = None
        else:
            require(executable_kind == winreg.REG_SZ and isinstance(server_executable, str)
                    and bool(server_executable), "invalid registered SOLIDWORKS ServerExecutable")
    require(kind in (winreg.REG_SZ, winreg.REG_EXPAND_SZ) and isinstance(command, str),
            "invalid registered SOLIDWORKS LocalServer32 command")
    candidate = _command_executable(command)
    require(candidate is not None, "SldWorks.Application LocalServer32 has no executable")
    path = Path(candidate)
    require(path.is_absolute() and path.name.casefold() == "sldworks.exe" and path.is_file(),
            "SldWorks.Application LocalServer32 does not identify an installed SLDWORKS.exe")
    executable = path.resolve(strict=True)
    require(executable.name.casefold() == "sldworks.exe", "registered SOLIDWORKS executable resolves to a different name")
    if server_executable is not None:
        named = Path(server_executable)
        require(named.is_absolute() and named.is_file() and named.samefile(executable),
                "registered ServerExecutable differs from LocalServer32")
    return clsid, executable


def require_local_installation(swconst, sldworks):
    clsid, executable = registered_local_executable()
    libraries = {}
    for supplied, filename in ((swconst, "swconst.tlb"), (sldworks, "sldworks.tlb")):
        expected = executable.with_name(filename)
        require(expected.is_file(), "registered SOLIDWORKS installation is missing " + str(expected))
        installed = expected.resolve(strict=True)
        require(installed.parent == executable.parent and installed.name.casefold() == filename,
                "installed type library resolves outside its registered location: " + str(expected))
        if supplied is not None:
            require(supplied.is_file() and supplied.samefile(installed),
                    "local verification requires the installed type library " + str(expected))
        libraries[filename] = dict(path=str(installed), sha256=hashlib.sha256(installed.read_bytes()).hexdigest())
    return dict(clsid=clsid, executable=str(executable), libraries=libraries)


def stop_owned_after_timeout(output, *, expected_image=None):
    """Recheck the recorded process against this run's preflight installation."""
    manifest=Path(output)/"owned-host.json"
    if not manifest.is_file():
        return dict(terminated=False,reason="no proven owned host identity; no host termination")
    from gate_support.revolve_direction_native import load_script
    owner=load_script("_direction_timeout_owner",CI/"gate_support/unit_owned_native.py")
    saved=json.loads(manifest.read_text())
    require(saved.get("expected_image") == expected_image,
            "recorded native host installation differs from supervisor preflight")
    capture_options = {"expected_image": expected_image} if expected_image is not None else {}
    handle=None
    try:
        handle,identity=owner.capture(saved["identity"]["pid"],saved["launch_timestamp"],
            **capture_options, observe=lambda observed:durable(Path(output)/"timeout-identity-observation.json",observed))
        require(identity==saved["identity"],"recorded native process identity changed; never terminate replacement")
        owner.terminate(handle,identity)
        import win32event
        require(win32event.WaitForSingleObject(handle,10000)==win32event.WAIT_OBJECT_0,"timed out owned host did not exit")
        return dict(terminated=True,identity=identity)
    finally:
        if handle is not None:handle.Close()


def supervise(command, output, *, expected_image=None, matrix_plane=None, controls=False, observe_plane=None, offset_rectangle=False, offset_fixtures=False):
    capture_options = {"expected_image": expected_image} if expected_image is not None else {}
    with (output/"stdout.log").open("wb") as stdout,(output/"stderr.log").open("wb") as stderr:
        child=subprocess.Popen(command,stdout=stdout,stderr=stderr,env={**os.environ,"SWCLI_TRACE_NATIVE_CALLS":"1"})
        try:
            code=child.wait(timeout=1800)
        except subprocess.TimeoutExpired:
            timeout=dict(seconds=1800,worker_pid=child.pid)
            try:durable(output/"group-timeout.json",timeout)
            except BaseException as error:timeout["initial_evidence_error"]=str(error)
            try:child.kill();child.wait(timeout=10)
            except BaseException as error:timeout["worker_cleanup_error"]=str(error)
            try:timeout["owned_cleanup"]=stop_owned_after_timeout(output, **capture_options)
            except BaseException as error:timeout["cleanup_error"]=dict(type=type(error).__name__,message=str(error))
            try:durable(output/"group-timeout.json",timeout)
            except BaseException as error:
                timeout["final_evidence_error"]=str(error)
                sys.stderr.write(json.dumps(timeout)+"\n");sys.stderr.flush()
            return 124
        report_path=output/"report.json"
        try:report=json.loads(report_path.read_text())
        except (OSError,ValueError):report={}
        if code == 0:
            require(report.get("success") is True and report.get("owned_cleanup_completed") is True and
                    report.get("public_acceptance") is False and report.get("matrix_enabled") is (matrix_plane is not None),
                    "worker exited zero without complete direction evidence")
            if matrix_plane is not None:
                planned = plane_plan(matrix_plane)
                cases = report.get("cases", [])
                require(report.get("matrix_plane") == matrix_plane and report.get("planned_cases") == planned
                        and [entry.get("case") for entry in cases] == planned
                        and all(entry.get("success") is True for entry in cases),
                        "worker exited zero without all scheduled matrix cases")
            if controls:
                from gate_support.revolve_controls import control_plan, verify_control_trace
                rows = report.get("controls", [])
                require(report.get("profile") == "internal-revolve-direction-controls-v1"
                        and report.get("planned_controls") == control_plan()
                        and [row.get("name") for row in rows] == control_plan()
                        and all(row.get("success") is True for row in rows),
                        "worker exited zero without all scheduled refusal and partial controls")
                verify_control_trace(output / "stderr.log")
            if offset_fixtures:
                from gate_support.revolve_offset_fixtures import verify_fixture_artifacts
                verify_fixture_artifacts(output,report)
            if offset_rectangle:
                from gate_support.revolve_offset import verify_offset_artifacts
                try:
                    proof = json.loads((output/"source-proof-parent.json").read_text(encoding="utf-8"))
                    worker_proof = json.loads((output/"source-proof.json").read_text(encoding="utf-8"))
                    require(proof == worker_proof and proof["source_commit"] == report["source_commit"],
                            "offset report provenance differs from the supervisor and worker proof")
                    verify_offset_artifacts(output, report)
                except Exception as error:
                    try:
                        durable(output/"supervisor-offset-failure.json",
                                dict(type=type(error).__name__, message=str(error)))
                    except Exception as evidence_error:
                        print(f"Could not retain offset supervisor failure: {evidence_error}", file=sys.stderr)
                    raise
            if observe_plane:
                from gate_support.revolve_plane_observation import verify_observation_artifacts
                verify_observation_artifacts(output, report, observe_plane)
        if code != 0 and not report.get("owned_cleanup_completed"):
            # A 600s os._exit watchdog bypasses worker finally; retain its first
            # report and clean only a separately reverified recorded process.
            cleanup={}
            try:cleanup=stop_owned_after_timeout(output, **capture_options)
            except BaseException as error:cleanup=dict(cleanup_error=str(error))
            durable(output/"supervisor-failure-cleanup.json",cleanup)
        return code


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-head",required=True)
    parser.add_argument("--output-dir",required=True,type=Path)
    parser.add_argument("--swconst",type=Path,help="installed swconst.tlb (required in CI)")
    parser.add_argument("--sldworks",type=Path,help="installed sldworks.tlb (required in CI)")
    parser.add_argument("--local-windows", action="store_true", help="verify from a local installed Windows checkout")
    profiles = parser.add_mutually_exclusive_group()
    profiles.add_argument("--matrix-plane", choices=tuple(PLANES), help="run the four fixed angles on one local plane")
    profiles.add_argument("--controls", action="store_true", help="run the fixed local refusal and partial controls")
    profiles.add_argument("--observe-120-plane-reference", dest="observe_plane", choices=tuple(PLANES),
                          help="observe a built-in origin plane and a coincident custom plane on a scratch part")
    profiles.add_argument("--observe-front-plane-reference", dest="observe_plane", action="store_const",
                          const="front", help=argparse.SUPPRESS)
    profiles.add_argument("--offset-rectangle", action="store_true",
                          help="calibrate one private front offset rectangle on local Windows")
    profiles.add_argument("--offset-public-fixtures", action="store_true",
                          help="prepare exact scratch inputs for the public front offset CLI gate")
    parser.add_argument("--wheel", type=Path, help="original wheel used to install SWCLI in local mode")
    parser.add_argument("--wheel-sha256", help="SHA256 of the prepared wheel in local mode")
    parser.add_argument("--worker",action="store_true",help=argparse.SUPPRESS)
    args=parser.parse_args(argv)
    if re.fullmatch(r"[0-9a-f]{40}",args.expected_head) is None:parser.error("full lowercase commit SHA required")
    local_args = []
    installation = None
    if (args.matrix_plane is not None or args.controls or args.observe_plane or args.offset_rectangle or args.offset_public_fixtures) and not args.local_windows:
        parser.error("matrix, controls, plane observations and offset rectangle require --local-windows")
    if args.local_windows:
        if args.wheel is None or re.fullmatch(r"[0-9a-fA-F]{64}", args.wheel_sha256 or "") is None:
            parser.error("--local-windows requires --wheel and its full SHA256 in --wheel-sha256")
        args.wheel = args.wheel.resolve()
        args.wheel_sha256 = args.wheel_sha256.lower()
        local_args = ["--local-windows", "--wheel", str(args.wheel), "--wheel-sha256", args.wheel_sha256]
        if args.matrix_plane is not None:
            local_args.extend(("--matrix-plane", args.matrix_plane))
        if args.controls:
            local_args.append("--controls")
        source_options = {}
        if args.observe_plane:
            local_args.extend(("--observe-120-plane-reference", args.observe_plane))
            source_options["local_ref"] = PLANE_OBSERVATION_REF
        if args.offset_public_fixtures:
            from gate_support.revolve_offset_fixtures import REF
            local_args.append("--offset-public-fixtures")
            source_options["local_ref"] = REF
        if args.offset_rectangle:
            local_args.append("--offset-rectangle")
            source_options["local_ref"] = OFFSET_RECTANGLE_REF
        proof = exact_source(args.expected_head, local_wheel=args.wheel, wheel_sha256=args.wheel_sha256,
                             **source_options)
    else:
        if args.wheel is not None or args.wheel_sha256 is not None:
            parser.error("wheel arguments require --local-windows")
        proof = exact_source(args.expected_head)
    if args.local_windows:
        installation = require_local_installation(args.swconst, args.sldworks)
        proof["installation"] = installation
        if args.matrix_plane is not None:
            proof["matrix_plane"] = args.matrix_plane
        if args.controls:
            proof["controls"] = True
        if args.observe_plane:
            from gate_support.revolve_plane_observation import case_names, profile
            proof.update(profile=profile(args.observe_plane), plane=args.observe_plane,
                         planned_cases=list(case_names(args.observe_plane)))
        if args.offset_rectangle:
            from gate_support.revolve_offset import CASE, CONTROLS, PROFILE
            proof.update(profile=PROFILE, case=CASE, planned_controls=list(CONTROLS))
        if args.offset_public_fixtures:
            from gate_support.revolve_offset_fixtures import CASES, PROFILE
            proof.update(profile=PROFILE, planned_cases=list(CASES))
        swconst, sldworks = (Path(installation["libraries"][name]["path"])
                             for name in ("swconst.tlb", "sldworks.tlb"))
    else:
        if args.swconst is None or args.sldworks is None:
            parser.error("CI requires --swconst and --sldworks")
        swconst, sldworks = args.swconst, args.sldworks
        require(swconst.is_file() and sldworks.is_file(), "both installed official type libraries are required")
    if args.worker:
        parent_proof = json.loads((args.output_dir / "source-proof-parent.json").read_text(encoding="utf-8"))
        require(proof == parent_proof, "worker provenance differs from the supervisor preflight")
        durable(args.output_dir/"source-proof.json",proof)
        evidence = Evidence(args.output_dir)
        if args.observe_plane:
            from gate_support.revolve_plane_observation import PlaneObservationBackend, run_observation
            backend = PlaneObservationBackend(args.output_dir, swconst, sldworks, installation=installation)
            report = run_observation(backend, evidence, args.expected_head, args.observe_plane)
        elif args.offset_public_fixtures:
            from gate_support.revolve_offset_fixtures import OffsetBackend, run_fixtures
            backend = OffsetBackend(args.output_dir, swconst, sldworks, installation=installation)
            report = run_fixtures(backend,evidence,args.expected_head)
        elif args.offset_rectangle:
            from gate_support.revolve_offset import OffsetBackend, run_offset
            backend = OffsetBackend(args.output_dir, swconst, sldworks, installation=installation)
            report = run_offset(backend, evidence, args.expected_head)
        elif args.controls:
            from gate_support.revolve_controls import run_controls
            from gate_support.revolve_controls_native import NativeControlsBackend
            backend = NativeControlsBackend(args.output_dir, swconst, sldworks, installation=installation)
            report = run_controls(backend, evidence, args.expected_head)
        else:
            from gate_support.revolve_direction_native import NativeBackend
            backend = NativeBackend(args.output_dir, swconst, sldworks, installation=installation)
            report = run_direction(backend, evidence, args.expected_head, matrix_plane=args.matrix_plane)
        print(json.dumps(dict(success=report["success"],failure=report.get("failure"),public_acceptance=False)))
        return 0 if report["success"] else 1
    output=args.output_dir.resolve()
    output.mkdir(parents=True,exist_ok=False)
    durable(output/"source-proof-parent.json",proof)
    if args.local_windows:
        with (output / "verify-installed.log").open("wb") as receipt:
            subprocess.run([sys.executable, "-I", str(CI / "verify-installed.py")],
                           check=True, stdout=receipt, stderr=subprocess.STDOUT)
    command=[sys.executable,"-I",str(Path(__file__).resolve()),"--worker","--expected-head",args.expected_head,
        "--output-dir",str(output),"--swconst",str(swconst.resolve()),"--sldworks",str(sldworks.resolve()), *local_args]
    supervisor_options = {"matrix_plane": args.matrix_plane} if args.matrix_plane is not None else {}
    if args.controls:
        supervisor_options["controls"] = True
    if args.observe_plane:
        supervisor_options["observe_plane"] = args.observe_plane
    if args.offset_rectangle:
        supervisor_options["offset_rectangle"] = True
    if args.offset_public_fixtures:
        supervisor_options["offset_fixtures"] = True
    return supervise(command, output, expected_image=installation["executable"] if installation else None,
                     **supervisor_options)


if __name__=="__main__":raise SystemExit(main())
