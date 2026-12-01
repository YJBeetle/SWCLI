"""Windows acceptance of one typed fixed linear feature pattern and its saved geometry."""
import argparse
import hashlib
import json
import math
from pathlib import Path, PureWindowsPath
from runpy import run_path
from uuid import uuid4

base = run_path(str(Path(__file__).with_name("verify-fillets.py")))["base"]


def direction_edge(rows):
    hits = []
    for row in rows:
        if row["curve_kind"] == "line":
            data = row["parameter_data"]
            a, b = sorted((data["start_point_mm"], data["end_point_mm"]))
            if all(abs(u-v) <= 1e-5 for u, v in zip((*a, *b), (-30, 15, 0, 30, 15, 0))):
                hits.append(row["entity_id"])
    base.require(len(hits) == 1, "expected exactly one direction edge")
    return hits[0]


def verify_holes(faces):
    xs = []
    for face in faces:
        if face["surface_kind"] == "cylinder":
            cylinder = face["surface_geometry"]["cylinder"]
            x, y, _ = cylinder["axis_point_mm"]
            xs.append(x)
            base.near(y, 0, "hole Y changed")
            base.near(cylinder["radius_mm"], 2, "hole radius changed")
            base.near(abs(cylinder["axis_direction"][2]), 1, "hole axis tilted")
            base.near(face["area_mm2"], 16 * math.pi, "hole wall area changed")
    base.require(len(xs) == 3, "hole count changed")
    for x, expected in zip(sorted(xs), (0, 10, 20)):
        base.near(x, expected, "hole X changed")


class PatternSmoke(base.ModelingSmoke):
    possibly_modified = None
    operation = "linear-pattern"
    pattern_type = "LPattern"
    seed_xy = (0, 0)
    pitch_option = "--pitch-mm"
    pitch_key = "pitch_mm"
    pitch = 10
    total_instances = 3
    negative_pairs = ((9, 3), (10, 4))
    replay_create = False
    axis_match_key = "direction_matches"
    find_axis = staticmethod(direction_edge)
    check_holes = staticmethod(verify_holes)

    def cleanup(self):
        # A failed native call can leave a partial feature. Preserve the scratch
        # document in that case so the operator can inspect it on the same host.
        if self.possibly_modified in self.owned:
            self.record["preserved_document_id"] = self.possibly_modified
            self.owned.pop(self.possibly_modified)
        super().cleanup()

    def save(self):
        artifact = self.directory / "pattern.SLDPRT"
        base.require(not artifact.exists(), "use a fresh output directory")
        self.record["host"] = self.health()["host"]
        capabilities = self.command("capabilities", "--full")
        base.require("feature." + self.operation in capabilities["operations"], "pattern capability unavailable")
        self.require_empty()
        a = self.create()
        profile = self.rectangle(a, width=60)
        boss = self.feature(a, profile["sketch"]["sketch_id"], depth=10)["feature"]["feature_id"]
        circle = self.circle(a, radius=2, x=self.seed_xy[0], y=self.seed_xy[1])
        seed_result = self.feature(a, circle["sketch"]["sketch_id"], cut=True, depth=4)
        seed = seed_result["feature"]["feature_id"]
        self.measure(a, volume=18000 - 16 * math.pi)
        b = self.create()
        listed = self.command("entity", "list", "--kind", "edge", document=a)
        self.background(listed, a)
        edge = self.find_axis(listed["entities"])
        stamp = listed["document"]["update_stamp"]
        base.require(type(stamp) is int, "native update stamp unavailable")
        self.command("document", "lease", "acquire", "--ttl-seconds", 600, document=a)
        self.possibly_modified = a
        args = ("feature", self.operation)
        fixed = (self.pitch_option, self.pitch, "--total-instances", self.total_instances)
        context = ("--if-update-stamp", stamp)
        self.command(*args, seed, edge, *fixed, *context, document=a, session=self.session + "-contender",
                     lease=self.leases[a], expected_error="DocumentLeaseConflict")
        self.command(*args, seed, edge, *fixed, *context, document=a, lease="l-000000000000",
                     expected_error="DocumentLeaseConflict")
        for pitch, count in self.negative_pairs:
            self.write(*args, seed, edge, self.pitch_option, pitch, "--total-instances", count, *context,
                       document=a, expected_error="ValueError")
        wrong_edge = next(item["entity_id"] for item in listed["entities"] if item["entity_id"] != edge)
        for wrong_seed, wrong_direction in ((boss, edge), (seed, wrong_edge)):
            refusal = self.write(*args, wrong_seed, wrong_direction, *fixed, *context,
                                 document=a, expected_error="RuntimeError")
            base.require(refusal["mutation"] == dict(attempted=False, creation_returned=False,
                                                     may_have_changed=False)
                         and refusal["document"]["update_stamp"] == stamp, "wrong target touched the document")
        self.write(*args, seed, edge, *fixed, "--if-update-stamp", stamp + 1, document=a,
                   expected_error="DocumentUpdateConflict")
        baseline = self.command("document", "inspect", document=a)
        base.require(baseline["document"]["update_stamp"] == stamp, "negative controls changed stamp")
        request_id = str(uuid4()) if self.replay_create else None
        result = self.write(*args, seed, edge, *fixed, *context, document=a, request_id=request_id)
        if self.replay_create:
            replay = self.write(*args, seed, edge, *fixed, *context, document=a, request_id=request_id)
            base.require(replay == result and self.record["events"][-1]["result"].get("replayed") is True,
                         "same request ID did not replay the exact creation receipt")
        self.background(result, a)
        proof = result["verification"]
        base.require(proof["passed"] is True and proof["seed_matches"] is True
                     and proof[self.axis_match_key] is True
                     and proof["total_instances"] == self.total_instances and proof[self.pitch_key] == self.pitch
                     and result["feature"]["type"] == self.pattern_type
                     and result["entity_id"] == edge and result["feature_id"] == seed
                     and all(result["mutation"].values()), "native pattern readback failed")
        expected = 18000 - self.total_instances * 16 * math.pi
        self.measure(a, volume=expected)
        self.check_holes(self.command("entity", "list", "--kind", "face", document=a)["entities"])
        self.command("entity", "inspect", edge, "--kind", "edge", document=a,
                     expected_error="EntityReferenceStale")
        rediscovered = self.command("entity", "list", "--kind", "edge", document=a)
        base.require(rediscovered["entities"] and edge not in
                     {item["entity_id"] for item in rediscovered["entities"]},
                     "topology mutation retained stale edge handle")
        self.background(rediscovered, a)
        self.background(self.command("document", "inspect", document=a), a)
        status_b = self.command("document", "inspect", document=b)["document"]
        base.require(status_b["active"] and status_b["current"], "pattern changed foreground/current")
        target = str(PureWindowsPath(self.host_directory) / "pattern.SLDPRT")
        saved = self.write("document", "save-as", target, document=a)
        base.require(not saved["document"]["modified"] and artifact.is_file()
                     and saved["api_saved"] is True and saved["save_errors"] == saved["save_warnings"] == 0
                     and artifact.stat().st_size >= 512, "native pattern save failed")
        saved_sha = hashlib.sha256(artifact.read_bytes()).hexdigest()
        self.record["artifact_sha256"] = saved_sha
        self.close(a)
        self.possibly_modified = None
        self.close(b)
        self.record["feature_name"] = result["feature"]["name"]
        self.record["seed_name"] = seed_result["feature"]["name"]
        self.record["pattern_parameters"] = [self.pitch, self.total_instances]
        self.finish_phase("save")

    def reopen(self, writer_directory):
        receipt = json.loads((writer_directory / "modeling.json").read_text(encoding="utf-8"))
        base.require(receipt["success"] is True and receipt["cases"] == [self.operation + "-save"]
                     and receipt["cleanup_errors"] == [], "writer phase did not pass")
        base.require(receipt.get("pattern_parameters", [10, 3] if self.operation == "linear-pattern" else [30, 3])
                     == [self.pitch, self.total_instances], "writer parameters differ")
        self.record["host"] = self.health()["host"]
        base.require(self.record["host"]["process_id"] != receipt["host"]["process_id"],
                     "reopen requires an independent SOLIDWORKS process")
        self.require_empty()
        artifact = writer_directory / "pattern.SLDPRT"
        target = str(artifact)
        saved_sha = receipt["artifact_sha256"]
        base.require(hashlib.sha256(artifact.read_bytes()).hexdigest() == saved_sha,
                     "native part changed before reopen")
        self.record["writer_host"] = receipt["host"]
        self.record["artifact_sha256"] = saved_sha
        expected = 18000 - self.total_instances * 16 * math.pi
        opened = self.command("document", "open", target, "--mode", "resolved", "--read-only")
        mode = opened["open_mode"]
        base.require(mode["actual_read_only"] is True and mode["actual"] == "resolved"
                     and mode["view_only"] is False and opened["api_errors"] == opened["api_warnings"] == 0,
                     "native reopen did not establish read-only mode")
        reopened = opened["document"]
        c = reopened["document_id"]
        base.require(reopened["type"] == 1 and not reopened["modified"], "native part reopen failed")
        metrics = self.measure(c, volume=expected)["metrics"]
        base.require(metrics["solid_body_count"] == 1, "pattern roundtrip lost one solid")
        status = self.command("entity", "list", "--kind", "edge", document=c)
        base.require(status["observation"]["after"]["editing"] is False,
                     "pattern roundtrip left sketch editing")
        self.check_holes(self.command("entity", "list", "--kind", "face", document=c)["entities"])
        inspection = self.command("document", "inspect", "--detail", "structure", document=c)
        features = inspection["structure"]["features"]
        patterns = [feature["name"] for feature in features["items"] if feature["type"] == self.pattern_type]
        seeds = [feature["name"] for feature in features["items"] if feature["type"] in ("ICE", "Cut")]
        base.require(not features["truncated"] and patterns == [receipt["feature_name"]]
                     and seeds == [receipt["seed_name"]]
                     and not inspection["document"]["modified"], "reopen lost the native pattern or dirtied the part")
        self.close(c)
        base.require(hashlib.sha256(artifact.read_bytes()).hexdigest() == saved_sha,
                     "saved artifact changed during read-only inspection")
        self.finish_phase("reopen")

    def finish_phase(self, phase):
        self.require_empty(after_case=self.operation + "-" + phase)
        self.record["host_after"] = self.health()["host"]
        base.require(self.record["host_after"] == self.record["host"], "pattern replaced host")
        self.record["cases"].append(self.operation + "-" + phase)


def main(factory=PatternSmoke, argv=None):
    parser = argparse.ArgumentParser(description=__doc__, add_help=False)
    parser.add_argument("--phase", choices=("save", "reopen"), default="save")
    parser.add_argument("--writer-directory", type=Path)
    options, remaining = parser.parse_known_args(argv)
    if options.phase == "reopen" and options.writer_directory is None:
        parser.error("--writer-directory is required to reopen")
    if options.phase == "save" and options.writer_directory is not None:
        parser.error("--writer-directory is for reopen only")

    class Acceptance(factory):
        def run(self, **unused):
            if options.phase == "save":
                self.save()
            else:
                self.reopen(options.writer_directory.resolve())

    base.ModelingSmoke = Acceptance
    base.main(remaining)


if __name__ == "__main__":
    main()
