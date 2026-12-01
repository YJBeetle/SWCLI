"""Installed Windows CLI acceptance for one blind Cut mirrored across the right datum."""

import hashlib
import json
import math
from pathlib import Path, PureWindowsPath
from runpy import run_path

from swcli.mcp import DaemonBridge
from swcli.sdk import Client

linear = run_path(str(Path(__file__).with_name("verify-linear-pattern.py")))
base = linear["base"]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class MirrorSmoke(linear["PatternSmoke"]):
    operation = "mirror"
    pattern_type = "MirrorPattern"

    def shapes(self, document, centers):
        metrics = self.measure(document, volume=18000 - len(centers) * 16 * math.pi)["metrics"]
        base.require(metrics["solid_body_count"] == 1, "expected one solid")
        holes = []
        for face in self.command("entity", "list", "--kind", "face", document=document)["entities"]:
            if face["surface_kind"] != "cylinder":
                continue
            cylinder = face["surface_geometry"]["cylinder"]
            x, y, _ = cylinder["axis_point_mm"]
            holes.append(x)
            base.near(y, 0, "hole Y changed")
            base.near(cylinder["radius_mm"], 2, "hole radius changed")
            base.near(abs(cylinder["axis_direction"][2]), 1, "hole axis tilted")
            base.near(face["area_mm2"], 16 * math.pi, "hole wall area changed")
        base.require(len(holes) == len(centers), "unexpected cylindrical face count")
        for actual, expected in zip(sorted(holes), centers):
            base.near(actual, expected, "hole X changed")

    def feature_tree(self, document):
        result = self.command("document", "inspect", "--detail", "structure", document=document)
        features = result["structure"]["features"]
        base.require(not features["truncated"], "feature tree truncated")
        return [[item["type"], item["name"]] for item in features["items"]]

    def save_part(self, document, filename):
        artifact = self.directory / filename
        base.require(not artifact.exists(), "save requires a fresh path")
        result = self.write("document", "save-as", str(PureWindowsPath(self.host_directory) / filename),
                            document=document)
        base.require(result["api_saved"] is True and result["save_errors"] == result["save_warnings"] == 0
                     and not result["document"]["modified"] and artifact.stat().st_size >= 512,
                     "native save failed")
        return digest(artifact)

    def save(self):
        self.record["host"] = self.health()["host"]
        capabilities = self.command("capabilities", "--full")
        base.require("feature.mirror" in capabilities["operations"], "mirror capability unavailable")
        self.require_empty()
        a = self.create()
        rectangle = self.rectangle(a, width=60)
        boss = self.feature(a, rectangle["sketch"]["sketch_id"], depth=10)["feature"]["feature_id"]
        circle = self.circle(a, x=10, radius=2)
        seed_result = self.feature(a, circle["sketch"]["sketch_id"], cut=True, depth=4)
        seed = seed_result["feature"]["feature_id"]
        self.shapes(a, (10,))
        self.record["original_tree"] = self.feature_tree(a)
        self.record["original_sha256"] = self.save_part(a, "original.SLDPRT")
        b = self.create()
        edges = self.command("entity", "list", "--kind", "edge", document=a)
        edge = edges["entities"][0]["entity_id"]
        stamp = edges["document"]["update_stamp"]
        self.command("document", "lease", "acquire", "--ttl-seconds", 600, document=a)
        self.possibly_modified = a
        args = ("feature", "mirror")
        intent = (seed, "--plane", "right")
        self.command(*args, *intent, "--if-update-stamp", stamp, document=a,
                     session=self.session + "-contender", lease=self.leases[a],
                     expected_error="DocumentLeaseConflict")
        context = dict(document_id=a, expected_update_stamp=stamp, lease_id=self.leases[a])
        sdk = Client(endpoint=self.endpoint, session_id=self.session, timeout_seconds=self.request_timeout_seconds)
        stale = sdk.feature.mirror(feature_id=seed, plane="right", **dict(context, expected_update_stamp=stamp + 1))
        self.record["sdk_stale_stamp"] = dict(stale.raw)
        base.require(not stale.ok and stale.error.code == "DocumentUpdateConflict", "SDK stale stamp did not refuse")
        mcp = DaemonBridge(endpoint=self.endpoint, session_id=self.session, timeout_seconds=self.request_timeout_seconds)
        self.record["mcp_plane_refusals"] = []
        for plane in ("front", "coincident-custom-plane"):
            rejected = mcp.call("execute", dict(operation="feature.mirror",
                                parameters=dict(feature_id=seed, plane=plane), **context))
            self.record["mcp_plane_refusals"].append(rejected)
            base.require(rejected["success"] is False and rejected["error"]["code"] == "ValueError",
                         "MCP accepted an unsupported datum")
        rejected = self.write(*args, boss, "--plane", "right", "--if-update-stamp", stamp,
                              document=a, expected_error="RuntimeError")
        self.check_refusal(rejected, stamp)
        result = self.write(*args, *intent, "--if-update-stamp", stamp, document=a)
        self.background(result, a)
        proof = result["verification"]
        base.require(result["feature"]["type"] == self.pattern_type and result["feature_id"] == seed
                     and all(result["mutation"].values())
                     and all(proof[key] is True for key in ("passed", "seed_matches", "plane_matches",
                                                          "neighbors_preserved"))
                     and proof["geometry_pattern"] is False and proof["body_count"] == 1,
                     "mirror definition or mutation receipt differs")
        mirror_stamp = result["document"]["update_stamp"]
        rejected = self.write(*args, *intent, "--if-update-stamp", mirror_stamp, document=a,
                              expected_error="RuntimeError")
        self.check_refusal(rejected, mirror_stamp)
        self.command("entity", "inspect", edge, "--kind", "edge", document=a, expected_error="EntityReferenceStale")
        self.shapes(a, (-10, 10))
        mirrored_tree = self.feature_tree(a)
        mirror = [self.pattern_type, result["feature"]["name"]]
        base.require(mirrored_tree.count(mirror) == 1
                     and [item for item in mirrored_tree if item != mirror] == self.record["original_tree"],
                     "existing features changed")
        status_b = self.command("document", "inspect", document=b)["document"]
        base.require(status_b["active"] and status_b["current"], "mirror changed current or foreground document")
        self.record["mirrored_tree"] = mirrored_tree
        self.record["mirrored_sha256"] = self.save_part(a, "mirror.SLDPRT")
        base.require(digest(self.directory / "original.SLDPRT") == self.record["original_sha256"],
                     "mirror modified the original file")
        self.close(a)
        self.possibly_modified = None
        self.close(b)
        self.finish_phase("save")

    @staticmethod
    def check_refusal(result, stamp):
        base.require(result["mutation"] == dict(attempted=False, creation_returned=False, may_have_changed=False)
                     and result["document"]["update_stamp"] == stamp, "refused mirror changed document")

    def reopen(self, writer_directory):
        receipt = json.loads((writer_directory / "modeling.json").read_text(encoding="utf-8"))
        base.require(receipt["success"] is True and receipt["cases"] == ["mirror-save"]
                     and not receipt["cleanup_errors"], "writer phase did not pass")
        self.record["host"] = self.health()["host"]
        base.require(self.record["host"]["process_id"] != receipt["host"]["process_id"],
                     "independent reader process required")
        self.require_empty()
        for key, filename, centers in (("original", "original.SLDPRT", (10,)),
                                       ("mirrored", "mirror.SLDPRT", (-10, 10))):
            artifact = writer_directory / filename
            expected = receipt[key + "_sha256"]
            base.require(digest(artifact) == expected, "saved file differs before reopen")
            opened = self.command("document", "open", artifact, "--mode", "resolved", "--read-only")
            mode = opened["open_mode"]
            base.require(mode["actual_read_only"] is True and mode["actual"] == "resolved"
                         and mode["view_only"] is False and opened["api_errors"] == opened["api_warnings"] == 0,
                         "native open did not establish actual resolved read-only mode")
            doc = opened["document"]["document_id"]
            self.shapes(doc, centers)
            base.require(self.feature_tree(doc) == receipt[key + "_tree"], "saved feature tree changed")
            status = self.command("document", "inspect", document=doc)["document"]
            base.require(not status["modified"], "reader dirtied the saved model")
            self.close(doc)
            base.require(digest(artifact) == expected, "saved file changed after read-only close")
            self.record[key + "_sha256"] = expected
        self.finish_phase("reopen")


if __name__ == "__main__":
    linear["main"](MirrorSmoke)
