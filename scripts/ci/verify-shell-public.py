"""CLI acceptance for a fixed shell save and independent actual read-only reopen."""

import argparse
import hashlib
import json
from pathlib import Path, PureWindowsPath
from runpy import run_path

from swcli.hosts.windows_shell_geometry import OPENING_FACE, SHELL_FACES, matches_face, matches_faces

base = run_path(str(Path(__file__).with_name("verify-fillets.py")))["base"]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ShellSmoke(base.ModelingSmoke):
    possibly_modified = None

    def cleanup(self):
        if self.possibly_modified in self.owned:
            self.record["preserved_document_id"] = self.possibly_modified
            self.owned.pop(self.possibly_modified)
        super().cleanup()

    def verify_geometry(self, document):
        self.measure(document, volume=4512)
        faces = self.command("entity", "list", "--kind", "face", document=document)["entities"]
        base.require(matches_faces(faces, SHELL_FACES), "shell opening, cavity or outer geometry differs")

    def save(self):
        artifact = self.directory / "shell.SLDPRT"
        base.require(not artifact.exists(), "use a fresh output directory")
        capabilities = self.command("capabilities", "--operation", "feature.shell")
        base.require("feature.shell" in capabilities["operation_schemas"], "shell capability unavailable")
        document = self.create()
        rectangle = self.rectangle(document)
        self.feature(document, rectangle["sketch"]["sketch_id"], depth=10)
        self.measure(document, volume=12000)
        foreground = self.create()
        listed = self.command("entity", "list", "--kind", "face", document=document)
        self.background(listed, document)
        opening = [face["entity_id"] for face in listed["entities"] if matches_face(face, OPENING_FACE)]
        base.require(len(opening) == 1 and len(listed["entities"]) == 6, "opening face missing or ambiguous")
        opening = opening[0]
        other = next(face["entity_id"] for face in listed["entities"] if face["entity_id"] != opening)
        stamp = listed["document"]["update_stamp"]
        base.require(type(stamp) is int, "native update stamp unavailable")
        self.command("document", "lease", "acquire", "--ttl-seconds", 600, document=document)
        self.possibly_modified = document
        args = ("feature", "shell", opening, "--thickness-mm", 2)
        self.write(*args, "--if-update-stamp", stamp + 1, document=document, expected_error="DocumentUpdateConflict")
        self.write("feature", "shell", opening, "--thickness-mm", 1, "--if-update-stamp", stamp,
                   document=document, expected_error="ValueError")
        refusal = self.write("feature", "shell", other, "--thickness-mm", 2, "--if-update-stamp", stamp,
                             document=document, expected_error="RuntimeError")
        base.require(not any(refusal["mutation"].values()) and refusal["document"]["update_stamp"] == stamp,
                     "wrong opening face touched the part")
        result = self.write(*args, "--if-update-stamp", stamp, document=document)
        self.background(result, document)
        base.require(result["verification"]["rim_loop_count"] == 2 and
                     result["verification"]["opening_face_verified"] is True, "opening proof missing")
        self.verify_geometry(document)
        self.command("entity", "inspect", opening, "--kind", "face", document=document,
                     expected_error="EntityReferenceStale")
        base.require(self.command("document", "inspect", document=foreground)["document"]["active"],
                     "shell changed the previous foreground")
        target = str(PureWindowsPath(self.host_directory) / "shell.SLDPRT")
        saved = self.write("document", "save-as", target, document=document)
        base.require(saved["api_saved"] is True and artifact.is_file() and artifact.stat().st_size >= 512,
                     "shell SaveAs3 failed")
        self.record.update(artifact_sha256=sha(artifact), feature_name=result["feature"]["name"])
        self.close(document)
        self.possibly_modified = None
        self.close(foreground)

    def reopen(self, writer_dir):
        writer = json.loads((writer_dir / "modeling.json").read_text(encoding="utf-8"))
        base.require(writer["success"] and writer["cases"] == ["shell-save"] and not writer["cleanup_errors"]
                     and writer["host"]["process_id"] != self.record["host"]["process_id"],
                     "readback requires a clean writer and independent CAD process")
        path = writer_dir / "shell.SLDPRT"
        base.require(sha(path) == writer["artifact_sha256"], "saved artifact changed before reopen")
        opened = self.command("document", "open", str(path), "--mode", "resolved", "--read-only")
        mode = opened["open_mode"]
        base.require(mode["actual_read_only"] is True and mode["actual"] == "resolved"
                     and mode["view_only"] is False, "actual resolved read-only open not established")
        document = opened["document"]["document_id"]
        self.verify_geometry(document)
        readback = self.command("document", "inspect", "--detail", "structure", document=document)
        tree = readback["structure"]["features"]
        shells = [item["name"] for item in tree["items"] if item["type"] == "Shell"]
        base.require(not tree["truncated"] and shells == [writer["feature_name"]]
                     and not readback["document"]["modified"], "saved shell lost or readback dirtied part")
        self.close(document)
        self.record["artifact_sha256"] = sha(path)
        base.require(self.record["artifact_sha256"] == writer["artifact_sha256"], "read-only open modified bytes")


def main():
    parser = argparse.ArgumentParser(description=__doc__, add_help=False)
    parser.add_argument("--phase", choices=("save", "reopen"), required=True)
    parser.add_argument("--writer-directory", type=Path)
    options, remaining = parser.parse_known_args()
    if (options.phase == "reopen") != (options.writer_directory is not None):
        parser.error("--writer-directory is required for reopen only")

    class Acceptance(ShellSmoke):
        def run(self, **unused):
            self.record["host"] = self.health()["host"]
            self.require_empty()
            if options.phase == "save":
                self.save()
            else:
                self.reopen(options.writer_directory.resolve())
            case = "shell-" + options.phase
            self.require_empty(after_case=case)
            base.require(self.health()["host"] == self.record["host"], "CAD host replaced during acceptance")
            self.record["cases"].append(case)

    base.ModelingSmoke = Acceptance
    base.main(remaining)


if __name__ == "__main__":
    main()
