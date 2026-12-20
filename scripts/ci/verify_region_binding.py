"""Read-only region/contour identity experiment on a copy of verify_loops_sdk's part.

The supervisor supplies an exclusive empty CAD host, a disposable *copy*,
its independently known SHA-256 and a durable record(**event) callback. This
module never starts, attaches to or exits CAD. No feature operation is tested.
"""

from collections import Counter
from dataclasses import dataclass
import math
from pathlib import Path

from swcli.daemon.pose_generation import fingerprint
from swcli.hosts import windows_documents as files
from swcli.hosts.windows import _com_value as read, _dispatch
from swcli.hosts.windows_contours import _read_contour_rows
from swcli.hosts.windows_edge_geometry import observe_edge_geometry
from swcli.hosts.windows_feature_depth_profiles import _profile_transform
from swcli.hosts.windows_sketch_inspection import list_sketches_windows_with_handles
from swcli.hosts.windows_sketch_references import _key
from swcli.sketch_loops import match_sketch_loops, validate_sketch_loops

from verify_hub_sdk import require
from verify_loops_sdk import FRONT, loops


def _int(value, expected):
    return type(value) is int and value == expected


def _error(exc):
    return dict(error=type(exc).__name__, message=str(exc))


def _capture(function):
    """Preserve a failed read as evidence, never as an equality result."""
    try:
        return function()
    except Exception as exc:
        return _error(exc)


def _scalar(value):
    if value is None or type(value) in (int, bool, str, dict):
        return value
    if type(value) is float and math.isfinite(value):
        return value
    return dict(unexpected_type=type(value).__name__)


def _pair(app, left, right):
    return [_scalar(_capture(lambda: app.IsSame(a, b))) for a, b in ((left, right), (right, left))]


def _is(pair, value):
    return all(_int(x, value) for x in pair)


def _objects(raw, limit):
    require(isinstance(raw, (tuple, list)) and 1 <= len(raw) <= limit
            and all(v is not None for v in raw), "missing or unbounded object array")
    return [_dispatch(v) for v in raw]


@dataclass
class Boundary:
    label: str
    outer: bool
    edges: list
    role: str = ""


def _matrix(app, rows, columns, label, record):
    """Never match by column position, coincident geometry or region proxy equality."""
    def flatten(groups):
        return [(f"{g.label}.edge[{i}]", e) for g in groups for i, e in enumerate(g.edges)]

    left, right = flatten(rows), flatten(columns)
    values = [[_pair(app, a, b) if a is not None and b is not None else None
               for _, b in right] for _, a in left]
    record(matrix=dict(label=label, rows=[k for k, _ in left], columns=[k for k, _ in right],
                       same=values))
    return values


def _binding(groups, reference, matrix):
    """Each loop must consume all edges of exactly one native boundary."""
    keys = [group.label for group in reference for _ in group.edges]
    matched = []
    for row in matrix:
        require(all(pair and (_is(pair, 0) or _is(pair, 1)) for pair in row),
                "unsupported, missing or asymmetric edge identity")
        hits = [i for i, pair in enumerate(row) if _is(pair, 1)]
        require(len(hits) == 1, "expected a unique matching edge")
        matched.append(hits[0])
    require(len(set(matched)) == len(matched), "edge reused within a region")
    result = {}
    offset = 0
    for group in groups:
        end = offset + len(group.edges)
        used = {keys[i] for i in matched[offset:end]}
        require(len(used) == 1, "empty or mixed boundary")
        target, = used
        require(keys.count(target) == len(group.edges) and target not in result, "partial or repeated boundary")
        result[target] = group.outer
        offset = end
    return result


def _role(groups, contours, matrix):
    mapping = _binding(groups, contours, matrix)
    by_role = {g.role: mapping[g.label] for g in contours if g.label in mapping}
    if by_role == {"d": True, "hole0": False, "hole1": False}:
        return "d"
    if len(by_role) == 1:
        role, = by_role
        if by_role[role] and role in ("quad", "hole0", "hole1"):
            return role
    raise ValueError("wrong region membership or loop orientation")


class Probe:
    def __init__(self, app, path, record):
        self.app, self.path, self.emit = app, path, record
        self.stage = "input"
        self.failures = []
        self.doc = None
        self.select_attempted = self.restore_option = False

    def record(self, **event):
        # A failed sink must stop new observations, never prevent independent
        # cleanup steps or cause a second exception while logging the first.
        if self.emit is not None:
            try:
                self.emit(**event)
            except Exception as exc:
                self.emit = None
                raise RuntimeError(f"record failed: {exc}") from exc

    def fail(self, stage, exc):
        failure = dict(stage=stage, **_error(exc))
        self.failures.append(failure)
        try:
            self.record(region_failure=failure)
        except Exception as log_error:
            self.failures.append(dict(stage="record", **_error(log_error)))

    def attempt(self, stage, operation):
        try:
            return operation()
        except Exception as exc:
            self.fail(stage, exc)

    def host(self, count):
        require(_int(read(self.app, "GetProcessID"), self.pid) and read(self.app, "Visible") is False
                and _int(read(self.app, "GetDocumentCount"), count), "host or document count changed")
        active = read(self.app, "ActiveDoc")
        if count:
            require(active is not None and _is(_pair(self.app, self.doc, active), 1)
                    and _int(read(self.doc, "GetType"), 1)
                    and Path(read(self.doc, "GetPathName")) == self.path, "wrong active part")
        else:
            require(active is None, "expected empty host")

    def state(self, label, selected=0):
        self.host(1)
        doc = self.doc
        state = dict(stamp=read(doc, "GetUpdateStamp"), modified=read(doc, "GetSaveFlag"),
                     readonly=read(doc, "IsOpenedReadOnly"), view_only=read(doc, "IsOpenedViewOnly"),
                     editing=read(read(doc, "SketchManager"), "ActiveSketch") is not None,
                     configuration=read(read(read(doc, "ConfigurationManager"), "ActiveConfiguration"), "Name"),
                     count=read(doc, "SelectionManager").GetSelectedObjectCount2(-1))
        self.record(region_state=label, **state)
        require(_int(state["count"], selected) and state["modified"] is False and state["readonly"] is True
                and state["view_only"] is False and not state["editing"]
                and isinstance(state["configuration"], str) and state["configuration"]
                and _int(state["stamp"], self.stamp), "unexpected part state or selection")
        return state["configuration"]

    def open(self):
        self.stage = "host"
        self.pid = read(self.app, "GetProcessID")
        require(type(self.pid) is int and self.pid > 0, "invalid CAD PID")
        self.host(0)
        self.stage = "open"
        result, self.doc = files.open_windows_document_with_handle(
            str(self.path), app=self.app, mode="resolved", read_only=True)
        self.record(native_open=result, cad_pid=self.pid)
        require(result.get("ok") is True and self.doc is not None and Path(result["path"]) == self.path
                and _int(result["api_errors"], 0) and _int(result["api_warnings"], 0), "open failed")
        mode, desc = result["open_mode"], result["document"]
        require(mode["actual"] == mode["requested"] == "resolved" and mode["matches_request"] is True
                and mode["actual_read_only"] is True and mode["view_only"] is False
                and "observation_error" not in mode, "wrong actual open mode")
        self.stamp = desc["update_stamp"]
        require(type(self.stamp) is int and self.stamp >= 0 and desc["modified"] is False
                and _int(desc["type"], 1) and Path(desc["path"]) == self.path, "wrong opened document")
        self.config = self.state("opened")
        require(fingerprint(self.path) == self.source, "copy changed while opening")

    def fixture(self):
        self.stage = "fixture"
        catalog, handles = list_sketches_windows_with_handles(app=self.app, document=self.doc, max_sketches=1)
        self.record(sketch_catalog=catalog)
        require(catalog.get("ok") is True and len(handles) == 1, "expected exactly one sketch")
        sketch = self.sketch = read(handles[0], "GetSpecificFeature2")
        status = read(sketch, "GetConstrainedStatus")
        require(read(handles[0], "GetOwnerFeature") is None and type(status) is int and status in (2, 3)
                and math.dist(_profile_transform(sketch), FRONT) < 1e-9
                and self.doc.GetBodies2(0, False) in (None, (), []), "expected front sketch only")
        expected = validate_sketch_loops(loops())
        rows, holes, lines, circles = _read_contour_rows(sketch, expected.segment_count)
        d, quad = match_sketch_loops(rows, holes, expected)
        keys = [_key(self.app, sketch, s) for s in lines + circles]
        require(len(set(keys)) == len(keys) and all(type(k[0]) is int and k[0] == r.get("kind", 1)
                for k, r in zip(keys, rows + holes)), "ambiguous native segment keys")
        self.record(segments=rows, circles=holes, segment_keys=keys)
        wanted = {frozenset(keys[i] for i in d.segment_indices): "d",
                  frozenset(keys[i] for i in quad.segment_indices): "quad"}
        for i, index in enumerate(d.hole_indices):
            wanted[frozenset([keys[len(rows) + index]])] = f"hole{i}"
        self.stage = "contours"
        self.contours = []
        for i, obj in enumerate(_objects(read(sketch, "GetSketchContours"), 4)):
            label = f"contour[{i}]"
            members = [_key(self.app, sketch, s) for s in _objects(read(obj, "GetSketchSegments"), 4)]
            owner = _pair(self.app, read(obj, "Sketch"), sketch)
            closed = read(obj, "IsClosed")
            role = wanted.pop(frozenset(members), None)
            self.record(contour=label, role=role, members=members, owner=owner, closed=closed)
            require(_is(owner, 1) and closed is True and role and len(set(members)) == len(members)
                    and all(type(k[0]) is int for k in members), "wrong contour members or owner")
            edges = self.edges(obj, label, "GetEdgesCount")
            if len(edges) != len(members):
                self.fail(label, ValueError("edge count differs from segment count"))
            self.contours.append(Boundary(label, not role.startswith("hole"), edges, role))
        require(not wanted, "incomplete contour coverage")

    def edges(self, obj, label, count_member):
        count = _scalar(_capture(lambda: read(obj, count_member)))
        raw = _capture(lambda: read(obj, "GetEdges"))
        array = isinstance(raw, (tuple, list))
        size = len(raw) if array else None
        self.record(edge_source=label, count=count, returned=type(raw).__name__, size=size,
                    detail=None if array else _scalar(raw))
        if not array or not 1 <= size <= 10:
            self.fail(label + ".GetEdges", ValueError("missing, empty or excessive edge array"))
            return []
        if not _int(count, size):
            self.fail(label + "." + count_member, ValueError("native edge count differs"))
        result = []
        for i, item in enumerate(raw):
            name = f"{label}.edge[{i}]"
            edge = None if item is None else self.attempt(name, lambda: _dispatch(item))
            if edge is None:
                self.fail(name, ValueError("missing edge handle"))
            else:
                # Diagnostic only. Analytic coincidence cannot repair a missing identity.
                self.record(edge=name, geometry=_capture(lambda: observe_edge_geometry(edge)))
            result.append(edge)
        return result

    def region(self, obj, label):
        owner = _pair(self.app, read(obj, "Sketch"), self.sketch)
        self.record(region=label, owner=owner)
        require(_is(owner, 1), "foreign sketch region")
        groups = []
        current = read(obj, "GetFirstLoop")
        while current is not None:
            require(len(groups) < 3, "cyclic or excessive region loops")
            current = _dispatch(current)
            name = f"{label}.loop[{len(groups)}]"
            outer = read(current, "IsOuter")
            self.record(loop=name, outer=outer)
            require(type(outer) is bool, "unreadable loop role")
            groups.append(Boundary(name, outer, self.edges(current, name, "GetEdgeCount")))
            current = read(current, "GetNext")
        table = _matrix(self.app, groups, self.contours, label + "/contours", self.record)
        role = self.attempt(label + ".binding", lambda: _role(groups, self.contours, table))
        self.record(region=label, matched_role=role)
        return groups, role

    def observe(self):
        self.stage = "regions"
        regions = _objects(read(self.sketch, "GetSketchRegions"), 4)
        self.record(region_count=len(regions))
        rows = [self.region(obj, f"region[{i}]") for i, obj in enumerate(regions)]
        roles = Counter(role for _, role in rows)
        if roles["d"] != 1 or roles["quad"] != 1 or None in roles or max(roles.values()) != 1:
            self.fail("region-census", ValueError("expected two material regions and optional unique disks"))
        # On this synthetic part only, the sole three-loop region can be
        # selected for observation even when contour edge identity failed.
        candidates = [i for i, (groups, _) in enumerate(rows)
                      if len(groups) == 3 and sum(g.outer for g in groups) == 1]
        require(len(candidates) == 1, "no unique two-hole observation candidate")
        target, = candidates
        self.record(selection_candidate=target, diagnostic_only=bool(self.failures))
        self.select(regions, target, rows[target][0])

    def select(self, regions, target, original):
        self.stage = "enable-selection"
        require(self.emit is not None, "no durable observation sink")
        require(self.state("before-selection") == self.config, "configuration changed")
        mgr = self.manager = read(self.doc, "SelectionManager")
        before = self.option = read(mgr, "EnableContourSelection")
        self.record(contour_selection_before=before)
        require(type(before) is bool, "unknown contour selection setting")
        if not before:
            self.restore_option = True
            mgr.EnableContourSelection = True
        require(read(mgr, "EnableContourSelection") is True, "contour selection was not enabled")
        data = read(mgr, "CreateSelectData")
        data.Mark = 4
        require(_int(read(data, "Mark"), 4) and self.state("ready") == self.config, "wrong selection context")
        self.stage = "Select2"
        self.record(intent="ISketchRegion.Select2", append=True, mark=4, index=target)
        self.select_attempted = True
        returned = regions[target].Select2(True, data)
        self.record(selection_returned=returned)
        self.stage = "selection-readback"
        counts = [mgr.GetSelectedObjectCount2(key) for key in (-1, 4)]
        self.record(selected_counts=counts)
        require(returned is True and all(_int(n, 1) for n in counts), "selection failed or incorrect count")
        mark = mgr.GetSelectedObjectMark(1)
        types = [mgr.GetSelectedObjectType3(1, key) for key in (-1, 4)]
        self.record(selected_mark=mark, selected_types=types)
        require(_int(mark, 4) and all(_int(n, 95) for n in types), "wrong selected mark or type")
        require(self.state("selected", 1) == self.config, "selected document changed")
        for key in (-1, 4):
            self.stage = label = f"selected[{key}]"
            obj = mgr.GetSelectedObject6(1, key)
            require(obj is not None, "selected region missing")
            obj = _dispatch(obj)
            direct = [_pair(self.app, obj, other) for other in regions]
            self.record(selected=label, region_identity=direct)
            # Unsupported region IsSame is not an edge proof. Require the
            # complete selected boundary independently against both sources.
            groups, role = self.region(obj, label)
            matrix = _matrix(self.app, groups, original, label + "/original", self.record)

            def check():
                require(_binding(groups, original, matrix) == {g.label: g.outer for g in original},
                        "selected loop membership or role changed")
                require(role == "d" and all(_is(pair, 2) or _is(pair, int(i == target))
                                             for i, pair in enumerate(direct)), "selected region differs")

            self.attempt(label + ".original", check)

    def clear(self):
        self.host(1)
        self.doc.ClearSelection2(True)
        require(_int(self.manager.GetSelectedObjectCount2(-1), 0), "selection not cleared")

    def restore(self):
        if self.restore_option or read(self.manager, "EnableContourSelection") is not self.option:
            self.manager.EnableContourSelection = self.option
        require(read(self.manager, "EnableContourSelection") is self.option, "selection mode not restored")

    def final_state(self):
        require(self.state("after-cleanup") == self.config, "configuration changed")
        if hasattr(self, "option"):
            after = read(self.manager, "EnableContourSelection")
            self.record(contour_selection_after=after)
            require(after is self.option, "selection mode changed")

    def close(self):
        self.host(1)
        require(read(self.doc, "GetSaveFlag") is False, "refusing to discard changes")
        result = files.close_active_windows_document(app=self.app, document=self.doc, discard=False)
        self.record(native_close=result)
        require(result["ok"] is True and result["closed"] is True and result["discard"] is False,
                "clean close failed")

    def unchanged(self):
        final = fingerprint(self.path)
        self.record(final_sha256=final[-1])
        require(final == self.source, "copy changed")

    def cleanup(self):
        if self.select_attempted:
            self.attempt("clear-selection", self.clear)
        if self.restore_option or self.select_attempted:
            self.attempt("restore-option", self.restore)
        if self.doc is not None:
            if hasattr(self, "config"):
                self.attempt("final-state", self.final_state)
            self.attempt("close", self.close)
        if hasattr(self, "pid"):
            self.attempt("empty-host", lambda: self.host(0))
        if hasattr(self, "source"):
            self.attempt("file", self.unchanged)


def run_stage(app, path, expected_sha, record):
    """Return a private binding summary. Failures raise after recording cleanup."""
    probe = Probe(app, Path(path), record)
    try:
        require(callable(record), "a durable event recorder is required")
        require(probe.path.suffix.lower() == ".sldprt", "expected an isolated part copy")
        probe.source = fingerprint(probe.path)
        probe.record(copy_sha256=probe.source[-1])
        require(probe.source[-1] == expected_sha, "unexpected fixture SHA-256")
        probe.open()
        probe.fixture()
        probe.observe()
    except Exception as exc:
        probe.fail(probe.stage, exc)
    finally:
        probe.cleanup()
    result = dict(binding_verified=not probe.failures, native_verified=False,
                  selection_attempted=probe.select_attempted, failures=probe.failures)
    probe.record(region_binding=result)
    if probe.failures:
        first = probe.failures[0]
        raise ValueError(f"{first['stage']}: {first['message']}")
    return result
