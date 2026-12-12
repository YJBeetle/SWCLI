"""Private, one-shot depth edit for a new generated capsule only."""

import hashlib

from swcli.hosts.native_trace import native_call
from swcli.hosts.windows import _com_value
from swcli.hosts.windows_documents import open_windows_document_with_handle
from swcli.hosts.windows_feature_depth_edits import _empty_variant, _stable, _staged_depth
from swcli.hosts.windows_feature_depth_profiles import _owned_profile
from swcli.hosts.windows_feature_inspection import _read_exact_extrusion, _types
from swcli.hosts.windows_feature_selections import _healthy, _null_dispatch, _same_geometry, _selection_scope
from swcli.hosts.windows_native_files import save_as_native_windows
from swcli.hosts.windows_sketches import _features

from .contour_depth import observe_capsule_depth
from .contour_native import _check_catalog, _require, probe_capsule


def _unchanged(first, second, *, allow_stamp=False):
    expected = dict(first["state"])
    if allow_stamp:
        expected["update_stamp"] = second["state"]["update_stamp"]
    _require(expected == second["state"] and first["frame"] == second["frame"]
             and _same_geometry(first["metrics"], second["metrics"]),
             "unexpected state or geometry change outside depth commit")


def _scope(app, document, boss, observed, observe, record, call):
    """Release every attempted access. Preserve the original error on dual failure."""
    payload, data = _read_exact_extrusion(app, document, boss)
    _require(all(payload[key] == observed["frame"][key] for key in ("definition", "feature")),
             "definition changed before selection access")
    record["health"] = _healthy(document)
    _stable(app, document, observed["state"], None, document)
    record["released"] = False
    complete = False
    try:
        record["access"] = call("AccessSelections", lambda: data.AccessSelections(document, _null_dispatch()))
        _require(record["access"] is True, "selection access refused")
        record["scope"] = call("scope", lambda: _selection_scope(app, document, data, "boss-extrude"))
        _require(record["scope"]["rollback_solid_body_count"] == 0, "expected first boss")
        complete = True
    finally:
        try:
            call("ReleaseSelectionAccess", lambda: data.ReleaseSelectionAccess())
            record["released"] = True
        except Exception as exc:
            record["release_error"] = str(exc)
            if complete:
                raise
    restored = record["restored"] = observe()
    _unchanged(observed, restored, allow_stamp=True)
    return restored


def _edit(app, doc, boss, profile, case, call):
    def traced(label, function):
        return call(label, lambda: native_call("private-contour-depth", label, function))

    def observe(phase="before", previous=None):
        return call("observe-" + phase, lambda: observe_capsule_depth(
            app=app, document=doc, boss=boss, profile=profile, phase=phase, previous=previous))

    before = case["before"] = observe()
    pre = case["preflight"] = {}
    ready = _scope(app, doc, boss, before, observe, pre, traced)
    current, data = _read_exact_extrusion(app, doc, boss)
    _require(all(current[key] == ready["frame"][key] for key in ("definition", "feature")),
             "definition changed after scope restoration")
    _stable(app, doc, ready["state"], None, doc)
    traced("SetDepth", lambda: data.SetDepth(True, 0.015))
    _staged_depth(data, 15)
    _require(traced("SetChangeToConfigurations", lambda: data.SetChangeToConfigurations(
        1, _empty_variant())) is True, "current configuration scope refused")
    case["staged_live"] = observe()
    _unchanged(ready, case["staged_live"])
    _staged_depth(data, 15)
    _stable(app, doc, ready["state"], None, doc)
    case["committed"] = traced("ModifyDefinition", lambda: boss.ModifyDefinition(data, doc, _null_dispatch()))
    _require(case["committed"] is True, "depth commit refused")
    case["rebuilt"] = traced("EditRebuild3", lambda: _com_value(doc, "EditRebuild3"))
    _require(case["rebuilt"] is True, "rebuild failed")
    edited = case["edited"] = observe("edited", before)
    post = case["postflight"] = {}
    restored = _scope(app, doc, boss, edited, lambda: observe("edited", before), post, traced)
    _require(pre["scope"] == post["scope"], "scope changed on commit")
    case["health"] = _healthy(doc)
    _stable(app, doc, restored["state"], None, doc)


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _close(app, pid, live, call):
    _check_catalog(app, pid, live["document"])
    title = _com_value(live["document"], "GetTitle")
    _require(isinstance(title, str) and title.strip(), "expected exact close title")
    live["document"] = None
    call("close", lambda: app.CloseDoc(title))
    _check_catalog(app, pid, None)


def writer(app, output, constants, plane, reverse, call, case, report, live, *, written, **kwargs):
    pid = report["host"]["process_id"]
    path = output / "Capsule.SLDPRT"
    _require(plane == "front" and reverse is False and not path.exists(), "unexpected writer case")
    _check_catalog(app, pid, None)
    profile, boss = probe_capsule(app=app, admitted_pid=pid, plane=plane, clockwise=False,
                                  call=call, case=case, live=live)
    doc = live["document"]
    _check_catalog(app, pid, doc)
    _edit(app, doc, boss, profile, case, call)
    _check_catalog(app, pid, doc)
    saved = case["save"] = call("save", lambda: save_as_native_windows(str(path), document=doc))
    _require(saved["ok"] and saved["api_saved"] is True and not saved.get("warnings")
             and saved["save_errors"] == saved["save_warnings"] == 0
             and path.samefile(_com_value(doc, "GetPathName")) and _com_value(doc, "GetSaveFlag") is False,
             "native save failed or warned")
    case["sha256"] = _digest(path)
    _close(app, pid, live, call)
    _require(_digest(path) == case["sha256"], "writer changed bytes on close")
    case["success"] = True
    written.update(sha256=case["sha256"], edited=case["edited"])


def reader(app, output, constants, plane, reverse, call, case, report, live, *, written, **kwargs):
    pid = report["host"]["process_id"]
    path = output.parent / "writer" / "Capsule.SLDPRT"
    _check_catalog(app, pid, None)
    _require(_digest(path) == written["sha256"], "wrong input bytes")
    opened, doc = call("reopen", lambda: open_windows_document_with_handle(str(path), read_only=True, app=app))
    live["document"] = doc
    case["open"] = opened
    _require(opened["ok"] and opened["api_errors"] == 0 and doc is not None
             and path.samefile(_com_value(doc, "GetPathName")), "unexpected reopen")
    _check_catalog(app, pid, doc)
    bosses = [item for item in _features(doc) if _types(item)[1] == "Extrusion"]
    _require(len(bosses) == 1, "missing or ambiguous reopened boss")
    profile, _, _ = _owned_profile(app, doc, bosses[0])
    case["reopened"] = call("observe-reopened", lambda: observe_capsule_depth(
        app=app, document=doc, boss=bosses[0], profile=profile, phase="reopened", previous=written["edited"]))
    case["health"] = _healthy(doc)
    _stable(app, doc, case["reopened"]["state"], None, doc)
    _close(app, pid, live, call)
    case["sha256"] = _digest(path)
    _require(case["sha256"] == written["sha256"], "reader changed saved bytes")
    case["success"] = True
