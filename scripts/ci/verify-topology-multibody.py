"""Verify complete public multibody references against an owned SOLIDWORKS host."""

import hashlib
import importlib.util
import json
from pathlib import Path, PureWindowsPath
import shutil

from swcli.mcp import DaemonBridge
from swcli.multibody_reference_contracts import COMPARE, decode_snapshot, encode_snapshot
from swcli.sdk import Client
from swcli.topology_references import document_path

spec = importlib.util.spec_from_file_location("multibody_modeling", Path(__file__).with_name("verify-modeling.py"))
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)


def face_location(face):
    plane = face["surface_geometry"]["plane"]
    normal = plane["outward_normal"]
    offset = sum(a * b for a, b in zip(normal, plane["point_mm"]))
    return tuple(round(value, 5) for value in (*normal, offset))


def edge_location(edge):
    values = edge["parameter_data"]
    return tuple(sorted(tuple(round(value, 5) for value in values[key])
                        for key in ("start_point_mm", "end_point_mm")))


def file_sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class MultibodySmoke(base.ModelingSmoke):
    def reopen_read_only(self, artifact, *, previous=None):
        if previous is not None:
            listing = self.command("document", "list")
            base.require(all(row["document_id"] != previous for row in listing["documents"]),
                         "the closed fixture remained in the document inventory")
        path = str(PureWindowsPath(self.host_directory) / artifact.name)
        opened = self.command("document", "open", path, "--read-only", "--mode", "resolved")
        document = opened["document"]
        mode = opened.get("open_mode") or {}
        base.require(
            mode.get("actual_read_only") is True and mode.get("actual") == "resolved"
            and mode.get("view_only") is False and "observation_error" not in mode
            and opened.get("read_only") is True and document["modified"] is False and document["type"] == 1
            and all(type(opened.get(field)) is int and opened[field] == 0
                    for field in ("api_errors", "api_warnings"))
            and document["document_id"] != previous
            and document_path(document["path"]) == document_path(path),
            "SOLIDWORKS did not verify a clean, resolved, actual read-only part open",
        )
        self.record["native_read_only_opens"].append({
            "document_id": document["document_id"], "previous_closed_id": previous,
            "path": document["path"], "sha256": file_sha256(artifact), "open_mode": mode,
        })
        self.checkpoint("native-read-only-open-verified")
        return document["document_id"]

    def extend(self, document, *, x, count):
        profile = self.rectangle(document, width=10, height=20, x=x, y=5)
        result = self.feature(document, profile["sketch"]["sketch_id"], depth=10, merge=False)
        base.require(result["bodies"]["count"] == count, "fixture solid body count differed")

    def snapshot(self, document, *, count):
        result = self.command("entity", "reference-snapshot", document=document)
        base.require(len(result["bodies"]) == count, "snapshot omitted a solid body")
        for row in result["bodies"]:
            base.require(len(row["faces"]) == 6 and len(row["edges"]) == 12,
                         "box did not return the complete face/edge census")
        return result

    def save_reference(self, name, result):
        file = self.directory / name
        with file.open("x", encoding="utf-8") as stream:
            json.dump(result, stream, indent=2)
        return file

    def compare(self, file, document, *, captured=None, error=None, read_only_artifact=None, **kwargs):
        before = file_sha256(read_only_artifact) if read_only_artifact is not None else None
        result = self.command("entity", "reference-compare", "--reference-file", file,
                              document=document, expected_error=error, **kwargs)
        if error:
            base.require({"reference", "bodies", "correspondence"}.isdisjoint(result),
                         "failed comparison published partial reference evidence")
        else:
            self.complete(result, captured)
        if read_only_artifact is not None:
            descriptor = result["document"]
            state = result["observation"]
            after = file_sha256(read_only_artifact)
            base.require(descriptor["document_id"] == document and descriptor["modified"] is False
                         and state["unchanged"] is True and state["before"] == state["after"] and before == after,
                         "read-only comparison changed the document state or saved bytes")
            if error:
                self.record["native_read_only_rejections"].append({
                    "document_id": document, "reference_file": file.name, "error": result["error"],
                    "sha256_before": before, "sha256_after": after, "observation": state,
                })
                self.checkpoint("native-read-only-reference-rejection")
        return result

    @staticmethod
    def complete(result, captured):
        count = len(captured["bodies"])
        base.require(result["ok"] and result["native_status"] == 0 and result["observation"]["unchanged"],
                     "compare lacked native success and unchanged state")
        base.require(len(result["bodies"]) == count and
                     sorted(row["body"] for row in result["correspondence"]) == list(range(count)),
                     "compare did not return a complete body bijection")
        base.require(result["reference_scope"] == captured["reference_scope"] and
                     result["captured_update_stamp"] == captured["captured_update_stamp"],
                     "comparison changed the captured scope or stamp")
        for source, row in zip(captured["bodies"], result["correspondence"]):
            base.require(sorted(row["faces"]) == list(range(6)) and sorted(row["edges"]) == list(range(12)),
                         "compare did not return complete per-body face and edge bijections")
            target = result["bodies"][row["body"]]
            for kind, signature in (("faces", face_location), ("edges", edge_location)):
                observed = [signature(target[kind][index]) for index in row[kind]]
                expected = [signature(member) for member in source[kind]]
                base.require(len(set(expected)) == len(expected) and observed == expected,
                             f"native mapping disagreed with the fixture's distinct {kind}")

    def run(self, **unused):
        self.record.update(full_acceptance_eligible=False, scope="targeted-public-multibody-references",
                           native_read_only_opens=[], native_read_only_rejections=[])
        host = self.record["host"] = self.health()["host"]
        base.require(host.get("revision") == "33.5.0" and host.get("solidworks_revision") == "33.5.0"
                     and host.get("owned_by_daemon") is True and host.get("shared_interactive") is False
                     and host.get("visible") is False and host["process_id"] > 0,
                     "requires an isolated, hidden, daemon-owned SOLIDWORKS 2025 SP5 host (33.5.0)")
        self.require_empty()
        host_path = PureWindowsPath(self.host_directory)
        artifact = self.directory / "multibody.SLDPRT"
        target = str(host_path / artifact.name)
        document = self.create()
        self.extend(document, x=5, count=1)
        self.extend(document, x=35, count=2)
        self.measure(document, volume=4000)
        self.write("document", "save-as", target, document=document)
        foreground = self.create()
        self.command("document", "lease", "acquire", "--ttl-seconds", 3600, document=document)
        captured = self.snapshot(document, count=2)
        self.background(captured, document)
        file = self.save_reference("two-solid-reference.json", captured)
        self.background(self.compare(file, document, captured=captured), document)
        self.compare(file, document, captured=captured, session=self.session + "-reader")

        swapped = []
        for kind in ("faces", "edges"):
            payload = decode_snapshot(captured["reference"])
            left, right = (row[kind] for row in payload["bodies"])
            left[0], right[0] = right[0], left[0]
            wrong = self.save_reference("cross-body-" + kind + ".json", {"reference": encode_snapshot(payload)})
            swapped.append(wrong)
            self.compare(wrong, document, error="PersistentReferenceTopologyChanged")
        payload = decode_snapshot(captured["reference"])
        payload["configuration"] += "_wrong"
        wrong = self.save_reference("wrong-configuration.json", {"reference": encode_snapshot(payload)})
        self.compare(wrong, document, error="PersistentReferenceScopeMismatch")

        sdk = Client(endpoint=self.endpoint, session_id=self.session + "-sdk",
                     timeout_seconds=self.request_timeout_seconds)
        sdk_result = sdk.entity.reference_compare(reference=captured["reference"], document_id=document).require_result()
        self.record["sdk_reference_result"] = sdk_result
        self.complete(sdk_result, captured)
        mcp = DaemonBridge(endpoint=self.endpoint, session_id=self.session + "-mcp",
                           timeout_seconds=self.request_timeout_seconds)
        mcp_result = mcp.call("execute", {"operation": COMPARE, "document_id": document,
                                        "parameters": {"reference": captured["reference"]}})
        self.record["mcp_reference_result"] = mcp_result
        base.require(mcp_result["success"] is True, "MCP reference comparison failed")
        self.complete(mcp_result["result"], captured)
        self.write("document", "rebuild", document=document)
        self.compare(file, document, captured=captured)
        stamp = self.command("document", "inspect", document=document)["document"]["update_stamp"]
        self.command("entity", "reference-compare", "--reference-file", file, "--if-update-stamp", stamp + 1,
                     document=document, expected_error="DocumentUpdateConflict")
        self.write("document", "save", document=document)
        digest = file_sha256(artifact)
        self.record["two_solid_sha256"] = digest
        self.close(document)

        copy = self.directory / "same-geometry-copy.SLDPRT"
        shutil.copyfile(artifact, copy)
        different = self.reopen_read_only(copy)
        self.measure(different, volume=4000)
        self.compare(file, different, error="PersistentReferenceScopeMismatch", read_only_artifact=copy)
        self.close(different)
        reopened = self.reopen_read_only(artifact, previous=document)
        for wrong in swapped:
            self.compare(wrong, reopened, error="PersistentReferenceTopologyChanged", read_only_artifact=artifact)
        self.close(foreground)
        foreground = self.create()
        self.background(self.compare(file, reopened, captured=captured, read_only_artifact=artifact), reopened)
        self.measure(reopened, volume=4000)
        self.close(reopened)
        base.require(file_sha256(artifact) == digest, "read-only reopen changed the file")

        writable = self.command("document", "open", target)["document"]["document_id"]
        self.extend(writable, x=65, count=3)
        self.compare(file, writable, error="PersistentReferenceTopologyChanged")
        self.write("document", "save", document=writable)
        changed_digest = file_sha256(artifact)
        self.close(writable)
        changed = self.reopen_read_only(artifact, previous=writable)
        self.measure(changed, volume=6000)
        self.snapshot(changed, count=3)
        self.compare(file, changed, error="PersistentReferenceTopologyChanged", read_only_artifact=artifact)
        self.close(changed)
        self.close(foreground)
        self.require_empty(after_case="topology-multibody")
        self.record["host_after"] = self.health()["host"]
        base.require(self.record["host_after"] == self.record["host"], "reference proof replaced host")
        self.record["three_solid_sha256"] = file_sha256(artifact)
        base.require(self.record["three_solid_sha256"] == changed_digest and changed_digest != digest,
                     "three-solid artifact digest did not survive the read-only reopen")
        self.record["cases"].append("complete-multibody-capture-rebuild-reopen-and-scope-rejections")


if __name__ == "__main__":
    base.ModelingSmoke = MultibodySmoke
    base.__doc__ = __doc__
    base.main()
