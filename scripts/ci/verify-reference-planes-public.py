#!/usr/bin/env python3
"""P7 Windows-only two-phase acceptance; coordinator supplies the running daemon.

Never starts/stops CAD or daemon, dispatches workflows, changes preferences, retries,
cleans up files, or closes a part on failure. See docs/design/reference-planes-p7.md.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid


def save(path, value):
    # Evidence is append-only at the file level; an existing run cannot be overwritten.
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def fingerprint(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class Runner:
    def __init__(self, args):
        from swcli.sdk import Client
        from swcli.mcp import DaemonBridge
        self.args = args
        self.client = Client(endpoint=args.endpoint, session_id="p7-" + uuid.uuid4().hex)
        self.bridge = DaemonBridge(endpoint=args.endpoint, session_id=self.client.session_id)
        self.sequence = 0
        self.directory = Path(args.output_dir).resolve()
        require(self.directory.parent.is_dir(), "output parent must already exist")
        self.directory.mkdir(exist_ok=False)
        self.report = dict(ok=False, phase=args.phase, route=args.route, calls=[],
                           native_acceptance="incomplete", candidate_sha=args.candidate_sha)

    def invoke(self, operation, params=None, *, negative=False, **context):
        from swcli import reference_planes as p
        from swcli.result_schemas import validate_operation_result
        params = params or {}
        self.sequence += 1
        entry = dict(operation=operation, parameters=params, context=context, negative=negative)
        self.report["calls"].append(entry)
        path = self.directory / f"{self.sequence:03d}-{operation}.json"
        try:
            if operation in p.OPERATIONS and self.args.route == "cli":
                entry["request_id"] = str(uuid.uuid4())
                command = [sys.executable, "-I", "-m", "swcli", "--endpoint", self.args.endpoint,
                           "--session", self.client.session_id, "--request-id", entry["request_id"],
                           *operation.split(".")]
                for key, value in params.items():
                    command += [str(value)] if key in ("feature_id", "sketch_id", "reference") else [
                        "--" + key.replace("_", "-"), str(value)]
                for key, flag in (("document_id", "--document"), ("expected_update_stamp", "--if-update-stamp"),
                                  ("lease_id", "--lease")):
                    if key in context: command += [flag, str(context[key])]
                completed = subprocess.run([*command, "--json"], capture_output=True, text=True, encoding="utf-8", timeout=650)
                entry.update(returncode=completed.returncode, stdout=completed.stdout, stderr=completed.stderr)
                result = json.loads(completed.stdout)
                require(result.pop("request_id", None) == entry["request_id"], "CLI request ID mismatch")
                require("replayed" not in result, "unexpected CLI replay")
                require(completed.returncode in (0, 1) and result.get("ok") is (completed.returncode == 0),
                        "CLI exit and receipt disagree")
                succeeded = completed.returncode == 0
            elif operation in p.OPERATIONS and self.args.route == "mcp":
                response = self.bridge.call("execute", dict(operation=operation, parameters=params, **context))
                entry["response"] = response
                result = response.get("result", {})
                succeeded = response.get("success") is True and result.get("ok") is not False
                require(not response.get("outcome_unknown"), "unknown transport outcome; coordinator must inspect, never retry")
            else:
                if operation in p.OPERATIONS:
                    namespace, method = operation.split(".")
                    response = getattr(getattr(self.client, namespace), method.replace("-", "_"))(**params, **context)
                else:
                    response = self.client.execute(operation, params, **context)
                entry["response"] = response.raw
                result = response.result or {}
                succeeded = response.success and result.get("ok") is not False
            entry.update(result=result, succeeded=succeeded)
            require(not result.get("outcome_unknown"), "unknown CLI result; never accept as a negative control")
            if negative:
                require(not succeeded, "negative control unexpectedly succeeded")
                if result.get("mutation"):
                    require(not any(result["mutation"].values()), "negative control may have changed the document")
            else:
                require(succeeded, "product call failed; see individual receipt")
                if operation in p.OPERATIONS:
                    validate_operation_result(operation, result)
                require(not result.get("warnings") and not result.get("cleanup_errors"), "warnings/cleanup failure")
            return result
        except Exception as exc:
            entry["exception"] = dict(type=type(exc).__name__, message=str(exc))
            # Only local validation errors are accepted as input-negative evidence.
            if (negative and type(exc) is ValueError and not getattr(exc, "outcome_unknown", False)
                    and "response" not in entry and "stdout" not in entry):
                entry["succeeded"] = False
                return {}
            raise
        finally:
            save(path, entry)

    def inspect(self, doc):
        result = self.invoke("document.inspect", document_id=doc)
        return dict(document_id=doc, expected_update_stamp=result["document"]["update_stamp"])

    def runtime(self):
        state = self.invoke("daemon.runtime-status")
        require(state["pid_namespace"] == "windows" and state["daemon_state"] == "ready"
                and state["daemon_sw_owned"] is True and state["other_sw_running"] is False
                and type(state["daemon_sw_pid"]) is int, "coordinator-owned single native Windows host required")
        return state

    def unchanged(self, before):
        after = self.inspect(before["document_id"])
        require(after == before, "negative control changed the update stamp")

    def writer(self):
        from swcli import reference_planes as p
        require(self.args.template and not self.args.manifest, "writer needs an explicit blank part template and no manifest")
        runtime = self.runtime()
        require(not self.invoke("document.list")["documents"], "coordinator must provide an empty document registry")
        created = self.invoke("document.create", dict(type="part", template=str(Path(self.args.template).resolve())))
        doc = created["document"]["document_id"]
        lease = self.invoke("document.lease.acquire", dict(ttl_seconds=600), document_id=doc)["lease"]["lease_id"]
        initial = self.inspect(doc)
        self.invoke(p.OFFSET, dict(base_plane="top", distance_mm=-30), negative=True, lease_id=lease, **initial)
        self.unchanged(initial)
        self.invoke(p.OFFSET, dict(base_plane="top", distance_mm=30), negative=True, lease_id=lease,
                    **dict(initial, expected_update_stamp=initial["expected_update_stamp"] + 1))
        self.unchanged(initial)
        plane = self.invoke(p.OFFSET, dict(base_plane="top", distance_mm=30), lease_id=lease, **initial)["plane"]["feature_id"]
        self.invoke(p.INSPECT, dict(feature_id=plane), lease_id=lease, **self.inspect(doc))
        circle_ids = []
        for _ in range(2):
            circle = self.invoke(p.CIRCLE, dict(feature_id=plane, radius_mm=5), lease_id=lease, **self.inspect(doc))
            circle_ids.append(circle["sketch_id"])
            self.invoke(p.SUPPORT, dict(feature_id=plane, sketch_id=circle["sketch_id"]), lease_id=lease, **self.inspect(doc))
        before = self.inspect(doc)
        self.invoke(p.OFFSET, dict(base_plane="top", distance_mm=30), negative=True, lease_id=lease, **before)
        self.unchanged(before)
        output = self.directory / "p7-plane-circles.SLDPRT"
        self.invoke("document.save-as", dict(output=str(output)), lease_id=lease, **self.inspect(doc))
        captured = self.invoke(p.CAPTURE, dict(feature_id=plane), lease_id=lease, **self.inspect(doc))
        require(captured["file_sha256"] == fingerprint(output), "writer disk fingerprint differs")
        manifest = dict(version=1, path=str(output), reference=captured["reference"],
                        configuration=captured["configuration"], sha256=captured["file_sha256"],
                        writer_runtime=runtime, writer_document_id=doc, writer_plane_id=plane,
                        writer_sketch_ids=circle_ids, candidate_sha=self.args.candidate_sha)
        save(self.directory / "manifest.json", manifest)
        # Expected lifecycle action, not a rollback/cleanup. Failures leave the document untouched.
        self.invoke("document.close", dict(discard=False), lease_id=lease, **self.inspect(doc))
        self.report.update(ok=True, native_acceptance="writer-only; reader in a NEW host is required")

    def reader(self):
        from swcli import reference_planes as p
        require(self.args.manifest and not self.args.template, "reader needs writer manifest and no template")
        manifest = json.loads(Path(self.args.manifest).read_text(encoding="utf-8"))
        require(manifest["candidate_sha"] == self.args.candidate_sha, "writer/reader candidate SHA mismatch")
        runtime = self.runtime()
        require(runtime["daemon_sw_pid"] != manifest["writer_runtime"]["daemon_sw_pid"],
                "not a new SOLIDWORKS process; coordinator must restart outside this script")
        require(not self.invoke("document.list")["documents"], "reader requires an empty fresh registry")
        require(fingerprint(manifest["path"]) == manifest["sha256"], "saved input changed before reader")
        opened = self.invoke("document.open", dict(path=manifest["path"], read_only=True, mode="resolved",
                                                   configuration=manifest["configuration"]))
        doc = opened["document"]["document_id"]
        before = self.inspect(doc)
        self.invoke(p.INSPECT, dict(feature_id=manifest["writer_plane_id"]), negative=True, **before)
        self.unchanged(before)
        # Critically: replay the original writer token. Do not create a new token first.
        resolved = self.invoke(p.RESOLVE, dict(reference=manifest["reference"]), **self.inspect(doc))
        plane = resolved["plane"]["feature_id"]
        sketches = self.invoke("sketch.list", **self.inspect(doc))["sketches"]
        require(len(sketches) == 2, "expected exactly the two saved circles")
        for sketch in sketches:
            self.invoke(p.SUPPORT, dict(feature_id=plane, sketch_id=sketch["sketch_id"]), **self.inspect(doc))
        before = self.inspect(doc)
        lease = self.invoke("document.lease.acquire", dict(ttl_seconds=600), document_id=doc)["lease"]["lease_id"]
        self.invoke(p.CIRCLE, dict(feature_id=plane, radius_mm=5), negative=True, lease_id=lease, **before)
        self.unchanged(before)
        inspection = self.invoke("document.inspect", document_id=doc)
        require(inspection["document"]["modified"] is False, "reader dirtied the part")
        require(fingerprint(manifest["path"]) == manifest["sha256"], "reader changed saved file bytes")
        self.report.update(ok=True, native_acceptance="bounded reader passed for this route and candidate only",
                           manifest=str(Path(self.args.manifest).resolve()))
        # Leave read-only model/lease to the sole coordinator; no cleanup or process control.


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", required=True, choices=("writer", "reader"))
    parser.add_argument("--route", required=True, choices=("cli", "sdk", "mcp"))
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--candidate-sha", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--template")
    parser.add_argument("--manifest")
    args = parser.parse_args()
    require(sys.platform == "win32" and not os.environ.get("WINEPREFIX"), "native Windows only; not run on Wine/macOS")
    runner = Runner(args)
    try:
        getattr(runner, args.phase)()
    except Exception as exc:
        runner.report["error"] = dict(type=type(exc).__name__, message=str(exc))
        raise
    finally:
        save(runner.directory / "summary.json", runner.report)


if __name__ == "__main__":
    main()
