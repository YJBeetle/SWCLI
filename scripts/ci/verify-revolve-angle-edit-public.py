"""Exercise the public angle edit through the CLI and reopen in a fresh native host."""
import argparse
import importlib.util
import json
from pathlib import Path
import sys

from swcli.hosts.windows import _com_value
from swcli.hosts.windows_revolve_angle_edit import observe_offset_revolve

spec = importlib.util.spec_from_file_location(
    "_revolve_edit_fixture", Path(__file__).with_name("verify-revolve-angle-edit-native.py"))
fixture_gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture_gate)
native = fixture_gate.native
require = native.require
ARTIFACT = "offset-90.SLDPRT"


def writer(args, root, source):
    module = native.sweep.modeling_gate()
    root.mkdir()
    gate = module.ModelingSmoke(directory=root, host_directory=str(root),
                                endpoint=args.endpoint, request_timeout_seconds=45)
    gate.record_path.touch(exist_ok=False)
    try:
        gate.record["writer_host"] = gate.health()["host"]
        gate.require_empty()
        working = root / "source-copy.SLDPRT"
        working.write_bytes(source.read_bytes())
        record = gate.record
        record["source_sha256"] = native.digest(working)
        document = gate.command("document", "open", working, "--mode", "resolved")["document"]["document_id"]
        gate.command("document", "lease", "acquire", "--ttl-seconds", "900", document=document)
        listed = gate.command("feature", "list", "--revolves", document=document)
        require(listed["scope"] == "part-revolves" and listed["count"] == 1, "expected one registered revolve")
        feature = listed["features"][0]["feature_id"]
        before = gate.command("document", "inspect", document=document)["document"]
        stamp = before["update_stamp"]

        def edit(at, feature_id=feature):
            return ["feature", "set-revolve-angle", feature_id, "--angle-deg", "90", "--if-update-stamp", at]

        gate.write(*edit(stamp + 1), document=document, expected_error="DocumentUpdateConflict")
        gate.write(*edit(stamp, "f-000000"), document=document, expected_error="FeatureNotFound")
        gate.command(*edit(stamp), document=document, session=gate.session + "-other",
                     lease=gate.leases[document], expected_error="DocumentLeaseConflict")
        require(gate.command("document", "inspect", document=document)["document"] == before,
                "refused requests changed the original document")
        changed = gate.write(*edit(stamp), document=document)
        require(changed["feature_id"] == feature and all(changed["mutation"].values()),
                "public edit receipt did not commit the exact displayed feature")
        again = gate.write(*edit(changed["document"]["update_stamp"]), document=document,
                           expected_error="RevolveDefinitionMismatch")
        require(not any(again["mutation"].values()), "repeat crossed the setter boundary")
        output = root / ARTIFACT
        saved = gate.write("document", "save-as", output, document=document)
        require(saved["api_saved"] and saved["save_errors"] == saved["save_warnings"] == 0
                and not saved["document"]["modified"] and saved["artifact"]["size_bytes"] == output.stat().st_size,
                "edited part did not save cleanly")
        gate.close(document)
        fresh = gate.command("document", "open", output, "--mode", "resolved", "--read-only")
        readonly = fresh["document"]["document_id"]
        require(fresh["open_mode"]["actual_read_only"] is True, "writer read-only control did not reopen read-only")
        gate.command("document", "lease", "acquire", "--ttl-seconds", "900", document=readonly)
        found = gate.command("feature", "list", "--revolves", document=readonly)["features"]
        require(len(found) == 1, "read-only control could not resolve the exact feature")
        denied = gate.write(*edit(fresh["document"]["update_stamp"], found[0]["feature_id"]),
                            document=readonly, expected_error="DocumentReadOnly")
        require(not any(denied["mutation"].values()), "read-only request crossed the setter boundary")
        gate.close(readonly)
        gate.require_empty()
        require(native.digest(working) == record["source_sha256"] == native.digest(source),
                "input source or input copy changed")
        record["writer_output"] = dict(path=str(output), sha256=native.digest(output),
                                      definition=changed["after"]["definition"], metrics=changed["after"]["metrics"])
        record["success"] = True
    except Exception as exc:
        gate.record["first_error"] = dict(type=type(exc).__name__, message=str(exc))
        raise
    finally:
        gate.cleanup()
        if gate.record["cleanup_errors"]:
            gate.record["success"] = False
        gate.record["state"] = "completed"
        gate.checkpoint("finished")
    return 0 if gate.record["success"] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--solidworks-exe", type=Path)
    parser.add_argument("--endpoint", help="internal writer mode")
    args = parser.parse_args()
    if not native._native_windows():
        parser.error("native Windows is required")
    root, source = args.output_dir.resolve(), args.fixture.resolve(strict=True)
    if args.endpoint:
        return writer(args, root, source)
    if args.solidworks_exe is None:
        parser.error("--solidworks-exe is required")
    image = args.solidworks_exe.resolve(strict=True)
    root.mkdir()
    report = {"success": False}

    def save():
        native.persist(root / "report.json", report)

    def probe(output, endpoint):
        return [sys.executable, "-I", str(Path(__file__).resolve()), "--fixture", str(source),
                "--output-dir", str(output), "--endpoint", endpoint]

    try:
        writer_report = report["writer"] = {}
        artifact = native.run_writer(root, source, image, writer_report, save,
                                     probe_factory=probe, artifact_name=ARTIFACT)
        reader = report["reader"] = {}
        require(writer_report["exit_confirmed"] is True, "writer exit was not confirmed")
        with native.direct_host(image, reader, save) as app:
            require(reader["identity"]["creation_timestamp"] >= writer_report["exit_observed_timestamp"],
                    "reader did not start after the writer exited")
            output = Path(artifact["path"])
            document = fixture_gate.open_part(app, output, True, reader, save)
            try:
                reader["observed"], _ = observe_offset_revolve(app, document, fixture_gate.revolve(app, document), 90)
                require(json.loads(json.dumps(reader["observed"]["definition"])) == artifact["definition"]
                        and not _com_value(document, "GetSaveFlag"), "reopened definition or dirty state differs")
            finally:
                native.close_document(app, document, reader)
            reader["output_sha256"] = native.digest(output)
            require(reader["output_sha256"] == artifact["sha256"], "read-only process changed saved bytes")
        report["success"] = True
    except Exception as exc:
        report["first_error"] = dict(type=type(exc).__name__, message=str(exc))
        raise
    finally:
        save()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
