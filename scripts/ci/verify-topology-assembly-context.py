"""Public native proof for two instances of one saved part on an owned host."""

import hashlib
import importlib.util
import json
from pathlib import Path, PureWindowsPath

from swcli.assembly_reference_contracts import COMPARE, decode_snapshot, encode_snapshot
from swcli.mcp import DaemonBridge
from swcli.sdk import Client

spec = importlib.util.spec_from_file_location("assembly_reference_modeling", Path(__file__).with_name("verify-modeling.py"))
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class AssemblyReferenceSmoke(base.ModelingSmoke):
    def host_path(self, local):
        return str(PureWindowsPath(self.host_directory) / local.name)

    def save_fixture(self, document, local):
        saved = self.write("document", "save-as", self.host_path(local), document=document)
        base.require(saved["api_saved"] is True and saved["save_errors"] == 0
                     and saved["save_warnings"] == 0 and saved["document"]["modified"] is False
                     and local.stat().st_size > 512, "failed to retain an exact saved native fixture")

    def open_read_only(self, local, doc_type, *, previous=None):
        path = self.host_path(local)
        result = self.command("document", "open", path, "--read-only", "--mode", "resolved")
        state, mode = result["document"], result.get("open_mode", {})
        base.require(mode.get("actual_read_only") is True and mode.get("actual") == "resolved"
                     and mode.get("view_only") is False and "observation_error" not in mode
                     and result["read_only"] is True and state["modified"] is False
                     and result["api_errors"] == 0 and result["api_warnings"] in (0, 2)
                     and state["type"] == doc_type and state["document_id"] != previous
                     and PureWindowsPath(state["path"]) == PureWindowsPath(path),
                     "did not open fresh resolved actual read-only fixture")
        return state["document_id"]

    def close_fixtures(self, assembly, source, local_source):
        self.close(assembly)
        remaining = self.command("document", "list")["documents"]
        base.require(all(doc["document_id"] != assembly for doc in remaining), "closed assembly remains loaded")
        if remaining:
            base.require(len(remaining) == 1
                         and PureWindowsPath(remaining[0]["path"]) == PureWindowsPath(self.host_path(local_source)),
                         "an unexpected document remains after the fixture close")
            remaining_id = remaining[0]["document_id"]
            self.owned[remaining_id] = self.session
            self.close(remaining_id)
        self.owned.pop(source, None)
        self.require_empty()

    def save_reference(self, name, result):
        path = self.directory / name
        with path.open("x", encoding="utf-8") as stream:
            json.dump(result, stream, indent=2)
        return path

    def compare(self, file, assembly, *, error=None):
        result = self.command("assembly", "reference-compare", "--reference-file", file,
                              document=assembly, expected_error=error)
        if error:
            base.require({"reference", "instances", "correspondence", "observation"}.isdisjoint(result),
                         "failed comparison published partial reference evidence")
        return result

    @staticmethod
    def complete(result, captured):
        base.require(result["ok"] is True and result["observation"]["actual_read_only"] is True
                     and result["observation"]["unchanged"] is True
                     and result["reference_scope"] == captured["reference_scope"]
                     and result["captured_update_stamp"] == captured["captured_update_stamp"],
                     "comparison omitted exact read-only scope and unchanged state")
        first, second = result["correspondence"]
        base.require({first["instance"], second["instance"]} == {0, 1}
                     and first["faces"] == second["faces"] and sorted(first["faces"]) == list(range(6))
                     and first["edges"] == second["edges"] and sorted(first["edges"]) == list(range(12)),
                     "comparison did not prove both instances and shared source members one-to-one")
        for original, matched in zip(captured["instances"], result["correspondence"]):
            current = result["instances"][matched["instance"]]
            base.require(original["name"] == current["name"] and original["transform"] == current["transform"],
                         "native mapping disagreed with the fixture's observed instance identity")

    def run(self, **unused):
        self.record.update(full_acceptance_eligible=False, scope="targeted-public-two-same-source-assembly-references")
        host = self.record["host"] = self.health()["host"]
        base.require(host["owned_by_daemon"] is True and host["shared_interactive"] is False
                     and host["visible"] is False and host["revision"] == "33.5.0",
                     "requires an isolated hidden SOLIDWORKS 2025 SP5 daemon")
        self.require_empty()
        part_file = self.directory / "shared-source.SLDPRT"
        assembly_file = self.directory / "same-source-pair.SLDASM"
        part = self.create()
        profile = self.rectangle(part, width=10, height=20)
        self.feature(part, profile["sketch"]["sketch_id"], depth=10)
        self.measure(part, volume=2000)
        self.save_fixture(part, part_file)
        self.close(part)
        source = self.open_read_only(part_file, 1, previous=part)
        config = self.command("document", "inspect", "--detail", "structure", document=source)["structure"]["configurations"]["active"]
        writable = self.command("document", "create", "--type", "assembly")["document"]["document_id"]
        for index, x in enumerate((0, 80)):
            added = self.write("assembly", "add-component", self.host_path(part_file),
                               "--configuration", config, "--x-mm", x, document=writable)
            base.require(added["inserted"] is True and added["component_count_before"] == index
                         and added["component_count_after"] == index + 1
                         and PureWindowsPath(added["component"]["path"]) == PureWindowsPath(self.host_path(part_file))
                         and added["component"]["configuration"] == config,
                         "failed to insert a second exact instance of the same source")
        self.save_fixture(writable, assembly_file)
        self.close_fixtures(writable, source, part_file)
        before = {path.name: digest(path) for path in (part_file, assembly_file)}

        # Natural PRT -> ASM open order keeps the exact target assembly active.
        source = self.open_read_only(part_file, 1)
        assembly = self.open_read_only(assembly_file, 2, previous=writable)
        captured = self.command("assembly", "reference-snapshot", document=assembly)
        first, second = captured["instances"]
        base.require(first["name"] != second["name"] and first["transform"][9:12] != second["transform"][9:12]
                     and all(row["face_count"] == 6 and row["edge_count"] == 12 for row in (first, second)),
                     "same-source fixture did not expose two distinct instances with complete box topology")
        file = self.save_reference("same-source-reference.json", captured)
        self.complete(self.compare(file, assembly), captured)
        wrong_files = []
        for kind in ("component", "faces", "edges"):
            payload = decode_snapshot(captured["reference"])
            left, right = payload["instances"]
            if kind == "component":
                left[kind], right[kind] = right[kind], left[kind]
            else:
                left[kind][0], right[kind][0] = right[kind][0], left[kind][0]
            wrong_files.append(self.save_reference("swapped-" + kind + ".json", {"reference": encode_snapshot(payload)}))
        self.close_fixtures(assembly, source, part_file)

        source = self.open_read_only(part_file, 1)
        reopened = self.open_read_only(assembly_file, 2, previous=assembly)
        self.complete(self.compare(file, reopened), captured)
        for wrong in wrong_files:
            self.compare(wrong, reopened, error="AssemblyReferenceOwnerMismatch")
        client = Client(endpoint=self.endpoint, session_id=self.session + "-sdk",
                        timeout_seconds=self.request_timeout_seconds)
        sdk = client.assembly.reference_compare(reference=captured["reference"], document_id=reopened).require_result()
        self.record["sdk_reference_result"] = sdk
        self.complete(sdk, captured)
        bridge = DaemonBridge(endpoint=self.endpoint, session_id=self.session + "-mcp",
                              timeout_seconds=self.request_timeout_seconds)
        mcp = bridge.call("execute", {"operation": COMPARE, "document_id": reopened,
                                     "parameters": {"reference": captured["reference"]}})
        self.record["mcp_reference_result"] = mcp
        base.require(mcp["success"] is True, "MCP assembly reference comparison failed")
        self.complete(mcp["result"], captured)
        self.close_fixtures(reopened, source, part_file)
        after = {path.name: digest(path) for path in (part_file, assembly_file)}
        base.require(before == after, "read-only reference comparison changed native fixture bytes")
        self.record.update(artifact_sha256=after, host_after=self.health()["host"])
        base.require(self.record["host_after"] == host, "reference proof replaced the owned host")
        self.record["cases"].append("two-same-source-instances-precise-native-identity-reopen-and-swap-refusals")


if __name__ == "__main__":
    base.ModelingSmoke = AssemblyReferenceSmoke
    base.__doc__ = __doc__
    base.main()
