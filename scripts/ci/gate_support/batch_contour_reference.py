"""One public front capsule through a leased batch, then independent read-only observation."""
import re

from swcli.result_schemas import validate_operation_result
from .assembly_target_public_plan import digest, require
from .public_contour import near, request, verify_metrics, verify_profile

SHAPE = (0, 0, 20, 5)
SKETCH = dict(operation="sketch.contour", parameters=request(*SHAPE))


def preflight(root, cli, target, stamp):
    plan = str(root / "plan.json")
    checked = cli("check", "batch-check", plan)
    require(checked["offline"] and not checked["executed"] and checked["step_count"] == 3
            and checked["steps"][1]["bindings"] == [
                dict(parameter="sketch_id", step=1, field="sketch.sketch_id")], "plan binding differs")
    before = cli("before-stale", "document", "inspect", *target[:2])["document"]
    part = root / "batch.SLDPRT"
    require(before["document_id"] == target[1] and before["update_stamp"] == stamp
            and not before["modified"] and part.samefile(before["path"]), "fixture changed")
    original = digest(part)
    refused = cli("stale", "batch", plan, *target, "--if-update-stamp", str(stamp+1), expected=1)
    require(refused["error"]["type"] == "DocumentUpdateConflict" and refused["error"]["step"] == 1
            and [r["status"] for r in refused["receipts"]] == ["failed", "not_executed", "not_executed"]
            and cli("after-stale", "document", "inspect", *target[:2])["document"] == before
            and digest(part) == original, "stale batch changed the fixture")


def verify_receipt(result):
    validate_operation_result("sketch.contour", result)
    sketch = result["sketch"]
    require(result["plane"] == "front" and sketch["type"] == "ProfileFeature"
            and re.fullmatch("s-[a-z0-9]{6}", sketch["sketch_id"]) and sketch["name"].strip()
            and not sketch["dimensions_created"] and result["document"]["modified"]
            and all(result["dimensions"][key] == SKETCH["parameters"][key] for key in ("start_mm", "segments")),
            "wrong capsule receipt")


def verify_writer(cli, doc, part):
    measured = cli("writer-metrics", "document", "measure", "--document", doc)
    state = measured["document"]
    require(state["document_id"] == doc and part.samefile(state["path"]) and not state["modified"]
            and part.stat().st_size >= 512, "wrong saved part")
    verify_metrics(measured["metrics"], False, *SHAPE)


def verify_reader(sketch, boss, profile, reread, metrics, fresh, responses):
    original, extrusion = (item["result"] for item in responses[:2])
    require(reread["document"] == profile["document"] == fresh and reread["feature"] == boss
            and boss["kind"] == "boss-extrude" and boss["name"] == extrusion["feature"]["name"]
            and boss["type"] == extrusion["feature"]["type"] and sketch["name"] == original["sketch"]["name"],
            "reopened feature identity differs")
    verify_profile(profile, SKETCH["parameters"], fresh["document_id"], sketch["sketch_id"],
                   original["model_to_sketch_transform"], dict(name=boss["name"], type=boss["type"]))
    definition = reread["definition"]
    require(near(definition["depth_mm"], 10) and definition["from_type"] == definition["end_condition"] == 0
            and definition["merge"] and not any(definition[k] for k in
            ("reverse_direction", "both_directions", "thin", "forward_draft", "reverse_draft")),
            "reopened capsule is not a forward 10 mm blind boss")
    verify_metrics(metrics, False, *SHAPE)
