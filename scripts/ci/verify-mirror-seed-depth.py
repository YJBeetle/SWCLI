"""M15 Windows candidate gate. Host lifecycle is scheduled externally by Codex.

Three separate save runs (--route cli/sdk/mcp), each on a fresh isolated host,
then three reopen runs on different owned hosts. No host launch/stop or dispatch.
Stage success is not independent native acceptance or proof of natural CAD exit.
"""

import argparse
import hashlib
import json
from pathlib import Path
from runpy import run_path
import sys

from swcli import mirror_seed_depth as contract
from swcli.mcp import DaemonBridge
from swcli.result_schemas import validate_operation_result
from swcli.sdk import Client

mirror_gate = run_path(str(Path(__file__).with_name("verify-part-mirror.py")))
base = mirror_gate["base"]
require = base.require


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def reopened_definition(path, host):
    """Guard ROT by the already checked owned host PID and exact open file.

    Re-resolve native types and definition object identity in this NEW process.
    Do not pretend names or same geometry are persistent feature references.
    """
    import pythoncom
    import win32com.client
    from swcli.hosts.windows import _com_value as get
    from swcli.hosts.windows_mirror_seed_depth import targets, observe_mirror
    from swcli.hosts.windows_mirrors import _feature_tree

    pythoncom.CoInitialize()
    try:
        app = win32com.client.GetActiveObject("SldWorks.Application")
        require(get(app, "GetProcessID") == host["process_id"] and get(app, "RevisionNumber") == "33.5.0",
                "ROT did not resolve the checked independent reader")
        documents = tuple(get(app, "GetDocuments") or ())
        doc = get(app, "ActiveDoc")
        require(len(documents) == 1 and Path(get(doc, "GetPathName")).samefile(path)
                and get(doc, "IsOpenedReadOnly") is True and get(doc, "IsOpenedViewOnly") is False
                and get(doc, "GetSaveFlag") is False, "reader is not the sole exact clean read-only part")
        tree = _feature_tree(doc)
        seeds = [f for f, _, kind in tree if kind == "Cut"]
        mirrors = [f for f, _, kind in tree if kind == "MirrorPattern"]
        require(len(seeds) == len(mirrors) == 1, "reader seed/mirror roles are ambiguous")
        original, datum = targets(app, doc, seeds[0], mirrors[0])
        row = observe_mirror(app=app, document=doc, seed=seeds[0], mirror=mirrors[0],
                             depth=4, original=original, datum=datum, read_only=True)
        return row
    finally:
        pythoncom.CoUninitialize()


class MirrorSeedDepthGate(mirror_gate["MirrorSmoke"]):
    operation = "mirror-seed-depth"

    def begin(self, route, source_head):
        self.route = route
        self.record.update(route=route, source_head_expected=source_head,
                           native_acceptance_passed=False,
                           evidence_boundary="stage-only; process exit, native trace completeness and independent review pending")
        host = self.health()["host"]
        require(host["platform"] == "windows" and host["revision"] == "33.5.0"
                and host["owned_by_daemon"] is True and host["shared_interactive"] is False,
                "requires an owned, unshared Windows SW2025 SP5 host")
        self.record["host"] = host
        self.require_empty()
        require(contract.OPERATION in self.command("capabilities", "--full")["operations"], "M15 candidate unavailable")
        self.record["installed_contract_sha256"] = digest(Path(contract.__file__))

    def invoke(self, operation, parameters, doc, *, stamp=None, expected_error=None):
        if stamp is None:
            stamp = self.command("document", "inspect", document=doc)["document"]["update_stamp"]
        self.renew(doc)
        context = dict(document_id=doc, expected_update_stamp=stamp, lease_id=self.leases[doc])
        if self.route == "cli":
            args = ["feature", operation.split(".")[1], parameters["feature_id"]]
            if operation == "feature.mirror":
                args += ["--plane", parameters["plane"]]
            else:
                args += ["--mirror", parameters["mirror_id"], "--depth-mm", parameters["depth_mm"]]
            return self.write(*args, "--if-update-stamp", stamp, document=doc, expected_error=expected_error)
        request = dict(operation=operation, parameters=parameters, **context)
        event = dict(route=self.route, request=request, state="running")
        self.record["events"].append(event)
        self.checkpoint(operation + "-start", event=event)
        if self.route == "sdk":
            client = Client(endpoint=self.endpoint, session_id=self.session, timeout_seconds=self.request_timeout_seconds)
            method = client.feature.mirror if operation == "feature.mirror" else client.feature.set_mirror_seed_depth
            envelope = dict(method(**parameters, **context).raw)
        else:
            envelope = DaemonBridge(endpoint=self.endpoint, session_id=self.session,
                timeout_seconds=self.request_timeout_seconds).call("execute", request)
        event.update(state="completed", result=envelope)
        self.checkpoint(operation + "-response", event=event)
        if expected_error:
            require(envelope["success"] is False and envelope["error"]["code"] == expected_error,
                    "public negative control did not refuse as expected")
            return envelope.get("result")
        require(envelope["success"] is True, "public candidate failed: " + str(envelope.get("error")))
        result = envelope["result"]
        validate_operation_result(operation, result)
        return result

    def geometry(self, doc, depth):
        mass = self.command("document", "measure", document=doc)["metrics"]
        rows = self.command("entity", "list", "--kind", "face", document=doc)["entities"]
        contract.verify_geometry(rows, mass, depth)
        return dict(metrics=mass, faces=rows)

    def save(self):
        doc = self.create()
        self.possibly_modified = doc
        self.command("document", "lease", "acquire", "--ttl-seconds", 900, document=doc)
        rectangle = self.rectangle(doc, width=60)
        boss = self.feature(doc, rectangle["sketch"]["sketch_id"], depth=10)["feature"]["feature_id"]
        circle = self.circle(doc, radius=2, x=10)
        seed = self.feature(doc, circle["sketch"]["sketch_id"], cut=True, depth=4)["feature"]["feature_id"]
        made = self.invoke("feature.mirror", dict(feature_id=seed, plane="right"), doc)
        mirror = made["feature"]["feature_id"]
        self.record["creation"] = made
        self.record["created_geometry"] = self.geometry(doc, 4)
        tree = self.feature_tree(doc)
        args = dict(feature_id=seed, mirror_id=mirror, depth_mm=6)
        before = self.command("document", "inspect", document=doc)["document"]
        stamp = before["update_stamp"]
        self.invoke(contract.OPERATION, args, doc, stamp=stamp + 1, expected_error="DocumentUpdateConflict")
        refused = self.invoke(contract.OPERATION, dict(args, mirror_id=boss), doc, stamp=stamp, expected_error="ValueError")
        if refused is not None:
            require(not any(refused["mutation"].values()) and not refused["observation_may_have_changed"],
                    "wrong mirror crossed observation/write boundary")
        contender = DaemonBridge(endpoint=self.endpoint, session_id=self.session + "-contender").call("execute", dict(
            operation=contract.OPERATION, parameters=args, document_id=doc, expected_update_stamp=stamp, lease_id=self.leases[doc]))
        self.record["contender"] = contender
        require(contender["success"] is False and contender["error"]["code"] == "DocumentLeaseConflict", "contender lease accepted")
        require(self.command("document", "inspect", document=doc)["document"] == before,
                "negative controls changed native state")
        self.record["depth_edits"] = []
        for target in (6, 4):
            result = self.invoke(contract.OPERATION, dict(args, depth_mm=target), doc)
            require(all(result["mutation"].values()) and result["depth_changed"] is True,
                    "candidate did not perform the single seed edit")
            self.record["depth_edits"].append(dict(result=result, geometry=self.geometry(doc, target)))
            require(self.feature_tree(doc) == tree, "seed edit recreated or changed the tree")
            self.checkpoint("depth-" + str(target))
        self.record["mirrored_tree"] = tree
        self.record["mirrored_sha256"] = self.save_part(doc, "mirror-seed-depth.SLDPRT")
        self.close(doc)
        self.possibly_modified = None
        self.finish_phase("save")

    def reopen(self, writer_directory):
        writer = json.loads((writer_directory / "modeling.json").read_text(encoding="utf-8"))
        require(writer["success"] is True and writer["cleanup_errors"] == []
                and writer["cases"] == [self.operation + "-save"]
                and writer["source_head_expected"] == self.record["source_head_expected"]
                and writer["route"] == self.route
                and writer["host"]["process_id"] != self.record["host"]["process_id"],
                "writer source, route, completion or independent reader differs")
        path = writer_directory / "mirror-seed-depth.SLDPRT"
        require(digest(path) == writer["mirrored_sha256"], "saved artifact changed")
        opened = self.command("document", "open", str(path), "--mode", "resolved", "--read-only")
        mode = opened["open_mode"]
        require(mode["actual_read_only"] is True and mode["actual"] == "resolved" and mode["view_only"] is False
                and opened["api_errors"] == opened["api_warnings"] == 0, "actual read-only resolved mode not established")
        doc = opened["document"]["document_id"]
        self.command("document", "lease", "acquire", "--ttl-seconds", 900, document=doc)
        self.possibly_modified = doc
        self.record["reopened_geometry"] = self.geometry(doc, 4)
        require(self.feature_tree(doc) == writer["mirrored_tree"], "saved feature tree differs")
        row = reopened_definition(path, self.record["host"])
        self.record["reopened_dependency"] = row
        self.checkpoint("reopened-dependency")
        require(row["ok"] is True, "read-only dependency observation blocked/failed: " + str(row.get("error")))
        require(not self.command("document", "inspect", document=doc)["document"]["modified"], "reader dirtied the model")
        self.close(doc)
        self.possibly_modified = None
        require(digest(path) == writer["mirrored_sha256"], "read-only close changed artifact bytes")
        self.record["mirrored_sha256"] = writer["mirrored_sha256"]
        self.finish_phase("reopen")


def main(argv=None):
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--route", choices=("cli", "sdk", "mcp"), required=True)
    parser.add_argument("--source-head", required=True)
    options, remaining = parser.parse_known_args(argv)
    if sys.platform != "win32":
        parser.error("native Windows required; this script does not start a host")
    require(len(options.source_head) == 40 and all(c in "0123456789abcdef" for c in options.source_head), "full expected source SHA required")

    class Gate(MirrorSeedDepthGate):
        def save(self):
            self.begin(options.route, options.source_head)
            super().save()

        def reopen(self, directory):
            self.begin(options.route, options.source_head)
            super().reopen(directory)

    mirror_gate["linear"]["main"](Gate, remaining)


if __name__ == "__main__":
    main()
