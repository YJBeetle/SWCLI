"""Single-case public CLI gate for derived view creation and read-only reopen."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "drawing_detail_base", Path(__file__).with_name("verify-drawings.py"))
drawing_base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(drawing_base)
base = drawing_base.base
require = base.require


class DetailSmoke(drawing_base.DrawingSmoke):
    def reopen_resolved_read_only(self, filename, previous_id):
        opened = self.command("document", "open", self.target(filename),
                              "--mode", "resolved", "--read-only")
        document = opened["document"]
        mode = opened.get("open_mode", {})
        require(document["document_id"] != previous_id
                and document["modified"] is False
                and mode.get("requested") == "resolved"
                and mode.get("actual") == "resolved"
                and mode.get("matches_request") is True
                and mode.get("actual_read_only") is True
                and mode.get("view_only") is False
                and "observation_error" not in mode,
                "expected a fresh, clean, resolved drawing opened read-only")
        return document

    def run_detail(self, template, kind="detail", *, edit_label=False):
        self.record["host"] = self.health()["host"]
        self.require_empty()
        source = self.create()
        sketch = self.rectangle(source)
        self.feature(source, sketch["sketch"]["sketch_id"], depth=10)
        part = self.save_native(source, f"{kind}-fixture.SLDPRT")
        part_hash = hashlib.sha256(part.read_bytes()).hexdigest()
        configuration = self.clean_source(source)["structure"]["configurations"]["active"]

        created = self.command("document", "create", "--type", "drawing",
                               "--template", template, "--projection", "third-angle")
        drawing = created["document"]["document_id"]
        lease = self.command("document", "lease", "acquire", "--ttl-seconds", 600,
                             document=drawing)["lease"]["lease_id"]
        views = self.write("drawing", "standard-views", source, "--configuration", configuration,
                           document=drawing)
        front, = [v for v in views["views"] if v["role"] == "front"]
        width, height = views["sheet"]["properties"][5:7]
        clearance = .025
        candidates = [(width * x, height * y) for y in (.75, .5, .25) for x in (.75, .5, .25)]
        position = next(((x, y) for x, y in candidates
                         if all(x + clearance < a or x - clearance > c
                                or y + clearance < b or y - clearance > d
                                for a, b, c, d in (v["outline"] for v in views["views"]))), None)
        require(position is not None, "fixture has no clear detail placement")

        target = ("--sheet", views["sheet"]["name"], "--parent-view", front["name"],
                  "--source-path", self.target(part.name), "--configuration", configuration, "--label", "A")
        profile = ("--parent-sketch-line-y-mm", -20, 20) if kind == "section" else (
            "--parent-sketch-circle-mm", 20, 15, 5)
        geometry = (*profile, "--position-mm", *(v * 1000 for v in position))
        stamp = views["document"]["update_stamp"]
        self.command("drawing", f"{kind}-create", *target, *geometry, "--if-update-stamp", stamp + 1,
                     document=drawing, lease=lease, expected_error="DocumentUpdateConflict")
        inserted = self.write("drawing", f"{kind}-create", *target, *geometry,
                              "--if-update-stamp", stamp, document=drawing)
        evidence = inserted[kind]
        require(inserted["verified"] and evidence["label"] == "A"
                and evidence["parent_view"] == front["name"], "derived view identity mismatch")
        if kind == "detail":
            require(evidence["view"]["scale"] == [1, 1]
                    and all(math.isclose(a, b, abs_tol=1e-6)
                            for a, b in zip(evidence["parent_sketch_circle_m"], (.020, .015, .005))),
                    "detail geometry mismatch")
        if edit_label:
            stamp = inserted["document"]["update_stamp"]
            self.command("drawing", "detail-label-set", *target, "--replacement", "B",
                         "--if-update-stamp", stamp + 1, document=drawing, lease=lease,
                         expected_error="DocumentUpdateConflict")
            same = self.write("drawing", "detail-label-set", *target, "--replacement", "A",
                              "--if-update-stamp", stamp, document=drawing)
            require(same["mutation"] == {"attempted": False, "may_have_changed": False}
                    and same["detail"] == evidence, "same-label request changed the detail")
            inserted = self.write("drawing", "detail-label-set", *target, "--replacement", "B",
                                  "--if-update-stamp", same["document"]["update_stamp"], document=drawing)
            renamed = inserted["detail"]
            require(inserted["verified"] and inserted["previous_label"] == "A"
                    and renamed["label"] == "B" and renamed["parent_view"] == front["name"]
                    and renamed["parent_sketch_circle_m"] == evidence["parent_sketch_circle_m"],
                    "detail label write verification failed")
            evidence = renamed
            target = (*target[:-1], "B")
        native = self.save_native(drawing, f"{kind}-fixture.SLDDRW")
        drawing_hash = hashlib.sha256(native.read_bytes()).hexdigest()
        self.close(drawing)
        self.retire_unloaded((source,), self.command("document", "list")["documents"])

        opened = self.reopen_resolved_read_only(native.name, drawing)
        reopened = opened["document_id"]
        checked = self.command("drawing", kind, *target, "--if-update-stamp",
                               opened["update_stamp"], document=reopened)
        require(checked[kind] == evidence and checked["views"] == inserted["views"]
                and checked["parent_native_type"] == inserted["parent_native_type"]
                and checked["document"]["modified"] is False, "reopened detail geometry or binding drift")
        self.write("document", "export", self.target(f"{kind}-fixture.PDF"), "--strict", document=reopened)
        require(base.export_file_valid("PDF", self.directory / f"{kind}-fixture.PDF"),
                "detail PDF failed bounded validation")
        self.record["pdf_artifact_valid"] = True
        self.close(reopened)
        remaining = self.command("document", "list")["documents"]
        if source in self.retire_unloaded((source,), remaining):
            self.close(source)
        require(hashlib.sha256(native.read_bytes()).hexdigest() == drawing_hash
                and hashlib.sha256(part.read_bytes()).hexdigest() == part_hash,
                "read-only reopen changed drawing or source bytes")
        self.require_empty(after_case=kind)
        self.record["host_after"] = self.health()["host"]
        require(self.record["host_after"]["process_id"] == self.record["host"]["process_id"],
                "detail gate replaced SOLIDWORKS")
        if edit_label:
            self.record["cases"].append("circular-detail-label")
        self.record["cases"].append("straight-section" if kind == "section" else "circular-detail")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--derived-view", choices=("detail", "section"), default="detail")
    parser.add_argument("--edit-label", action="store_true")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--host-output-dir", type=base.host_directory)
    parser.add_argument("--drawing-template", type=base.host_directory, required=True)
    parser.add_argument("--cli-command", type=base.executable)
    parser.add_argument("--endpoint", default=os.environ.get("SWCLI_ENDPOINT", base.DEFAULT_ENDPOINT))
    parser.add_argument("--request-timeout", type=base.request_timeout, default=30)
    args = parser.parse_args(argv)
    if args.edit_label and args.derived_view != "detail":
        parser.error("--edit-label requires the circular detail fixture")
    directory = args.output_dir.expanduser().resolve()
    host = base.host_directory(args.host_output_dir or str(directory))
    directory.mkdir(parents=True, exist_ok=True)
    smoke = DetailSmoke(directory=directory, host_directory=host, endpoint=args.endpoint,
                        cli=[args.cli_command] if args.cli_command else None,
                        request_timeout_seconds=args.request_timeout)
    smoke.record_path = directory / f"drawing-{args.derived_view}.json"
    with smoke.record_path.open("x", encoding="utf-8") as stream:
        json.dump(smoke.record, stream)
    try:
        smoke.run_detail(args.drawing_template, args.derived_view, **({"edit_label": True} if args.edit_label else {}))
    except Exception as error:
        smoke.record["error"] = {"type": type(error).__name__, "message": str(error)}
        raise
    finally:
        smoke.cleanup()
        smoke.record.update(state="completed", success="error" not in smoke.record
                            and not smoke.record["cleanup_errors"])
        smoke.checkpoint("completed")
    require(smoke.record["success"] and smoke.checkpoint_error is None, "detail gate cleanup/checkpoint failed")


if __name__ == "__main__":
    main()
