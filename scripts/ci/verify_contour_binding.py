"""Read-only ISketchContour.Select2 experiment on verify_loops_sdk's isolated part.

Use the same owned empty host and durable callback contract as verify_region_binding.
No whole sketch, coordinate, region, feature, or file mutation is involved.
"""

import math
from pathlib import Path

from swcli.daemon.pose_generation import fingerprint
from swcli.hosts.windows import _com_value as read, _dispatch
from swcli.hosts.windows_contours import _read_contour_rows
from swcli.hosts.windows_feature_depth_profiles import _profile_transform
from swcli.hosts.windows_sketch_inspection import list_sketches_windows_with_handles
from swcli.hosts.windows_sketch_references import _key
from swcli.sketch_loops import match_sketch_loops, validate_sketch_loops

from verify_hub_sdk import require
from verify_loops_sdk import FRONT, loops
from verify_region_binding import Probe, _capture, _int, _is, _objects, _pair, _scalar


TARGET = ("d", "hole0", "hole1")
MARK = 4
CONTOUR = 96


def _exact(row, target):
    return all(_is(pair, int(i == target)) for i, pair in enumerate(row))


def _contradiction(row, target):
    return any(i != target and any(_int(v, 1) for v in pair) for i, pair in enumerate(row))


class ContourProbe(Probe):
    """Reuse only the previous probe's host checks, event sink and cleanup."""

    def __init__(self, app, path, record):
        super().__init__(app, path, record)
        self.steps = []
        self.direct_members = []
        self.direct_contours = []

    def record(self, **event):
        for name in ("failure", "state"):
            if "region_" + name in event:
                event["contour_" + name] = event.pop("region_" + name)
        super().record(**event)

    def fixture(self):
        self.stage = "fixture"
        catalog, features = list_sketches_windows_with_handles(app=self.app, document=self.doc, max_sketches=1)
        self.record(sketch_catalog=catalog)
        require(catalog.get("ok") is True and len(features) == 1, "expected exactly one sketch")
        sketch = self.sketch = read(features[0], "GetSpecificFeature2")
        status = read(sketch, "GetConstrainedStatus")
        require(read(features[0], "GetOwnerFeature") is None and type(status) is int and status in (2, 3)
                and math.dist(_profile_transform(sketch), FRONT) < 1e-9
                and self.doc.GetBodies2(0, False) in (None, (), []), "expected front sketch only")
        expected = validate_sketch_loops(loops())
        rows, holes, lines, circles = _read_contour_rows(sketch, expected.segment_count)
        d, quad = match_sketch_loops(rows, holes, expected)

        # Geometry is used only here, to name the known fixture roles. Subsequent
        # selection checks never identify a member by coordinates or array order.
        self.segments = lines + circles
        keys = self.keys = [_key(self.app, sketch, s) for s in self.segments]
        require(len(set(keys)) == len(keys) and all(type(k[0]) is int and k[0] == r.get("kind", 1)
                for k, r in zip(keys, rows + holes)), "ambiguous original segment keys")
        self.roles = {frozenset(keys[i] for i in d.segment_indices): "d",
                      frozenset(keys[i] for i in quad.segment_indices): "quad"}
        for i, index in enumerate(d.hole_indices):
            self.roles[frozenset([keys[len(rows) + index]])] = f"hole{i}"
        self.record(segments=rows, holes=holes, segment_columns=keys,
                    expected_members={role: sorted(group) for group, role in self.roles.items()})
        self.stage = "original-contours"
        self.originals = _objects(read(sketch, "GetSketchContours"), 4)
        require(len(self.originals) == 4, "expected four native contours")
        roles = [self.identify(obj, f"original[{i}]", i) for i, obj in enumerate(self.originals)]
        self.record(contour_columns=roles)
        require(set(roles) == set(self.roles.values()), "missing or repeated native contour")
        self.positions = {role: i for i, role in enumerate(roles)}

    def identify(self, obj, label, source_index=None):
        contour_identity = [_pair(self.app, obj, original) for original in self.originals]
        owner = _capture(lambda: _pair(self.app, read(obj, "Sketch"), self.sketch))
        closed = _scalar(_capture(lambda: read(obj, "IsClosed")))
        count = _scalar(_capture(lambda: read(obj, "GetSketchSegmentsCount")))
        raw = _capture(lambda: read(obj, "GetSketchSegments"))
        self.record(contour=label, owner=owner, closed=closed, member_count=count,
                    contour_identity=contour_identity,
                    returned=len(raw) if isinstance(raw, (tuple, list)) else _scalar(raw))
        members = _objects(raw, 10)
        keys = [_capture(lambda: _key(self.app, self.sketch, m)) for m in members]
        owners = [_capture(lambda: _pair(self.app, read(m, "GetSketch"), self.sketch)) for m in members]
        matrix = [[_pair(self.app, member, original) for original in self.segments] for member in members]
        valid = all(isinstance(k, tuple) and type(k[0]) is int for k in keys)
        role = self.roles.get(frozenset(keys)) if valid else None
        self.record(contour=label, member_keys=keys, member_owners=owners, member_identity=matrix, role=role)
        require(closed is True and _is(owner, 1) and _int(count, len(members))
                and all(_is(pair, 1) for pair in owners) and role is not None and len(set(keys)) == len(keys),
                "unverified closed contour or members")

        # Keep the direct comparison separate from the local-key proof. Even
        # when the host does not support IsSame on a proxy, preserve the raw
        # values and collect the remaining read-only observations.
        column = self.positions[role] if source_index is None else source_index
        self.direct_contours.append(_exact(contour_identity, column))
        expected = [self.keys.index(k) for k in keys]
        self.direct_members.extend(_exact(row, i) for row, i in zip(matrix, expected))
        require(not _contradiction(contour_identity, column)
                and not any(_contradiction(row, i) for i, row in zip(expected, matrix)),
                "native positive identity contradicts sketch-local keys")
        return role

    def selected(self, index, filter_mark, step):
        mgr = self.manager
        label = f"step[{step}].selected[{filter_mark}][{index}]"
        kind = _scalar(_capture(lambda: mgr.GetSelectedObjectType3(index, filter_mark)))
        # GetSelectedObjectMark indexes the full list, never the filtered list.
        mark = _scalar(_capture(lambda: mgr.GetSelectedObjectMark(index))) if filter_mark == -1 else None
        self.record(selection=label, type_code=kind, mark=mark)
        require(_int(kind, CONTOUR), "selected object is not a sketch contour")
        raw = mgr.GetSelectedObject6(index, filter_mark)
        require(raw is not None, "missing selected object")
        role = self.identify(_dispatch(raw), label)
        require(filter_mark != -1 or _int(mark, MARK), "wrong selection mark")
        return role

    def readback(self, step):
        self.stage = f"step[{step}].readback"
        counts = [_scalar(_capture(lambda: self.manager.GetSelectedObjectCount2(k))) for k in (-1, MARK)]
        self.record(selection_step=step, selected_counts=counts)
        observed = []
        for key, count in zip((-1, MARK), counts):
            require(type(count) is int and 0 <= count <= 4, "unbounded selection")
            roles = [self.attempt(f"{self.stage}[{key}][{i}]", lambda: self.selected(i, key, step))
                     for i in range(1, count + 1)]
            observed.append(roles)
        wanted = TARGET[:step]
        self.record(selection_step=step, expected_roles=wanted, all_roles=observed[0], marked_roles=observed[1])
        require(counts == [step, step] and all(set(roles) == set(wanted) for roles in observed),
                "selection is not the exact requested contour set")
        require(self.state(f"selected-{step}", step) == self.config, "selection changed target")
        self.steps.append(step)

    def observe(self):
        self.stage = "enable-selection"
        require(self.state("before-selection") == self.config, "configuration changed")
        mgr = self.manager = read(self.doc, "SelectionManager")
        before = self.option = read(mgr, "EnableContourSelection")
        self.record(contour_selection_before=before)
        require(type(before) is bool, "unknown contour selection setting")
        if not before:
            self.restore_option = True
            mgr.EnableContourSelection = True
        for step, role in enumerate(TARGET, 1):
            self.stage = f"step[{step}].prepare"
            data = read(mgr, "CreateSelectData")
            data.Mark = MARK
            require(_int(read(data, "Mark"), MARK) and read(mgr, "EnableContourSelection") is True
                    and self.state(f"ready-{step}", step - 1) == self.config
                    and _int(mgr.GetSelectedObjectCount2(MARK), step - 1), "wrong selection context")
            self.stage = f"step[{step}].Select2"
            index = self.positions[role]
            self.record(intent="ISketchContour.Select2", step=step, role=role, source_index=index,
                        append=True, mark=MARK)
            self.select_attempted = True
            returned = _scalar(_capture(lambda: self.originals[index].Select2(True, data)))
            self.record(selection_step=step, selection_returned=returned)
            if returned is not True:
                self.fail(self.stage, ValueError(f"selection refused or unreadable: {returned}"))
            self.readback(step)
            require(returned is True, "selection did not succeed")


def run_stage(app, path, expected_sha, record):
    """Observe one sequence of three appends. Never retry a failed selection."""
    probe = ContourProbe(app, Path(path), record)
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
    complete = probe.steps == [1, 2, 3]
    members = complete and all(probe.direct_members)
    contours = complete and all(probe.direct_contours)
    result = dict(membership_verified=complete and not probe.failures,
                  member_identity_verified=members, contour_identity_verified=contours,
                  binding_verified=members and contours and not probe.failures,
                  native_verified=False, selection_attempted=probe.select_attempted,
                  steps=probe.steps, failures=probe.failures)
    probe.record(contour_binding=result)
    if probe.failures:
        first = probe.failures[0]
        raise ValueError(f"{first['stage']}: {first['message']}")
    return result
