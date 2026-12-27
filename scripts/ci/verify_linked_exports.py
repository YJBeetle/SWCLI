"""Verify linked saves and exports with the public SDK on a synthetic block.

A supervisor supplies the same two original files as verify_projected_depth_sdk.
The writer creates its own assembly and edits only copies. The reader uses a
different empty CAD process and an independent directory. The drawing references
the part directly. The assembly contains two instances of that same part.
"""
from pathlib import Path
import shutil
from uuid import uuid4

from verify_projected_depth_sdk import (
    AFTER, BEFORE, INPUT, _Stage, _identity, _same, _target, check_change, fingerprint, need,
)

ASSEMBLY = "linked.SLDASM"


def check_open(result, path, readonly):
    """An open-mode match alone does not prove that both occurrences loaded."""
    d, m = result["document"], result["open_mode"]
    # Only the updated assembly is opened writable, immediately before a
    # mandatory forced rebuild and save. 32 = swFileLoadWarning_NeedsRegen.
    allowed = (0, 2) if readonly else (0, 32)
    need(d["type"] == 2 and d["active"] and Path(d["path"]) == Path(result["path"]) == path
         and result["api_errors"] == 0 and result["api_warnings"] in allowed
         and m["actual_read_only"] is readonly and m["requested"] == m["actual"] == "resolved"
         and "observation_error" not in m and m["matches_request"] and not m["view_only"]
         and m["large_design_review_state"] == 0 and m["resolved_count"] == 2
         and m.get("suppressed_count") == m["lightweight_count"] == 0, "incomplete assembly open")
    return d


def check_instances(report, names, part, configuration):
    rows = report["components"]
    need(len(names) == len(set(names)) == report["component_count"] == len(rows) == 2
         and {r["name"] for r in rows} == set(names), "missing or replaced instance")
    need(report["needs_rebuild"] == 0 and report["assembly"]["modified"] is False,
         "unresolved assembly state")
    for row in rows:
        need(row["status"] == row.get("component_status") == "within_limit"
             and row["solid_count"] == row["component_solid_count"] == 1 and row["sheet_count"] == 0
             and row["source_face_count"] == row["component_face_count"] == 6,
             "incomplete assembly geometry")
        source = row["source"]
        need(source["readonly"] is True and source["modified"] is source["view_only"] is False
             and source["update_stamp"] == part["update_stamp"]
             and row["referenced_configuration"] == source["configuration"] == configuration,
             "unexpected part or configuration")


def verify_export(result, path):
    need(result["api_saved"] is result["save_attempted"] is True
         and result["save_errors"] == result["save_warnings"] == 0
         and not result.get("warnings") and not result.get("cleanup_errors"), "unclean export")
    artifact = result["artifact"]
    fmt = path.suffix[1:].upper()
    need(Path(result["output"]) == Path(artifact["path"]) == path
         and artifact["format"] == fmt and artifact["kind"] == "cad-export"
         and path.stat().st_size == artifact["size_bytes"] > 128, "wrong exported artifact")
    state = fingerprint(path)
    with path.open("rb") as f:
        head = f.read(16)
        f.seek(max(0, artifact["size_bytes"] - 1024))
        tail = f.read()
    signatures = {
        "STEP": head.startswith(b"ISO-10303-21;") and b"END-ISO-10303-21;" in tail,
        "PDF": head.startswith(b"%PDF-") and b"%%EOF" in tail,
        "DWG": head.startswith(b"AC10"),
    }
    need(signatures.get(fmt) and state == fingerprint(path), "invalid or unstable export")
    return state


def verify_rejection(result, drawing, output):
    _same(result["document"], drawing)
    need(drawing["modified"] is True and result.get("ok") is False
         and result["action"] == "document.export" and Path(result["output"]) == output
         and result["error"]["type"] == "SourceNotClean"
         and any(row["code"] == "source-modified" for row in result["error"]["violations"])
         and not any(result.get(k) for k in ("save_attempted", "api_saved", "artifact", "cleanup_errors"))
         and not output.exists() and not output.is_symlink(), "dirty drawing was not refused before export")


class Project(_Stage):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.assembly = self.model.with_name(ASSEMBLY)
        self.outputs = {}
        self.phase = "initial"
        self.refused = False

    def export(self, current, lease, stem, fmt):
        path = self.model.with_name(f"{self.phase}-{stem}.{fmt}")
        need(not current["modified"] and not path.exists() and not path.is_symlink(), "export precondition")
        self.unchanged()
        result = self.call(self.docs.export, output=str(path), strict=True, overwrite=False,
                           lease_id=lease, **_target(current))
        _same(result["document"], current)
        state = verify_export(result, path)
        self.files[path] = state
        self.outputs[path.name] = state[-1]
        self.record(exported=path.name, sha256=state[-1])
        self.unchanged()

    def lease(self, d):
        lease = super().lease(d)
        if self.phase == "updated" and d["type"] == 3:
            need(Path(d["path"]) == self.drawing and not self.refused, "wrong dirty control target")
            # A successful resolved open may already have refreshed the views.
            # Require a dirty drawing here to actually exercise the refusal.
            need(d["modified"] is True, "missing dirty drawing control")
            out = self.drawing.with_name("stale.PDF")
            need(not out.exists() and not out.is_symlink(), "stale path occupied")
            request = str(uuid4())
            self.record(negative="dirty-drawing", request_id=request)
            response = self.docs.export(output=str(out), strict=True, overwrite=False, lease_id=lease,
                                        request_id=request, **_target(d))
            self.record(sdk=response.raw)
            need(not response.ok and not response.replayed and response.request_id == request, "wrong refusal")
            result = response.raw["result"]
            need(result["session_id"] == self.client.session_id, "wrong rejection session")
            verify_rejection(result, d, out)
            self.unchanged()
            self.refused = True
        return lease

    def close(self, doc, lease, part=None):
        if doc["type"] == 3 and self.phase != "reader":
            # _Stage.observe validates the model, parent view and both outlines
            # before calling close. Verify the document between the two exports.
            self.inventory(part, doc)
            for fmt in ("PDF", "DWG"):
                self.export(doc, lease, "drawing", fmt)
                self.inventory(part, doc)
        super().close(doc, lease, part)

    def build_assembly(self):
        part = self.open(self.model)
        d = self.call(self.docs.create, type="assembly")["document"]
        need(d["type"] == 2 and not d["path"] and d["active"], "expected an unsaved assembly")
        lease = self.lease(d)
        names, config = [], ""
        for i, x in enumerate((0, 20)):
            self.inventory(part, d)
            self.unchanged()
            r = self.call(self.client.assembly.add_component, path=str(self.model), configuration=config,
                          x_mm=x, y_mm=0, z_mm=0, lease_id=lease, **_target(d))
            need(r["inserted"] and r["component_count_before"] == i and r["component_count_after"] == i + 1
                 and Path(r["component"]["path"]) == self.model, "wrong component insertion")
            config_after = r["component"]["configuration"]
            need(config_after and (not i or config_after == config), "inconsistent inserted configuration")
            config = config_after
            names.append(r["component"]["name"])
            _identity(r["document"], d)
            d = r["document"]
        need(len(set(names)) == 2 and not self.assembly.exists() and not self.assembly.is_symlink(),
             "assembly output collision or ambiguous instance")
        self.inventory(part, d)
        self.unchanged()
        r = self.call(self.docs.save_as, output=str(self.assembly), lease_id=lease, **_target(d))
        saved = r["document"]
        need(r["api_saved"] and r["save_errors"] == r["save_warnings"] == 0 and not saved["modified"]
             and Path(saved["path"]) == self.assembly and saved["document_id"] == d["document_id"],
             "assembly save-as failed")
        self.files[self.assembly] = fingerprint(self.assembly)
        self.record(assembly_sha256=self.files[self.assembly][-1], components=names)
        self.close(saved, lease, part)
        return names

    def refresh_assembly(self, d, part, lease, warnings):
        # Rebuilding through the whole tree can dirty even the read-only part.
        # A top-level request is still followed by a full inventory check.
        self.record(assembly_before_refresh=dict(warnings=warnings, stamp=d["update_stamp"]))
        self.unchanged()
        result = self.call(self.docs.rebuild, force=True, top_only=True, lease_id=lease, **_target(d))
        check = result["diagnostics"]
        need(result["rebuilt"] is result["force"] is result["top_only"] is True
             and result["needs_rebuild_after"] == 0 and check["healthy"] and not check["truncated"]
             and not check["issue_count"] and not check["issues"], "assembly rebuild failed")
        self.record(assembly_rebuilt=dict(before=result["needs_rebuild_before"], after=result["needs_rebuild_after"]))
        _identity(result["document"], d)
        current = result["document"]
        self.inventory(part, current)
        saved = self.save(current, lease)
        self.inventory(part, saved)
        return saved

    def verify_assembly(self, depth, source, names):
        part = self.open(self.model)
        feature, config = self.geometry(part, depth)
        need((feature["name"], config) == source, "source feature or configuration changed")
        if self.phase != "reader":
            token = self.lease(part)
            self.export(part, token, "part", "STEP")
            self.inventory(part)
            released = self.call(self.docs.lease.release, lease_id=token)
            need(released["released"] and released["lease"]["document_id"] == part["document_id"]
                 and released["lease"]["lease_id"] == token, "wrong part lease release")
        self.unchanged()
        update = self.phase == "updated"
        result = self.call(self.docs.open, path=str(self.assembly), mode="resolved", read_only=not update)
        d = check_open(result, self.assembly, not update)
        self.inventory(part, d)
        lease = self.lease(d)
        if update:
            d = self.refresh_assembly(d, part, lease, result["api_warnings"])
        need(d["modified"] is False, "unsaved assembly")
        preflight = self.call(self.client.assembly.scan_preflight, **_target(d))
        _same(preflight["document"], d)
        check_instances(preflight, names, part, config)
        self.inventory(part, d)
        if self.phase != "reader":
            self.export(d, lease, "assembly", "STEP")
            self.inventory(part, d)
        self.close(d, lease, part)


def writer(client, model, drawing, root, record):
    stage = Project(client, model, drawing, root, record, INPUT)
    before, source = stage.observe(BEFORE)
    names = stage.build_assembly()
    stage.verify_assembly(BEFORE, source, names)
    stage.grow(source)
    stage.phase = "updated"
    stage.verify_assembly(AFTER, source, names)
    saved, _ = stage.observe(AFTER, update=True, source=source)
    check_change(before, saved)
    stage.unchanged()
    need(stage.refused and len(stage.outputs) == 8, "missing export or negative control")
    return stage.receipt("linked-writer", before=before, saved=saved, components=names,
                         assembly_sha256=stage.files[stage.assembly][-1], outputs=stage.outputs,
                         assembly_path=str(stage.assembly), boss=source[0], configuration=source[1])


def reader(client, saved, root, record):
    need(saved["stage"] == "linked-writer" and saved["session_id"] != client.session_id,
         "writer evidence or independent reader missing")
    stage = Project(client, Path(saved["model_path"]), Path(saved["drawing_path"]), root, record,
                    (saved["model_sha256"], saved["drawing_sha256"]), prior_pid=saved["cad_pid"])
    stage.phase = "reader"
    original = Path(saved["assembly_path"])
    old = fingerprint(original)
    need(old[-1] == saved["assembly_sha256"], "writer assembly changed")
    with original.open("rb") as src, stage.assembly.open("xb") as dst:
        shutil.copyfileobj(src, dst)
    stage.originals.append(old)
    stage.files[stage.assembly] = fingerprint(stage.assembly)
    need(stage.files[stage.assembly][-1] == old[-1], "reader assembly copy changed")
    source = (saved["boss"], saved["configuration"])
    stage.verify_assembly(AFTER, source, saved["components"])
    current, _ = stage.observe(AFTER, source=source)
    check_change(saved["before"], saved["saved"], current)
    stage.unchanged()
    return stage.receipt("linked-reader", reopened=current, assembly_sha256=old[-1])
