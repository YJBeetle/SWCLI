"""Write and independently reopen a rectangular cut-end fixture using only SWCLI SDK.

The caller supplies separate empty hosts and owns their lifecycle. Failures
leave the original response and any in-progress document for the supervisor.
"""
import math
from pathlib import Path

from swcli.sdk import Client

from verify_hub_sdk import digest, require


def _result(response):
    return response.require_result()


def _path(path):
    path = Path(path)
    require(path.is_absolute() and path.suffix.lower() == ".sldprt", "absolute SLDPRT path required")
    return path


def _offset(offset_mm):
    require(type(offset_mm) in (int, float) and offset_mm in (0, 1.25, 2), "fixture offset must be 0, 1.25 or 2 mm")
    return offset_mm


def _check_document(document, *, document_id=None, path=None, clean=False):
    require(document["active"] is True and document["type"] == 1
            and type(document["update_stamp"]) is int
            and (document_id is None or document["document_id"] == document_id)
            and (path is None or Path(document["path"]) == path)
            and (not clean or document["modified"] is False), "unexpected part state")
    return document


def _lease(client, document):
    document_id = document["document_id"]
    acquired = _result(client.document.lease.acquire(document_id=document_id, ttl_seconds=240))
    return dict(document_id=document_id, expected_update_stamp=document["update_stamp"],
                lease_id=acquired["lease"]["lease_id"])


def _advance(context, document, **conditions):
    _check_document(document, document_id=context["document_id"], **conditions)
    context["expected_update_stamp"] = document["update_stamp"]


def _open(client, path, *, read_only):
    opened = _result(client.document.open(path=str(path), read_only=read_only, mode="resolved"))
    mode = opened["open_mode"]
    require(mode["actual"] == "resolved" and mode["actual_read_only"] is read_only
            and mode["view_only"] is False, "unexpected actual open mode")
    return _check_document(opened["document"], path=path, clean=True)


def _close(client, context, path):
    before = digest(path)
    reply = _result(client.document.close(**context))
    require(reply["closed"] is True and reply["document"]["document_id"] == context["document_id"],
            "target part did not close")
    require(_result(client.document.list())["count"] == 0 and digest(path) == before,
            "closed host or file differs")
    return before


def _discover(client, context, path, offset, thickness):
    query = {key: value for key, value in context.items() if key != "lease_id"}
    features = _result(client.feature.list(**query))
    faces = _result(client.entity.list(kind="face", **query))
    for observation in (features, faces):
        document = _check_document(observation["document"], document_id=context["document_id"],
                                   path=path, clean=True)
        require(document["update_stamp"] == context["expected_update_stamp"], "discovery changed the stamp")
    require(features["count"] == len(features["features"]) == 2, "expected a boss and a cut")
    cuts = [row["feature_id"] for row in features["features"] if row["native_type"] == "Cut"]
    bosses = [row["feature_id"] for row in features["features"] if row["native_type"] == "Extrusion"]
    require(len(cuts) == len(bosses) == 1, "expected one native boss and one native Cut feature")
    count = 8 if offset else 7
    require(faces["body_count"] == 1 and faces["face_count"] == len(faces["entities"]) == count,
            "unexpected complete face count")
    backs = []
    for row in faces["entities"]:
        plane = row["surface_geometry"].get("plane")
        if (row["surface_kind"] == "plane" and plane
                and math.isclose(plane["point_mm"][2], thickness, rel_tol=0, abs_tol=1e-6)
                and math.dist(plane["outward_normal"], (0, 0, 1)) < 1e-8):
            backs.append(row["entity_id"])
    require(len(backs) == 1, "expected one +Z back face")
    return dict(feature_id=cuts[0], face_id=backs[0]), bosses[0]


def _target_ids(client, context, path, offset, *, thickness=10):
    ids, _ = _discover(client, context, path, offset, thickness)
    return ids


def _volume(thickness, offset):
    return 40 * 30 * thickness - 9 * math.pi * (thickness - offset)


def _geometry(result, offset, *, thickness=10):
    depth = thickness - offset
    geometry = result["geometry"]
    require(result["offset_mm"] == offset
            and math.isclose(geometry["depth_mm"], depth, rel_tol=0, abs_tol=1e-5)
            and math.isclose(geometry["volume_mm3"], _volume(thickness, offset),
                             rel_tol=0, abs_tol=1e-5), "cut offset, depth or volume differs")


def _references(references):
    require(isinstance(references, dict) and references.keys() == {"cut", "face"}
            and all(isinstance(value, str) and value for value in references.values()),
            "expected cut and face references")
    return references


def _saved(result):
    require(result["api_saved"] is True and result["save_errors"] == result["save_warnings"] == 0,
            "SOLIDWORKS save failed")


def writer(client: Client, path, offset_mm, *, end_condition=None) -> dict:
    """Build a fresh part, reopen it writable and save the requested end condition."""
    path, offset = _path(path), _offset(offset_mm)
    require(path.parent.is_dir() and not path.exists() and not path.is_symlink(), "fresh output required")
    require(_result(client.document.list())["count"] == 0, "writer host must be empty")
    document = _check_document(_result(client.document.create(type="part"))["document"])
    context = _lease(client, document)

    def write(method, **parameters):
        result = _result(method(**parameters, **context))
        _advance(context, result["document"])
        return result

    rectangle = write(client.sketch.rectangle, plane="front", width_mm=40, height_mm=30)
    write(client.feature.extrude, sketch_id=rectangle["sketch"]["sketch_id"], depth_mm=10)
    circle = write(client.sketch.circle, plane="front", center_x_mm=0, center_y_mm=0, radius_mm=3)
    initial = write(client.feature.cut_extrude, sketch_id=circle["sketch"]["sketch_id"],
                    end_condition="through-all")
    require(initial["end_condition"] == "through-all" and initial["depth_mm"] is None,
            "baseline cut is not through-all")
    require(math.isclose(initial["measurement_after"]["volume_mm3"], (1200 - 9 * math.pi) * 10,
                         rel_tol=0, abs_tol=1e-5), "baseline bore volume differs")
    require(not path.exists() and not path.is_symlink(), "output appeared during baseline build")
    baseline = _result(client.document.save_as(output=str(path), **context))
    _saved(baseline)
    _advance(context, baseline["document"], path=path, clean=True)
    _close(client, context, path)

    document = _open(client, path, read_only=False)
    context = _lease(client, document)
    ids = _target_ids(client, context, path, 0)
    options = {} if end_condition is None else dict(end_condition=end_condition)
    edited = _result(client.feature.set_cut_end(**ids, offset_mm=offset, **options, **context))
    if end_condition is not None:
        require(edited["end_condition"] == end_condition, "unexpected native cut end")
    _geometry(edited, offset)
    references = _references(edited["references"])
    _advance(context, edited["document"], path=path)
    saved = _result(client.document.save(**context))
    _saved(saved)
    _check_document(saved["document"], document_id=context["document_id"], path=path)
    # document_after is a raw native descriptor, without the session registry fields.
    after = saved["document_after"]
    require(after["type"] == 1 and Path(after["path"]) == path and after["modified"] is False
            and type(after["update_stamp"]) is int, "unexpected part state after save")
    context["expected_update_stamp"] = after["update_stamp"]
    return dict(sha256=_close(client, context, path), offset_mm=offset, references=references, **options)


def reader(client: Client, path, receipt) -> dict:
    """Check the writer's digest and references in a fresh read-only open."""
    return _read(client, path, receipt, thickness=10)


def _read(client, path, receipt, *, thickness):
    path, offset = _path(path), _offset(receipt["offset_mm"])
    references = _references(receipt["references"])
    expected_digest = receipt["sha256"]
    require(digest(path) == expected_digest, "reader copy differs from writer output")
    require(_result(client.document.list())["count"] == 0, "reader host must be empty")
    document = _open(client, path, read_only=True)
    context = _lease(client, document)
    ids = _target_ids(client, context, path, offset, thickness=thickness)
    options = {k: receipt[k] for k in ("end_condition",) if k in receipt}
    verified = _result(client.feature.verify_cut_end(**ids, expected_offset_mm=offset,
                                                    references=references, **context, **options))
    _geometry(verified, offset, thickness=thickness)
    _advance(context, verified["document"], path=path, clean=True)
    require(_close(client, context, path) == expected_digest, "reader changed the saved bytes")
    return dict(sha256=expected_digest, offset_mm=offset, references=references, **options)


def grow(client: Client, path, receipt) -> dict:
    """Thicken only the boss in the caller's same-byte writable copy."""
    path, offset = _path(path), _offset(receipt["offset_mm"])
    references = _references(receipt["references"])
    source_digest = receipt["sha256"]
    require(digest(path) == source_digest, "grow copy differs from writer output")
    require(_result(client.document.list())["count"] == 0, "grow host must be empty")
    context = _lease(client, _open(client, path, read_only=False))
    _, boss = _discover(client, context, path, offset, 10)
    grown = _result(client.feature.set_depth(feature_id=boss, depth_mm=25, **context))
    require(grown["depth_changed"] is True and grown["rebuilt"] is True
            and grown["mutation"]["committed"] is True and grown["verification"]["passed"] is True,
            "boss depth change failed")
    require(math.isclose(grown["measurement_after"]["volume_mm3"], _volume(25, offset),
                         rel_tol=0, abs_tol=1e-5), "grown volume differs")
    stamp = grown["final_state"]["update_stamp"]
    require(type(stamp) is int and stamp != context["expected_update_stamp"], "boss depth stamp did not change")
    context["expected_update_stamp"] = stamp
    saved = _result(client.document.save(**context))
    _saved(saved)
    after = saved["document_after"]
    require(after["modified"] is False and Path(after["path"]) == path
            and type(after["update_stamp"]) is int, "unexpected state after saving grown part")
    context["expected_update_stamp"] = after["update_stamp"]
    sha256 = _close(client, context, path)
    require(sha256 != source_digest, "thicker part has the original file digest")
    return dict(sha256=sha256, offset_mm=offset, references=references)


def check_grown(client: Client, path, receipt) -> dict:
    """Verify the grown copy and the writer's original references in a new host."""
    return _read(client, path, receipt, thickness=25)
