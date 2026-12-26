"""An explicit sketch support proved before entry, in edit and after solving."""
from .windows import _com_value as read
from .windows_face_circle import _support_matches
from .windows_feature_inspection import _state
from .windows_profile_material import axes_for
from .windows_profile_selection import _both, _require
from .windows_reference_planes import member
from .windows_revolves import _sketch_has_plane
from .windows_simple_hole_geometry import single_body


class BoundSupport:
    def __init__(self, app, doc, kind, target):
        self.app = app
        self.doc = doc
        self.kind = kind
        self.selection = read(doc, "SelectionManager")
        self.check_empty()
        if kind == "face":
            self.target = target.face
            _require(_both(app, target.body, single_body(doc))
                     and _both(app, read(self.target, "GetBody"), target.body)
                     and read(read(self.target, "GetSurface"), "IsPlane") is True,
                     "expected a planar face of the registered single solid")
        else:
            _require(kind == "reference", "invalid support type")
            self.target = member(app, doc, target)
            _require(read(self.target, "IsSuppressed") is False
                     and read(self.target, "IsRolledBack") is False, "unavailable reference plane")

    def check_empty(self):
        _require(self.selection.GetSelectedObjectCount2(-1) == 0, "existing selection refused")

    def select(self):
        self.check_empty()
        if self.kind == "face":
            data = read(self.selection, "CreateSelectData")
            data.Mark = 0
            ok = self.target.Select4(False, data)
        else:
            ok = self.target.Select2(False, 0)
        _require(ok is True, "native support selection failed")
        self.check_selected()
        return True

    def check_selected(self):
        sel = self.selection
        _require(sel.GetSelectedObjectCount2(-1) == 1 and sel.GetSelectedObjectCount2(0) == 1
                 and sel.GetSelectedObjectType3(1, -1) == (2 if self.kind == "face" else 4)
                 and sel.GetSelectedObjectMark(1) == 0
                 and _both(self.app, self.target, sel.GetSelectedObject6(1, -1)),
                 "support selection does not identify the requested object")

    def verify(self, sketch):
        if self.kind == "face":
            _support_matches(self.app, sketch, self.target)
        else:
            _require(_sketch_has_plane(self.app, sketch, self.target, trace_scope="profile-support"),
                     "sketch does not reference the chosen datum")
        axes_for(read(read(sketch, "ModelToSketchTransform"), "ArrayData"))


def resolve(context, kind, token):
    from ..daemon.operations import _observe_entities, _register_entities

    app, entry = context.app, context.entry
    doc = entry.document
    if kind == "face":
        state, _, _ = _state(app, doc)
        scope = dict(kind="face", configuration=state["configuration"], update_stamp=context.expected_update_stamp)
        entry.entities.resolve(token, **scope)
        result, bindings = _observe_entities(context, "face")
        _require(result["ok"], "could not refresh support faces")
        _register_entities(context, result, bindings, "face")
        target = entry.entities.resolve(token, **scope).binding
    else:
        target = context.documents.resolve_feature(entry, token)
    return BoundSupport(app, doc, kind, target)
