"""Isolated SDK writer/reader. See docs/verification/radial-pattern.md for axis stages."""
import hashlib
import math
from pathlib import Path

from swcli.sdk import Client
from swcli.sdk.runtime import ProtocolError


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Recorder(Client):
    def __init__(self, endpoint, record):
        super().__init__(endpoint=endpoint)
        self.record = record

    def _dispatch(self, envelope, transport=None):
        self.record(request=envelope)
        try:
            reply = super()._dispatch(envelope, transport)
        except ProtocolError as exc:
            self.record(response=exc.raw)
            raise
        self.record(response=reply.raw)
        check(not reply.replayed and reply.request_id == envelope["request_id"], "wrong or replayed reply")
        return reply


def geometry(rows, repeated):
    n = 7 if repeated else 1
    check(len(rows) == 3 + 2*n, "unexpected total face count")
    cylinders = [r for r in rows if r["surface_kind"] == "cylinder"]
    check(len(cylinders) == 1 + 2*n, "unexpected cylinder count")
    axes = []
    for row in cylinders:
        c = row["surface_geometry"]["cylinder"]
        x, y, _ = c["axis_point_mm"]
        check(abs(abs(c["axis_direction"][2])-1) < 1e-8, "nonaxial hole")
        axes.append((x, y, c["radius_mm"], row["entity_id"]))
    expected = [(2., 1., 30.)]
    for dx, dy, r in ((11., 3., 1.), (-4., 20., 1.5)):
        for i in range(n):
            a = i*math.tau/7
            expected.append((2+dx*math.cos(a)-dy*math.sin(a), 1+dx*math.sin(a)+dy*math.cos(a), r))
    ids = []
    for target in expected:
        hit, = [i for i, item in enumerate(axes) if math.dist(item[:3], target) < 1e-5]
        ids.append(axes.pop(hit)[3])
    return ids


def run(mode, endpoint, base, record):
    check(mode in ("stock", "write", "read", "axis-write", "axis-read"), "unknown stage")
    reading = mode in ("read", "axis-read")
    ref = mode.startswith("axis-")
    output = base / ("stock.SLDPRT" if mode == "stock" else "pattern.SLDPRT")
    source = output if reading else base / "axis.SLDPRT" if ref else None
    check(base.is_absolute() and base.is_dir() and (reading or not output.exists()), "unsafe output")
    if source:
        check(source.is_file() and not source.is_symlink(), "expected isolated input")
        before = digest(source)
        record(source_sha256=before)
    client = Recorder(endpoint, record)
    doc = client.document
    check(doc.list().require_result()["count"] == 0, "expected empty host")
    if source:
        opened = doc.open(path=str(source), read_only=reading, mode="resolved").require_result()
        status = opened["open_mode"]
        d = opened["document"]
        check(status["actual_read_only"] is reading and status["actual"] == "resolved" and not status["view_only"]
              and not d["modified"] and Path(d["path"]) == source, "wrong opening state")
    else:
        d = doc.create(type="part").require_result()["document"]
    check(d["active"] and d["type"] == 1, "expected active part")
    ctx = dict(document_id=d["document_id"], expected_update_stamp=d["update_stamp"])
    lease = doc.lease.acquire(document_id=ctx["document_id"], ttl_seconds=240).require_result()["lease"]
    check(lease["document_id"] == ctx["document_id"], "foreign lease")
    token = lease["lease_id"]

    def call(method, leased=False, **params):
        result = method(**ctx, **params, **({"lease_id": token} if leased else {})).require_result()
        state = result["document"]
        check(state["active"] and state["document_id"] == ctx["document_id"]
              and (leased or state["update_stamp"] == ctx["expected_update_stamp"])
              and (not reading or not state["modified"]), "document changed")
        ctx["expected_update_stamp"] = state["update_stamp"]
        return result

    if not source:
        for x, y, r in ((2, 1, 30), (13, 4, 1), (-2, 21, 1.5)):
            sketch = call(client.sketch.circle, True, plane="front", center_x_mm=x,
                          center_y_mm=y, radius_mm=r)["sketch"]["sketch_id"]
            if r == 30:
                call(client.feature.extrude, True, sketch_id=sketch, depth_mm=6, merge=True)
            else:
                call(client.feature.cut_extrude, True, sketch_id=sketch, end_condition="through-all")
    ids = geometry(call(client.entity.list, kind="face")["entities"], reading)
    if mode != "stock":
        cuts = [f["feature_id"] for f in call(client.feature.list)["features"] if f["native_type"] == "Cut"]
        check(len(cuts) == 2, "expected two cuts")
        axis = ids[0]
        if ref:
            ref_axis, = call(client.feature.list, reference_axes=True)["features"]
            axis = ref_axis["feature_id"]
        params = dict(total_instances=7, geometry_pattern=not ref, axis_id=axis, seed_ids=cuts)
        if reading:
            pattern, = call(client.feature.list, circular_patterns=True)["features"]
            result = call(client.feature.verify_radial_pattern, True, feature_id=pattern["feature_id"], **params)
        else:
            result = call(client.feature.radial_pattern, True, **params)
        check(result["verification"]["released"] and result["mutation"]["attempted"] is not reading,
              "incorrect creation/access report")
        geometry(call(client.entity.list, kind="face")["entities"], True)
        expected_volume = math.pi*(30**2-7*(1+1.5**2))*6
        measure = call(doc.measure)["metrics"]
        check(measure["solid_body_count"] == 1 and abs(measure["volume_mm3"]-expected_volume) < 1e-4,
              "independent volume mismatch")
    if not reading:
        check(not output.exists(), "output appeared")
        saved = call(doc.save_as, True, output=str(output))
        check(saved["api_saved"] and saved["save_errors"] == saved["save_warnings"] == 0
              and Path(saved["document"]["path"]) == output and not saved["document"]["modified"],
              "save failed")
    digest_before_close = digest(output)
    check(doc.close(**ctx, lease_id=token).require_result()["closed"]
          and doc.list().require_result()["count"] == 0 and digest(output) == digest_before_close,
          "close or saved hash mismatch")
    if source:
        check(digest(source) == before, "original file changed")
    record(complete=True, sha256=digest_before_close, mode=mode)
