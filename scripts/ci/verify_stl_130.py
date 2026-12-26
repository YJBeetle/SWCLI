"""Two independent public SDK stages. Only the writer creates a part."""

from hashlib import sha256
import math
from pathlib import Path
import struct

from swcli.sdk import Client
from swcli.sdk.stl_deviation import compare_stl
from swcli.stl_registration import StlRegistration


def require(value, message):
    if not value:
        raise ValueError(message)


class _Recorded(Client):
    def _dispatch(self, envelope, transport=None):
        self.record(request=envelope)
        try:
            reply = super()._dispatch(envelope, transport)
        except Exception as exc:
            self.record(error=str(exc), response=getattr(exc, "raw", None))
            raise
        self.record(response=reply.raw)
        require(not reply.replayed, "unexpected replay")
        return reply


def _sha(path):
    return sha256(path.read_bytes()).hexdigest()


# An independent STL in cm: model X = -local Y + 6, model Y = local X - 4.
ALIGN = StlRegistration(((0, -1, 0), (1, 0, 0), (0, 0, 1)), (6, -4, 2))
BOUNDS = ((-20, 20), (-15, 15), (0, 10))
SIDES = ("-x", "+x", "-y", "+y", "-z", "+z")


def _point(side, u, v, delta=0.):
    axis, positive = divmod(SIDES.index(side), 2)
    p = [0., 0., 0.]
    p[axis] = BOUNDS[axis][positive] + (delta if side == "+z" else 0)
    # Leave one mm around every edge so shifted samples never hit adjacent faces.
    for i, fraction in (((axis+1) % 3, u), ((axis+2) % 3, v)):
        low, high = BOUNDS[i]
        p[i] = low + 1 + fraction * (high - low - 2)
    return p


def make_mesh(path, delta, *, hidden_patch=False):
    data = bytearray(struct.pack("<80sI", b"trimmed patches in cm", 13 if hidden_patch else 12))
    labels = {}
    for side in SIDES:
        corners = [_point(side, u, v, delta) for u, v in ((0, 0), (1, 0), (1, 1), (0, 1))]
        for indices in ((0, 1, 2), (0, 2, 3)):
            points = []
            for index in indices:
                x, y, z = corners[index]
                points.extend(((y+4)/10, (6-x)/10, (z-2)/10))
            data.extend(struct.pack("<12fH", 0, 0, 0, *points, 0))
            labels[len(labels)] = side
    if hidden_patch:
        # A separate tiny triangle at model z=11 mm, one mm off the top.
        # Its low area can hide it from a stratified sample budget.
        data.extend(struct.pack("<12fH", 0, 0, 1, .4, .6, .9, .4001, .6, .9, .4, .6001, .9, 0))
        labels[len(labels)] = "+z"
    with path.open("xb") as output:
        output.write(data)
    return labels


def face_plan(row):
    plane = row["face"]["surface_geometry"]["plane"]
    normal = plane["outward_normal"]
    side, = [side for side in SIDES if math.dist(normal, [
        (1 if side[0] == "+" else -1) if axis == side[1] else 0 for axis in "xyz"]) < 1e-7]
    return side, [_point(side, u, v) for u in (.16, .43, .77) for v in (.28, .68)]


def check(report, delta, outside):
    require(len(report["model_coverage"]) == 6, "expected six faces")
    for direction, count in (("mesh_to_brep", 9), ("brep_to_mesh", 6)):
        for side in SIDES:
            row = report["summary"][direction][side]
            require(row["sample_count"] == count, "sampling budget changed")
            if outside and side == "+z":
                require(row["unmatched_by_status"] == {"outside-limit": count}
                        and "rms_mm" not in row and not row["all_samples_within"], "missing limit rejection")
            else:
                expected = delta if side == "+z" else 0
                require(row["matched_count"] == count and row["all_samples_within"] == (expected == 0)
                        and all(abs(row[k]-expected) < 1e-5 for k in ("max_mm", "rms_mm", "p95_mm")),
                        f"unexpected deviation in {direction} {side}")


def run(mode, endpoint, base, record):
    client = _Recorded(endpoint=endpoint)
    client.record = record
    part = base / "block.SLDPRT"
    require(mode in ("write", "read") and base.is_absolute() and not part.is_symlink(), "bad stage or path")
    require(client.document.list().require_result()["count"] == 0, "expected empty host")
    if mode == "write":
        require(not part.exists(), "fresh destination required")
        doc = client.document.create(type="part").require_result()["document"]
        ctx = dict(document_id=doc["document_id"], expected_update_stamp=doc["update_stamp"])
        lease = client.document.lease.acquire(document_id=doc["document_id"], ttl_seconds=240).require_result()
        ctx["lease_id"] = lease["lease"]["lease_id"]

        def write(method, **params):
            result = method(**ctx, **params).require_result()
            require(result["document"]["document_id"] == ctx["document_id"], "writer changed documents")
            ctx["expected_update_stamp"] = result["document"]["update_stamp"]
            return result

        sketch = write(client.sketch.rectangle, plane="front", width_mm=40, height_mm=30)
        write(client.feature.extrude, sketch_id=sketch["sketch"]["sketch_id"], depth_mm=10)
        require(not part.exists() and not part.is_symlink(), "output appeared")
        saved = write(client.document.save_as, output=str(part))
        require(saved["api_saved"] and saved["save_errors"] == saved["save_warnings"] == 0
                and not saved["document"]["modified"] and Path(saved["document"]["path"]) == part,
                "unexpected save result")
        digest = _sha(part)
    else:
        digest = _sha(part)
        opened = client.document.open(path=str(part), mode="resolved", read_only=True).require_result()
        doc, actual = opened["document"], opened["open_mode"]
        require(actual["actual"] == "resolved" and actual["actual_read_only"] and not actual["view_only"]
                and Path(doc["path"]) == part and not doc["modified"] and doc["type"] == 1, "invalid reader")
        ctx = dict(document_id=doc["document_id"], expected_update_stamp=doc["update_stamp"])
        for case, delta, limit in (("aligned", 0, .5), ("local", .125, .5), ("missing", .125, .05),
                                   ("blindspot", 0, .5)):
            path = base / (case + ".stl")
            labels = make_mesh(path, delta, hidden_patch=case == "blindspot")
            report = compare_stl(client, path, **ctx, unit="cm", registration=ALIGN,
                                 triangle_regions=labels, samples_per_region=dict.fromkeys(SIDES, 9),
                                 seed=130, face_plan=face_plan, probe_limit_mm=1e-5, tolerance_mm=.01,
                                 match_limit_mm=limit, page_size=3)
            record(case=case, report=report)
            check(report, delta, limit < delta)
            if case == "blindspot":
                require(report["mesh_coverage"]["+z"]["uncovered_triangle_count"] == 1 and
                        all(row["source_triangle_id"] != 12 for row in report["mesh_to_brep"]),
                        "expected an unsampled outlier triangle")
    closed = client.document.close(**ctx).require_result()
    require(closed["closed"] and closed["document"]["document_id"] == ctx["document_id"]
            and client.document.list().require_result()["count"] == 0 and _sha(part) == digest,
            "unexpected close state or part digest")
    record(stage=mode, sha256=digest)
    return dict(sha256=digest)
