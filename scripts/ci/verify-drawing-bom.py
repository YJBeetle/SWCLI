"""Public Windows gate for a disposable assembly and a persisted parts-only BOM."""

import argparse
from copy import deepcopy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import ntpath


spec = importlib.util.spec_from_file_location(
    "drawing_base", Path(__file__).with_name("verify-drawings.py"))
drawing_base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(drawing_base)
base = drawing_base.base
require = base.require


class BomSmoke(drawing_base.DrawingSmoke):
    def stamp(self, document):
        return self.command("document", "inspect", document=document)["document"]["update_stamp"]

    def list_bom(self, document, lease=None):
        stamp = self.stamp(document)
        result = self.command("drawing", "bom", "list", "--if-update-stamp", stamp,
                              document=document, lease=lease)
        require(result["document"]["update_stamp"] == stamp, "enumeration changed the drawing stamp")
        return result

    def edit_local_cell(self, drawing, lease, tables):
        table = tables[0]
        require([column["native_type"] for column in table["columns"]] == [202, 201, 0, 203, 0]
                and table["columns"][2]["custom_property"] == "Description"
                and table["columns"][4]["custom_property"] == ""
                and table["columns"][4]["title"] == "LOCAL NOTE", "wrong local-cell BOM template")
        row, = [item for item in table["rows"] if not item["header"]]
        require(row["cells"][4] == "", "local template cell did not start empty")
        args = ("drawing", "bom", "edit", "--table-name", table["name"], "--row", row["index"])
        stamp = self.stamp(drawing)
        for column in range(4):
            refused = self.write(*args, "--column", column, "--expected-text", row["cells"][column],
                                 "--replacement", "Local proof", "--if-update-stamp", stamp,
                                 document=drawing, expected_error="ValueError")
            require(not refused["mutation"]["attempted"]
                    and "generated or property-bound" in refused["error"]["message"],
                    "protected column reached write")
        target = (*args, "--column", 4, "--replacement", "Local proof")
        self.command(*target, "--expected-text=", "--if-update-stamp", stamp + 1,
                     document=drawing, lease=lease, expected_error="DocumentUpdateConflict")
        self.command(*target, "--expected-text=", "--if-update-stamp", stamp,
                     document=drawing, lease="l-000000000000", expected_error="DocumentLeaseConflict")
        stale = self.write(*target, "--expected-text", "stale", "--if-update-stamp", stamp,
                           document=drawing, expected_error="ValueError")
        require(not stale["mutation"]["attempted"], "stale text reached write")
        require(self.list_bom(drawing, lease)["tables"] == tables, "negative controls changed the BOM")
        edited = self.write(*target, "--expected-text=", "--if-update-stamp", stamp, document=drawing)
        expected = deepcopy(tables)
        expected[0]["rows"][row["index"]]["cells"][4] = "Local proof"
        require(edited["changed"] and edited["mutation"]["attempted"] and edited["tables"] == expected,
                "public local-cell edit did not round trip")
        require(self.list_bom(drawing, lease)["tables"] == expected, "independent edited BOM read differs")
        noop = self.write(*target, "--expected-text", "Local proof", "--if-update-stamp", self.stamp(drawing),
                          document=drawing)
        require(not noop["changed"] and not noop["mutation"]["attempted"], "no-op reached write")
        return expected

    def run_bom(self, drawing_template, bom_template, *, local_cell_edit=False):
        self.record["host"] = self.health()["host"]
        self.require_empty()
        part = self.create()
        sketch = self.rectangle(part)
        self.feature(part, sketch["sketch"]["sketch_id"], depth=10)
        part_file = self.save_native(part, "bom-source.SLDPRT")
        part_config = self.clean_source(part)["structure"]["configurations"]["active"]
        assembly = self.command("document", "create", "--type", "assembly")["document"]["document_id"]
        self.write("assembly", "add-component", self.target(part_file.name),
                   "--configuration", part_config, document=assembly)
        assembly_file = self.save_native(assembly, "bom-source.SLDASM")
        source_states = {source: self.clean_source(source) for source in (part, assembly)}
        hashes = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in (part_file, assembly_file)}
        config = source_states[assembly]["structure"]["configurations"]["active"]
        drawing = self.command("document", "create", "--type", "drawing", "--template", drawing_template,
                               "--projection", "third-angle")["document"]["document_id"]
        views = self.write("drawing", "standard-views", assembly, "--configuration", config,
                           document=drawing)["views"]
        view = next(item["name"] for item in views if item["role"] == "front")
        blocker = self.create()
        lease = self.command("document", "lease", "acquire", "--ttl-seconds", 600,
                             document=drawing)["lease"]["lease_id"]
        stamp = self.stamp(drawing)
        require(self.list_bom(drawing, lease)["tables"] == [], "new drawing contains a BOM")
        args = ("drawing", "bom", "insert", assembly, "--view-name", view, "--x-mm", "180", "--y-mm", "55")
        parameters = ("--configuration", config, "--template", bom_template)
        self.command(*args, *parameters, "--if-update-stamp", stamp + 1,
                     document=drawing, lease=lease, expected_error="DocumentUpdateConflict")
        self.command(*args, *parameters, "--if-update-stamp", stamp,
                     document=drawing, lease="l-000000000000", expected_error="DocumentLeaseConflict")
        for bad_config, template in ((config + "-absent", bom_template),
                                     (config, self.target("missing.sldbomtbt"))):
            rejected = self.write(*args, "--configuration", bad_config, "--template", template,
                                  "--if-update-stamp", stamp, document=drawing, expected_error="RuntimeError")
            require(not rejected["mutation"]["attempted"] and not rejected["mutation"]["may_have_changed"],
                    "invalid BOM request crossed the insertion boundary")
        require(self.stamp(drawing) == stamp and self.list_bom(drawing, lease)["tables"] == [],
                "negative controls changed the BOM inventory")
        inserted = self.write(*args, *parameters, "--if-update-stamp", stamp, document=drawing)
        self.background(inserted, drawing)
        require(inserted["view_name"] == view and inserted["source_unchanged"],
                "insertion did not verify the requested view and source")
        tables = self.list_bom(drawing, lease)["tables"]
        require(tables == inserted["tables"] and len(tables) == 1, "independent BOM read differs")
        table = tables[0]
        bindings = [component for row in table["rows"] for component in row["components"]]
        require(table["configuration"] == config and view in table["matching_views"]
                and ntpath.normcase(table["model"]) == ntpath.normcase(self.target(assembly_file.name))
                and len(bindings) == 1 and bindings[0]["configuration"] == part_config
                and ntpath.normcase(bindings[0]["path"]) == ntpath.normcase(self.target(part_file.name)),
                "native BOM assembly/view/configuration or component binding differs")
        require(len(table["columns"]) >= 3 and len({column["native_type"] for column in table["columns"]}) >= 3,
                "standard BOM column bindings are missing")
        duplicate = self.write(*args, *parameters, "--if-update-stamp", self.stamp(drawing),
                               document=drawing, expected_error="RuntimeError")
        require(not duplicate["mutation"]["attempted"], "duplicate BOM reached native insertion")
        if local_cell_edit:
            tables = self.edit_local_cell(drawing, lease, tables)
        native = self.save_native(drawing, "bom-result.SLDDRW")
        drawing_digest = hashlib.sha256(native.read_bytes()).hexdigest()
        for source, before in source_states.items():
            after = self.clean_source(source)
            require(after["structure"] == before["structure"]
                    and after["document"]["update_stamp"] == before["document"]["update_stamp"],
                    "a source document changed during BOM insertion")
        self.close(drawing)
        self.retire_unloaded((part, assembly), self.observe_catalog("drawing-closed", assembly))
        reopened = self.command("document", "open", self.target(native.name), "--read-only")["document"]
        require(reopened["document_id"] != drawing, "drawing reopen reused the original handle")
        readback = self.list_bom(reopened["document_id"])
        require(readback["read_only"] is True and readback["document"]["modified"] is False
                and readback["tables"] == tables, "read-only reopen lost BOM evidence")
        self.close(reopened["document_id"])
        require(hashlib.sha256(native.read_bytes()).hexdigest() == drawing_digest, "read-only reopen changed drawing bytes")
        require(all(hashlib.sha256(path.read_bytes()).hexdigest() == digest for path, digest in hashes.items()),
                "BOM gate changed source file bytes")
        self.retire_unloaded((part, assembly), self.observe_catalog("readonly-drawing-closed", assembly))
        self.close(blocker)
        self.record["host_after"] = self.health()["host"]
        require(self.record["host_after"]["process_id"] == self.record["host"]["process_id"],
                "BOM gate replaced SOLIDWORKS")
        self.record["cases"].append("parts-only-bom-local-cell" if local_cell_edit else "parts-only-bom")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--host-output-dir", type=base.host_directory)
    parser.add_argument("--drawing-template", type=base.host_directory, required=True)
    parser.add_argument("--bom-template", type=base.host_directory, required=True)
    parser.add_argument("--local-cell-edit", action="store_true",
                        help="verify one public edit using the five-column native LOCAL NOTE template")
    parser.add_argument("--cli-command", type=base.executable)
    parser.add_argument("--endpoint", default=os.environ.get("SWCLI_ENDPOINT", base.DEFAULT_ENDPOINT))
    parser.add_argument("--request-timeout", type=base.request_timeout, default=60)
    args = parser.parse_args()
    directory = args.output_dir.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    smoke = BomSmoke(directory=directory, host_directory=args.host_output_dir or base.host_directory(str(directory)),
                     endpoint=args.endpoint, cli=[args.cli_command] if args.cli_command else None,
                     request_timeout_seconds=args.request_timeout)
    smoke.record_path = directory / "drawing-bom.json"
    with smoke.record_path.open("x", encoding="utf-8") as stream:
        json.dump(smoke.record, stream)
    error = None
    try:
        smoke.run_bom(args.drawing_template, args.bom_template, local_cell_edit=args.local_cell_edit)
    except Exception as exc:
        error = exc
        smoke.record["error"] = {"type": type(exc).__name__, "message": str(exc)}
    finally:
        smoke.cleanup()
        smoke.record.update(state="completed", success=error is None and not smoke.record["cleanup_errors"])
        smoke.checkpoint("completed")
    if error:
        raise error
    require(smoke.record["success"] and smoke.checkpoint_error is None, "BOM gate cleanup/checkpoint failed")


if __name__ == "__main__":
    main()
