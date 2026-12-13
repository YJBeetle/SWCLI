"""J23 Windows candidate driver, connection-only; never launch/attach/stop CAD.

Coordinator supplies an installed wheel, exclusive daemon and already-active
fixture. Run writer and reader separately for each CLI/SDK/MCP route. This is
NOT a full native gate: original-reference reopen, DOF and process exits remain
external requirements. No workflow or native dispatch is performed here.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import uuid
from zipfile import ZipFile


def require(value, message):
    if not value:
        raise RuntimeError(message)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load(path):
    def pairs(rows):
        result = {}
        for key, value in rows:
            require(key not in result, "duplicate JSON key: " + key)
            result[key] = value
        return result
    def nonfinite(value):
        raise ValueError("nonfinite JSON: " + value)
    return json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=pairs, parse_constant=nonfinite)


def durable(path, value):
    with Path(path).open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, allow_nan=False, indent=2)
        stream.write("\n")


def preflight(grant):
    require(sys.platform == "win32" and sys.flags.isolated == 1 and sys.prefix != sys.base_prefix,
            "Windows installed-wheel virtual environment with python -I required")
    require(grant["authorized"] is True and grant["phase"] in ("writer", "reader")
            and grant["route"] in ("cli", "sdk", "mcp")
            and re.fullmatch(r"127\.0\.0\.1:[0-9]{1,5}", grant["endpoint"])
            and re.fullmatch(r"[0-9a-f]{40}", grant["product_sha"]), "invalid explicit coordinator grant")
    require(grant["write_authorized"] is (grant["phase"] == "writer"), "phase/write authorization differs")
    require(bool(grant["session_id"]) and re.fullmatch(r"d-[a-z0-9]{6}", grant["document_id"])
            and type(grant["expected_update_stamp"]) is int and grant["expected_update_stamp"] >= 0,
            "explicit document session and stamp required")
    if grant["phase"] == "writer":
        require(re.fullmatch(r"l-[a-z0-9]{12}", grant["lease_id"]) is not None, "exclusive writer lease required")
    root = Path(grant["isolated_root"]).resolve(strict=True)
    require(root.is_dir(), "isolated fixture root missing")
    for key, suffix in (("assembly", ".sldasm"), ("source", ".sldprt")):
        path = Path(grant[key])
        require(path.is_absolute() and not path.is_symlink() and path.resolve(strict=True).is_relative_to(root)
                and path.suffix.lower() == suffix and digest(path) == grant[key + "_sha256"], "fixture path/hash differs: " + key)
    import swcli
    installed = Path(swcli.__file__).resolve().parent
    require(installed.is_relative_to(Path(sys.prefix).resolve()), "SWCLI must be installed in this isolated venv")
    wheel = Path(grant["wheel"])
    require(digest(wheel) == grant["wheel_sha256"], "wheel digest differs")
    with ZipFile(wheel) as archive:
        expected = {name[6:]: archive.read(name) for name in archive.namelist()
                    if name.startswith("swcli/") and not name.endswith("/")}
    observed = {p.relative_to(installed).as_posix() for p in installed.rglob("*")
                if p.is_file() and "__pycache__" not in p.parts}
    require(expected and observed == set(expected), "installed product file inventory differs")
    for name, content in expected.items():
        require((installed / name).read_bytes() == content, "installed product bytes differ: " + name)
    return root


def cli_arguments(operation, values):
    if operation == "assembly.mates.edit":
        return ["assembly", "mates", "edit", values["mate_id"], "--snapshot-id", values["snapshot_id"],
                "--distance-mm", str(values["distance_mm"])]
    if operation == "assembly.targets.list":
        return ["assembly", "targets", "list", *values["components"]]
    if operation == "document.save":
        return ["document", "save"]
    if operation in ("assembly.mates.targets", "assembly.mates.list"):
        return ["assembly", "mates", operation.rsplit(".", 1)[1]]
    raise ValueError("unplanned operation")


class Driver:
    def __init__(self, grant, output):
        self.grant, self.output = grant, output
        self.mcp = None
        self.report = dict(schema="j23-candidate-driver-v1", phase=grant["phase"], route=grant["route"],
                           product_sha=grant["product_sha"], wheel_sha256=grant["wheel_sha256"],
                           session_id=grant["session_id"], document_id=grant["document_id"],
                           requests={}, native_acceptance_proven=False, first_error=None, cleanup_errors=[],
                           pending=["original-persistent-reference-independent-reopen", "calibrated-native-dof",
                                    "actual-writer-reader-daemon-cad-exit-codes", "coordinator-review-of-native-trace"])

    def call(self, label, operation, parameters, *, stamp, lease=None, expected=True):
        from swcli.cli import _typed_payload
        from swcli.result_schemas import validate_operation_result
        request_id = str(uuid.uuid4())
        context = dict(document_id=self.grant["document_id"], expected_update_stamp=stamp, request_id=request_id)
        if lease is not None:
            context["lease_id"] = lease
        request = dict(operation=operation, parameters=parameters, **context)
        self.report["requests"][label] = request_id
        durable(self.output / (label + "-request.json"), request)
        route = self.grant["route"]
        if route == "cli":
            command = [sys.executable, "-I", "-B", "-m", "swcli", "--endpoint", self.grant["endpoint"],
                       "--session", self.grant["session_id"], "--request-id", request_id,
                       "--request-timeout", "180", *cli_arguments(operation, parameters),
                       "--document", context["document_id"], "--if-update-stamp", str(stamp), "--json"]
            if lease is not None:
                command.extend(["--lease", lease])
            with (self.output / (label + ".stdout")).open("xb") as stdout, (self.output / (label + ".stderr")).open("xb") as stderr:
                completed = subprocess.run(command, stdout=stdout, stderr=stderr, timeout=200)
            durable(self.output / (label + "-exit.json"), dict(exit=completed.returncode))
            require(completed.returncode == (0 if expected else 1), "CLI exit differs; no retry")
            value = load(self.output / (label + ".stdout"))
        elif route == "sdk":
            from swcli.sdk import Client
            client = Client(endpoint=self.grant["endpoint"], session_id=self.grant["session_id"], timeout_seconds=180)
            response = (client.assembly.mates.edit(**parameters, **context) if operation == "assembly.mates.edit"
                        else client.execute(operation, parameters, **context))
            raw = dict(response.raw)
            durable(self.output / (label + "-wire.json"), raw)
            value = _typed_payload(operation, raw)
        else:
            if self.mcp is None:
                sys.path.insert(0, str(Path(__file__).resolve().parent))
                from gate_support.unit_public_transports import MCPStdio
                self.mcp = MCPStdio(self.grant["endpoint"], self.grant["session_id"], self.output)
            raw, presentation = self.mcp.call("execute", request)
            durable(self.output / (label + "-wire.json"), raw)
            durable(self.output / (label + "-presentation.json"), presentation)
            value = _typed_payload(operation, raw)
        durable(self.output / (label + "-result.json"), value)
        require(value.get("ok") is expected, "unexpected request result: " + label)
        validate_operation_result(operation, value)
        return value

    def refuse(self, label, values, stamp, lease):
        result = self.call(label, "assembly.mates.edit", values, stamp=stamp, lease=lease, expected=False)
        require(result["mutation"] == dict(attempted=False, native_succeeded=False, may_have_changed=False)
                and not result["cleanup_errors"], "negative request may have written")
        return result

    def writer(self):
        from swcli.hosts.windows_assembly_distance_edit import signed_gap
        from swcli import assembly_distance_edit_contracts as profile
        grant = self.grant
        stamp, lease = grant["expected_update_stamp"], grant["lease_id"]
        before = self.call("before", "assembly.mates.targets", {}, stamp=stamp, lease=lease)
        require(len(before["mates"]) == 1, "single distance baseline required")
        mate = before["mates"][0]
        require(mate["kind"] == "distance" and profile.close(mate["distance_mm"], 7.5), "wrong initial mate")
        gap = signed_gap(before["census"]["components"], mate["endpoints"])
        require(profile.close(abs(gap), 7.5), "wrong initial signed gap")
        for component in before["census"]["components"]:
            require(Path(component["source_state"]["path"]).resolve() == Path(grant["source"]).resolve(), "unexpected source part")
        values = dict(snapshot_id=before["snapshot_id"], mate_id=mate["mate_id"], distance_mm=10)
        self.refuse("wrong-stamp", values, stamp + 1, lease)
        self.refuse("wrong-mate", dict(values, mate_id="am-" + "0"*64), stamp, lease)
        self.refuse("stale-snapshot", dict(values, snapshot_id="mc-" + "0"*64), stamp, lease)
        changed = self.call("edit", "assembly.mates.edit", values, stamp=stamp, lease=lease)
        require(changed["distance_edit"] == profile.evidence(gap, changed["distance_edit"]["after_signed_gap_mm"]),
                "distance proof differs")
        require(digest(grant["assembly"]) == grant["assembly_sha256"]
                and digest(grant["source"]) == grant["source_sha256"], "implicit save or source mutation")
        self.refuse("repeat-old-dirty", values, changed["update_stamp"], lease)
        saved = self.call("explicit-save", "document.save", {}, stamp=changed["update_stamp"], lease=lease)
        require(saved["api_saved"] is True and type(saved["save_errors"]) is int and saved["save_errors"] == 0
                and type(saved["save_warnings"]) is int and saved["save_warnings"] == 0
                and saved["document_after"]["modified"] is False, "explicit save did not return true/0/0")
        stamp = saved["document_after"]["update_stamp"]
        self.refuse("repeat-old-saved", values, stamp, lease)
        after = self.call("after-saved", "assembly.mates.targets", {}, stamp=stamp, lease=lease)
        self.refuse("repeat-fresh", dict(values, snapshot_id=after["snapshot_id"], mate_id=after["mates"][0]["mate_id"]), stamp, lease)
        require(digest(grant["source"]) == grant["source_sha256"], "source file changed")
        require(digest(grant["assembly"]) != grant["assembly_sha256"], "save did not change assembly bytes")
        self.report.update(observation_pass=True, before=before, changed=changed, after=after,
                           saved_sha256=digest(grant["assembly"]), source_sha256=digest(grant["source"]))

    def reader(self):
        from swcli.hosts.windows_assembly_distance_edit import signed_gap
        from swcli import assembly_distance_edit_contracts as profile
        grant = self.grant
        require(digest(grant["writer_report"]) == grant["writer_report_sha256"], "writer report digest differs")
        writer = load(grant["writer_report"])
        require(writer["phase"] == "writer" and writer["observation_pass"] is True
                and writer["first_error"] is None and not writer["cleanup_errors"]
                and writer["route"] == grant["route"] and writer["product_sha"] == grant["product_sha"]
                and writer["wheel_sha256"] == grant["wheel_sha256"]
                and writer["session_id"] != grant["session_id"] and writer["document_id"] != grant["document_id"]
                and writer["saved_sha256"] == grant["assembly_sha256"] and writer["source_sha256"] == grant["source_sha256"],
                "reader did not use the exact saved writer output and fresh public context")
        stamp = grant["expected_update_stamp"]
        listing = self.call("readonly-list", "assembly.mates.list", {}, stamp=stamp)
        require(len(listing["mates"]) == 1, "reader mate count differs")
        mate, old = listing["mates"][0], writer["changed"]["mate"]
        require(all(mate[key] == old[key] for key in ("name", "kind", "alignment", "endpoints"))
                and profile.close(mate["distance_mm"], 10) and profile.close(mate["solved_distance_mm"], 10),
                "reader distance or endpoints differ (not a persistent identity proof)")
        names = [end["component_name"] for end in mate["endpoints"]]
        census = self.call("readonly-census", "assembly.targets.list", dict(components=names), stamp=stamp)["census"]
        gap = signed_gap(census["components"], mate["endpoints"])
        require(profile.close(gap, writer["changed"]["distance_edit"]["after_signed_gap_mm"]), "reader signed side differs")
        require([c["transform"] for c in census["components"]] ==
                [c["transform"] for c in writer["after"]["census"]["components"]], "saved solved pose differs")
        require(digest(grant["assembly"]) == grant["assembly_sha256"]
                and digest(grant["source"]) == grant["source_sha256"], "reader changed disk files")
        self.report.update(observation_pass=True, listing=listing, signed_gap_mm=gap)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--grant", type=Path)
    parser.add_argument("--audit-report", type=Path, help="offline audit of a completed driver report")
    parser.add_argument("--native-trace", type=Path)
    parser.add_argument("--output", required=True, type=Path, help="new run directory or new audit JSON file")
    args = parser.parse_args()
    if args.audit_report is not None:
        require(args.grant is None and args.native_trace is not None, "audit requires only report and native trace")
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from gate_support.assembly_distance_edit_audit import audit
        result = audit(load(args.audit_report), args.native_trace.read_text(encoding="utf-8"))
        durable(args.output, result)
        return 0
    require(args.grant is not None and args.native_trace is None, "run requires explicit grant")
    grant = load(args.grant)
    root = preflight(grant)
    require(not args.output.exists() and args.output.resolve().is_relative_to(root), "output must be new and inside isolated root")
    args.output.mkdir(parents=False)
    durable(args.output / "grant.json", grant)
    driver = Driver(grant, args.output)
    try:
        getattr(driver, grant["phase"])()
    except BaseException as error:
        driver.report["first_error"] = dict(type=type(error).__name__, message=str(error))
        driver.report["outcome_unknown"] = True  # Never retry/save/repair after an exception.
    finally:
        if driver.mcp is not None:
            try:
                driver.mcp.close()
            except BaseException as error:
                driver.report["cleanup_errors"].append(dict(type=type(error).__name__, message=str(error)))
        durable(args.output / "report.json", driver.report)
    return int(driver.report["first_error"] is not None or bool(driver.report["cleanup_errors"]))


if __name__ == "__main__":
    raise SystemExit(main())
