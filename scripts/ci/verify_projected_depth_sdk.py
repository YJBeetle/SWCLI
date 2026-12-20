"""Public SDK regression on the synthetic saved pair from verify_projected_follow.

Use two empty owned hidden hosts and two fresh absolute task roots. The supervisor
passes a durable record(**event) sink and keeps lifecycle / first-error evidence.
Pass run_stage's returned dictionary and its model_path / drawing_path to the
independent read_stage. No retries, overwrite of inputs, discard or CAD shutdown.

The drawing can already update on open. This checks the result after a forced
rebuild and Save3, without attributing all geometric changes to ForceRebuild3.
"""
from itertools import product
from pathlib import Path
import shutil
import uuid

from swcli.daemon.pose_generation import fingerprint
from swcli.projected_view import check_frame, near, need
from swcli.sdk.runtime import ProtocolError


INPUT = ("1cf33f6c8f083b9df1313db46f3f3bedeb9d994cf34b0d884b12d588f2db34fd",
         "f656b89d8f4aecbc77a05b9fcc7a19c1257b6418b87182083686eaf2a317a6b1")
BEFORE, AFTER = 3, 5  # mm
SHEET = ("sheet", "sheet_properties", "projection", "parent_view", "configuration", "state")


def _metrics(metrics, depth):
    center = metrics["centroid_mm"]
    need(metrics["solid_body_count"] == 1 and
         near([metrics["volume_mm3"], metrics["surface_area_mm2"], *(center[a] for a in "xyz")],
              [60 * depth, 120 + 32 * depth, 0, 0, depth / 2], 1e-6),
         "wrong solid count, volume, area or centroid")


def _box(faces, depth):
    """Locate all six oriented planes in model coordinates, independent of view extents."""
    rows = faces["entities"]
    need(faces["scope"] == "single-solid-part-faces" and faces["body_count"] == 1 and
         faces["face_count"] == len(rows) == len({r["entity_id"] for r in rows}) == 6,
         "expected all six distinct faces")
    expected = {}
    for axis, (lo, hi, area) in enumerate(((-5, 5, 6 * depth), (-3, 3, 10 * depth), (0, depth, 60))):
        for sign, coord in ((-1, lo), (1, hi)):
            normal = tuple(sign if i == axis else 0 for i in range(3))
            expected[normal] = (axis, coord, area)
    for row in rows:
        geometry = row["surface_geometry"]
        need(row["surface_kind"] == "plane" and geometry["available"] is True and
             geometry["coordinate_system"] == "part-model", "expected a model plane")
        plane = geometry["plane"]
        matches = [n for n in expected if near(plane["outward_normal"], n)]
        need(len(matches) == 1, "duplicate or unexpected plane direction")
        axis, coord, area = expected.pop(matches[0])
        need(near([plane["point_mm"][axis], row["area_mm2"]], [coord, area], 1e-6),
             "wrong face location or area")


def _frame(frame, depth):
    """Check both outlines against the measured box, including the original A4 margin."""
    check_frame(frame)
    need(frame["state"] == "projected" and frame["projection"] == "first-angle",
         "expected the original first-angle drawing with both views")
    corners = list(product((-5, 5), (-3, 3), (0, depth)))
    # GetOutline includes 4.2 mm per side on this frozen sheet. A view's
    # position is not necessarily the translation in ModelToViewTransform.
    margin = .0042
    for view in frame["views"]:
        m = view["transform"]
        axes = [[m[9+i] + .001 * m[12] * sum(p[j] * m[j*3+i] for j in range(3))
                 for p in corners] for i in (0, 1)]
        outline = [min(a) - margin for a in axes] + [max(a) + margin for a in axes]
        need(near(view["outline_m"], outline, 1e-8),
             view["role"] + " outline disagrees with projected model corners")


def check_change(before, saved, reopened=None):
    """Require a 4 mm top-view height gain at 2:1 and an unchanged front outline."""
    _frame(before, BEFORE)
    _frame(saved, AFTER)
    need(all(before[k] == saved[k] for k in SHEET), "sheet or source configuration changed")
    for old, new in zip(before["views"], saved["views"]):
        need(old["name"] == new["name"] and near(new["position_m"], old["position_m"]),
             "view replaced or displaced")
        a, b = old["outline_m"], new["outline_m"]
        delta = 0 if old["role"] == "front" else .002 * (AFTER - BEFORE)
        need(near([b[0], b[2], b[3] - b[1]], [a[0], a[2], a[3] - a[1] + delta], 1e-8)
             and (old["role"] == "top" or near(b, a, 1e-8)), "unexpected drawing response to source depth")
    if reopened is not None:
        _frame(reopened, AFTER)
        need(all(saved[k] == reopened[k] for k in SHEET), "reopened drawing context differs")
        for a, b in zip(saved["views"], reopened["views"]):
            need(a["name"] == b["name"] and all(near(b[k], a[k], 1e-8)
                 for k in ("position_m", "transform", "outline_m")), "reopened view differs")


def _same(doc, expected):
    _identity(doc, expected)
    need(doc["update_stamp"] == expected["update_stamp"] and doc["modified"] is expected["modified"],
         "document state changed")


def _identity(doc, expected):
    need(all(doc[k] == expected[k] for k in ("document_id", "path", "type")), "document changed")


def _target(doc):
    return dict(document_id=doc["document_id"], expected_update_stamp=doc["update_stamp"])


class _Stage:
    def __init__(self, client, source_model, source_drawing, base, record, hashes, prior_pid=None):
        self.client, self.docs, self.record = client, client.document, record
        runtime = self.call(client.daemon.runtime_status)
        self.pid = runtime["daemon_sw_pid"]
        need(runtime["daemon_state"] == "ready" and runtime["daemon_sw_owned"] is True and
             runtime["daemon_sw_visible"] is runtime["other_sw_running"] is False and
             type(self.pid) is int and self.pid > 0 and self.pid != prior_pid, "expected fresh owned hidden CAD")
        self.inventory()
        self.originals = [fingerprint(Path(p)) for p in (source_model, source_drawing)]
        need(tuple(f[-1] for f in self.originals) == hashes, "unexpected source pair")
        root = Path(base) / "v21-depth"
        need(root.is_absolute() and root.parent.resolve(strict=True) == root.parent, "invalid task root")
        root.mkdir()
        # Keep the referenced leaf names but never open a previous run's file.
        self.model, self.drawing = root / "v21-seed.SLDPRT", root / "v21-front.SLDDRW"
        self.files = {}
        for original, path in zip(self.originals, (self.model, self.drawing)):
            with original[0].open("rb") as src, path.open("xb") as dst:
                shutil.copyfileobj(src, dst)
            self.files[path] = fingerprint(path)
            need(self.files[path][-1] == original[-1], "copy bytes changed")
        self.unchanged()

    def unchanged(self):
        need(all(fingerprint(f[0]) == f for f in (*self.originals, *self.files.values())),
             "input or stage file changed unexpectedly")

    def call(self, method, **kwargs):
        rid = str(uuid.uuid4())
        self.record(sdk_intent=method.__qualname__, request_id=rid, parameters=kwargs)
        try:
            reply = method(request_id=rid, **kwargs)
        except ProtocolError as exc:
            self.record(invalid_sdk=exc.raw)
            raise
        self.record(sdk=reply.raw)
        need(reply.request_id == rid and not reply.replayed, "unrelated or replayed SDK result")
        result = reply.require_result()
        if method != self.client.daemon.runtime_status:
            need(result["ok"] is True and result["session_id"] == self.client.session_id,
                 "wrong SDK session or result")
        return result

    def inventory(self, *expected):
        listing = self.call(self.docs.list)
        rows = {d["document_id"]: d for d in listing["documents"]}
        need(listing["count"] == len(listing["documents"]) == len(rows) == len(expected)
             and set(rows) == {d["document_id"] for d in expected}, "unexpected open documents")
        for doc in expected:
            _same(rows[doc["document_id"]], doc)
        if expected:
            need(rows[expected[-1]["document_id"]]["active"] is True, "bound document lost focus")

    def lease(self, doc):
        reply = self.call(self.docs.lease.acquire, document_id=doc["document_id"], ttl_seconds=240)
        _same(reply["document"], doc)
        lease = reply["lease"]
        need(lease["session_id"] == self.client.session_id and lease["document_id"] == doc["document_id"],
             "foreign lease")
        return lease["lease_id"]

    def open(self, path, readonly=True):
        self.unchanged()
        result = self.call(self.docs.open, path=str(path), mode="resolved", read_only=readonly)
        doc, mode = result["document"], result["open_mode"]
        drawing = path == self.drawing
        need(Path(result["path"]) == Path(doc["path"]) == path and doc["type"] == (3 if drawing else 1)
             and doc["active"] is True and result["api_errors"] == result["api_warnings"] == 0
             and mode["requested"] == mode["actual"] == "resolved" and mode["actual_read_only"] is readonly
             and mode["matches_request"] is True and mode["view_only"] is False and "observation_error" not in mode,
             "wrong opened document or open mode")
        if drawing:
            need(mode["detailing_mode"] is False and mode["resolved_count"] == 2
                 and mode["unloaded_count"] == mode["lightweight_count"] == 0, "incomplete drawing load")
        need((drawing and not readonly) or doc["modified"] is False, "unexpected dirty input")
        return doc

    def close(self, doc, lease, part=None):
        need(doc["modified"] is False, "refuse to close a dirty document")
        result = self.call(self.docs.close, discard=False, lease_id=lease, **_target(doc))
        _same(result["document"], doc)
        need(result["closed"] is True and result["discard"] is False, "close failed")
        if part and self.call(self.docs.list)["count"]:
            self.inventory(part)
            self.close(part, self.lease(part))
        self.inventory()
        self.unchanged()

    def save(self, doc, lease):
        self.unchanged()
        result = self.call(self.docs.save, lease_id=lease, **_target(doc))
        path = Path(doc["path"])
        after = result["document_after"]  # The registry ID is on the pre-save descriptor.
        current = fingerprint(path)
        self.record(saved_path=str(path), sha256=current[-1])
        _same(result["document"], doc)
        need(result["api_saved"] is True and result["save_errors"] == result["save_warnings"] == 0
             and after["path"] == doc["path"] and after["type"] == doc["type"] and after["modified"] is False
             and current[-1] != self.files[path][-1], "save or changed-file proof failed")
        self.files[path] = current
        self.unchanged()
        return dict(doc, modified=False, update_stamp=after["update_stamp"])

    def geometry(self, part, depth):
        ctx = _target(part)
        listing = self.call(self.client.feature.list, **ctx)
        need(listing["scope"] == "part-extrusions" and listing["count"] == len(listing["features"]) == 1,
             "expected a sole extrusion")
        boss = listing["features"][0]
        need(boss["native_type"] == "Extrusion" and boss["kind"] == "boss-extrude", "wrong feature")
        inspect = self.call(self.client.feature.inspect, feature_id=boss["feature_id"], **ctx)
        definition = inspect["definition"]
        need(inspect["feature"] == boss and definition["end_condition"] == 0
             and not any(definition[k] for k in ("both_directions", "thin", "reverse_direction",
                                                  "forward_draft", "reverse_draft", "from_type"))
             and near([definition["depth_mm"]], [depth], 1e-6), "wrong blind boss definition")
        faces = self.call(self.client.entity.list, kind="face", **ctx)
        for row in (listing, inspect, faces):
            _same(row["document"], part)
            need(row["observation"]["unchanged"] is True, "observation changed model state")
        _box(faces, depth)
        measure = self.call(self.docs.measure, **ctx)
        _same(measure["document"], part)
        _metrics(measure["metrics"], depth)
        return boss, listing["observation"]["before"]["configuration"]

    def grow(self, source):
        part = self.open(self.model, readonly=False)
        boss, config = self.geometry(part, BEFORE)
        need((boss["name"], config) == source, "source changed before depth edit")
        lease = self.lease(part)
        self.inventory(part)
        self.unchanged()
        edit = self.call(self.client.feature.set_depth, feature_id=boss["feature_id"], depth_mm=AFTER,
                         lease_id=lease, **_target(part))
        state = edit["final_state"]
        initial = edit["selection_checks"]["preflight"]["observation"]["before"]
        need(edit["feature"] == boss and edit["feature_id"] == boss["feature_id"]
             and edit["depth_changed"] is edit["rebuilt"] is edit["verification"]["passed"] is True
             and edit["mutation"]["committed"] is True and all(edit["mutation"].values())
             and near([edit["before_depth_mm"], edit["requested_depth_mm"], edit["definition_after"]["depth_mm"]],
                      [BEFORE, AFTER, AFTER], 1e-6)
             and initial["modified"] is False and initial["update_stamp"] == part["update_stamp"]
             and state["modified"] is True and initial["configuration"] == state["configuration"] == config
             and state["update_stamp"] != part["update_stamp"], "unverified depth edit")
        _metrics(edit["measurement_before"], BEFORE)
        _metrics(edit["measurement_after"], AFTER)
        changed = dict(part, modified=True, update_stamp=state["update_stamp"])
        _same(edit["document"], changed)
        self.inventory(changed)
        self.close(self.save(changed, lease), lease)

    def observe(self, depth, *, update=False, source=None):
        part = self.open(self.model)
        boss, config = self.geometry(part, depth)
        identity = (boss["name"], config)
        need(source is None or source == identity, "unexpected saved boss or configuration")
        drawing = self.open(self.drawing, readonly=not update)
        lease = self.lease(drawing)
        self.inventory(part, drawing)
        if update:
            rebuilt = self.call(self.docs.rebuild, force=True, top_only=False, lease_id=lease, **_target(drawing))
            diagnostics = rebuilt["diagnostics"]
            need(rebuilt["rebuilt"] is rebuilt["force"] is True and rebuilt["top_only"] is False
                 and rebuilt["needs_rebuild_after"] == 0 and diagnostics["healthy"] is True
                 and diagnostics["truncated"] is False and diagnostics["issue_count"] == 0
                 and diagnostics["issues"] == [], "drawing rebuild failed or unhealthy")
            current = rebuilt["document"]
            _identity(current, drawing)
            self.inventory(part, current)
            drawing = self.save(current, lease)
            self.inventory(part, drawing)
        # The public inspection rejects dirty drawings. It checks both real
        # ReferencedDocument objects and the resolved paths against the local part.
        inspect = self.call(self.client.drawing.projected_view.inspect, source_document_id=part["document_id"],
                            lease_id=lease, **_target(drawing))
        _same(inspect["document"], drawing)
        need(inspect["source_document_id"] == part["document_id"] and inspect["configuration"] == config
             and inspect["read_only"] is (not update) and inspect["update_stamp"] == drawing["update_stamp"]
             and "snapshot_id" not in inspect, "unbound drawing inspection")
        frame = {k: inspect[k] for k in (*SHEET, "target_position_m", "views")}
        _frame(frame, depth)
        self.record(measured_depth_mm=depth, frame=frame)
        self.inventory(part, drawing)
        self.close(drawing, lease, part)
        return frame, identity

    def receipt(self, stage, **evidence):
        return dict(stage=stage, cad_pid=self.pid, session_id=self.client.session_id, native_verified=False,
                    model_path=str(self.model), drawing_path=str(self.drawing),
                    model_sha256=self.files[self.model][-1], drawing_sha256=self.files[self.drawing][-1],
                    **evidence)


def run_stage(client, source_model, source_drawing, base, record):
    """Writer. Baseline, edit and drawing refresh use three separate open/close cycles."""
    stage = _Stage(client, source_model, source_drawing, base, record, INPUT)
    before, source = stage.observe(BEFORE)
    stage.grow(source)
    saved, _ = stage.observe(AFTER, update=True, source=source)
    check_change(before, saved)
    result = stage.receipt("sdk-depth-writer", before=before, saved=saved, boss=source[0],
                           input_sha256=list(INPUT))
    record(writer=result)
    return result


def read_stage(client, source_model, source_drawing, base, writer, record):
    """Reader. An independent session must see the saved geometry without rebuilding or saving."""
    hashes = writer["model_sha256"], writer["drawing_sha256"]
    need(writer["stage"] == "sdk-depth-writer" and writer["native_verified"] is False and
         writer["input_sha256"] == list(INPUT) and all(a != b for a, b in zip(hashes, INPUT)) and
         type(writer["cad_pid"]) is int and writer["cad_pid"] > 0 and writer["session_id"] != client.session_id,
         "invalid writer evidence or reused session")
    check_change(writer["before"], writer["saved"])
    stage = _Stage(client, source_model, source_drawing, base, record, hashes, writer["cad_pid"])
    reopened, _ = stage.observe(AFTER, source=(writer["boss"], writer["saved"]["configuration"]))
    check_change(writer["before"], writer["saved"], reopened)
    result = stage.receipt("sdk-depth-reader", reopened=reopened)
    record(reader=result)
    return result
