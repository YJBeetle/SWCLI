"""T18 explicit Windows candidate exercise; never starts/stops CAD or dispatches CI.

Codex supplies separate clean writer/reader daemons. Success is execution evidence,
not native acceptance: raw native trace and every process exit still need review.
"""

import argparse
import ctypes
import hashlib
import json
from pathlib import Path, PureWindowsPath
from runpy import run_path
import subprocess
import sys
import uuid

from swcli import shell_edit as contract
from swcli.hosts.windows_shell_geometry import OPENING_FACE, matches_face
from swcli.result_schemas import validate_operation_result
from swcli.sdk import Client
from swcli.mcp import DaemonBridge

base = run_path(str(Path(__file__).with_name("verify-fillets.py")))["base"]
ROUTES = ("cli", "sdk", "mcp")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def process_identity(pid):
    """Pair PID with kernel creation time; no process control or termination."""
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
    kernel.GetProcessTimes.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.OpenProcess(0x1000, False, pid)
    base.require(bool(handle), "cannot observe CAD process creation time")
    try:
        times = [wintypes.FILETIME() for _ in range(4)]
        base.require(kernel.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)), "GetProcessTimes failed")
        return dict(pid=pid, creation_time=(times[0].dwHighDateTime << 32) | times[0].dwLowDateTime)
    finally:
        kernel.CloseHandle(handle)


class ShellEditSmoke(base.ModelingSmoke):
    possibly_modified = None

    def cleanup(self):
        # Keep an uncertain document for diagnosis. Do not discard, retry or undo.
        if self.possibly_modified in self.owned:
            self.record["preserved_document_id"] = self.possibly_modified
            self.owned.pop(self.possibly_modified)
        super().cleanup()

    def route(self, route, operation, parameters, document, stamp):
        lease = self.renew(document)
        context = dict(document_id=document, expected_update_stamp=stamp, lease_id=lease, request_id=str(uuid.uuid4()))
        if route == "cli":
            args = (("feature", "set-shell-thickness", parameters["feature_id"], "--thickness-mm", 3)
                    if operation == contract.EDIT else ("feature", "verify-shell-opening", parameters["readback_reference"]))
            result = self.write(*args, "--if-update-stamp", stamp, document=document, request_id=context["request_id"])
        else:
            event = dict(surface=route, operation=operation, parameters=parameters, context=context, state="running")
            self.record["events"].append(event)
            self.checkpoint(operation + ".started", event=event)
            try:
                if route == "sdk":
                    client = Client(endpoint=self.endpoint, session_id=self.session, timeout_seconds=self.request_timeout_seconds)
                    method = client.feature.set_shell_thickness if operation == contract.EDIT else client.feature.verify_shell_opening
                    response = dict(method(**parameters, **context).raw)
                else:
                    response = DaemonBridge(endpoint=self.endpoint, session_id=self.session,
                        timeout_seconds=self.request_timeout_seconds).call("execute", dict(operation=operation, parameters=parameters, **context))
                event["response"] = response
                base.require(response.get("success") is True and not response.get("replayed"), "public operation failed/replayed")
                result = response["result"]
                base.require(result["ok"] is True, "native candidate operation failed")
                event["state"] = "completed"
            except Exception as exc:
                event.update(state="failed", error=str(exc))
                raise
            finally:
                self.checkpoint(operation + ".finished", event=event)
        validate_operation_result(operation, {k: v for k, v in result.items() if k != "request_id"})
        return result

    def save_route(self, route):
        path = self.directory / (route + ".SLDPRT")
        base.require(not path.exists(), "refuse existing artifact")
        document = self.create()
        rectangle = self.rectangle(document)
        self.feature(document, rectangle["sketch"]["sketch_id"], depth=10)
        self.command("document", "lease", "acquire", "--ttl-seconds", 600, document=document)
        listed = self.command("entity", "list", "--kind", "face", document=document)
        faces = [f["entity_id"] for f in listed["entities"] if matches_face(f, OPENING_FACE)]
        base.require(len(faces) == 1, "opening must be unique")
        self.possibly_modified = document
        created = self.write("feature", "shell", faces[0], "--thickness-mm", 2,
            "--if-update-stamp", listed["document"]["update_stamp"], document=document)
        feature = created["feature"]["feature_id"]
        stamp = created["document"]["update_stamp"]
        args = ("feature", "set-shell-thickness", feature, "--thickness-mm", 3)
        self.write(*args, "--if-update-stamp", stamp + 1, document=document, expected_error="DocumentUpdateConflict")
        for target in (2, 2.5, 10, 15, 20):
            self.write("feature", "set-shell-thickness", feature, "--thickness-mm", target,
                "--if-update-stamp", stamp, document=document, expected_error="ValueError")
        refused = self.command(*args, "--if-update-stamp", stamp, document=document,
            session=self.session + "-contender", lease=self.leases[document], expected_error="DocumentLeaseConflict")
        baseline = self.command("document", "inspect", document=document)["document"]
        base.require(baseline["update_stamp"] == stamp and baseline["modified"] == created["document"]["modified"],
                     "early rejection changed stamp/dirty state")
        result = self.route(route, contract.EDIT, dict(feature_id=feature, thickness_mm=3), document, stamp)
        self.measure(document, volume=6288)
        final_stamp = result["document"]["update_stamp"]
        self.write(*args, "--if-update-stamp", final_stamp, document=document, expected_error="ShellEditUnavailable")
        self.command("entity", "inspect", faces[0], "--kind", "face", document=document, expected_error="EntityReferenceStale")
        saved = self.write("document", "save-as", str(PureWindowsPath(self.host_directory) / path.name), document=document)
        base.require(saved["api_saved"] is True and saved["save_errors"] == saved["save_warnings"] == 0
                     and not saved["document"]["modified"] and path.is_file() and path.stat().st_size >= 512, "native save failed")
        self.record["routes"][route] = dict(artifact_sha256=sha(path), readback_reference=result["readback_reference"],
            old_document_id=document, old_feature_id=feature, result=result)
        self.close(document)
        self.possibly_modified = None

    def reopen_route(self, route, writer, directory):
        entry = writer["routes"][route]
        path = directory / (route + ".SLDPRT")
        base.require(sha(path) == entry["artifact_sha256"], "writer artifact hash changed")
        opened = self.command("document", "open", str(path), "--mode", "resolved", "--read-only")
        mode = opened["open_mode"]
        document = opened["document"]["document_id"]
        base.require(mode["actual_read_only"] is True and mode["actual"] == "resolved" and mode["view_only"] is False
                     and not opened["document"]["modified"] and document != entry["old_document_id"], "actual independent read-only open not proved")
        self.command("document", "lease", "acquire", "--ttl-seconds", 600, document=document)
        # If rollback access dirties this reader, preserve rather than discard it.
        self.possibly_modified = document
        self.write("feature", "inspect-shell", entry["readback_reference"], "--if-update-stamp",
                   opened["document"]["update_stamp"], document=document, expected_error="ShellOpeningAccessRequired")
        prior = self.command("entity", "list", "--kind", "face", document=document)
        old_faces = {row["entity_id"] for row in prior["entities"]}
        base.require(len(old_faces) == len(prior["entities"]) == 11, "missing shell faces before rollback")
        result = self.route(route, contract.VERIFY, {"readback_reference": entry["readback_reference"]},
                            document, opened["document"]["update_stamp"])
        base.require(not result["document"]["modified"] and result["initial_stamp"] == opened["document"]["update_stamp"]
                     and result["document"]["update_stamp"] == opened["document"]["update_stamp"] + 2
                     and result["model_sha256"] == entry["artifact_sha256"],
                     "unexpected temporary rollback, saved bytes or dirty state")
        self.command("entity", "inspect", sorted(old_faces)[0], "--kind", "face", document=document,
                     expected_error="EntityReferenceStale")
        fresh = self.command("entity", "list", "--kind", "face", document=document)
        new_faces = {row["entity_id"] for row in fresh["entities"]}
        base.require(len(new_faces) == len(fresh["entities"]) == 11 and not old_faces.intersection(new_faces)
                     and fresh["document"]["update_stamp"] == result["final_stamp"], "face handles were not retired")
        self.measure(document, volume=6288)
        self.write("feature", "set-shell-thickness", entry["old_feature_id"], "--thickness-mm", 3,
            "--if-update-stamp", result["document"]["update_stamp"], document=document, expected_error="FeatureNotFound")
        self.close(document)
        self.possibly_modified = None
        base.require(sha(path) == entry["artifact_sha256"], "read-only reopen changed artifact bytes")
        self.record["routes"][route] = dict(result=result, artifact_sha256=sha(path))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, add_help=False)
    parser.add_argument("--phase", choices=("save", "reopen"), required=True)
    parser.add_argument("--writer-directory", type=Path)
    parser.add_argument("--product-sha", required=True)
    options, remaining = parser.parse_known_args(argv)
    if (options.phase == "reopen") != (options.writer_directory is not None):
        parser.error("--writer-directory is required only for reopen")
    base.require(sys.platform == "win32", "Windows-only explicit candidate exercise")
    root = Path(__file__).resolve().parents[2]
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    base.require(len(options.product_sha) == 40 and head == options.product_sha, "product SHA differs from checkout")
    base.require(not subprocess.check_output(["git", "status", "--porcelain", "--", "src/swcli", "scripts/ci"], cwd=root), "product/exercise sources changed")
    import swcli
    installed = Path(swcli.__file__).parent
    for source in (root / "src/swcli").rglob("*.py"):
        actual = installed / source.relative_to(root / "src/swcli")
        base.require(actual.is_file() and sha(actual) == sha(source), "installed product differs from candidate source")

    class Acceptance(ShellEditSmoke):
        def run(self, **unused):
            self.record.update(product_sha=head, routes={}, native_verified=False, full_acceptance_eligible=False,
                acceptance_pending="native trace, all process exits and independent Codex review")
            self.record["host"] = self.health()["host"]
            self.record["cad_identity"] = process_identity(self.record["host"]["process_id"])
            self.require_empty()
            capabilities = self.command("capabilities", "--full")["operation_schemas"]
            base.require(all(op in capabilities for op in (contract.EDIT, contract.INSPECT, contract.VERIFY)), "T18 candidate capability missing")
            writer = None
            if options.phase == "reopen":
                writer = json.loads((options.writer_directory / "modeling.json").read_text(encoding="utf-8"))
                base.require(writer["success"] and not writer["cleanup_errors"] and writer["product_sha"] == head
                             and set(writer["routes"]) == set(ROUTES) and writer["cad_identity"] != self.record["cad_identity"],
                             "writer evidence incomplete or same native process")
                # Do not assert clean CAD/daemon exit here. The external owner supplies
                # actual exit receipts; a different PID alone is not acceptance.
            for route in ROUTES:
                if writer is None:
                    self.save_route(route)
                else:
                    self.reopen_route(route, writer, options.writer_directory)
                self.require_empty(after_case="t18-" + route)
                self.record["cases"].append("t18-" + options.phase + "-" + route)
            base.require(self.health()["host"] == self.record["host"], "CAD host was replaced during exercise")

    base.ModelingSmoke = Acceptance
    base.main(remaining)


if __name__ == "__main__":
    main()
