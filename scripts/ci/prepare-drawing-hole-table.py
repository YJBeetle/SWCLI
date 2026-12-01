"""Make a real two-hole plate and blank drawing for a private hole-table gate."""
import argparse
import importlib.util
import json
from pathlib import Path

spec = importlib.util.spec_from_file_location("drawings", Path(__file__).with_name("verify-drawings.py"))
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


def prepare(smoke, template):
    smoke.require_empty()
    part = smoke.create()
    smoke.command("document", "lease", "acquire", "--ttl-seconds", 600, document=part)
    plate = smoke.rectangle(part, width=40, height=30)
    smoke.feature(part, plate["sketch"]["sketch_id"], depth=8)
    for x, y, radius in [(-8, -3, 2), (10, 5, 3)]:
        circle = smoke.circle(part, x=x, y=y, radius=radius)
        cut = smoke.write("feature", "cut-extrude", circle["sketch"]["sketch_id"],
                          "--through-all", document=part)
        gate.require(cut["end_condition"] == "through-all", "fixture hole is not through-all")
    source = smoke.save_native(part, "drilled-plate.SLDPRT")
    configuration = smoke.clean_source(part)["structure"]["configurations"]["active"]
    drawing = smoke.command("document", "create", "--type", "drawing", "--template", template,
                            "--projection", "third-angle")["document"]["document_id"]
    smoke.command("document", "lease", "acquire", "--ttl-seconds", 600, document=drawing)
    views = smoke.write("drawing", "standard-views", part, "--configuration", configuration, document=drawing)
    front, = [item for item in views["views"] if item["role"] == "front"]
    draw = smoke.save_native(drawing, "drilled-plate.SLDDRW")
    smoke.close(drawing)
    if part in smoke.retire_unloaded((part,), smoke.command("document", "list")["documents"]):
        smoke.close(part)
    smoke.require_empty(after_case="plate-fixture")
    return dict(sheet=views["sheet"]["name"], parent_view=front["name"], configuration=configuration,
                files={path.name: gate.hashlib.sha256(path.read_bytes()).hexdigest() for path in (source, draw)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--drawing-template", required=True)
    parser.add_argument("--endpoint", required=True)
    args = parser.parse_args()
    directory = args.output_dir.resolve()
    directory.mkdir()
    smoke = gate.DrawingSmoke(directory=directory, host_directory=str(directory), endpoint=args.endpoint)
    with smoke.record_path.open("x", encoding="utf-8") as stream:
        json.dump(smoke.record, stream)
    try:
        fixture = prepare(smoke, args.drawing_template)
    finally:
        smoke.cleanup()
        smoke.checkpoint("completed")
    gate.require(not smoke.record["cleanup_errors"] and smoke.checkpoint_error is None, "fixture cleanup failed")
    (directory / "plate.json").write_text(json.dumps(fixture, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
