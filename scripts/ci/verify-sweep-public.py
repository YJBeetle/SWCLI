"""Run the bounded sweep acceptance on the scheduled Windows VM."""

import argparse
import hashlib
import importlib.util
import os
from pathlib import Path
import sys

from swcli.hosts.windows import _com_value
from swcli.hosts.windows_feature_inspection import _same, _state
from swcli.hosts.windows_sketch_inspection import _list_features
from swcli.hosts.windows_sweeps import observe_sweep_definition, verify_sweep_source_geometry
from swcli.sweep_geometry import SWEEP_PATH_LENGTHS_MM, SWEEP_QUARTER_ARC, verify_sweep_metrics


def modeling_gate():
    path = Path(__file__).with_name("verify-modeling.py")
    spec = importlib.util.spec_from_file_location("_sweep_modeling_gate", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def sketch_ids(gate, document, names):
    listed = gate.command("sketch", "list", document=document)["sketches"]
    by_name = {item["name"]: item["sketch_id"] for item in listed}
    require(len(listed) == len(by_name) == 2 and set(by_name) == set(names.values()),
            "expected exactly the two named source sketches")
    return [by_name[names[role]] for role in ("profile", "path")]


def inspect_reopened_definition(app, doc, path, name, names, path_geometry):
    require(_com_value(app, "RevisionNumber") == "33.5.0" and
            Path(_com_value(doc, "GetPathName")).resolve() == path and
            _com_value(doc, "IsOpenedReadOnly") is True,
            "native handle does not identify the exact reopened read-only part")
    selection = _com_value(doc, "SelectionManager")
    before, edit_before, foreground_before = _state(app, doc)
    require(selection.GetSelectedObjectCount2(-1) == 0 and not before["modified"],
            "reopened part must start clean with empty selection")
    features = tuple(_list_features(app, doc))
    sweep = [item for item in features if _com_value(item, "GetTypeName2") == "Sweep"]
    require(len(sweep) == 1 and _com_value(sweep[0], "Name") == name,
            "saved part lacks the exact named native sweep")
    sources = {}
    for role, sketch_name in names.items():
        candidates = [item for item in features if _com_value(item, "Name") == sketch_name
                      and _com_value(item, "GetTypeName2") == "ProfileFeature"]
        require(len(candidates) == 1, f"reopened {role} sketch is missing or ambiguous")
        sources[role] = candidates[0]
        geometry = verify_sweep_source_geometry(app, doc, sources[role], role)
        if role == "path":
            require(geometry == path_geometry, "reopened path geometry differs")
    evidence = {}
    observe_sweep_definition(app, doc, sweep[0], sources, evidence, lambda stage, call: call())
    after, edit_after, foreground_after = _state(app, doc)
    stamp_before = before.pop("update_stamp")
    stamp_after = after.pop("update_stamp")
    # SW2025 SP5 advances the stamp when AccessSelections rolls the model
    # back and ReleaseSelectionAccess restores it, even on a clean file.
    require(stamp_after - stamp_before in (0, 2) and before == after and
            _same(app, edit_before, edit_after) and _same(app, foreground_before, foreground_after) and
            _com_value(doc, "IsOpenedReadOnly") is True and selection.GetSelectedObjectCount2(-1) == 0,
            "reopened definition access did not restore native state")
    return evidence, {"before": stamp_before, "after": stamp_after}


def reopened_definition(path, name, names, path_geometry):
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    try:
        app = win32com.client.GetActiveObject("SldWorks.Application")
        return inspect_reopened_definition(app, _com_value(app, "ActiveDoc"), path, name, names, path_geometry)
    finally:
        pythoncom.CoUninitialize()


def verify_major_arc_refusal(gate, fixture, names):
    contents = fixture.read_bytes()
    working = gate.directory / "sweep-major-arc-input.SLDPRT"
    working.write_bytes(contents)
    gate.record["major_arc_fixture_sha256"] = hashlib.sha256(contents).hexdigest()
    document = gate.command("document", "open", working, "--mode", "resolved")["document"]["document_id"]
    gate.command("document", "lease", "acquire", "--ttl-seconds", "900", document=document)
    profile, path = sketch_ids(gate, document, names)
    before = gate.command("document", "inspect", document=document)["document"]
    refused = gate.write("feature", "sweep", profile, path, "--if-update-stamp", before["update_stamp"],
                         document=document, expected_error="SweepPathConflict")
    require(refused["error"]["message"] == "arc path must follow the 90 degree minor arc",
            "major-arc control did not reach the segment-length boundary")
    require(not any(refused["mutation"].values()), "major arc crossed the native creation boundary")
    require(gate.command("document", "inspect", document=document)["document"] == before,
            "major-arc refusal changed the input document")
    gate.close(document)
    require(working.read_bytes() == contents, "major-arc input copy changed on disk")


def run(gate, fixture, names, path_geometry, *, writer_only=False):
    fixture_digest = hashlib.sha256(fixture.read_bytes()).hexdigest()
    working = gate.directory / "sweep-input.SLDPRT"
    working.write_bytes(fixture.read_bytes())
    gate.record["fixture_sha256"] = fixture_digest
    gate.record["expected_path_geometry"] = path_geometry
    if isinstance(path_geometry, int):
        gate.record["expected_path_length_mm"] = path_geometry
    opened = gate.command("document", "open", working, "--mode", "resolved")
    document = opened["document"]["document_id"]
    gate.command("document", "lease", "acquire", "--ttl-seconds", "900", document=document)
    profile, path = sketch_ids(gate, document, names)
    gate.command("sketch", "inspect", path, document=document)
    before = gate.command("document", "inspect", document=document)["document"]

    def arguments(stamp, profile_id=profile, path_id=path):
        return ["feature", "sweep", profile_id, path_id, "--if-update-stamp", stamp]

    stamp = before["update_stamp"]
    gate.write(*arguments(stamp, path_id="s-000000"), document=document, expected_error="SketchNotFound")
    gate.write(*arguments(stamp + 1), document=document, expected_error="DocumentUpdateConflict")
    gate.command(*arguments(stamp), document=document, session=gate.session + "-other",
                 expected_error="DocumentLeaseConflict")
    refused = gate.write(*arguments(stamp, profile_id=path, path_id=profile), document=document,
                         expected_error="SweepProfileConflict")
    require(not any(refused["mutation"].values()), "swapped roles crossed the native creation boundary")
    require(gate.command("document", "inspect", document=document)["document"] == before,
            "refused writes changed the input")

    made = gate.write(*arguments(stamp), document=document)
    verify_sweep_metrics(made["metrics"], path_geometry)
    verify_sweep_metrics(gate.measure(document)["metrics"], path_geometry)
    current = gate.command("document", "inspect", document=document)["document"]
    duplicate = gate.write(*arguments(current["update_stamp"]), document=document,
                            expected_error="SweepBodyConflict")
    require(not any(duplicate["mutation"].values()), "duplicate crossed the native creation boundary")
    require(gate.command("document", "inspect", document=document)["document"] == current,
            "duplicate changed the document")

    saved_path = gate.directory / "sweep-output.SLDPRT"
    saved = gate.write("document", "save-as", saved_path, document=document)
    require(saved["save_attempted"] is True and saved["api_saved"] is True and
            saved["save_errors"] == saved["save_warnings"] == 0 and
            saved["document"]["modified"] is False and
            saved["artifact"]["size_bytes"] == saved_path.stat().st_size >= 512,
            "native save receipt is incomplete")
    digest = hashlib.sha256(saved_path.read_bytes()).hexdigest()
    gate.record["output_sha256"] = digest
    gate.close(document)
    require(hashlib.sha256(working.read_bytes()).hexdigest() == fixture_digest, "positive input copy changed")
    if writer_only:
        gate.record["writer_output"] = dict(path=str(saved_path), sha256=digest, feature=made["feature"],
                                            definition=made["definition"])
        return
    reopened = gate.command("document", "open", saved_path, "--mode", "resolved", "--read-only")
    fresh = reopened["document"]["document_id"]
    mode = reopened["open_mode"]
    require(fresh != document and reopened["read_only"] is True and mode["actual_read_only"] is True and
            mode["actual"] == "resolved" and mode["view_only"] is False and
            reopened["api_errors"] == reopened["api_warnings"] == 0 and
            reopened["document"]["modified"] is False, "expected clean, actual resolved read-only reopen")
    fresh_profile, fresh_path = sketch_ids(gate, fresh, names)
    gate.command("sketch", "inspect", fresh_path, document=fresh)
    verify_sweep_metrics(gate.measure(fresh)["metrics"], path_geometry)
    refused = gate.write(*arguments(reopened["document"]["update_stamp"], fresh_profile, fresh_path),
                         document=fresh, expected_error="DocumentReadOnly")
    require(not any(refused["mutation"].values()), "read-only write crossed the native creation boundary")
    gate.checkpoint("read-reopened-definition")
    definition, stamps = reopened_definition(saved_path, made["feature"]["name"], names, path_geometry)
    gate.record.update(reopened_definition=definition, definition_probe_update_stamps=stamps)
    require(gate.record["reopened_definition"] == made["definition"], "saved sweep definition changed")
    gate.close(fresh)
    require(hashlib.sha256(saved_path.read_bytes()).hexdigest() == digest, "saved output changed after reopen")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--endpoint", default=os.environ.get("SWCLI_ENDPOINT"))
    parser.add_argument("--profile-name", default="SweepCircle")
    parser.add_argument("--path-name", default="SweepLine")
    path = parser.add_mutually_exclusive_group()
    path.add_argument("--path-length-mm", type=int, choices=SWEEP_PATH_LENGTHS_MM, default=30)
    path.add_argument("--quarter-arc", action="store_true")
    parser.add_argument("--major-arc-fixture", type=Path,
                        help="separate 270 degree negative control with the same center and endpoints")
    parser.add_argument("--writer-only", action="store_true")
    args = parser.parse_args()
    if args.writer_only and not args.quarter_arc:
        parser.error("--writer-only requires --quarter-arc")
    if args.quarter_arc != (args.major_arc_fixture is not None):
        parser.error("--quarter-arc and --major-arc-fixture must be used together")
    if args.major_arc_fixture and args.major_arc_fixture.resolve() == args.fixture.resolve():
        parser.error("the major-arc control must use a separate fixture")
    if sys.platform != "win32":
        parser.error("native Windows is required")
    modeling = modeling_gate()
    directory = args.output_dir.resolve()
    directory.mkdir()
    gate = modeling.ModelingSmoke(directory=directory, host_directory=str(directory),
                                   endpoint=args.endpoint or modeling.DEFAULT_ENDPOINT,
                                   request_timeout_seconds=45)
    gate.record_path.touch(exist_ok=False)
    try:
        names = {"profile": args.profile_name, "path": args.path_name}
        if args.writer_only:
            gate.record["writer_host"] = gate.health()["host"]
            gate.require_empty()
        if args.major_arc_fixture:
            verify_major_arc_refusal(gate, args.major_arc_fixture.resolve(), names)
        run(gate, args.fixture.resolve(), names, SWEEP_QUARTER_ARC if args.quarter_arc else args.path_length_mm,
            writer_only=args.writer_only)
        if args.writer_only:
            require(gate.health()["host"] == gate.record["writer_host"], "writer native host changed")
            gate.require_empty()
        gate.record["success"] = True
    except Exception as exc:
        gate.record["first_error"] = {"type": type(exc).__name__, "message": str(exc)}
        raise
    finally:
        gate.cleanup()
        if gate.record["cleanup_errors"]:
            gate.record["success"] = False
        gate.record["state"] = "completed"
        gate.checkpoint("finished")
    return 0 if gate.record["success"] else 1


if __name__ == "__main__":
    sys.exit(main())
