"""Client-side, opt-in verification of a saved extrusion in an independent reader."""
from __future__ import annotations

from dataclasses import replace
import hashlib
import math
from pathlib import Path
from typing import Any, Optional, Sequence
from uuid import uuid4

from ..daemon.client import parse_endpoint
from ..material_profile_replies import profile_index
from ..revolve_geometry import calibrated_revolve_plane
from ..sketch_frame import axes_for
from ._batch_progress import BatchProgress, Cancelled, Progress, report as notify, stop_reason
from .client import BatchReceipt, BatchStep, Client

REOPEN = "batch.verify-reopen"


def _need(value: object, reason: str) -> None:
    if not value:
        raise ValueError(reason)


def _digest(path: Path) -> str:
    _need(path.is_absolute() and path.suffix.lower() == ".sldprt" and path.is_file()
          and not path.is_symlink() and path.stat().st_size > 0, "expected a local saved part")
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def _live(reply: Any) -> Any:
    _need(not reply.replayed, "replayed reader response")
    return reply.require_result()


def _pid(client: Client, *, owned: bool) -> int:
    state = _live(client.daemon.runtime_status())
    pid = state["daemon_sw_pid"]
    _need(state["host_connected"] and state["daemon_state"] == "ready"
          and state["pid_namespace"] == "windows" and type(pid) is int and pid > 0
          and (not owned or state["daemon_sw_owned"] is True), "expected an independent Windows reader")
    return int(pid)


def _empty(client: Client) -> None:
    listing = _live(client.document.list())
    _need(listing["count"] == 0 and listing["documents"] == [], "reader must be empty")


def _compatible(writer: Client, reader: Client, reader_pid: Optional[int] = None) -> tuple[int, int]:
    for client in (writer, reader):
        _need(parse_endpoint(client.endpoint)[0] in ("127.0.0.1", "localhost", "::1"),
              "saved profile verification requires two local daemons")
    _need(writer.endpoint != reader.endpoint, "expected a separate reader endpoint")
    pids = (_pid(writer, owned=False), _pid(reader, owned=reader_pid is None))
    _need(reader_pid is None or (type(reader_pid) is int and pids[1] == reader_pid), "reader PID differs")
    _need(pids[0] != pids[1], "reader must use a different SOLIDWORKS process")
    _empty(reader)
    return pids


def _close(a: float, b: float) -> bool:
    return math.isfinite(a) and math.isfinite(b) and math.isclose(a, b, rel_tol=1e-8, abs_tol=1e-5)


def _geometry(sketch: Any, boss: Any, metrics: Any, faces: list[Any]) -> dict[str, object]:
    """Match cap locations, axes and full bore walls in the source sketch frame."""
    scope = (sketch["session_id"], sketch["document"]["document_id"],
             sketch["sketch"]["sketch_id"], sketch["document"]["update_stamp"])
    frame = sketch["model_to_sketch_transform"]
    material = boss.get("material")
    plane = calibrated_revolve_plane(frame) or ("sketch" if material else None)
    _need(plane and boss["plane"] == plane, "source plane differs")
    geometry = profile_index(sketch["segments"], frame, scope)[boss["profile_id"]].geometry
    proof, depth = boss["geometry_verification"], boss["depth_mm"]
    _need(len(faces) == proof["face_count"] and metrics["solid_body_count"] == proof["solid_body_count"] == 1
          and _close(metrics["volume_mm3"], proof["volume_mm3"])
          and _close(metrics["surface_area_mm2"], proof["area_mm2"]), "saved solid count, volume or area differs")
    axes = axes_for(frame)

    def local(point: Sequence[float], *, direction: bool = False) -> list[float]:
        return [math.fsum(x*y for x, y in zip(point, axis[:3])) + (0. if direction else axis[3]) for axis in axes]

    holes = list(geometry.holes)
    sign = -1 if boss["reverse"] else 1
    cut = material == "cut"
    ends = {(-sign if cut else sign): sign*depth}
    if not material:
        ends[-sign] = 0.
    height = depth - boss.get("support_distance_mm", 0.)
    matched = []
    seen_ends: set[int] = set()
    matched_holes: set[int] = set()
    for row in faces:
        if material and row["surface_kind"] not in ("plane", "cylinder"):
            continue
        surface = row["surface_geometry"]
        _need(surface["available"] and surface["coordinate_system"] == "part-model",
              "missing model-space surface geometry")
        if row["surface_kind"] == "plane":
            wall = surface["plane"]
            normal = local(wall["outward_normal"], direction=True)
            if abs(normal[2]) < 1e-8:
                continue
            sign = 1 if normal[2] > 0 else -1
            is_end = (sign in ends and math.dist(normal, (0., 0., sign)) < 1e-8
                      and abs(local(wall["point_mm"])[2] - ends[sign]) <= 1e-6
                      and _close(row["area_mm2"], abs(geometry.signed_area_mm2)))
            if material and not is_end:
                continue
            _need(is_end and sign not in seen_ends, "extrusion end differs or is ambiguous")
            seen_ends.add(sign)
            continue
        _need(row["surface_kind"] == "cylinder", "unexpected extrusion side")
        cyl = surface["cylinder"]
        axis = local(cyl["axis_direction"], direction=True)
        aligned = math.dist(axis, (0., 0., math.copysign(1., axis[2]))) < 1e-8
        if material and not aligned:
            continue
        _need(aligned, "wrong cylinder axis")
        radius = cyl["radius_mm"]
        if not _close(row["area_mm2"], math.tau * radius * height):
            continue  # a trimmed arc on the outside of a mixed contour
        center = local(cyl["axis_point_mm"])[:2]
        hits = [i for i, (xy, r) in enumerate(holes)
                if math.dist(xy, center) <= 1e-6 and abs(radius-r) <= 1e-6]
        if material and not hits:
            continue
        _need(len(hits) == 1 and hits[0] not in matched_holes and surface["face_normal_opposes_surface"] is (not cut),
              "missing, ambiguous or reversed bore wall")
        matched_holes.add(hits[0])
        matched.append(dict(center_mm=center, diameter_mm=2*radius))
    _need(len(holes) == len(matched) == proof["hole_count"] and set(ends) == seen_ends, "incomplete holes or caps")
    return dict(plane=plane, depth_mm=depth, reverse=boss["reverse"], holes=matched,
                material=material or "first", material_depth_mm=height,
                solid_body_count=1, face_count=len(faces), volume_mm3=metrics["volume_mm3"],
                surface_area_mm2=metrics["surface_area_mm2"])


def _read(reader: Client, path: Path, pid: int, sketch: Any, boss: Any,
          report: dict[str, Any]) -> None:
    report["stage"] = "open"
    opened = _live(reader.document.open(path=str(path), read_only=True, mode="resolved"))
    doc = opened["document"]
    _need(doc["active"] and doc["type"] == 1 and not doc["modified"] and Path(doc["path"]) == path
          and opened["open_mode"]["actual_read_only"] is True, "unexpected document or access mode")
    context: dict[str, Any] = dict(document_id=doc["document_id"], expected_update_stamp=doc["update_stamp"])
    report.update(reader_document_id=doc["document_id"], reader_stamp=doc["update_stamp"])

    def bound(response: Any) -> Any:
        value = _live(response)
        _need(value["document"] == doc and value["session_id"] == reader.session_id,
              "reader document or session changed")
        return value

    try:
        _need(opened["open_mode"]["actual"] == "resolved" and opened["open_mode"]["view_only"] is False
              and opened["api_errors"] == opened["api_warnings"] == 0, "part did not resolve cleanly")
        report["stage"] = "diagnose"
        state = bound(reader.document.diagnose(**context))
        _need(state["diagnostics"]["healthy"] and not state["diagnostics"]["truncated"]
              and state["needs_rebuild"] == 0, "saved model is unhealthy or incomplete")
        report["stage"] = "geometry"
        measured = bound(reader.document.measure(**context))
        count = boss["geometry_verification"]["face_count"]
        faces: list[Any] = []
        params: dict[str, Any] = {"page_size": 64}
        while len(faces) < count:
            page = bound(reader.entity.surface_page(**context, **params))
            _need(page["body_face_counts"] == [count] and page["offset"] == len(faces)
                  and page["surface_kind"] == "all" and page["visited_count"] == len(page["faces"]) > 0,
                  "incomplete surface page")
            for item in page["faces"]:
                _need(item["body_index"] == 0 and item["face_index"] == len(faces), "surface order changed")
                faces.append(item["face"])
            _need(page["has_more"] is (len(faces) < count), "unexpected surface continuation")
            if page["has_more"]:
                params = {"cursor": page["next_cursor"]}
        report["geometry"] = _geometry(sketch, boss, measured["metrics"], faces)
    finally:
        try:
            _need(_pid(reader, owned=not report.get("explicit_pid", False)) == pid, "reader changed before close")
            current = _live(reader.document.list())
            _need(current["documents"] == [doc], "changed reader state, refusing to close")
            _need(_live(reader.document.close(**context))["closed"], "reader close failed")
            _empty(reader)
            report["reader_closed"] = True
        except Exception as exc:
            report["cleanup_error"] = str(exc)


def execute_reopen(writer: Client, reader: Optional[Client], steps: Sequence[BatchStep],
                   document_id: str, lease_id: str, stamp: int,
                   reader_pid: Optional[int] = None, *, progress: Optional[Progress] = None,
                   cancelled: Optional[Cancelled] = None) -> tuple[BatchReceipt, ...]:
    from .batch_check import check_batch

    if not steps or steps[-1].operation != REOPEN or reader is None:
        raise ValueError("batch.verify-reopen requires a final verification step and a reader")
    check_batch(steps)
    identity = (writer.endpoint, writer.session_id, reader.endpoint, reader.session_id)
    try:
        pids = _compatible(writer, reader, reader_pid)
        docs = _live(writer.document.list())["documents"]
        target, = [d for d in docs if d["document_id"] == document_id and d["active"]
                   and d["update_stamp"] == stamp and d["type"] == 1]
        path = Path(target["path"])
        _digest(path)
    except Exception as exc:
        raise ValueError(f"reopen preflight failed before writing: {exc}") from exc
    _need(identity == (writer.endpoint, writer.session_id, reader.endpoint, reader.session_id),
          "endpoint or session changed during reopen preflight")

    def writer_progress(event: BatchProgress) -> None:
        if progress is not None:
            progress(replace(event, total=len(steps)))

    run = writer.execute_batch(steps[:-1], document_id=document_id, lease_id=lease_id, expected_update_stamp=stamp,
                               progress=writer_progress if progress is not None else None, cancelled=cancelled)
    request_id = str(uuid4())
    if any(item.status != "succeeded" for item in run):
        return (*run, BatchReceipt(REOPEN, request_id, "not_executed"))
    reason = stop_reason(run[-1], cancelled)
    if reason is not None:
        return (*run, BatchReceipt(REOPEN, request_id, "not_executed", error=reason))
    report: dict[str, Any] = dict(stage="saved", saved=True, writer_pid=pids[0], reader_pid=pids[1],
                                  reader_closed=False, explicit_pid=reader_pid is not None)
    try:
        sketch, boss, save = [_live(item.response) for item in run[-3:]]
        _need(Path(save["document_after"]["path"]) == path and save["save_warnings"] == 0,
              "unexpected saved path or save warning")
        _need(identity == (writer.endpoint, writer.session_id, reader.endpoint, reader.session_id)
              and _compatible(writer, reader, reader_pid) == pids, "host changed since preflight")
        report["sha256"] = _digest(path)
        _read(reader, path, pids[1], sketch, boss, report)
        report["stage"] = "postcheck"
        _need(report["reader_closed"] and "cleanup_error" not in report, "reader cleanup failed")
        _need(report["sha256"] == _digest(path), "saved file changed during verification")
        _need(identity == (writer.endpoint, writer.session_id, reader.endpoint, reader.session_id)
              and _compatible(writer, reader, reader_pid) == pids, "host changed during verification")
        after = save["document_after"]
        _need(any(d["document_id"] == document_id and d["active"] and
                  all(d[key] == after[key] for key in ("path", "title", "modified", "update_stamp"))
                  for d in _live(writer.document.list())["documents"]), "writer state changed")
        report["stage"] = "complete"
        receipt = BatchReceipt(REOPEN, request_id, "succeeded", verification=report)
    except Exception as exc:
        receipt = BatchReceipt(REOPEN, request_id, "failed", error=exc, verification=report)
    return (*run, notify(receipt, len(steps), len(steps), progress))
