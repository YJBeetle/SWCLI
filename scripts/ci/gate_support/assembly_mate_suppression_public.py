"""Installed public peer-suppression workflow and offline replay."""
import json
import shutil
import stat

from . import assembly_mate_configuration_probe as probe
from .assembly_mate_creation_public import SOURCE, _close_source_after, _command, same_path
from .assembly_target_public_plan import digest, durable, require

CASE = "suppress-peer-public"
TARGETS = "assembly.mates.suppression-targets"
SUPPRESS = "assembly.mates.suppress"
FLAGS = dict.fromkeys(("attempted", "native_succeeded", "may_have_changed"), True)
NEGATIVES = {
    "wrong-stamp": "DocumentUpdateConflict",
    "stale-snapshot": "AssemblyMateStale",
    "wrong-mate": "AssemblyMateNotFound",
    "wrong-configuration-id": "AssemblyMateTargetMismatch",
    "active-configuration": "AssemblyMateTargetMismatch",
    "wrong-lease": "DocumentLeaseConflict",
}


def check_rejection(value, code):
    require(value["ok"] is False and value["error"]["type"] == code
            and value["mutation"] == dict.fromkeys(FLAGS, False)
            and not {"scope", "snapshot_id", "mate", "configurations", "update_stamp", "target", "changed"} & value.keys(),
            "suppression rejection leaked verified state or crossed the mutation boundary")


def check_matrix(value, suppressed):
    require(value["configuration"] == probe.ORIGINAL and value["configurations"] == [
        {"name": probe.ORIGINAL, "configuration_id": 0, "suppressed": False},
        {"name": probe.PEER, "configuration_id": 1, "suppressed": suppressed},
    ], "public suppression matrix differs")
    mate = value["mate"]
    require(mate["name"] == probe.MATE_NAME and mate["kind"] == "parallel" and mate["alignment"] == "aligned"
            and mate["endpoints"] == [
                {"component_name": f"coincident-aligned-component-{i}", "face_index": 2, "surface_kind": "plane"}
                for i in (1, 2)
            ], "parallel mate identity or endpoint roles differ")


def check_outcome(targets, changed, saved, noop_targets, noop):
    for value, suppressed in ((targets, False), (changed, True), (noop_targets, True), (noop, True)):
        check_matrix(value, suppressed)
    require(changed["changed"] is True and changed["mutation"] == FLAGS
            and changed["update_stamp"] != targets["update_stamp"] and changed["document"]["modified"] is True,
            "changed suppression receipt differs")
    require(saved["api_saved"] is True and saved["save_errors"] == saved["save_warnings"] == 0
            and saved["document_after"]["modified"] is False, "explicit Save3 did not succeed cleanly")
    require(noop["changed"] is False and noop["mutation"] == dict.fromkeys(FLAGS, False)
            and noop["update_stamp"] == noop_targets["update_stamp"] and noop["document"]["modified"] is False,
            "already suppressed peer did not remain clean")


def check_reopens(rows, baseline):
    for label, suppressed in (("target", False), ("peer", True)):
        row = rows[f"{label}_reopened"]
        require(probe.expected_mate(row, suppressed)
                and row["flags"] == {"readonly": True, "view_only": False, "modified": False}
                and row["configuration_ids"] == {probe.ORIGINAL: 0, probe.PEER: 1}
                and len(row["instances"]) == 2
                and all(item["get_mates_count"] == len(item["associations"]) == 1
                        for item in row["instances"].values()), "independent readonly native mate evidence differs")
        require(row["instances"] == baseline["instances"], "readonly occurrence poses or associations changed")


def run(ticket, fixtures):
    source_path = fixtures / SOURCE
    work = ticket.output / "work"
    work.mkdir()
    path = work / "mate-result.SLDASM"
    shutil.copyfile(fixtures / probe.SAVED_FIXTURE, path)
    path.chmod(stat.S_IREAD | stat.S_IWRITE)
    before = digest(path)
    require(before == probe.SAVED_SHA, "public suppression baseline differs")
    ticket.catalog("empty-suppression-catalog", ())

    def open_assembly(label, readonly, name=probe.ORIGINAL):
        args = ["document", "open", str(path), "--configuration", name]
        if readonly:
            args.append("--read-only")
        value = _command(ticket, label, args, "document.open",
                         {"path": str(path), "configuration": name, "read_only": readonly})
        doc = value["document"]
        require(value["read_only"] is readonly and value["api_errors"] == 0 and doc["modified"] is False
                and doc["type"] == 2 and same_path(doc["path"], path), "wrong assembly opened")
        return doc

    def acquire(label, doc):
        return _command(ticket, label, ["document", "lease", "acquire", "--ttl-seconds", "600"],
                        "document.lease.acquire", {"ttl_seconds": 600}, doc=doc)["lease"]["lease_id"]

    def targets(label, doc, lease):
        return _command(ticket, label, ["assembly", "mates", "suppression-targets"], TARGETS, {},
                        doc=doc, stamp=doc["update_stamp"], lease=lease)

    def apply(label, doc, lease, value, *, expected=0, stamp=None, **overrides):
        params = dict(snapshot_id=value["snapshot_id"], mate_id=value["mate"]["mate_id"],
                      configuration_name=probe.PEER, configuration_id=1)
        params.update(overrides)
        return _command(ticket, label, ["assembly", "mates", "suppress", params["mate_id"],
                        "--snapshot-id", params["snapshot_id"], "--configuration-name", params["configuration_name"],
                        "--configuration-id", str(params["configuration_id"])], SUPPRESS, params, doc=doc,
                        stamp=doc["update_stamp"] if stamp is None else stamp, lease=lease, expected=expected)

    def close_writable(label, doc, source, lease):
        _command(ticket, label + "-release", ["document", "lease", "release", lease],
                 "document.lease.release", {}, lease=lease)
        ticket.close(label + "-close", doc)
        _close_source_after(ticket, label, source)

    def native_observation(phase, label):
        durable(ticket.output / f"configuration-{phase}-intent.json", {
            "phase": phase, "public_readback": True, "suppression": True,
            "source": str(source_path), "source_configuration": ticket.data["configuration"],
            "source_sha256": digest(source_path), "pid": ticket.report["host"]["pid"], "before": before,
        })
        ticket.cli(label, ["document", "list"], operation="document.list")
        return json.loads((ticket.output / f"configuration-{phase}.json").read_bytes())["observations"]

    source = ticket.open("suppression-source", source_path, 1)
    doc = open_assembly("suppression-writable", False)
    baseline = native_observation("public-baseline", "native-baseline")["public_baseline"]
    require(probe.expected_mate(baseline, False) and baseline["flags"]["modified"] is False,
            "initial native mate state differs")
    lease = acquire("suppression-lease", doc)
    observed = targets("suppression-targets", doc, lease)
    check_matrix(observed, False)
    controls = {
        "wrong-stamp": {"stamp": doc["update_stamp"] + 1},
        "stale-snapshot": {"snapshot_id": "mc-" + "0" * 64},
        "wrong-mate": {"mate_id": "am-" + "0" * 64},
        "wrong-configuration-id": {"configuration_id": 0},
        "active-configuration": {"configuration_name": probe.ORIGINAL, "configuration_id": 0},
        "wrong-lease": {},
    }
    for label, params in controls.items():
        token = "l-000000000000" if label == "wrong-lease" else lease
        check_rejection(apply(label, doc, token, observed, expected=1, **params), NEGATIVES[label])
    require(targets("suppression-after-controls", doc, lease)["snapshot_id"] == observed["snapshot_id"]
            and digest(path) == before, "negative controls changed the writable snapshot or saved bytes")
    changed = apply("suppress-peer", doc, lease, observed)
    require(digest(path) == before, "unsaved suppression changed assembly bytes")
    saved = _command(ticket, "save-suppression", ["document", "save"], "document.save", {},
                     doc=doc, stamp=changed["update_stamp"], lease=lease)
    after = digest(path)
    require(after != before, "suppression save did not modify the file")
    close_writable("changed", doc, source, lease)

    source = ticket.open("noop-source", source_path, 1)
    noop_doc = open_assembly("noop-writable", False)
    noop_lease = acquire("noop-lease", noop_doc)
    noop_targets = targets("noop-targets", noop_doc, noop_lease)
    noop = apply("already-suppressed", noop_doc, noop_lease, noop_targets)
    check_outcome(observed, changed, saved, noop_targets, noop)
    require(targets("noop-after", noop_doc, noop_lease)["snapshot_id"] == noop_targets["snapshot_id"]
            and digest(path) == after, "same-value operation changed snapshot or saved bytes")
    close_writable("noop", noop_doc, source, noop_lease)

    rows = {}
    ids = {doc["document_id"], noop_doc["document_id"]}
    for label, name in (("target", probe.ORIGINAL), ("peer", probe.PEER)):
        src = ticket.open(f"readonly-{label}-source", source_path, 1)
        opened = open_assembly(f"readonly-{label}", True, name)
        require(opened["document_id"] not in ids, "readonly assembly reused a document handle")
        ids.add(opened["document_id"])
        rows.update(native_observation(f"reopen-{label}", f"native-{label}"))
        ticket.close(f"close-readonly-{label}", opened)
        _close_source_after(ticket, f"readonly-{label}", src)
    check_reopens(rows, baseline)
    require(digest(path) == after and digest(source_path) == ticket.data["fixtures"][SOURCE],
            "readonly validation changed saved assembly or source bytes")
    return {"before": before, "after": after, "baseline": baseline, "reopened": rows}


def audit_trace(parent, report):
    events = [json.loads(line) for line in (parent / "daemon.stderr").read_bytes().splitlines()
              if line.startswith(b'{"event": "swcli.native-call"')]
    begins = [row for row in events if row["phase"] == "begin"]
    for native, label in (("SetSuppression2", "suppress-peer"), ("EditRebuild3", "suppress-peer"),
                          ("ModelDoc2.Save3", "save-suppression")):
        selected = [row for row in begins if row["call"] == native]
        require(len(selected) == 1 and selected[0]["request_id"] == report["requests"][label],
                "unexpected native suppression, rebuild or save call")
    require(not any(row["call"] in ("ShowConfiguration2", "CreateMate", "CreateMateData") for row in begins),
            "public suppression ticket switched configuration or created a mate")


def audit(parent, report, result):
    evidence = report["public_suppression"]
    for label, code in NEGATIVES.items():
        check_rejection(result(label), code)
    targets = result("suppression-targets")
    noop_targets = result("noop-targets")
    check_outcome(targets, result("suppress-peer"), result("save-suppression"), noop_targets, result("already-suppressed"))
    require(result("suppression-after-controls")["snapshot_id"] == targets["snapshot_id"]
            and result("noop-after")["snapshot_id"] == noop_targets["snapshot_id"], "snapshot drift in control")
    rows = {}
    ids = {result(label)["document"]["document_id"] for label in ("suppression-writable", "noop-writable")}
    for label in ("target", "peer"):
        opened = result(f"readonly-{label}")
        doc_id = opened["document"]["document_id"]
        require(opened["read_only"] is True and doc_id not in ids, "readonly reopen transport differs")
        ids.add(doc_id)
        result(f"native-{label}")
        rows.update(json.loads((parent / f"configuration-reopen-{label}.json").read_bytes())["observations"])
    require(rows == evidence["reopened"], "native readonly records differ")
    result("native-baseline")
    baseline = json.loads((parent / "configuration-public-baseline.json").read_bytes())["observations"]["public_baseline"]
    require(baseline == evidence["baseline"] and probe.expected_mate(baseline, False), "baseline evidence differs")
    check_reopens(rows, baseline)
    require(evidence["before"] == probe.SAVED_SHA
            and digest(parent / "work" / "mate-result.SLDASM") == evidence["after"] != evidence["before"],
            "saved assembly original differs")
    audit_trace(parent, report)
    return evidence
