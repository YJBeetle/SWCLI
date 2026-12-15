"""R13 Windows-only bounded probe, NOT a public/native acceptance gate.

Codex must schedule this manually on an exclusive host. No CI dispatch, attach,
retry, force exit, preference change or public calibration override. A bounded
probe match still exits 2 (evidence incomplete). Failed probes exit 1. --help is
portable; importing the module never starts CAD.
"""

import argparse
import hashlib
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]


def require(value, message):
    if not value:
        raise RuntimeError(message)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def evidence_value(value):
    # Preserve unknown/nonfinite raw observations as explicit tagged evidence,
    # never silently coerce them to a successful numeric measurement.
    if isinstance(value, float) and not math.isfinite(value):
        return {"unrepresentable_native_number": repr(value)}
    if isinstance(value, dict):
        return {key: evidence_value(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [evidence_value(item) for item in value]
    return value


def zero_codes(receipt, *keys):
    return all(type(receipt.get(key)) is int and receipt[key] == 0 for key in keys)


def record(path, value):
    # Immutable checkpoints: no Windows replace/rename of an in-use report.
    with Path(path).open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(evidence_value(value), stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def check_source(expected):
    head = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip()
    require(len(expected) == 40 and head == expected, "full product SHA differs")
    dirty = subprocess.check_output(["git", "-C", str(ROOT), "status", "--porcelain", "--untracked-files=no"], text=True)
    require(not dirty, "tracked product source is dirty")
    return dict(commit=head, script_sha256=digest(__file__),
                adapter_sha256=digest(ROOT/"src/swcli/hosts/windows_revcut.py"),
                contract_sha256=digest(ROOT/"src/swcli/revcut.py"), python=sys.version)


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--expected-head", required=True)
    p.add_argument("--fixture", type=Path, required=True, help="frozen single-cylinder and unabsorbed Front profile SLDPRT")
    p.add_argument("--fixture-sha256", required=True)
    p.add_argument("--output-dir", type=Path, required=True, help="new directory; never reused or overwritten")
    p.add_argument("--swconst-tlb", type=Path, required=True)
    p.add_argument("--sldworks-tlb", type=Path, required=True)
    p.add_argument("--executable", type=Path, required=True)
    p.add_argument("--phase", choices=("writer", "reader"), help=argparse.SUPPRESS)
    return p


def shutdown(backend):
    """Never terminate. Record the actual owned CAD exit code before closing handle."""
    result = dict(forced_exit=False, cad_exit_code=None, cleanup_errors=[])
    def clean(stage, action):
        try:
            action()
        except BaseException as exc:
            result["cleanup_errors"].append(dict(stage=stage, error=str(exc)))
    if backend.document is not None and not backend.close_attempted:
        clean("close-owned-document", backend.close)
    if backend.owned:
        clean("ExitApp", lambda: backend.value(backend.app, "ExitApp"))
    if backend.process is not None:
        def waited():
            import win32event
            import win32process
            require(win32event.WaitForSingleObject(backend.process, 10000) == win32event.WAIT_OBJECT_0,
                    "owned CAD exit unconfirmed; stop and hand back without force exit")
            result["cad_exit_code"] = win32process.GetExitCodeProcess(backend.process)
            require(result["cad_exit_code"] == 0, "owned CAD exited nonzero")
        clean("wait-owned-exit", waited)
        clean("close-owned-process-handle", backend.process.Close)
    if backend.initialized:
        clean("CoUninitialize", backend.pythoncom.CoUninitialize)
    if backend.owned:
        clean("final-inventory", lambda: require(backend.inventory() == [], "native host remains"))
    return result


def worker(args, source):
    from gate_support.revolve_direction_native import NativeBackend
    sys.path.insert(0, str(ROOT/"src"))
    from swcli import revcut
    from swcli.hosts.windows import _com_value
    from swcli.hosts.windows_documents import open_windows_document_with_handle, _diagnose_features
    from swcli.hosts.windows_sketches import _features
    from swcli.hosts.windows_rectangle_profiles import observe_rectangle_profile
    from swcli.hosts.windows_revolves import observe_offset_rectangle_axis, _require_standard_origin_plane, _sketch_transform
    from swcli.hosts.windows_revcut import _probe_revcut_windows_with_handle, observe_revcut_definition, _single_solid
    from swcli.hosts.windows_measurements import measure_part_windows
    from swcli.hosts.native_trace import trace_native_request
    from swcli.hosts.windows_feature_inspection import _state

    out = args.output_dir/args.phase
    out.mkdir(exist_ok=False)
    installation = dict(executable=str(args.executable.resolve()), libraries={
        key: dict(path=str(path.resolve()), sha256=digest(path))
        for key, path in (("swconst", args.swconst_tlb), ("sldworks", args.sldworks_tlb))})
    backend = NativeBackend(out, args.swconst_tlb.resolve(), args.sldworks_tlb.resolve(), installation=installation)
    result = dict(source=source, phase=args.phase, native_execution_verified=False,
                  full_acceptance_eligible=False, bounded_probe_passed=False, cleanup_errors=[])
    try:
        record(out/"source.json", source)
        result["host"] = backend.start()
        record(out/"host.json", result["host"])
        if args.phase == "writer":
            target = out/"fixture-copy.SLDPRT"
            shutil.copyfile(args.fixture, target)
            require(digest(target) == args.fixture_sha256, "copied fixture digest differs")
        else:
            prior = json.loads((args.output_dir/"writer/report.json").read_text(encoding="utf-8"))
            require(prior["bounded_probe_passed"] is True and prior["lifecycle"]["cad_exit_code"] == 0 and
                    not prior["lifecycle"]["cleanup_errors"], "writer did not finish naturally")
            require(prior["host"]["process_id"] != result["host"]["process_id"], "reader must be an independent CAD process")
            target = Path(prior["saved"]["path"])
            require(digest(target) == prior["saved"]["file_sha256"], "saved product changed before reader")
        result["open"], backend.document = open_windows_document_with_handle(
            str(target), app=backend.app, read_only=args.phase == "reader", mode="resolved")
        backend.close_attempted = False
        require(result["open"]["ok"] is True and backend.document is not None, "fixture open failed")
        require(zero_codes(result["open"], "api_errors", "api_warnings"), "open warnings/errors or unknown codes")
        doc = backend.document
        if args.phase == "writer":
            sketches = [f for f in _features(doc) if _com_value(f, "GetTypeName2") == "ProfileFeature"]
            require(len(sketches) == 1, "fixture must contain one unabsorbed profile (no name/index guessing)")
            with trace_native_request("r13-private-probe", "feature.revolve-cut.internal-candidate"):
                receipt, backend.feature = _probe_revcut_windows_with_handle(app=backend.app, document=doc,
                    sketch_feature=sketches[0], expected_update_stamp=_state(backend.app, doc)[0]["update_stamp"],
                    constants=backend.constants)
            result["creation"] = receipt
            result["exact_feature_retained"] = backend.feature is not None
            record(out/"creation.json", receipt)
            if receipt["probe_passed"] is not True:
                result["error"] = dict(receipt["error"])
            require(receipt["probe_passed"] is True and backend.feature is not None, "bounded creation probe failed; no save or retry")
            result["saved"] = backend.save({}, filename="revcut-candidate.SLDPRT")
            save = result["saved"]["save"]
            require(save["ok"] is True and result["saved"]["file_size_bytes"] >= 512 and
                    zero_codes(save, "save_errors", "save_warnings") and not save.get("warnings"), "candidate save failed or warned")
            record(out/"saved.json", result["saved"])
        else:
            mode = result["open"].get("open_mode", {})
            require(mode.get("actual") == "resolved" and mode.get("actual_read_only") is True and
                    mode.get("view_only") is False and not mode.get("observation_error") and
                    _com_value(doc, "IsOpenedReadOnly") is True, "actual read-only resolved mode unproven")
            features = [f for f in _features(doc) if _com_value(f, "GetTypeName2") == "RevCut"]
            require(len(features) == 1, "saved model does not have exactly one RevCut")
            sub, sketches = _com_value(features[0], "GetFirstSubFeature"), []
            for _ in range(100):
                if sub is None:
                    break
                if _com_value(sub, "GetTypeName2") == "ProfileFeature":
                    sketches.append(sub)
                sub = _com_value(sub, "GetNextSubFeature")
            else:
                raise RuntimeError("absorbed profile traversal truncated")
            require(len(sketches) == 1, "saved RevCut lacks one exact absorbed profile")
            sketch = _com_value(sketches[0], "GetSpecificFeature2")
            axis = observe_offset_rectangle_axis(sketch, observe_rectangle_profile(sketch))
            _require_standard_origin_plane(backend.app, doc, sketch, _sketch_transform(sketch), front_only=True)
            result["definition"] = {}
            observe_revcut_definition(backend.app, doc, features[0], axis, backend.constants, result["definition"])
            _single_solid(doc)
            result["measurement"] = measure_part_windows(document=doc)
            require(result["measurement"]["ok"] is True, "reader measurement failed")
            revcut.verify_metrics(result["measurement"]["metrics"], after=True)
            result["diagnostics"] = _diagnose_features(doc, 500)
            require(result["diagnostics"]["healthy"] is True and result["diagnostics"]["truncated"] is False, "reader unhealthy")
            require(_com_value(doc, "GetSaveFlag") is False, "read-only observation dirtied model")
            require(_com_value(doc, "SelectionManager").GetSelectedObjectCount2(-1) == 0, "reader selection remains")
            result["file_sha256"] = digest(target)
            require(result["file_sha256"] == prior["saved"]["file_sha256"], "reader modified disk file")
        result["bounded_probe_passed"] = True
    except BaseException as exc:
        result.setdefault("error", dict(type=type(exc).__name__, message=str(exc)))
    finally:
        result["lifecycle"] = shutdown(backend)
        if result["lifecycle"]["cleanup_errors"] or result["lifecycle"]["cad_exit_code"] != 0:
            result["bounded_probe_passed"] = False
            result.setdefault("error", dict(type="RevCutLifecycleIncomplete", message="owned native exit not clean or not observed"))
        try:
            result["fixture_sha256_after"] = digest(args.fixture)
            if result["fixture_sha256_after"] != args.fixture_sha256:
                result["bounded_probe_passed"] = False
                result.setdefault("error", dict(type="FixtureChanged", message="frozen input changed"))
            if args.phase == "reader" and "file_sha256" in result:
                result["file_sha256_after_close"] = digest(target)
                if result["file_sha256_after_close"] != result["file_sha256"]:
                    result["bounded_probe_passed"] = False
                    result.setdefault("error", dict(type="SavedFileChanged", message="reader disk file changed"))
        except Exception as exc:
            result["bounded_probe_passed"] = False
            result["cleanup_errors"].append(dict(stage="final-file-hashes", error=str(exc)))
            result.setdefault("error", dict(type=type(exc).__name__, message=str(exc)))
        record(out/"report.json", result)
    return 0 if result["bounded_probe_passed"] else 1


def main(argv=None):
    args = parser().parse_args(argv)
    require(sys.platform == "win32", "native Windows only; no CAD launched")
    require(args.fixture.is_file() and args.fixture.suffix.lower() == ".sldprt", "frozen SLDPRT fixture required")
    require(digest(args.fixture) == args.fixture_sha256, "fixture SHA-256 mismatch")
    source = check_source(args.expected_head)
    args.output_dir = args.output_dir.resolve()
    if args.phase:
        return worker(args, source)
    args.output_dir.mkdir(exist_ok=False)
    record(args.output_dir/"source.json", source)
    reports = []
    for phase in ("writer", "reader"):
        command = [sys.executable, str(Path(__file__).resolve()), "--phase", phase,
                   "--expected-head", args.expected_head, "--fixture", str(args.fixture.resolve()),
                   "--fixture-sha256", args.fixture_sha256, "--output-dir", str(args.output_dir),
                   "--swconst-tlb", str(args.swconst_tlb.resolve()), "--sldworks-tlb", str(args.sldworks_tlb.resolve()),
                   "--executable", str(args.executable.resolve())]
        with (args.output_dir/(phase+".log")).open("x", encoding="utf-8") as log:
            child = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
            try:
                code = child.wait(timeout=600)
            except subprocess.TimeoutExpired:
                record(args.output_dir/"blocked.json", dict(phase=phase, worker_pid=child.pid,
                    outcome_unknown=True, forced_exit=False, message="timeout; no retry/kill; Codex must inspect owned host"))
                return 1
        reports.append(dict(phase=phase, worker_exit_code=code))
        if code != 0:
            record(args.output_dir/"blocked.json", dict(phases=reports, full_acceptance_eligible=False))
            return 1
    record(args.output_dir/"summary.json", dict(source=source, phases=reports, bounded_probe_passed=True,
        native_execution_verified=False, full_acceptance_eligible=False,
        remaining=["global Boolean/section/point/fault collection", "public three-route native creation", "Codex independent review"]))
    return 2  # Deliberately not a green full-native gate.


if __name__ == "__main__":
    raise SystemExit(main())
