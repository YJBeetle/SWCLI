"""Verify one offset revolve angle edit with a separate read-only process."""
import argparse
import importlib.util
from pathlib import Path

from swcli.hosts.windows import _com_value
from swcli.hosts.windows_documents import open_windows_document_with_handle
from swcli.hosts.windows_feature_inspection import _FeatureError
from swcli.hosts.windows_native_files import save_as_native_windows
from swcli.hosts.windows_revolve_angle_edit import edit_offset_revolve_angle, observe_offset_revolve
from swcli.hosts.windows_sketch_inspection import _list_features

spec = importlib.util.spec_from_file_location(
    "_owned_native_sweep_gate", Path(__file__).with_name("run-sweep-arc-native.py"))
native = importlib.util.module_from_spec(spec)
spec.loader.exec_module(native)
require = native.require


def open_part(app, path, read_only, record, save):
    receipt, document = open_windows_document_with_handle(str(path), app=app, read_only=read_only, mode="resolved")
    record["open"] = receipt
    save()
    mode = receipt.get("open_mode", {})
    require(receipt["ok"] is True and document is not None and mode["actual"] == "resolved"
            and mode["actual_read_only"] is read_only and mode["view_only"] is False
            and receipt["api_errors"] == receipt["api_warnings"] == 0 and not receipt["document"]["modified"],
            "part did not open in the expected mode")
    return document


def revolve(app, document):
    features = [f for f in _list_features(app, document) if _com_value(f, "GetTypeName2") == "Revolution"]
    require(len(features) == 1, "expected one Revolution")
    return features[0]


def refusal(app, document, feature, record, code, *, offset=0, angle=90):
    stamp = _com_value(document, "GetUpdateStamp")
    modified = _com_value(document, "GetSaveFlag")
    try:
        edit_offset_revolve_angle(app, document, feature, expected_update_stamp=stamp + offset,
                                  angle_deg=angle, evidence=record)
    except _FeatureError as exc:
        record["error"] = dict(code=exc.code, message=str(exc))
        require(exc.code == code and not any(record["mutation"].values()), "refusal reached mutation")
        require(_com_value(document, "GetSaveFlag") == modified
                and _com_value(document, "GetUpdateStamp") - stamp in (0, 2),
                "refusal changed the document")
    else:
        raise RuntimeError("edit unexpectedly accepted")


def run(root, image, source, report, save):
    working = root / "source-copy.SLDPRT"
    contents = source.read_bytes()
    working.write_bytes(contents)
    output = root / "offset-90.SLDPRT"
    writer = report["writer"] = {}
    with native.direct_host(image, writer, save) as app:
        document = open_part(app, working, False, writer, save)
        try:
            feature = revolve(app, document)
            refusal(app, document, feature, writer.setdefault("bad_angle", {}),
                    "UnsupportedRevolveEditAngle", angle=45)
            refusal(app, document, feature, writer.setdefault("stale_stamp", {}), "DocumentUpdateConflict", offset=1)
            edit = writer["edit"] = {}
            edit_offset_revolve_angle(app, document, feature,
                                      expected_update_stamp=_com_value(document, "GetUpdateStamp"),
                                      angle_deg=90, evidence=edit)
            refusal(app, document, feature, writer.setdefault("repeat", {}), "RevolveDefinitionMismatch")
            repeated, _ = observe_offset_revolve(app, document, feature, 90)
            require(repeated == edit["after"], "repeat refusal changed the edited model")
            writer["save"] = saved = save_as_native_windows(str(output), document=document)
            require(saved["ok"] and saved["api_saved"] and saved["save_errors"] == saved["save_warnings"] == 0
                    and not saved["document"]["modified"], "edited part did not save cleanly")
            writer["output_sha256"] = native.digest(output)
        finally:
            save()
            native.close_document(app, document, writer)
    reader = report["reader"] = {}
    require(writer["exit_confirmed"] is True and writer["native_exit_code"] == 0, "writer exit unconfirmed")
    with native.direct_host(image, reader, save) as app:
        require(reader["identity"]["creation_timestamp"] >= writer["exit_observed_timestamp"],
                "reader did not start after writer exit")
        document = open_part(app, output, True, reader, save)
        try:
            feature = revolve(app, document)
            refusal(app, document, feature, reader.setdefault("read_only_refusal", {}), "DocumentReadOnly")
            reader["observed"], _ = observe_offset_revolve(app, document, feature, 90)
            require(reader["observed"]["definition"] == writer["edit"]["after"]["definition"]
                    and not _com_value(document, "GetSaveFlag"), "reader definition or dirty state differs")
        finally:
            save()
            native.close_document(app, document, reader)
        reader["output_sha256"] = native.digest(output)
        require(reader["output_sha256"] == writer["output_sha256"], "saved file bytes changed during readback")
    require(source.read_bytes() == working.read_bytes() == contents, "original or source copy changed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--solidworks-exe", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    if not native._native_windows():
        parser.error("native Windows is required")
    root = args.output_dir.resolve()
    root.mkdir()
    report = {"success": False}

    def save():
        native.persist(root / "report.json", report)

    try:
        run(root, args.solidworks_exe.resolve(strict=True), args.fixture.resolve(strict=True), report, save)
        report["success"] = True
    except Exception as exc:
        report["first_error"] = dict(type=type(exc).__name__, message=str(exc))
        raise
    finally:
        save()


if __name__ == "__main__":
    main()
