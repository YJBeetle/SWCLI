"""Exercise the public Base Flange/Tab write and independent read-only reopen."""

import argparse
import hashlib
import json
from pathlib import Path
from runpy import run_path
from uuid import uuid4

from swcli.hosts.windows import _com_value as native_value
from swcli.hosts.windows_sheet_metal import _observe, calibrated_part_template
from swcli.hosts.windows_sketches import _features
from swcli.mcp import DaemonBridge
from swcli.result_schemas import validate_operation_result
from swcli.sdk import Client


ACTION = "feature.sheet-metal-base-flange"
PART_FILENAME = "base-flange.SLDPRT"
PHASE = "sheet-metal-base-flange"
base = run_path(str(Path(__file__).with_name("verify-modeling.py")))
require = base["require"]
near = base["near"]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def observe_reopened_native(path, expected_host, name):
    """Supplement public open/inspect with a guarded native definition read."""
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    try:
        app = win32com.client.GetActiveObject("SldWorks.Application")
        require(native_value(app, "GetProcessID") == expected_host["process_id"]
                and native_value(app, "RevisionNumber") == "33.5.0",
                "ROT does not identify the owned independent reader")
        document = native_value(app, "ActiveDoc")
        require(Path(native_value(document, "GetPathName")).samefile(path)
                and native_value(document, "IsOpenedReadOnly") is True
                and native_value(document, "IsOpenedViewOnly") is False
                and native_value(document, "GetSaveFlag") is False,
                "ROT does not identify the exact unmodified resolved read-only part")
        before = native_value(document, "GetUpdateStamp")
        hits = [feature for feature in _features(document)
                if native_value(feature, "GetTypeName2") == "SMBaseFlange"]
        require(len(hits) == 1 and native_value(hits[0], "Name") == name,
                "reopen lost the exact named native Base Flange/Tab")
        evidence = _observe(document, app, hits[0])
        require(native_value(document, "GetUpdateStamp") == before
                and native_value(document, "GetSaveFlag") is False, "native readback changed the saved model")
        return evidence
    finally:
        pythoncom.CoUninitialize()


class BaseFlangeGate(base["ModelingSmoke"]):
    def start_phase(self, phase, source_head):
        self.record["phase"] = phase
        self.record["source_head"] = source_head
        host = self.health()["host"]
        require(host["platform"] == "windows" and host["revision"] == "33.5.0"
                and host["owned_by_daemon"] is True and host["shared_interactive"] is False,
                "requires an independently owned native SW2025 SP5.0 host")
        self.record["host"] = host
        self.require_empty()
        operations = self.command("capabilities", "--full")["operations"]
        require(ACTION in operations, "public Base Flange/Tab capability was not advertised")

    def finish_phase(self):
        self.require_empty(after_case=PHASE)
        self.record["host_after"] = self.health()["host"]
        require(self.record["host"] == self.record["host_after"], "native host changed during phase")
        self.record["cases"].append(PHASE)

    def save(self, template):
        require(calibrated_part_template(template), "official GB part template does not match calibration")
        part = self.command("document", "create", "--type", "part", "--template", template)
        doc = part["document"]["document_id"]
        sketched = self.rectangle(doc, plane="front", width=80, height=40)
        sketch = sketched["sketch"]["sketch_id"]
        stamp = sketched["document"]["update_stamp"]
        self.command("document", "lease", "acquire", "--ttl-seconds", 600, document=doc)
        lease = self.leases[doc]
        before = self.command("document", "inspect", document=doc)["document"]
        require(type(stamp) is int and stamp == before["update_stamp"], "native update stamp changed before controls")

        sdk = Client(endpoint=self.endpoint, session_id=self.session, timeout_seconds=self.request_timeout_seconds)
        stale = sdk.feature.sheet_metal_base_flange(
            sketch_id=sketch, document_id=doc, expected_update_stamp=stamp + 1, lease_id=lease)
        self.record["sdk_stale"] = dict(stale.raw)
        self.checkpoint("sdk-stale-cas")
        error = stale.error
        require(not stale.success and error is not None and error.code == "DocumentUpdateConflict",
                "typed SDK did not enforce CAS")
        bridge = DaemonBridge(endpoint=self.endpoint, session_id=self.session + "-contender",
                              timeout_seconds=self.request_timeout_seconds)
        contender = bridge.call("execute", {"operation": ACTION, "parameters": {"sketch_id": sketch},
                                             "document_id": doc, "expected_update_stamp": stamp, "lease_id": lease})
        self.record["mcp_contender"] = contender
        require(contender["success"] is False and contender["error"]["code"] == "DocumentLeaseConflict",
                "MCP execute did not enforce the exact writer lease")
        require(self.command("document", "inspect", document=doc)["document"] == before,
                "rejected public writes changed native document state")

        request = str(uuid4())
        args = ("feature", "sheet-metal-base-flange", sketch, "--if-update-stamp", stamp)
        created = self.write(*args, document=doc, request_id=request)
        validate_operation_result(ACTION, created)
        require(all(created["mutation"].values()) and created["sketch_id"] == sketch
                and created["feature"]["type"] == "SMBaseFlange", "unverified native feature creation")
        replay = self.write(*args, document=doc, request_id=request)
        require(replay == created and self.record["events"][-1]["result"].get("replayed") is True,
                "the same request ID did not replay the exact receipt")
        self.record["creation"] = created
        self.measure(doc, volume=4800, area=6760)

        artifact = self.directory / PART_FILENAME
        require(not artifact.exists(), "native output path already exists")
        saved = self.write("document", "save-as", str(artifact), document=doc)
        require(saved["api_saved"] is True and saved["save_errors"] == saved["save_warnings"] == 0
                and saved["document"]["modified"] is False and artifact.stat().st_size >= 512,
                "native SLDPRT save failed")
        self.record["artifact_sha256"] = digest(artifact)
        self.close(doc)

    def reopen(self, writer_dir):
        writer = json.loads((writer_dir / "modeling.json").read_text(encoding="utf-8"))
        require(writer["success"] is True and writer["source_head"] == self.record["source_head"]
                and writer["phase"] == "save" and writer["cases"] == [PHASE]
                and writer["cleanup_errors"] == [], "writer did not pass on the exact source head")
        require(writer["host"]["process_id"] != self.record["host"]["process_id"],
                "resolved reopen requires an independent SOLIDWORKS process")
        artifact = writer_dir / PART_FILENAME
        require(digest(artifact) == writer["artifact_sha256"], "saved part SHA changed before reopen")
        self.record["artifact_sha256"] = writer["artifact_sha256"]
        opened = self.command("document", "open", str(artifact), "--read-only", "--mode", "resolved")
        mode = opened["open_mode"]
        require(mode["actual"] == "resolved" and mode["actual_read_only"] is True and mode["view_only"] is False
                and opened["api_errors"] == opened["api_warnings"] == 0 and not opened["document"]["modified"],
                "actual resolved read-only reopen was not verified")
        doc = opened["document"]["document_id"]
        inspection = self.command("document", "inspect", "--detail", "structure", document=doc)
        features = inspection["structure"]["features"]
        present = [row["type"] for row in features["items"]]
        require(not features["truncated"] and all(present.count(kind) == 1
                for kind in ("SMBaseFlange", "SheetMetal", "FlatPattern")), "saved native feature tree changed")
        self.measure(doc, volume=4800, area=6760)
        creation = writer["creation"]
        evidence = observe_reopened_native(artifact, self.record["host"], creation["feature"]["name"])
        for field in ("thickness_mm", "bend_radius_mm", "k_factor"):
            near(evidence["definition"][field], creation["definition"][field], f"reopened {field} changed")
        self.record["native_reopen"] = evidence
        self.close(doc)
        require(digest(artifact) == writer["artifact_sha256"], "read-only reopen changed saved part bytes")


def main(argv=None):
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--phase", choices=("save", "reopen"), required=True)
    parser.add_argument("--template", type=Path)
    parser.add_argument("--writer-directory", type=Path)
    parser.add_argument("--source-head", required=True)
    options, remaining = parser.parse_known_args(argv)
    if options.phase == "save" and (options.template is None or options.writer_directory is not None):
        parser.error("save requires --template and a fresh output directory")
    if options.phase == "reopen" and (options.writer_directory is None or options.template is not None):
        parser.error("reopen requires --writer-directory")

    class Acceptance(BaseFlangeGate):
        def run(self, **unused):
            self.start_phase(options.phase, options.source_head)
            if options.phase == "save":
                self.save(options.template.resolve())
            else:
                self.reopen(options.writer_directory.resolve())
            self.finish_phase()

    base["main"].__globals__["ModelingSmoke"] = Acceptance
    base["main"](remaining)


if __name__ == "__main__":
    main()
