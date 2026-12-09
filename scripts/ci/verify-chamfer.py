"""Windows acceptance of a fixed chamfer and its independently reopened geometry."""
import argparse
import hashlib
import json
import math
from pathlib import Path, PureWindowsPath
from runpy import run_path

support = run_path(str(Path(__file__).with_name("verify-fillets.py")))
base, fixture_edge = support["base"], support["fixture_edge"]


def verify_bevel(faces, distance_mm):
    diagonal = math.sqrt(0.5)
    matches = []
    for face in faces:
        if face["surface_kind"] != "plane":
            continue
        plane = face["surface_geometry"]["plane"]
        normal = plane["outward_normal"]
        if all(abs(actual - expected) <= 1e-8
               for actual, expected in zip(normal, (diagonal, diagonal, 0))):
            matches.append(face)
            x, y, _ = plane["point_mm"]
            base.near(x + y, 35 - distance_mm, "bevel plane offset changed")
            base.near(face["area_mm2"], 10 * distance_mm * math.sqrt(2), "bevel face area changed")
    base.require(len(faces) == 7 and len(matches) == 1, "expected exactly one bevel on the box")


class ChamferSmoke(base.ModelingSmoke):
    possibly_modified = None
    distance_mm = 2.54
    preserve_failed_scratch = True

    def cleanup(self):
        # A failed native call can leave a partial feature. Preserve the scratch
        # document in that case so the operator can inspect it on the same host.
        if self.preserve_failed_scratch and self.possibly_modified in self.owned:
            self.record["preserved_document_id"] = self.possibly_modified
            self.owned.pop(self.possibly_modified)
        super().cleanup()

    def save(self):
        distance = self.distance_mm
        symmetric = distance == 2
        artifact = self.directory / "chamfer.SLDPRT"
        base.require(not artifact.exists(), "use a fresh output directory")
        self.record["host"] = self.health()["host"]
        capabilities = self.command("capabilities", "--full")
        base.require("feature.chamfer" in capabilities["operations"], "chamfer capability unavailable")
        self.require_empty()
        a = self.create()
        profile = self.rectangle(a)
        self.feature(a, profile["sketch"]["sketch_id"], depth=10)
        self.measure(a, volume=12000)
        b = self.create()
        listed = self.command("entity", "list", "--kind", "edge", document=a)
        self.background(listed, a)
        edge = fixture_edge(listed["entities"])
        stamp = listed["document"]["update_stamp"]
        base.require(type(stamp) is int, "native update stamp unavailable")
        self.command("document", "lease", "acquire", "--ttl-seconds", 600, document=a)
        self.possibly_modified = a
        args = ("feature", "chamfer", edge, "--distance-mm", distance)
        context = ("--if-update-stamp", stamp)
        self.command(*args, *context, document=a, session=self.session + "-contender",
                     lease=self.leases[a], expected_error="DocumentLeaseConflict")
        self.command(*args, *context, document=a, lease="l-000000000000",
                     expected_error="DocumentLeaseConflict")
        self.write("feature", "chamfer", edge, "--distance-mm", 2.1, *context,
                   document=a, expected_error="ValueError")
        other_edge = next(item["entity_id"] for item in listed["entities"] if item["entity_id"] != edge)
        refused = self.write("feature", "chamfer", other_edge, "--distance-mm", distance, *context,
                             document=a, expected_error="RuntimeError")
        base.require(refused["mutation"] == dict(attempted=False, creation_returned=False, may_have_changed=False)
                     and refused["document"]["update_stamp"] == stamp,
                     "out-of-scope edge request touched the document")
        self.write(*args, "--if-update-stamp", stamp + 1, document=a,
                   expected_error="DocumentUpdateConflict")
        result = self.write(*args, "--if-update-stamp", stamp, document=a)
        self.background(result, a)
        proof = result["verification"]
        base.require(proof["passed"] is True and proof["edge_count"] == 1
                     and proof["tangent_propagation"] is (not symmetric)
                     and result["feature"]["type"] == "Chamfer"
                     and result["entity_id"] == edge and result["bodies"] == 1
                     and result["diagnostics"]["healthy"] is True
                     and result["diagnostics"]["truncated"] is False
                     and all(result["mutation"].get(key) is True for key in
                             ("attempted", "creation_returned", "may_have_changed"))
                     and result["rebuilt"] is True and result["cleanup_errors"] == [],
                     "chamfer native readback/rebuild/cleanup failed")
        base.near(proof["distance_mm"], distance, "chamfer distance changed")
        if symmetric:
            base.near(proof["second_distance_mm"], distance, "second chamfer distance changed")
        else:
            base.near(proof["angle_deg"], 45, "chamfer angle changed")
        expected = 12000 - 5 * self.distance_mm ** 2
        base.near(result["before_volume_mm3"], 12000, "chamfer baseline changed")
        base.near(result["after_volume_mm3"], expected, "chamfer volume delta changed")
        self.measure(a, volume=expected)
        verify_bevel(self.command("entity", "list", "--kind", "face", document=a)["entities"], distance)
        self.command("entity", "inspect", edge, "--kind", "edge", document=a,
                     expected_error="EntityReferenceStale")
        rediscovered = self.command("entity", "list", "--kind", "edge", document=a)
        base.require(rediscovered["entities"] and edge not in
                     {item["entity_id"] for item in rediscovered["entities"]},
                     "topology mutation retained stale edge handle")
        self.background(rediscovered, a)
        self.background(self.command("document", "inspect", document=a), a)
        status_b = self.command("document", "inspect", document=b)["document"]
        base.require(status_b["active"] and status_b["current"], "chamfer changed foreground/current")
        target = str(PureWindowsPath(self.host_directory) / "chamfer.SLDPRT")
        saved = self.write("document", "save-as", target, document=a)
        base.require(not saved["document"]["modified"] and artifact.is_file()
                     and saved["api_saved"] is True and artifact.stat().st_size >= 512, "native chamfer save failed")
        saved_sha = hashlib.sha256(artifact.read_bytes()).hexdigest()
        self.record["distance_mm"] = self.distance_mm
        self.record["artifact_sha256"] = saved_sha
        self.close(a)
        self.possibly_modified = None
        self.close(b)
        self.record["feature_name"] = result["feature"]["name"]
        self.finish_phase("save")

    def reopen(self, writer_directory):
        receipt = json.loads((writer_directory / "modeling.json").read_text(encoding="utf-8"))
        base.require(receipt["success"] is True and receipt["cases"] == ["chamfer-save"]
                     and receipt.get("distance_mm", 2.54) == self.distance_mm
                     and receipt["cleanup_errors"] == [], "writer phase did not pass")
        self.record["host"] = self.health()["host"]
        base.require(self.record["host"]["process_id"] != receipt["host"]["process_id"],
                     "reopen requires an independent SOLIDWORKS process")
        self.require_empty()
        artifact = writer_directory / "chamfer.SLDPRT"
        target = str(artifact)
        saved_sha = receipt["artifact_sha256"]
        base.require(hashlib.sha256(artifact.read_bytes()).hexdigest() == saved_sha,
                     "native part changed before reopen")
        self.record["writer_host"] = receipt["host"]
        self.record["distance_mm"] = self.distance_mm
        self.record["artifact_sha256"] = saved_sha
        expected = 12000 - 5 * self.distance_mm ** 2
        opened = self.command("document", "open", target, "--mode", "resolved", "--read-only")
        mode = opened["open_mode"]
        base.require(mode["actual_read_only"] is True and mode["actual"] == "resolved"
                     and mode["view_only"] is False, "native reopen did not establish read-only mode")
        reopened = opened["document"]
        c = reopened["document_id"]
        base.require(reopened["type"] == 1 and not reopened["modified"], "native part reopen failed")
        metrics = self.measure(c, volume=expected)["metrics"]
        base.require(metrics["solid_body_count"] == 1, "chamfer roundtrip lost one solid")
        status = self.command("entity", "list", "--kind", "edge", document=c)
        base.require(status["observation"]["after"]["editing"] is False,
                     "chamfer roundtrip left sketch editing")
        verify_bevel(self.command("entity", "list", "--kind", "face", document=c)["entities"], self.distance_mm)
        inspection = self.command("document", "inspect", "--detail", "structure", document=c)
        features = inspection["structure"]["features"]
        chamfers = [feature["name"] for feature in features["items"] if feature["type"] == "Chamfer"]
        base.require(not features["truncated"] and chamfers == [receipt["feature_name"]]
                     and not inspection["document"]["modified"], "reopen lost the native chamfer or dirtied the part")
        self.close(c)
        base.require(hashlib.sha256(artifact.read_bytes()).hexdigest() == saved_sha,
                     "saved artifact changed during read-only inspection")
        self.finish_phase("reopen")

    def finish_phase(self, phase):
        self.require_empty(after_case="chamfer-" + phase)
        self.record["host_after"] = self.health()["host"]
        base.require(self.record["host_after"] == self.record["host"], "chamfer replaced host")
        self.record["cases"].append("chamfer-" + phase)


def main():
    parser = argparse.ArgumentParser(description=__doc__, add_help=False)
    parser.add_argument("--phase", choices=("save", "reopen"), default="save")
    parser.add_argument("--writer-directory", type=Path)
    parser.add_argument("--discard-scratch-on-failure", action="store_true")
    parser.add_argument("--distance-mm", type=float, choices=(2, 2.54), default=2.54)
    options, remaining = parser.parse_known_args()
    if options.phase == "reopen" and options.writer_directory is None:
        parser.error("--writer-directory is required to reopen")
    if options.phase == "save" and options.writer_directory is not None:
        parser.error("--writer-directory is for reopen only")

    class Acceptance(ChamferSmoke):
        distance_mm = options.distance_mm
        preserve_failed_scratch = not options.discard_scratch_on_failure

        def run(self, **unused):
            if options.phase == "save":
                self.save()
            else:
                self.reopen(options.writer_directory.resolve())

    base.ModelingSmoke = Acceptance
    base.main(remaining)


if __name__ == "__main__":
    main()
