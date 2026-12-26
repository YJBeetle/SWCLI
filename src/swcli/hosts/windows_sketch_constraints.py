"""Single-relation edits on an idle, unabsorbed, registered planar sketch."""
import math

from ..sketch_constraints import CODES, OP, TOL, point, require, validate_input, verify_geometry
from .native_trace import native_call
from .windows import _com_value as read, _dispatch, _error
from .windows_circle_positions import _length
from .windows_constraint_selection import bind_inputs, verify_selected
from .windows_dimension_pitch import _quiet_input
from .windows_dimensions import _annotation_location, _configuration, _integer, _same_dimension, _variant
from .windows_document_detailing import _native_windows
from .windows_feature_depth import _running_command
from .windows_link_selection import _both, _count, empty, selected_sketch
from .windows_linked_diameter import _health
from .windows_rectangle_center import _key as point_key
from .windows_sketch_inspection import _segment, inspect_sketch_windows
from .windows_sketch_rebuild import force_verified_edit
from .windows_segment_edit import _deselect_segment
from .windows_feature_inspection import _integer as strict_int
from .windows_sketch_references import _key as segment_key

POINTS = {"start": "GetStartPoint2", "end": "GetEndPoint2", "center": "GetCenterPoint2"}
AXES = {"horizontal-distance": 11, "vertical-distance": 12}


class Profile:
    """Keep roles and native identities independent of COM wrapper and array order."""

    def __init__(self, app, doc, feature, scope, segment_refs):
        self.app, self.feature = app, feature
        self.segment_refs = segment_refs
        require(read(feature, "IsSuppressed") is False and read(feature, "IsFrozen") is False,
                "suppressed or frozen sketch")
        self.sketch = read(feature, "GetSpecificFeature2")
        self.rows = {}
        options = {"segment_references": True} if segment_refs else {}
        raw = inspect_sketch_windows(app=app, document=doc, sketch_feature=feature,
                                     max_segments=256, reference_scope=scope, native_index=self.rows, **options)
        require(raw["ok"], raw.get("error", {}).get("message", "sketch inspection failed"))
        self.frame = raw["model_to_sketch_transform"]
        require(not raw["editing"] and not raw["sketch"]["absorbed"] and read(self.sketch, "Is3D") is False,
                "expected idle unabsorbed planar sketch")
        self.status = _integer(self.sketch, "GetConstrainedStatus")
        require(self.status in (2, 3), "over-defined or unresolved sketch")
        self.roles = {}
        for key, row in self.rows.items():
            for role, token in row["references"].items():
                if role != "contour":
                    require(token not in self.roles, "ambiguous reference")
                    self.roles[token] = key, role
        self.refresh()

    def refresh(self):
        raw = read(self.sketch, "GetSketchSegments")
        require(isinstance(raw, (list, tuple)) and len(raw) == len(self.rows), "segment count changed")
        self.live, self.points, self.membership = {}, {}, {}
        for obj in raw:
            segment = _dispatch(obj)
            key = segment_key(self.app, self.sketch, segment)
            require(key in self.rows and key not in self.live, "sketch segment identity changed")
            self.check_segment(segment, key)
            self.live[key] = segment
            for role, member in POINTS.items():
                if role not in self.rows[key]["references"]:
                    continue
                handle = read(segment, member)
                pair = point_key(self.app, self.sketch, handle)
                xy = point(self.rows[key]["geometry"][role + "_mm"])
                require(pair not in self.points or self.points[pair] == xy, "ambiguous point ID")
                self.points[pair] = xy
                self.membership[key, role] = pair
                self.check_point(handle)

    def check_segment(self, segment, key):
        row = self.rows[key]
        observed = _segment(segment, 0, **({"free": True} if self.segment_refs else {"profile": True}))
        if not self.segment_refs:
            # The default closed-loop references lack arc trim metadata. Keep
            # independent length and rotation evidence for every non-target arc.
            for field in ("length_mm", "rotation"):
                if field in observed:
                    row.setdefault(field, observed[field])
        if "rotation" in observed:
            require(type(observed["rotation"]) is int and observed["rotation"] in (-1, 1), "unknown arc winding")
        require(type(key[0]) is int and read(segment, "ConstructionGeometry") is row["construction"]
                and all(observed.get(k) == row.get(k) for k in ("geometry", "rotation", "length_mm")),
                "non-target or target geometry changed")

    def check_point(self, handle):
        pair = point_key(self.app, self.sketch, handle)
        coords = tuple(read(handle, a) for a in "XYZ")
        require(_both(self.app, read(handle, "GetSketch"), self.sketch) and pair in self.points
                and all(type(v) in (int, float) for v in coords)
                and math.dist(tuple(1000*v for v in coords), (*self.points[pair], 0.)) <= TOL,
                "point identity or geometry changed")
        return pair

    def resolve(self, role):
        key, name = role
        segment = self.live[key]
        if name == "segment":
            return segment, self.rows[key]["geometry"]
        handle = read(segment, POINTS[name])
        pair = self.check_point(handle)
        require(pair == self.membership[role], "point no longer belongs to requested role")
        return handle, self.points[pair]

    def fingerprint(self):
        return (self.frame, {k: (v["geometry"], v["construction"], v.get("rotation"), v.get("length_mm"))
                             for k, v in self.rows.items()}, self.points, self.membership)


def _entity(profiles, handle, code):
    require(type(code) is int and code in (2, 3, 4), "unsupported relation entity")
    obj = _dispatch(handle)
    owner = read(obj, "GetSketch")
    index, = [i for i, item in enumerate(profiles) if _both(item.app, item.sketch, owner)]
    item = profiles[index]
    if code == 2:
        return index, code, item.check_point(obj)
    key = segment_key(item.app, item.sketch, obj)
    require(key in item.live and code == 3 + key[0], "foreign relation segment")
    item.check_segment(obj, key)
    return index, code, key


def _pierce_members(profiles, types, definitions):
    """Bind the two definition objects by owner, independent of entity-array order."""
    require(len(profiles) == 2 and len(definitions) == 2
            and all(type(t) is int for t in types) and sorted(types) == [2, 3],
            f"pierce requires one point and one line, GetEntitiesType={types!r}")
    app = profiles[0].app
    keys = {}
    for slot, raw in enumerate(definitions):
        obj = _dispatch(raw)
        owner = read(obj, "GetSketch")
        require(owner is not None, f"missing pierce definition owner at {slot}")
        matches = []
        for index, profile in enumerate(profiles):
            forward = app.IsSame(owner, profile.sketch)
            reverse = app.IsSame(profile.sketch, owner)
            require(type(forward) is type(reverse) is int and forward == reverse and forward in (0, 1),
                    f"unresolved pierce owner identity at {slot} against sketch {index}")
            if forward:
                matches.append(index)
        require(len(matches) == 1 and matches[0] not in keys,
                f"missing, duplicate or ambiguous pierce owner at {slot}")
        index = matches[0]
        # A pierce reference here is strictly a point in the edited sketch
        # and a line in the distinct guide sketch. Recheck actual native IDs,
        # point coordinates, line geometry and ownership via the normal path.
        try:
            member = _entity(profiles, obj, (2, 3)[index])
            require(member[0] == index, "pierce definition owner changed")
        except Exception as exc:
            raise ValueError(f"pierce GetDefinitionEntities2[{slot}] owner={index}, "
                             f"GetEntitiesType={types!r}: {exc}") from exc
        keys[index] = member
    return keys[0], keys[1]


def _signature(profiles, relation, doc, config, readonly, *, pierce_inputs=None, pierce_refs=None):
    kind = _integer(relation, "GetRelationType")
    count = _integer(relation, "GetEntitiesCount")
    require(read(relation, "Suppressed") is False and kind in (1, 4, 5, 6, 8, 9, 11, 14, 15, 25, 26, 40)
            and 1 <= count <= 3, "unsupported or suppressed sketch relation")
    types = read(relation, "GetEntitiesType")
    entities = read(relation, "GetDefinitionEntities2")
    require(all(isinstance(a, (tuple, list)) and len(a) == count for a in (types, entities)),
            "incomplete relation entities")
    if kind == CODES["pierce"]:
        if tuple(types) == (2, 2) and all(type(t) is int for t in types):
            from .windows_pierce import verify_pair
            try:
                keys = verify_pair(profiles, doc, relation, entities, pierce_inputs, pierce_refs)
            except Exception as failure:
                message = f"pierce GetEntitiesType=(2, 2) proof failed: {failure}"
                if pierce_inputs is not None:
                    try:
                        from .windows_pierce_diagnostic import observe
                        detail = observe(profiles, relation, entities, pierce_inputs)
                    except Exception as exc:
                        detail = "diagnostic unavailable: " + type(exc).__name__
                    message += "; " + detail
                raise ValueError(message) from failure
        else:
            keys = _pierce_members(profiles, types, entities)
    else:
        keys = tuple(sorted(_entity(profiles, entity, code) for entity, code in zip(entities, types)))
    require(len(set(keys)) == count, "duplicate relation member")
    axis, driver = 0, None
    if kind in (1, 15):
        display = _dispatch(read(relation, "GetDisplayDimension"))
        axis = _integer(display, "Type2")
        require((kind == 1 and axis in (11, 12) and count == 2 and list(types) == [2, 2])
                or (kind == 15 and axis == 6 and list(types) == [4]), "unsupported dimension")
        role = {11: "center_x", 12: "center_y", 6: "diameter"}[axis]
        facts, _ = _length(profiles[0].app, doc, profiles[0].feature, display, role, config, readonly)
        driver = facts["native_name"], facts["value"]
    return (kind, keys, axis), driver


def _graph(profiles, doc, config, readonly):
    rm = read(profiles[0].sketch, "RelationManager")
    counts = [rm.GetRelationsCount(i) for i in range(4)]
    require(all(type(v) is int for v in counts) and 0 <= counts[0] <= 256 and counts[1:3] == [0, 0]
            and 0 <= counts[3] <= 1, "over-defined, dangling or unsupported external relations")
    raw = rm.GetRelations(0)
    if raw is None and counts[0] == 0:
        raw = ()
    require(isinstance(raw, (tuple, list)) and len(raw) == counts[0], "incomplete relation census")
    graph, handles = {}, {}
    for obj in raw:
        rel = _dispatch(obj)
        key, driver = _signature(profiles, rel, doc, config, readonly)
        require(key not in graph, "duplicate relation")
        graph[key], handles[key] = driver, rel
    require(counts[3] == sum(any(m[0] == 1 for m in key[1]) for key in graph), "external relation mismatch")
    return graph, handles


def _resolve(profiles, roles, p):
    handles, values, identities = [], [], []
    for index, role in roles:
        obj, value = profiles[index].resolve(role)
        code = 3 + role[0][0] if role[1] == "segment" else 2
        identities.append(_entity(profiles, obj, code))
        handles.append(obj)
        values.append(value)
    kind = p["relation"]
    types = [i[1] for i in identities]
    require(types == {"tangent": [3, 4], "symmetric": [2, 2, 3], "pierce": [2, 3],
                      "coincident": [2, 3]}.get(kind, [2, 2]) and len(set(identities)) == len(roles),
            "wrong ordered element roles or repeated point")
    if kind == "coincident":
        item, line = profiles[0], roles[1][1][0]
        require(identities[0][-1] not in (item.membership[line, "start"], item.membership[line, "end"]),
                "point already belongs to this line")
    verify_geometry(p, values, profiles[0].frame, profiles[1].frame if len(profiles) == 2 else None)
    key = CODES[kind], tuple(sorted(identities)), AXES.get(kind, 0)
    return key, handles, values


def _preflight(graph, key, status, mode):
    if mode != "add":
        require(key in graph, "requested relation missing")
        return
    require(status == 2 and len(graph) < 256 and key not in graph, "duplicate or over-defining relation")
    if key[0] == 1:
        conflict = 26 if key[2] == 11 else 25
        require((conflict, key[1], 0) not in graph, "distance conflicts with alignment")


def _verify_change(before, after, key, mode):
    expected = dict(before)
    if mode == "add":
        require(key in after, "new relation not found")
        expected[key] = after[key]
    elif mode == "remove":
        del expected[key]
    require(after == expected, "non-target relation or dimension changed")


def _release_owned(app, doc, profiles, selected, driver, config, check, result, *, refs=None):
    """Inspect both views before any deselection. Never sweep the global selection."""
    manager = read(doc, "SelectionManager")
    count, unmarked = [strict_int(manager.GetSelectedObjectCount2(m), "selection count") for m in (-1, 0)]
    result.update(selection_counts=[count, unmarked], selection_marks=[], selection_types=[], deselect_status=[])
    require(0 <= count <= 3, "unexpected selection count")
    for i in range(1, count+1):
        result["selection_marks"].append(strict_int(manager.GetSelectedObjectMark(i), "selection mark"))
        result["selection_types"].append(strict_int(manager.GetSelectedObjectType3(i, -1), "selection type"))
    require(unmarked == count and not any(result["selection_marks"]), "foreign marked selection")
    if not count:
        return
    stamp = _integer(doc, "GetUpdateStamp")

    def snapshot(n):
        check(editing=True)
        _count(manager, n)
        identities = []
        for i in range(1, n+1):
            require(strict_int(manager.GetSelectedObjectMark(i), "mark") == 0, "selection mark changed")
            views = []
            for mark in (-1, 0):
                typ = strict_int(manager.GetSelectedObjectType3(i, mark), "type")
                obj = _dispatch(manager.GetSelectedObject6(i, mark))
                if typ == 14:
                    require(driver is not None and n == 1, "unexpected selected dimension")
                    facts, actual = _length(app, doc, profiles[0].feature, obj, driver[0], config, False)
                    require(facts["native_name"] == result["driver_name"]
                            and _same_dimension(app, actual, driver[1]) and _same_dimension(app, driver[1], actual),
                            "selected driver identity changed")
                    views.append(("driver", result["driver_name"]))
                else:
                    require(typ in (10, 11, 24), "unknown selected object")
                    key = _entity(profiles, obj, 2 if typ == 11 else 3+_integer(obj, "GetType"))
                    require(key in selected and typ == (11 if key[1] == 2 else 24 if key[0] else 10),
                            "foreign selected element")
                    original = selected[key]
                    try:
                        verify_selected(app, doc, profiles[key[0]], key, obj, original, refs)
                    except Exception as exc:
                        raise ValueError(f"selected element {i} type={typ} mark-view={mark}: {exc}") from exc
                    views.append(key)
            require(views[0] == views[1] and views[0] not in identities, "ambiguous selection")
            identities.append(views[0])
        check(editing=True)
        require(_integer(doc, "GetUpdateStamp") == stamp, "document changed during selection cleanup")
        return identities

    remaining = snapshot(count)
    while remaining:
        require(snapshot(len(remaining)) == remaining, "selection changed before deselect")
        status = native_call(OP, "DeSelect2", lambda: _deselect_segment(manager))
        result["deselect_status"].append(strict_int(status, "deselection status"))
        require(status in (-1, 1), "deselection refused")
        remaining.pop(0)
    empty(manager)


def _edit(app, doc, profiles, roles, values, check, before, target, config, result):
    owner = profiles[0]
    manager, selection = read(doc, "SketchManager"), read(doc, "SelectionManager")
    rm = read(owner.sketch, "RelationManager")
    entered = False
    selected = {}
    verified_refs = None
    driver = None

    def verify_selection():
        _count(selection, len(selected))
        for i, expected in enumerate(selected, 1):
            actual = selection.GetSelectedObjectMark(i)
            require(type(actual) is int and actual == 0, "unexpected selection mark")
            for mark in (-1, 0):
                typ = selection.GetSelectedObjectType3(i, mark)
                want = 11 if expected[1] == 2 else (24 if expected[0] else 10)
                require(type(typ) is int and typ == want, "unexpected selection type")
                obj = selection.GetSelectedObject6(i, mark)
                require(_entity(profiles, obj, expected[1]) == expected
                        and _both(app, _dispatch(obj), selected[expected]), "foreign selection")

    check()
    empty(selection)
    try:
        require(owner.feature.Select2(True, 0) is True, "sketch selection failed")
        selected_sketch(app, selection, owner.feature)
        check()
        entered = result["may_have_changed"] = True
        read(doc, "EditSketch")
        check(editing=True)
        empty(selection)
        for profile in profiles:
            initial = profile.fingerprint()
            profile.refresh()
            require(initial == profile.fingerprint(), "point identities changed entering edit")
        edit_stamp = _integer(doc, "GetUpdateStamp")

        def check_pending():
            check(editing=True)
            require(_integer(doc, "GetUpdateStamp") == edit_stamp, "document changed during edit preparation")

        key, handles, coords = _resolve(profiles, roles, values)
        graph, bindings = _graph(profiles, doc, config, False)
        require(key == target and graph == before, "sketch bindings changed entering edit")
        check_pending()
        empty(selection)
        if values["mode"] == "remove":
            result["attempted"] = True
            require(native_call(OP, "DeleteRelation", lambda: rm.DeleteRelation(bindings[key])) is True,
                    "relation deletion refused")
        elif key[0] == 1:
            horizontal = key[2] == 11
            x, y = ((a+b)/2 for a, b in zip(*coords))
            gap = max(2., values["distance_mm"]/4)
            loc = _annotation_location(app, owner.sketch, (x if horizontal else x+gap)/1000,
                                       (y+gap if horizontal else y)/1000)
            method = "AddHorizontalDimension2" if horizontal else "AddVerticalDimension2"
            with _quiet_input(app, result["cleanup_errors"]):
                for handle in handles:
                    check_pending()
                    verify_selection()
                    require(handle.Select4(True, _variant("dispatch", None)) is True, "point selection failed")
                    selected[_entity(profiles, handle, 2)] = handle
                check_pending()
                verify_selection()
                result["attempted"] = True
                display = native_call(OP, method, lambda: getattr(doc, method)(*loc))
                require(display is not None, "no dimension returned")
                role = "center_x" if horizontal else "center_y"
                facts, dimension = _length(app, doc, owner.feature, display, role, config, False)
                driver = role, dimension
                result["driver_name"] = facts["native_name"]
        else:
            array = _variant("dispatch-array", tuple(handles))
            selected.update((_entity(profiles, h, 2 if role[1] != "segment" else 3+role[0][0]), h)
                            for h, (_, role) in zip(handles, roles))
            refs = None
            options = {}
            if key[0] == CODES["pierce"]:
                # Only the local point may use the verified role binding for
                # deselection. The external guide still needs direct identity.
                refs = bind_inputs(app, doc, owner, {key[1][0]: handles[0]})
                options = dict(pierce_inputs=handles, pierce_refs=refs)
            if values["relation"] in ("coincident", "symmetric", "tangent") and owner.segment_refs:
                refs = bind_inputs(app, doc, owner, selected)
            check_pending()
            empty(selection)
            result["attempted"] = True
            relation = native_call(OP, "AddRelation", lambda: rm.AddRelation(array, key[0]))
            require(relation is not None and _signature(profiles, relation, doc, config, False, **options)[0] == key,
                    "wrong native relation returned")
            verified_refs = refs
    finally:
        try:
            require(_both(app, read(app, "ActiveDoc"), doc), "active document changed")
            active = read(manager, "ActiveSketch")
            if active is not None:
                require(entered and _both(app, active, owner.sketch), "foreign active edit")
                _release_owned(app, doc, profiles, selected, driver, config, check, result, refs=verified_refs)
                empty(selection)
                native_call(OP, "ExitSketch", lambda: manager.InsertSketch(True))
            elif not entered and selection.GetSelectedObjectCount2(-1):
                selected_sketch(app, selection, owner.feature)
                require(strict_int(_deselect_segment(selection), "sketch deselection") in (-1, 1),
                        "sketch deselection failed")
            require(read(manager, "ActiveSketch") is None, "sketch edit remained open")
            empty(selection)
        except Exception as exc:
            result["cleanup_errors"].append("exit sketch: " + str(exc))
    return driver


def constrain(app, doc, feature, scope, values, guard, *, guide=None, bindings=None):
    result = dict(ok=False, action=OP, attempted=False, may_have_changed=False, cleanup_errors=[],
                  before_update_stamp=scope[-1], **values)
    try:
        validate_input(values)
        require(_native_windows() and read(app, "RevisionNumber") == "33.5.0"
                and read(app, "Visible") is False and _integer(app, "GetDocumentCount") == 1,
                "expected isolated hidden SW 2025 SP5")
        require((guide is not None) == (values["relation"] == "pierce"), "unexpected guide binding")
        config = _configuration(doc)
        readonly = read(doc, "IsOpenedReadOnly")
        write = values["mode"] != "verify"
        require(type(readonly) is bool and not (write and readonly), "writable part required")
        manager, selection = read(doc, "SketchManager"), read(doc, "SelectionManager")
        sketch = read(feature, "GetSpecificFeature2")
        if guide is not None:
            other = read(guide, "GetSpecificFeature2")
            require(other is not None and all(type(v) is int and v == 0
                    for v in (app.IsSame(sketch, other), app.IsSame(other, sketch))), "guide aliases target")

        def check(editing=False):
            guard()
            require(_both(app, read(app, "ActiveDoc"), doc) and _integer(doc, "GetType") == 1
                    and read(app, "Visible") is False and _integer(app, "GetDocumentCount") == 1
                    and _configuration(doc) == config and _integer(doc, "GetConfigurationCount") == 1
                    and read(doc, "IsOpenedReadOnly") is readonly and read(doc, "IsOpenedViewOnly") is False,
                    "active part or configuration changed")
            active = read(manager, "ActiveSketch")
            if editing:
                require(_both(app, active, sketch), "wrong active edit")
            else:
                require(active is None and not _running_command(app)["ui_active"], "unexpected active edit")
            if not result["may_have_changed"]:
                require(_integer(doc, "GetUpdateStamp") == scope[-1], "stale constraint request")

        def inspect(stamp):
            items = [Profile(app, doc, f, (*scope[:2], values[field], stamp), values.get("segment_references"))
                     for f, field in ((feature, "sketch_id"), (guide, "guide_sketch_id")) if f is not None]
            require(_both(app, sketch, items[0].sketch) and
                    (guide is None or _both(app, other, items[1].sketch)), "registered sketch changed")
            return items

        check()
        empty(selection)
        _health(doc, tree_end=True)
        profiles = inspect(scope[-1])
        roles = []
        for i, token in enumerate(values["element_ids"]):
            owner = 1 if i == 1 and guide is not None else 0
            require(token in profiles[owner].roles, "stale or foreign sketch element")
            roles.append((owner, profiles[owner].roles[token]))
        key, _, _ = _resolve(profiles, roles, values)
        before, _ = _graph(profiles, doc, config, readonly)
        result.update(native_type=key[0], relations_before=len(before))
        _preflight(before, key, profiles[0].status, values["mode"])
        if values.get("bind_driver"):
            from .windows_point_distance import preflight
            require(bindings is not None, "driver registry unavailable")
            preflight(profiles[0], roles, before, values["mode"], readonly, key[2]-11)
        initial = [p.fingerprint() for p in profiles]
        driver = None
        if write:
            driver = _edit(app, doc, profiles, roles, values, check, before, key, config, result)
            require(not result["cleanup_errors"], "sketch cleanup failed")
            check()
            result["rebuilt"] = native_call(OP, "EditRebuild3", lambda: read(doc, "EditRebuild3")) is True
            require(result["rebuilt"], "constraint rebuild failed")
        else:
            result["rebuilt"] = False

        def verify():
            check()
            empty(selection)
            _health(doc, tree_end=True)
            stamp = _integer(doc, "GetUpdateStamp")
            require(stamp >= scope[-1] if write else stamp == scope[-1], "unexpected update stamp")
            candidate = None
            final = inspect(stamp)
            require(initial == [p.fingerprint() for p in final]
                    and _resolve(final, roles, values)[0] == key, "sketch geometry or point identity changed")
            after, relation_handles = _graph(final, doc, config, readonly)
            _verify_change(before, after, key, values["mode"])
            if key[0] == 1:
                name, actual = after[key]
                require(name == result.get("driver_name", name) and abs(actual-values["distance_mm"]) <= TOL,
                        "wrong driving dimension")
                result.update(driver_name=name, actual_mm=actual)
                if driver is not None:
                    display = _dispatch(read(relation_handles[key], "GetDisplayDimension"))
                    dim = display.GetDimension2(0)
                    require(dim is not None and _same_dimension(app, dim, driver[1])
                            and _same_dimension(app, driver[1], dim), "returned driver differs from relation")
                if values.get("bind_driver"):
                    from .windows_point_distance import capture
                    candidate = capture(final[0], doc, config, stamp, roles, key, relation_handles, values)
            check()
            empty(selection)
            require(_integer(doc, "GetUpdateStamp") == stamp, "part changed during verification")
            return stamp, final, after, candidate

        stamp, final, after, candidate = verify()
        if write and stamp == scope[-1]:
            def check_force_target():
                check()
                require(_both(app, read(feature, "GetSpecificFeature2"), sketch)
                        and (guide is None or _both(app, read(guide, "GetSpecificFeature2"), other)),
                        "changed sketch before or after forced rebuild")

            force_verified_edit(app, doc, stamp=stamp, check=check_force_target, operation=OP, result=result)
            stamp, final, after, candidate = verify()
            require(stamp > scope[-1], f"constraint verified but stamp {stamp} unchanged after ForceRebuild3")
        if candidate is not None:
            bindings.append(candidate)
        result.update(ok=True, constraint_status=final[0].status, geometry_unchanged=True,
                      relations_after=len(after))
    except Exception as exc:
        result["error"] = _error(exc)
    return result
