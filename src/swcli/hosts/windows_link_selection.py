"""Keep diameter creation bound to the original sketch and circle centers."""

from ..linked_diameter import require
from .native_trace import native_call
from .windows import _com_value as read, _dispatch
from .windows_dimensions import _same
from .windows_entity_references import _reference_bytes, capture_verified_reference, resolve_verified_reference
from .windows_feature_inspection import _integer
from .windows_sketch_references import _key


def _both(app, a, b):
    return a is not None and b is not None and _same(app, a, b) and _same(app, b, a)


def _count(manager, count):
    for mark in (-1, 0):
        require(_integer(manager.GetSelectedObjectCount2(mark), "selection count") == count,
                "selection count or mark changed")


def empty(manager):
    _count(manager, 0)


def _selected(manager, index, mark, kind):
    require(_integer(manager.GetSelectedObjectMark(index), "selection mark") == 0
            and _integer(manager.GetSelectedObjectType3(index, mark), "selection type") == kind,
            "selection mark or type changed")
    raw = manager.GetSelectedObject6(index, mark)
    require(raw is not None, "missing selected object")
    return _dispatch(raw)


def selected_sketch(app, manager, feature):
    _count(manager, 1)
    for mark in (-1, 0):
        require(_both(app, _selected(manager, 1, mark, 9), feature), "selected sketch identity changed")


class CircleBindings:
    """AddRelation can replace segment wrappers while retaining the original centers."""

    def __init__(self, app, doc, sketch, manager, live, keys):
        self.app, self.doc, self.sketch, self.manager = app, doc, sketch, manager
        self.extension = read(doc, "Extension")
        self.references, self.centers = {}, {}
        for key in keys:
            center = read(live[key], "GetCenterPoint2")
            require(center is not None, "circle center missing")
            self.centers[key] = center
            self.references[key] = capture_verified_reference(app, self.extension, live[key])

    def _verify(self, key, obj):
        current = _key(self.app, self.sketch, obj)
        require(type(current[0]) is int and current == key and current[0] == 1
                and _both(self.app, read(obj, "GetCenterPoint2"), self.centers[key]),
                "driver selection or circle center changed")

    def resolve(self, key):
        obj = resolve_verified_reference(self.extension, self.references[key])
        self._verify(key, obj)
        return obj

    def _selected_circle(self, key, target, actual):
        self._verify(key, actual)
        raw = native_call("link-diameter", "IModelDocExtension.GetPersistReference3",
                          lambda: self.extension.GetPersistReference3(actual))
        resolved = resolve_verified_reference(self.extension, _reference_bytes(raw))
        self._verify(key, resolved)
        require(_both(self.app, target, resolved), "wrong selected circle reference")

    def selected(self, *keys):
        # Compare independently resolved native objects, never reference
        # bytes or a sketch-local ID alone. The selection can change without
        # a change to the update stamp.
        targets = [self.resolve(key) for key in keys]
        for mark in (-1, 0):
            _count(self.manager, len(keys))
            for index, (key, target) in enumerate(zip(keys, targets), 1):
                self._selected_circle(key, target, _selected(self.manager, index, mark, 10))

    def clear_pair(self, driver, other):
        # SOLIDWORKS may select both inputs to the equal-radius relation.
        if _integer(self.manager.GetSelectedObjectCount2(-1), "selection count"):
            self.selected(driver, other)
            self.doc.ClearSelection2(True)
        empty(self.manager)
