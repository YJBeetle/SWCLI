"""Run installed CLI, SDK and MCP acceptance against one owned native Windows daemon."""

import argparse
import hashlib
import json
import os
from pathlib import Path
from runpy import run_path
import shutil
import sys
from uuid import uuid4

from swcli import drawing_table_instances as instance
from swcli.mcp import DaemonBridge
from swcli.result_schemas import validate_operation_result
from swcli.sdk import Client

base = run_path(str(Path(__file__).with_name("verify-modeling.py")))
require = base["require"]
SHEET = "Sheet1"
REVISION_TEXT = "中文修订说明"
TEMPLATE_SHA = "0839ab3750340cf7fb4befd5cc5da896dea2cfc327eedcd84842327f039ff2af"
FIXTURES = {
    "hole": ("drilled-plate.SLDPRT", "drilled-plate.SLDDRW", "drilled-plate-with-hole-table.SLDDRW"),
    "revision": ("detail-fixture.SLDPRT", "detail-label-B.SLDDRW", "revision-public.SLDDRW"),
}
FIXTURES["hole-english"] = FIXTURES["hole"]
ENGLISH_DIGESTS = {
    "drilled-plate.SLDPRT": "6c2790edf01d03f567170c6d5376a555203182a286a0a75c58f7f849c77b0482",
    "drilled-plate.SLDDRW": "5532e0cbca6dc97e2d37089a501679165c931640217bee7d55acf50c15996945",
}
FIXTURE_DIGESTS = {
    "drilled-plate.SLDPRT": "c2d1ebf72c23be59dfc2e987f89f4d40b2221d9c7a323414ee293d4e76b38452",
    "drilled-plate.SLDDRW": "bde7a86d9a2ded20c892c53975fd44fed232802eb28ba07b5d1c777dba79a4fc",
    "detail-fixture.SLDPRT": "542c6532f82caf3dba73879b2fb8ef77ed90d8b3bb357371a6492fa89fb933a1",
    "detail-label-B.SLDDRW": "68e988b023ca4fa11dd6a0603cc853d993fe018f9052dd1068116d110e009aa3",
}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fixture_digests(suite, drawing_name, drawing_digest):
    if suite == "hole-english" and drawing_digest == ENGLISH_DIGESTS[drawing_name]:
        return ENGLISH_DIGESTS
    return FIXTURE_DIGESTS


class TableGate(base["ModelingSmoke"]):
    def open_file(self, path, read_only):
        result = self.command("document", "open", path, "--mode", "resolved",
                              *(("--read-only",) if read_only else ()))
        mode = result["open_mode"]
        require(mode["actual_read_only"] is read_only and mode["view_only"] is False
                and mode["actual"] == "resolved" and result["api_errors"] == result["api_warnings"] == 0
                and not result["document"]["modified"],
                "native file did not open clean in the requested actual resolved access mode")
        require(Path(result["document"]["path"]).samefile(path), "native document path differs from the input")
        return result["document"]["document_id"]

    def context(self, document, *, write=False):
        current = self.command("document", "inspect", document=document)["document"]
        result = dict(document_id=document, expected_update_stamp=current["update_stamp"])
        if write:
            result["lease_id"] = self.leases[document]
        return result

    def sdk(self):
        return Client(endpoint=self.endpoint, session_id=self.session,
                      timeout_seconds=self.request_timeout_seconds).drawing

    def mcp(self, operation, parameters, context, name):
        bridge = DaemonBridge(endpoint=self.endpoint, session_id=self.session,
                              timeout_seconds=self.request_timeout_seconds)
        discovered = bridge.call("capabilities", {"operation": operation})
        require(discovered["success"] and operation in discovered["result"]["operation_schemas"],
                f"MCP did not discover {operation}")
        response = bridge.call("execute", dict(operation=operation, parameters=parameters, **context))
        self.record[name] = response
        self.checkpoint(name)
        if response["success"]:
            validate_operation_result(operation, response["result"])
        return response

    def hole_parameters(self, part):
        # The saved fixture contract names the view. The public operation
        # resolves it through IDrawingDoc.GetViews and checks its geometry.
        contract = self.fixture_contract
        return dict(sheet=SHEET, parent_view=contract["parent_view"], source_document_id=part,
                    configuration=contract["configuration"])

    def check_hole(self, table, suite):
        if suite == "hole-english":
            feature, header, through = "Hole Table1", ["TAG", "X LOC", "Y LOC", "SIZE"], "THRU"
        else:
            feature, through = "孔表1", "贯穿"
            header = ["<FONT size=3.5>标签", "<FONT size=3.5>X 位置",
                      "<FONT size=3.5>Y 位置", "<FONT size=3.5>大小"]
        require(table["feature"] == feature and table["raw_rows"] == table["rows"]
                and table["rows"][0] == header, "hole table identity or locale formatting differs")
        require(table["location_use_document_precision"] is True
                or table["location_precision"] == 2, "hole table location precision differs")
        expected = {"A1": (12, 12, 4), "B1": (30, 20, 6)}
        require(len(table["holes"]) == 2, "hole table has the wrong number of rows")
        for row in table["holes"]:
            for name, value in zip(("x_mm", "y_mm", "diameter_mm"), expected.pop(row["tag"])):
                base["near"](row[name], value, "hole geometry differs from the fixture")
        require(not expected and [row[-1] for row in table["rows"][1:]] ==
                [f"<MOD-DIAM>0.16 {through}", f"<MOD-DIAM>0.24 {through}"], "diameter callouts differ")

    def save_drawing(self, drawing, target):
        result = self.write("document", "save-as", target, document=drawing)
        require(result["api_saved"] is True and result["save_errors"] == result["save_warnings"] == 0
                and not result["document"]["modified"] and target.is_file(),
                "native save of the table instance failed")
        return digest(target)

    def save_phase(self, suite, template, drawing, part, saved):
        self.command("document", "lease", "acquire", "--ttl-seconds", 600, document=drawing)
        context = self.context(drawing, write=True)
        sdk = self.sdk()
        if suite in ("hole", "hole-english"):
            params = self.hole_parameters(part)
            stale = sdk.hole_table.insert(**params, **dict(context, expected_update_stamp=context["expected_update_stamp"] + 1))
            self.record["sdk_stale"] = dict(stale.raw)
            require(not stale.ok and stale.error.code == "DocumentUpdateConflict", "stale hole-table write was not refused")
            source = params["source_document_id"]
            options = (source, "--sheet", SHEET, "--parent-view", params["parent_view"],
                       "--configuration", params["configuration"], "--if-update-stamp", context["expected_update_stamp"])
            request_id = uuid4().hex
            written = self.write("drawing", "hole-table", "insert", *options, document=drawing, request_id=request_id)
            self.check_hole(written["table"], suite)
            require(all(written["mutation"].values()), "hole insertion omitted the mutation receipt")
            replay = self.write("drawing", "hole-table", "insert", *options, document=drawing, request_id=request_id)
            require(self.record["events"][-1]["result"]["replayed"] is True
                    and replay == written, "hole insertion request did not replay")
            refused = self.mcp(instance.HOLE_INSERT, params, self.context(drawing, write=True), "duplicate-hole")
            require(not refused["success"] and refused["result"]["mutation"]["attempted"] is False,
                    "a second hole table reached the native insert")
        else:
            require(template is not None and digest(template) == TEMPLATE_SHA, "the exact installed revision template is required")
            written = self.write("drawing", "revision-table", "insert", "--sheet", SHEET, "--template", template,
                                 "--if-update-stamp", context["expected_update_stamp"], document=drawing)
            require(all(written["mutation"].values()) and written["row_attempted"], "revision A creation receipt differs")
            require([item["revision"] for item in written["table"]["revisions"]] == ["A"], "revision A was not created")
            row = written["table"]["revisions"][0]["row"]
            column = written["table"]["columns"].index(303)
            original = written["table"]["rows"][row][column]
            context = self.context(drawing, write=True)
            stale = sdk.revision_table.edit(sheet=SHEET, expected_text="wrong prior revision description",
                                            replacement=REVISION_TEXT, **context)
            self.record["sdk_stale"] = dict(stale.raw)
            require(not stale.ok and stale.result["mutation"]["attempted"] is False, "stale revision text reached the setter")
            result = sdk.revision_table.edit(sheet=SHEET, expected_text=original, replacement=REVISION_TEXT, **context)
            self.record["sdk_write"] = dict(result.raw)
            self.checkpoint("sdk-revision-write")
            written = result.require_result()
            validate_operation_result(instance.REVISION_EDIT, written)
            require(written["changed"] and all(written["mutation"].values())
                    and written["table"]["rows"][row][column] == REVISION_TEXT, "revision description did not round-trip")
            noop = self.mcp(instance.REVISION_EDIT, dict(sheet=SHEET, expected_text=REVISION_TEXT, replacement=REVISION_TEXT),
                            self.context(drawing, write=True), "revision-noop")
            require(noop["success"] and not noop["result"]["changed"]
                    and not any(noop["result"]["mutation"].values()), "revision no-op attempted to write")
        self.record["written_table"] = written["table"]
        self.record["saved_sha256"] = self.save_drawing(drawing, saved)

    def reopen_phase(self, suite, drawing, part, writer):
        context = self.context(drawing)
        if suite in ("hole", "hole-english"):
            params = self.hole_parameters(part)
            typed = self.sdk().hole_table.inspect(**params, **context)
            self.record["sdk_read"] = dict(typed.raw)
            checked = typed.require_result()
            self.check_hole(checked["table"], suite)
            mcp = self.mcp(instance.HOLE_INSPECT, params, context, "read-hole")
        else:
            typed = self.sdk().revision_table.inspect(sheet=SHEET, **context)
            self.record["sdk_read"] = dict(typed.raw)
            checked = typed.require_result()
            mcp = self.mcp(instance.REVISION_INSPECT, dict(sheet=SHEET), context, "read-revision")
            output = self.directory / "revision-public.pdf"
            printed = self.command("drawing", "revision-table", "print-pdf", "--sheet", SHEET, "--output", output,
                                   "--if-update-stamp", context["expected_update_stamp"], document=drawing)
            require(printed["print_attempted"] and printed["source_unchanged"] and digest(output) == printed["sha256"],
                    "virtual print artifact did not match the public receipt")
            self.record["print"] = printed
            duplicate = self.mcp(instance.REVISION_PRINT, dict(sheet=SHEET, output=str(output)), context, "existing-pdf")
            require(not duplicate["success"] and duplicate["result"]["print_attempted"] is False
                    and digest(output) == printed["sha256"], "existing PDF was not protected")
        require(mcp["success"] and mcp["result"]["table"] == checked["table"] == writer["written_table"],
                "saved table differs after independent read-only reopen")
        later = self.context(drawing)
        require(later == context, "read-only public operations changed the drawing stamp")

    def run_gate(self, args):
        part_name, drawing_name, saved_name = FIXTURES[args.suite]
        files = self.directory / "files"
        files.mkdir()
        part = files / part_name
        saved = files / saved_name
        if args.phase == "save":
            original = files / drawing_name
            shutil.copyfile(args.fixtures / part_name, part)
            shutil.copyfile(args.fixtures / drawing_name, original)
            input_drawing_sha = digest(original)
            expected = fixture_digests(args.suite, drawing_name, input_drawing_sha)
            require(digest(part) == expected[part_name] and input_drawing_sha == expected[drawing_name],
                    "writer input fixture bytes differ")
        else:
            writer = json.loads((args.writer_directory / "modeling.json").read_text(encoding="utf-8"))
            require(writer["success"] and writer["phase"] == "save" and writer["native_suite"] == args.suite
                    and writer["source_head"] == args.source_head
                    and writer["host"]["process_id"] != self.record["host"]["process_id"],
                    "reopen requires the exact successful writer and an independent CAD")
            input_drawing_sha = writer["input_sha256"][drawing_name]
            expected = fixture_digests(args.suite, drawing_name, input_drawing_sha)
            require(input_drawing_sha == expected[drawing_name], "writer used an unrecognized source drawing")
            shutil.copyfile(args.writer_directory / "files" / part_name, part)
            shutil.copyfile(args.writer_directory / "files" / saved_name, saved)
            original = saved
            require(digest(part) == expected[part_name] and digest(saved) == writer["saved_sha256"],
                    "reader did not receive the exact saved bytes")
        if args.suite == "hole-english":
            # The retained unmodified drawing from the Simplified Chinese gate
            # has the same plate geometry and preserves its original view and configuration names.
            if expected is ENGLISH_DIGESTS:
                self.fixture_contract = dict(parent_view="Drawing View1", configuration="Default")
            else:
                self.fixture_contract = dict(parent_view="工程图视图1", configuration="默认")
        else:
            self.fixture_contract = json.loads((args.fixtures / "hole-view.json").read_text(encoding="utf-8"))
        before = {path: digest(path) for path in (part, original)}
        model = self.open_file(part, True)
        drawing = self.open_file(original, args.phase == "reopen")
        if args.phase == "save":
            self.save_phase(args.suite, args.revision_template, drawing, model, saved)
        else:
            self.reopen_phase(args.suite, drawing, model, writer)
        self.close(drawing)
        self.close(model)
        self.require_empty()
        require(all(digest(path) == code for path, code in before.items()), "input part or drawing bytes changed")
        self.record["input_sha256"] = {path.name: code for path, code in before.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=tuple(FIXTURES), required=True)
    parser.add_argument("--phase", choices=("save", "reopen"), required=True)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--source-head", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--fixtures", type=Path, required=True)
    parser.add_argument("--revision-template", type=Path)
    parser.add_argument("--writer-directory", type=Path)
    args = parser.parse_args()
    args.output_dir.mkdir()
    cli = (sys.executable, "-I", "-X", "utf8", "-B", "-m", "swcli")
    gate = TableGate(directory=args.output_dir, host_directory=str(args.output_dir), cli=cli,
                     endpoint=args.endpoint, request_timeout_seconds=60)
    gate.record.update(phase=args.phase, source_head=args.source_head, native_suite=args.suite, gate_pid=os.getpid())
    gate.record_path.touch(exist_ok=False)
    try:
        host = gate.record["host"] = gate.health()["host"]
        require(host["platform"] == "windows" and host["revision"] == "33.5.0"
                and host["owned_by_daemon"] is True and host["shared_interactive"] is False,
                "an independently owned native SOLIDWORKS x64 instance is required")
        gate.require_empty()
        gate.run_gate(args)
    except Exception as error:
        gate.record["error"] = dict(type=type(error).__name__, message=str(error))
        raise
    finally:
        gate.cleanup()
        gate.record["success"] = ("error" not in gate.record and not gate.record["cleanup_errors"]
                                  and gate.checkpoint_error is None)
        gate.checkpoint("completed")
    return 0 if gate.record["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
