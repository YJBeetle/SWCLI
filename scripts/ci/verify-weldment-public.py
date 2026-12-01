"""Exercise public weldment creation and readback with separately supervised CAD phases."""

import argparse
import hashlib
import json
from pathlib import Path
from runpy import run_path
from uuid import uuid4

from swcli.hosts.windows import _com_value as get
from swcli.hosts.windows_weldments import (
    _top_features, observe_weldment, observe_weldment_configurations, read_member_profile, read_path_segment,
)
from swcli.weldment_contract import PATH_LENGTH_MM, PROFILE_CONFIGURATION

base = run_path(str(Path(__file__).with_name("verify-modeling.py")))
require = base["require"]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class WeldmentSmoke(base["ModelingSmoke"]):
    def begin(self):
        self.record["host"] = self.health()["host"]
        require(self.record["host"]["owned_by_daemon"] is True, "acceptance requires an owned CAD process")
        self.require_empty()

    def finish(self, phase):
        self.require_empty(after_case="weldment-" + phase)
        require(self.health()["host"] == self.record["host"], "CAD host changed during the phase")
        self.record["cases"].append("weldment-" + phase)

    def save(self):
        self.begin()
        document = self.create()
        self.command("document", "lease", "acquire", "--ttl-seconds", 600, document=document)
        baseline = self.command("document", "inspect", document=document)["document"]
        inspected = self.command("document", "inspect", "--detail", "structure", document=document)
        self.record["writer_baseline_structure"] = inspected["structure"]
        require(inspected["document"] == baseline, "pre-write structure observation changed the part")
        stamp = baseline["update_stamp"]
        args = ("feature", "weldment", "--configuration", PROFILE_CONFIGURATION, "--length-mm", PATH_LENGTH_MM)
        self.command(*args, "--if-update-stamp", stamp, document=document,
                     session=self.session + "-contender", lease=self.leases[document],
                     expected_error="DocumentLeaseConflict")
        self.write(*args, "--if-update-stamp", stamp + 1, document=document,
                   expected_error="DocumentUpdateConflict")
        require(self.command("document", "inspect", document=document)["document"] == baseline,
                "rejected contexts changed the document")

        request_id = str(uuid4())
        created = self.write(*args, "--if-update-stamp", stamp, document=document, request_id=request_id)
        replayed = self.write(*args, "--if-update-stamp", stamp, document=document, request_id=request_id)
        require(created == replayed and self.record["events"][-1]["result"]["replayed"] is True,
                "same request ID did not replay the weldment receipt")
        require(created["feature"]["type"] == "WeldMemberFeat" and all(created["mutation"].values())
                and created["solid_bodies"] == created["cut_list"]["body_count"] == 1,
                "writer lacks the native feature and one cut-list body")
        duplicate = self.write(*args, "--if-update-stamp", created["document"]["update_stamp"],
                               document=document, expected_error="WeldmentPartConflict")
        require(not any(duplicate["mutation"].values()), "repeat creation crossed the native mutation boundary")

        artifact = self.directory / "single-member.SLDPRT"
        saved = self.write("document", "save-as", artifact, document=document)
        require(saved["api_saved"] is True and saved["save_errors"] == saved["save_warnings"] == 0
                and artifact.stat().st_size >= 512 and saved["document"]["modified"] is False,
                "native weldment save failed")
        self.record.update(feature=created["feature"], profile=created["profile"],
                           configurations=created["configurations"], artifact_sha256=digest(artifact))
        self.close(document)
        self.finish("save")

    def reopen(self, writer):
        self.begin()
        prior = json.loads((writer / "modeling.json").read_text(encoding="utf-8"))
        require(prior["success"] is True and prior["cases"] == ["weldment-save"] and not prior["cleanup_errors"],
                "weldment writer did not pass")
        pid = self.record["host"]["process_id"]
        require(pid != prior["host"]["process_id"], "expected an independent SOLIDWORKS reader process")
        artifact = writer / "single-member.SLDPRT"
        saved_sha = prior["artifact_sha256"]
        require(digest(artifact) == saved_sha, "saved bytes changed before reopen")
        opened = self.command("document", "open", artifact, "--mode", "resolved", "--read-only")
        mode = opened["open_mode"]
        document = opened["document"]["document_id"]
        require(mode["actual_read_only"] is True and mode["actual"] == "resolved" and mode["view_only"] is False
                and opened["api_errors"] == opened["api_warnings"] == 0 and not opened["document"]["modified"],
                "SOLIDWORKS did not open the exact part cleanly in resolved read-only mode")
        self.checkpoint("native-weldment-readback")
        self.record["native_readback"] = readback(pid, artifact, prior["feature"]["name"])
        require(self.record["native_readback"]["profile"] == prior["profile"], "saved profile definition changed")
        require(self.record["native_readback"]["configurations"] ==
                {name: prior["configurations"][name] for name in ("as_machined", "as_welded")},
                "saved configuration hierarchy or activation changed")
        self.record["artifact_sha256"] = saved_sha
        self.close(document)
        require(digest(artifact) == saved_sha, "native model bytes changed during read-only acceptance")
        self.finish("reopen")


def readback(pid, artifact, member_name):
    import pythoncom
    from win32com.client import GetActiveObject

    pythoncom.CoInitialize()
    try:
        app = GetActiveObject("SldWorks.Application")
        require(get(app, "GetProcessID") == pid and get(app, "RevisionNumber") == "33.5.0",
                "ROT is not bound to the owned acceptance host")
        document = app.GetOpenDocumentByName(str(artifact))
        require(document is not None and Path(get(document, "GetPathName")).samefile(artifact)
                and get(document, "IsOpenedReadOnly") is True and get(document, "IsOpenedViewOnly") is False,
                "native readback did not bind the resolved read-only document")
        stamp = get(document, "GetUpdateStamp")
        require(get(document, "GetSaveFlag") is False, "read-only model starts dirty")
        tree = tuple(_top_features(document))
        members = [feature for feature, kind in tree if kind == "WeldMemberFeat"]
        sketches = [feature for feature, kind in tree if kind == "3DProfileFeature"]
        require(len(members) == len(sketches) == 1 and get(members[0], "Name") == member_name,
                "reopen lost the exact native member or its 3D path")
        read_path_segment(get(sketches[0], "GetSpecificFeature2"))
        profile = read_member_profile(members[0])
        cut_list = observe_weldment(document)
        configurations = observe_weldment_configurations(app, document)
        require(get(document, "GetSaveFlag") is False and get(document, "GetUpdateStamp") == stamp,
                "native readback changed the read-only model")
        return {"member": member_name, "profile": profile, "cut_list": cut_list, "update_stamp": stamp,
                "configurations": configurations}
    finally:
        pythoncom.CoUninitialize()


def main():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--phase", choices=("save", "reopen"), required=True)
    parser.add_argument("--writer-directory", type=Path)
    args, remaining = parser.parse_known_args()
    if (args.phase == "reopen") != (args.writer_directory is not None):
        parser.error("--writer-directory is required only for reopen")

    class Acceptance(WeldmentSmoke):
        def run(self, **unused):
            if args.phase == "save":
                self.save()
            else:
                self.reopen(args.writer_directory.resolve())

    base["main"].__globals__["ModelingSmoke"] = Acceptance
    return base["main"](remaining)


if __name__ == "__main__":
    raise SystemExit(main())
