"""Run the bounded loft acceptance on the scheduled Windows VM."""

import argparse
import hashlib
import importlib.util
import os
from pathlib import Path
import sys

from swcli.hosts.windows import _com_value
from swcli.hosts.windows_feature_inspection import _same, _state
from swcli.hosts.windows_sketch_inspection import _list_features, inspect_sketch_windows
from swcli.hosts.windows_lofts import observe_loft_box, read_definition, verify_section
from swcli.loft_geometry import verify_loft_metrics


def modeling_gate():
    path = Path(__file__).with_name("verify-modeling.py")
    spec = importlib.util.spec_from_file_location("_loft_modeling_gate", path)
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
    return [by_name[names[role]] for role in ("start", "end")]


def reopened_definition(path, name, names):
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    try:
        app = win32com.client.GetActiveObject("SldWorks.Application")
        doc = _com_value(app, "ActiveDoc")
        require(_com_value(app, "RevisionNumber") == "33.5.0" and
                Path(_com_value(doc, "GetPathName")).resolve() == path and
                _com_value(doc, "IsOpenedReadOnly") is True,
                "ROT does not identify the exact reopened read-only part")
        selection = _com_value(doc, "SelectionManager")
        before, edit_before, foreground_before = _state(app, doc)
        require(selection.GetSelectedObjectCount2(-1) == 0 and not before["modified"],
                "reopened part must start clean with empty selection")
        features = tuple(_list_features(app, doc))
        loft = [item for item in features if _com_value(item, "GetTypeName2") == "Blend"]
        require(len(loft) == 1 and _com_value(loft[0], "Name") == name,
                "saved part lacks the exact named native loft")
        sources = []
        observations = []
        for role, y_mm in (("start", 0), ("end", 30)):
            candidates = [item for item in features if _com_value(item, "Name") == names[role]
                          and _com_value(item, "GetTypeName2") == "ProfileFeature"]
            require(len(candidates) == 1, f"reopened {role} sketch is missing or ambiguous")
            sources.append(candidates[0])
            observation = inspect_sketch_windows(app=app, document=doc, sketch_feature=candidates[0], max_segments=1)
            verify_section(observation, y_mm)
            observations.append(observation)
        cleanup_errors = []

        def cleanup(stage, call):
            try:
                call()
            except Exception as exc:
                cleanup_errors.append({"stage": stage, "message": str(exc)})

        try:
            evidence = read_definition(app, doc, loft[0], sources, cleanup)
        except Exception as exc:
            if cleanup_errors:
                raise RuntimeError(f"{exc}; definition cleanup errors: {cleanup_errors}") from exc
            raise
        require(not cleanup_errors, f"definition cleanup errors: {cleanup_errors}")
        after, edit_after, foreground_after = _state(app, doc)
        stamp_before = before.pop("update_stamp")
        stamp_after = after.pop("update_stamp")
        # SW2025 SP5 advances the stamp when AccessSelections rolls the model
        # back and ReleaseSelectionAccess restores it, even on a clean file.
        require(stamp_after - stamp_before in (0, 2) and before == after and
                _same(app, edit_before, edit_after) and _same(app, foreground_before, foreground_after) and
                _com_value(doc, "IsOpenedReadOnly") is True and selection.GetSelectedObjectCount2(-1) == 0,
                "reopened definition access did not restore native state")
        return evidence, {"before": stamp_before, "after": stamp_after}, observations, observe_loft_box(doc)
    finally:
        pythoncom.CoUninitialize()


def run(gate, fixture, names):
    fixture_digest = hashlib.sha256(fixture.read_bytes()).hexdigest()
    working = gate.directory / "loft-input.SLDPRT"
    working.write_bytes(fixture.read_bytes())
    gate.record["fixture_sha256"] = fixture_digest
    opened = gate.command("document", "open", working, "--mode", "resolved")
    document = opened["document"]["document_id"]
    gate.command("document", "lease", "acquire", "--ttl-seconds", "900", document=document)
    start, end = sketch_ids(gate, document, names)
    section_before = [gate.command("sketch", "inspect", sid, document=document) for sid in (start, end)]
    for observation, y_mm in zip(section_before, (0, 30)):
        verify_section(observation, y_mm)
    gate.record["sections_before"] = section_before
    before = gate.command("document", "inspect", document=document)["document"]

    def arguments(stamp, start_id=start, end_id=end):
        return ["feature", "loft", start_id, end_id, "--if-update-stamp", stamp]

    stamp = before["update_stamp"]
    gate.write(*arguments(stamp, end_id="s-000000"), document=document, expected_error="SketchNotFound")
    gate.write(*arguments(stamp + 1), document=document, expected_error="DocumentUpdateConflict")
    gate.command(*arguments(stamp), document=document, session=gate.session + "-other", lease=gate.leases[document],
                 expected_error="DocumentLeaseConflict")
    refused = gate.write(*arguments(stamp, start_id=end, end_id=start), document=document,
                         expected_error="LoftSectionConflict")
    require(not any(refused["mutation"].values()), "swapped roles crossed the native creation boundary")
    require(gate.command("document", "inspect", document=document)["document"] == before,
            "refused writes changed the input")

    made = gate.write(*arguments(stamp), document=document)
    verify_loft_metrics(made["metrics"])
    require(gate.measure(document)["metrics"] == made["metrics"], "created loft measurement changed")
    current = gate.command("document", "inspect", document=document)["document"]
    duplicate = gate.write(*arguments(current["update_stamp"]), document=document,
                            expected_error="LoftBodyConflict")
    require(not any(duplicate["mutation"].values()), "duplicate crossed the native creation boundary")
    require(gate.command("document", "inspect", document=document)["document"] == current,
            "duplicate changed the document")

    saved_path = gate.directory / "loft-output.SLDPRT"
    saved = gate.write("document", "save-as", saved_path, document=document)
    require(saved["save_attempted"] is True and saved["api_saved"] is True and
            saved["save_errors"] == saved["save_warnings"] == 0 and
            saved["document"]["modified"] is False and
            saved["artifact"]["size_bytes"] == saved_path.stat().st_size >= 512,
            "native save receipt is incomplete")
    digest = hashlib.sha256(saved_path.read_bytes()).hexdigest()
    gate.record["output_sha256"] = digest
    gate.close(document)
    reopened = gate.command("document", "open", saved_path, "--mode", "resolved", "--read-only")
    fresh = reopened["document"]["document_id"]
    mode = reopened["open_mode"]
    require(fresh != document and reopened["read_only"] is True and mode["actual_read_only"] is True and
            mode["actual"] == "resolved" and mode["view_only"] is False and
            reopened["api_errors"] == reopened["api_warnings"] == 0 and
            reopened["document"]["modified"] is False, "expected clean, actual resolved read-only reopen")
    fresh_start, fresh_end = sketch_ids(gate, fresh, names)
    gate.command("document", "lease", "acquire", "--ttl-seconds", "900", document=fresh)
    require(gate.measure(fresh)["metrics"] == made["metrics"], "reopened loft measurement changed")
    refused = gate.write(*arguments(reopened["document"]["update_stamp"], fresh_start, fresh_end),
                         document=fresh, expected_error="DocumentReadOnly")
    require(not any(refused["mutation"].values()), "read-only write crossed the native creation boundary")
    gate.checkpoint("read-reopened-definition")
    definition, stamps, sections, box = reopened_definition(saved_path, made["feature"]["name"], names)
    gate.record["sections_after"] = sections
    for prior, observed in zip(section_before, sections):
        for field in ("model_to_sketch_transform", "segments"):
            require(prior[field] == observed[field], "saved loft section geometry changed")
    require(box == made["bounding_box"], "saved loft bounding box changed")
    gate.record.update(reopened_definition=definition, definition_probe_update_stamps=stamps)
    require(gate.record["reopened_definition"] == made["definition"], "saved loft definition changed")
    gate.close(fresh)
    require(hashlib.sha256(saved_path.read_bytes()).hexdigest() == digest, "saved output changed after reopen")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--endpoint", default=os.environ.get("SWCLI_ENDPOINT"))
    parser.add_argument("--start-name", default="LoftStart")
    parser.add_argument("--end-name", default="LoftEnd")
    args = parser.parse_args()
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
        run(gate, args.fixture.resolve(), {"start": args.start_name, "end": args.end_name})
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
